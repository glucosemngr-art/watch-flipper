"""One scan: search every source, update market prices, find leads, alert the phone.

Usage: python bot/scan.py --data DIR [--config config.yml] [--mock listings.json] [--test-alert] [--now EPOCH]
Secrets come from environment variables (see README).
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request

import yaml

import metals
import wanted
import cards
import coins
import luxe
import oem
import sources
from vault import Vault

DAY = 86400


def env(name):
    return (os.environ.get(name) or "").strip()


# ---------------------------------------------------------------- pricing

def quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def _trimmed(vals):
    vals = sorted(vals)
    q1, q3 = quantile(vals, 0.25), quantile(vals, 0.75)
    iqr = q3 - q1
    return [v for v in vals if q1 - 1.5 * iqr <= v <= q3 + 1.5 * iqr] or vals


def _clamp01(x):
    return max(0.0, min(1.0, x))


def speed_stats(samples, now, mk, s, bids=None):
    """Demand: how much people want this model, from listings the bot watched disappear (probable sales)
    and how hard people bid on its auctions.
    days: median days a sold listing was up (eBay listing date -> gone). per_week: probable sales a week.
    score 0-100 = 30% days to sell + 25% sales a week + 20% sell-through + 10% auction bidding + 15% price consistency. tier: hot / steady / slow / learning."""
    recent = [v for v in samples.values() if now - v["t"] <= s["lookback_days"] * DAY]
    if not recent:
        return {"tier": "learning", "score": None, "days": None, "per_week": 0, "sold": 0, "active": 0}
    gone = [v for v in recent if v.get("g")]
    watched = max(2.0, (now - min(v.get("f", v["t"]) for v in recent)) / DAY)  # days the bot has watched this model
    per_week = len(gone) / watched * 7
    durations = sorted((v["g"] - (v.get("c") or v.get("f", v["g"]))) / DAY for v in gone)
    days = durations[len(durations) // 2] if durations else None
    active = sum(1 for v in recent if not v.get("g") and now - v["t"] <= DAY)
    out = {"days": round(days, 1) if days is not None else None, "per_week": round(per_week, 1), "sold": len(gone),
           "active": active}
    if len(gone) < s["speed_min_sales"]:
        return {**out, "tier": "learning", "score": None}
    spread = (mk["p75"] - mk["p25"]) / mk["median"] if mk and mk.get("median") else 0.5
    through = per_week / max(active + len(gone), 1)  # share of the listings out there that sell each week
    out["sell_through"] = round(through, 2)
    recent_bids = [b["b"] for b in (bids or {}).values() if now - b["t"] <= s["lookback_days"] * DAY]
    avg_bids = sum(recent_bids) / len(recent_bids) if recent_bids else None
    out["avg_bids"] = round(avg_bids, 1) if avg_bids is not None else None
    score = round(100 * (0.30 * _clamp01((45 - days) / 38)          # sells in 7 days or less = full marks, 45+ = none
                         + 0.25 * _clamp01(per_week / 10)            # 10+ sales a week = full marks
                         + 0.20 * _clamp01(through / 0.25)           # a quarter of listings selling each week = full marks
                         + 0.10 * (_clamp01(avg_bids / 10) if avg_bids is not None else 0.5)  # bidding wars = wanted
                         + 0.15 * _clamp01((0.6 - spread) / 0.45)))  # tight prices = predictable resale
    tier = "hot" if score >= s["hot_score"] else "steady" if score >= s["steady_score"] else "slow"
    return {**out, "tier": tier, "score": score}


def market_stats(samples, now, lookback_days, retail=None, min_us=8):
    """Asking prices of listings seen lately, plus 'probable sales': Buy It Now listings that
    disappeared while they should still have shown up in the search (sold, or ended by the seller).
    US listings are used when there are enough of them (sellers abroad, Japan especially, often ask far
    more than watches sell for); asks more than 25% above retail are ignored."""
    recent = [v for v in samples.values() if now - v["t"] <= lookback_days * DAY]
    us = [v for v in recent if v.get("x") == 0]
    if len(us) >= min_us:
        recent = us
    if retail:
        recent = [v for v in recent if v["p"] <= retail * 1.25] or recent
    if not recent:
        return None
    kept = _trimmed([v["p"] for v in recent])
    out = {"median": quantile(kept, 0.5), "p25": quantile(kept, 0.25), "p75": quantile(kept, 0.75), "n": len(kept),
           "sold_median": None, "sold_n": 0}
    gone = [v["p"] for v in recent if v.get("g")]
    if gone:
        g = _trimmed(gone)
        out.update(sold_median=quantile(g, 0.5), sold_n=len(g))
    out["us_only"] = recent is us
    full = [v["p"] for v in recent if v.get("fs") is True]
    naked = [v["p"] for v in recent if v.get("fs") is False]
    if len(full) >= 4 and len(naked) >= 4:
        fm, nm = quantile(_trimmed(full), 0.5), quantile(_trimmed(naked), 0.5)
        if fm > nm:
            out["set_premium"] = (fm - nm) * 0.85  # asks; like the market, assume it sells for ~85% of the gap
            out["naked_ratio"] = min(1.0, nm / out["median"])
    return out


def expected_sale(mk, s):
    """What the watch should actually sell for, and what that's based on."""
    if mk.get("sold_n", 0) >= s["min_sold"]:
        sale, basis = mk["sold_median"] * s["sold_to_sale"], "sales"
    else:
        sale, basis = mk["median"] * s["ask_to_sale"], "asking"
    if mk.get("cap") and sale > mk["cap"]:  # used watches rarely sell for more than ~90% of a current retail price
        sale, basis = mk["cap"], basis + ", capped at 90% of retail"
    return sale, basis


def ebay_fee(sale, s):
    """eBay final value fee for watches: tiered %, charged on the total incl. the buyer's sales tax, plus a per-order fee."""
    base, fee, lo = sale * (1 + s["resale_tax_rate"]), 0.0, 0.0
    for hi, rate in s["fee_tiers"]:
        top = base if hi is None else min(base, hi)
        if top > lo:
            fee += (top - lo) * rate
        if hi is None or base <= hi:
            break
        lo = hi
    return fee + s["per_order_fee"]


def net_after_resale(sale, s):
    # a cheap watch ships in a padded mailer, not an insured box
    ship = s.get("small_ship", 10) if sale < s.get("small_ship_below", 300) else s["resale_shipping"]
    return sale - ebay_fee(sale, s) - ship


def profit_floor(price, normal, s):
    """Smallest profit worth a lead: $15 up to $100, then 15% of the price until the normal minimum."""
    return sources.deal_floor(price, normal, s)


def japan_landed(jpy, fx, s):
    """Total cost in dollars of a watch bought in Japan through a proxy (Buyee/ZenMarket) and shipped to you."""
    j = s["japan"]
    item = jpy * fx
    return (item + (j["proxy_fee_jpy"] + j["domestic_ship_jpy"]) * fx + j["intl_ship_usd"]
            + item * s["import_rate"] + s["import_fixed"])


def japan_max_jpy(sale, fx, s):
    """Highest Japan price (yen) that still leaves min_profit after reselling in the US."""
    if not sale or not fx:
        return None
    j = s["japan"]
    room = (net_after_resale(sale, s) - s["min_profit"] - j["intl_ship_usd"] - s["import_fixed"]
            - (j["proxy_fee_jpy"] + j["domestic_ship_jpy"]) * fx)
    return max(0, int(room / (fx * (1 + s["import_rate"])) // 1000 * 1000))


def box_papers(aspects):
    """eBay item specifics -> (box, papers): True / False / None."""
    def yn(*names):
        for n in names:
            v = str(aspects.get(n, "")).strip().lower()
            if v in ("yes", "true"):
                return True
            if v in ("no", "false"):
                return False
        return None
    return yn("With Original Box/Packaging", "With Original Box"), yn("With Papers")


TWO_WORD_BRANDS = ("grand seiko", "tag heuer", "christopher ward", "raymond weil", "frederique constant", "bell & ross")


def brand_of(m):
    n = m["name"].lower()
    return m.get("brand") or next((b for b in TWO_WORD_BRANDS if n.startswith(b)), n.split()[0])


def model_kw(m):
    return m.get("kw") or m["match"][0].split()[0]


def search_groups(models, sizes, limit, per=6):
    """Models packed into shared eBay searches, brand by brand: "(spb143,spb147,sbdc101)" finds all three at once.
    Busy keywords get fewer partners so a search rarely hits eBay's result limit (sizes = listings last seen)."""
    by_kw = {}
    for m in sorted(models, key=lambda m: (brand_of(m), m["id"])):
        by_kw.setdefault(model_kw(m), []).append(m)
    groups, cur, load = [], [], 0
    for kw in by_kw:
        n = sizes.get(kw, 30)
        if cur and (len(cur) >= per or load + n > limit * 0.75):
            groups.append(cur)
            cur, load = [], 0
        cur.append(kw)
        load += n
    if cur:
        groups.append(cur)
    return [(g, [m for kw in g for m in by_kw[kw]]) for g in groups]


def round_down(x, step=25):
    return int(math.floor(x / step) * step)


def evaluate(listing, model, market, s):
    """Return a lead dict if the listing is a deal, else None."""
    if not market or market["n"] < s["min_samples"]:
        return None
    sale, basis = expected_sale(market, s)  # what it should actually sell for
    net = net_after_resale(sale, s)
    price = listing["price"]
    if price > s["budget"]:
        return None
    intl = listing.get("country") not in (None, "", "US")
    tax = s["import_rate"] if intl else s["buy_tax_rate"]  # eBay adds sales tax, or US duty from abroad
    fixed = s["import_fixed"] if intl else 0                 # customs processing + carrier brokerage
    fs = listing["full_set"] if "full_set" in listing else sources.full_set(listing.get("text") or listing["title"])
    if fs is False and market.get("naked_ratio"):  # watch only: price it against other watch-only listings
        sale = sale * market["naked_ratio"]
        basis += ", watch-only price"
    if price <= s.get("small_deal_max", 100) and market.get("p25"):
        # cheap things: lots of sellers ask the same, so you can't sell above the cheaper quarter of them
        sale = min(sale, market["p25"])
        basis += ", capped at what the cheaper sellers ask"
    net = net_after_resale(sale, s)
    profit = net - price * (1 + tax) - fixed
    auction = bool(listing.get("auction"))
    floor = 0.25 if auction else s["too_good_floor"]  # auction bids start low on purpose
    sp = market.get("speed") or {}
    bar = s["min_profit"] * (s["slow_profit_x"] if sp.get("tier") == "slow" else 1)
    if model.get("vintage"):  # vintage: condition and originality vary a lot, so ask for more room
        bar *= s["vintage_profit_x"]
    bar = max(bar, price * s["min_margin"])  # big-ticket watches need a margin, not just a dollar amount
    bar = profit_floor(price, bar, s)
    if profit < bar or price < sale * floor:
        return None
    max_buy = min((net - profit_floor(price, s["min_profit"], s) - fixed) / (1 + tax), s["budget"])
    walk = int(min(price, max_buy))  # most you should pay: never more than asking
    opening = round_down(min(price, walk) * s["opening_ratio"])
    retail = model.get("retail")
    extra, ship = {}, listing.get("shipping", 0)
    if auction:
        walk = int(max_buy - ship)  # highest bid: total cost incl. shipping stays under max_buy
        opening = None
        extra = {"auction": True, "ends": listing.get("ends"), "bids": listing.get("bids", 0), "max_bid": walk,
                 "shipping": ship}
    lead = {
        "id": listing["id"], "source": listing["source"], "model": model["id"], "model_name": model["name"],
        "title": listing["title"], "url": listing["url"], "image": listing.get("image", ""),
        "seller": listing.get("seller", ""), "seller_score": listing.get("seller_score"),
        "condition": listing.get("condition", ""), "posted": listing.get("posted"),
        "price": round(price), "market": round(sale), "basis": basis, "sold_n": market.get("sold_n", 0), "max_buy": round(max_buy), "profit": round(profit),
        "pct_under_market": round(1 - price / sale, 3),
        "pct_under_retail": round(1 - price / retail, 3) if retail else None,
        "full_set": fs, "open_offer": opening, "walk_away": walk,
        "call_line": (f"Hi, is your {model['name']} still available? I'm a serious buyer and can move fast. "
                      f"{'' if fs else 'Does it come with the box and papers? '}When was it last serviced? "
                      f"Would you take ${opening:,}?") if not auction else
                     (f"Auction: bid up to ${walk:,}{f' (plus ${ship:,.0f} shipping)' if ship else ''}. "
                      f"Bid in the last minute so you don't push the price up early."),
    }
    lead.update(extra)
    if sp:
        lead["speed"] = {k: sp.get(k) for k in ("tier", "score", "days", "per_week", "sell_through", "avg_bids")}
    if intl:
        lead["ships_from"], lead["import_est"] = listing["country"], round(price * tax + fixed)
    if model.get("vintage"):
        lead["vintage"] = True
    if fs is False:  # naked: what a full set adds, and what an original box costs
        prem = market.get("set_premium") or sale * s["set_premium_default"]
        lead["naked"] = {"premium": round(prem), "premium_est": not market.get("set_premium"),
                         "net_gain": round(net_after_resale(sale + prem, s) - net)}
    lead["series"], lead["oem"] = model.get("series"), model.get("oem")
    lead["movement"], lead["refs"], lead["tells"] = model.get("movement"), model.get("refs"), model.get("tells")
    lead["photos_q"] = model.get("photos_q") or model["query"]
    for k in ("factory_img", "factory_page", "factory_src", "retail", "retail_note"):
        lead[k] = model.get(k)
    return lead


def recheck_leads(leads, by_id, markets, s, vault):
    """Recompute saved Buy It Now leads with today's market and settings.
    Leads that no longer clear the profit bar are dropped, unless you gave them a status or note."""
    try:
        touched = vault.load("notes.enc", {}) or {}
    except Exception:
        touched = {}
    for lid, old in list(leads.items()):
        m = by_id.get(old.get("model"))
        if old.get("auction") or not m:
            continue
        listing = {"id": lid, "source": old.get("source", "ebay"), "title": old["title"], "text": old["title"],
                   "price": old["price"], "url": old["url"], "image": old.get("image", ""),
                   "seller": old.get("seller", ""), "seller_score": old.get("seller_score"),
                   "condition": old.get("condition", ""), "posted": old.get("posted"),
                   "country": old.get("ships_from") or old.get("country") or "US", "full_set": old.get("full_set")}
        new = evaluate(listing, m, markets.get(m["id"]), s)
        if new:
            new.update(found=old["found"], quiet=old.get("quiet", False), full_set=old.get("full_set"))
            for k in ("box", "papers"):
                if k in old:
                    new[k] = old[k]
            for k in ("oem_check", "photo_check"):
                if k in old:
                    new[k] = old[k]
            leads[lid] = new
        elif lid not in touched:
            del leads[lid]


# ---------------------------------------------------------------- alerts

def notify_lead(topic, l, title, body, **kw):
    """A lead alert; auctions say so up front, with the time left and the max bid."""
    if l.get("auction"):
        mins = max(0, round(((l.get("ends") or 0) - time.time()) / 60))
        left = f"{mins} min" if mins < 60 else f"{mins // 60} h {mins % 60} min"
        title = f"AUCTION {left}: " + title.split(": ", 1)[-1]
        body = (f"Ends in {left}, {l.get('bids', 0)} bid{'s' if l.get('bids') != 1 else ''}. "
                f"BID UP TO {money(l.get('max_bid', 0))} (current {money(l['price'])} with shipping)\n" + body)
        kw["priority"] = "urgent" if mins <= 30 else "high"
    notify(topic, title, body, **kw)


def notify(topic, title, body, click=None, dashboard=None, priority="default", tags="watch"):
    if not topic:
        print(f"[alert skipped, no NTFY_TOPIC] {title}: {body}")
        return
    headers = {"Title": title.encode("ascii", "replace").decode(), "Priority": priority, "Tags": tags}
    if click:
        headers["Click"] = click
    if dashboard:
        headers["Actions"] = f"view, Dashboard, {dashboard}"
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode("utf-8"), headers=headers, method="POST")
    urllib.request.urlopen(req, timeout=15).read()


def money(x):
    return f"${x:,.0f}"


# ---------------------------------------------------------------- main

DEFAULTS = {
    "speed_min_sales": 4, "hot_score": 80, "steady_score": 55, "slow_profit_x": 2, "alert_speeds": ["hot", "steady", "learning"],
    "budget": 150000, "alert_budget": 5000, "min_margin": 0.08, "buy_tax_rate": 0.06, "auctions": True, "auction_window_min": 180, "mid_deal_margin": 0.15, "min_profit": 100, "resale_shipping": 30, "small_deal_max": 100, "small_deal_profit": 15, "small_ship": 10, "small_ship_below": 300,
    "fee_tiers": [[1000, 0.15], [7500, 0.065], [None, 0.03]], "per_order_fee": 0.40, "resale_tax_rate": 0.07,
    "min_sold": 5, "sold_to_sale": 0.95, "daily_call_limit": 5000, "min_samples": 8, "lookback_days": 60,
    "ask_to_sale": 0.85, "too_good_floor": 0.45, "opening_ratio": 0.88, "max_alerts_per_run": 8,
    "keep_leads_days": 45, "oem_checks_per_run": 6, "max_samples_per_model": 300, "ebay_results_per_model": 200,
    "import_rate": 0.15, "import_fixed": 25, "international": True, "retail_cap": 0.90,
    "vintage_profit_x": 1.5, "set_premium_default": 0.08,
    "japan": {"proxy_fee_jpy": 800, "domestic_ship_jpy": 1200, "intl_ship_usd": 60},
}


TRACK_MAX = 60  # per category: the oldest lookups drop off first


def add_tracked(state, data_dir, models, s, now):
    """Everything you look up on the dashboard is tracked from then on: read new lookup results, remember them in the
    (encrypted) state, and add them to the watch models / coin, card and luxury item lists for this scan."""
    tr = state.setdefault("tracked", {"watch": [], "coin": [], "card": [], "luxe": [], "ids": []})
    done = set(tr.setdefault("ids", []))
    folder = os.path.join(data_dir, "lookup")
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        rid = name[:-5]
        if not name.endswith(".json") or name.startswith("req-") or rid in done:
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                t = json.load(f).get("track")
        except (OSError, ValueError):
            continue
        tr["ids"].append(rid)
        if not t or t.get("kind") not in ("watch", "coin", "card", "luxe"):
            continue
        lst = tr.setdefault(t["kind"], [])
        key = t["name"].lower()
        if any(x["name"].lower() == key for x in lst):
            continue
        lst.append({"name": t["name"], "t": now, "model": t.get("model"), "item": t.get("item")})
        del lst[:-TRACK_MAX]
    del tr["ids"][:-500]
    known = {m["id"] for m in models} | {m["name"].lower() for m in models}
    extra = [x["model"] for x in tr.get("watch", []) if x.get("model") and x["model"]["id"] not in known and x["name"].lower() not in known]
    s = dict(s)
    for kind, mod, key in (("coin", coins, "coins"), ("card", cards, "cards"), ("luxe", luxe, "luxe")):
        base = (s.get(key) or {}).get("items") or mod.DEFAULTS["items"]
        names = {it[0].lower() for it in base}
        more = [x["item"] for x in tr.get(kind, []) if x.get("item") and x["item"][0].lower() not in names]
        if more:
            s[key] = {**(s.get(key) or {}), "items": list(base) + more}
    return models + extra, s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--config", default="config.yml")
    ap.add_argument("--mock", help="JSON file of listings to use instead of the live sources (testing)")
    ap.add_argument("--test-alert", action="store_true")
    ap.add_argument("--now", type=int)
    a = ap.parse_args()

    now = a.now or int(time.time())
    with open(a.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    s = {**DEFAULTS, **(cfg.get("settings") or {})}
    models = cfg["models"]
    by_id = {m["id"]: m for m in models}
    exclude = cfg.get("exclude", [])
    topic, dash = env("NTFY_TOPIC"), env("DASHBOARD_URL")
    if not dash and "/" in env("GITHUB_REPOSITORY"):  # GitHub Pages address of this repo
        owner, repo = env("GITHUB_REPOSITORY").split("/", 1)
        dash = f"https://{owner.lower()}.github.io/{repo}/"

    vault = Vault(a.data, env("PASSPHRASE"))
    state = vault.load("state.enc", {"samples": {}, "seen": {}, "seeded": [], "calls": {}, "runs": 0})
    doc = vault.load("leads.enc", {"leads": []})
    health, errors = {}, []
    models, s = add_tracked(state, a.data, models, s, now)
    by_id = {m["id"]: m for m in models}

    if a.test_alert:
        try:
            notify(topic, "LowBuy is connected",
                   "Test alert: your phone will get deals here." + (f"\nDashboard: {dash}" if dash else ""),
                   click=dash or None, dashboard=dash or None, tags="white_check_mark")
            health["ntfy"] = "ok"
        except Exception as e:
            health["ntfy"] = f"error: {e}"
            errors.append(f"ntfy: {e}")

    # ---- collect listings
    listings, ebay_tok = [], None
    pac = now - 8 * 3600  # eBay's daily limits reset at midnight Pacific (PST; an hour early in summer)
    today = time.strftime("%Y-%m-%d", time.gmtime(pac))
    runs_left = (DAY - pac % DAY) // 600  # scans still to come today, one every 10 minutes
    searched = {}  # model id -> (ids eBay returned, whether the result list was cut off at the limit)
    diag = state.setdefault("diag", {})  # model id -> what its last search returned and what got filtered
    n_kw = len({model_kw(m) for m in models})
    auction_calls = math.ceil(n_kw / 6) if s["auctions"] else 0
    # Spread the free daily eBay calls over the scans left today (keeping a little for detail checks):
    # with more models than that allows, each scan searches the ones that waited longest.
    used = state.get("calls", {}).get(today, 0)
    n_search = int((s["daily_call_limit"] * 0.97 - used) // max(1, runs_left)) - auction_calls
    mset = {**metals.DEFAULTS, **(s.get("metals") or {})}
    if mset["enabled"]:  # leave room for the gold & silver search and its listing checks
        n_search -= mset["searches_per_scan"] + mset["checks_per_scan"] + mset["auction_searches"]
    cset = {**cards.DEFAULTS, **(s.get("cards") or {})}
    if cset["enabled"]:  # and for Pokemon slabs & sealed: item searches and listing checks
        n_search -= cset["searches_per_scan"] + cset["checks_per_scan"] + cset["auction_searches"]
    oset = {**coins.DEFAULTS, **(s.get("coins") or {})}
    if oset["enabled"]:  # and for graded coins
        n_search -= oset["searches_per_scan"] + oset["checks_per_scan"] + oset["auction_searches"]
    lset = {**luxe.DEFAULTS, **(s.get("luxe") or {})}
    if lset["enabled"]:  # and for designer bags & fine jewelry
        n_search -= lset["searches_per_scan"] + lset["checks_per_scan"] + lset["auction_searches"]
    wset = {**wanted.DEFAULTS, **(s.get("wanted") or {})}
    if wset["enabled"]:  # and for Wanted requests (one search each, the ones that waited longest)
        n_search -= wset["searches_per_scan"]
    n_search = max(1, min(len(models), n_search))
    if a.mock:
        with open(a.mock, encoding="utf-8") as f:
            listings = json.load(f)
        health["ebay"] = "mock"
    else:
        calls = state.setdefault("calls", {})
        if env("EBAY_APP_ID") and env("EBAY_CERT_ID"):
            try:
                tok = ebay_tok = sources.ebay_token(env("EBAY_APP_ID"), env("EBAY_CERT_ID"))
                failed = 0
                searched_at = state.setdefault("searched_at", {})
                sizes = state.setdefault("kw_size", {})
                groups = search_groups(models, sizes, s["ebay_results_per_model"])
                for kws, gms in sorted(groups, key=lambda g: min(searched_at.get(m["id"], 0) for m in g[1]))[:n_search]:
                    calls[today] = calls.get(today, 0) + 1
                    try:
                        q = {"query": "(" + ",".join(kws) + ")", "min_price": min(m.get("min_price", 500) for m in gms)}
                        found = sources.ebay_search(tok, q, s["ebay_results_per_model"], s["international"])
                    except sources.SourceError as e:
                        failed += 1
                        errors.append(f"eBay {'/'.join(kws)}: {e}")
                        continue
                    cut = len(found) >= s["ebay_results_per_model"]  # only the newest came back: no "sold" guesses
                    mine = {m["id"]: (set(), set()) for m in gms}
                    for m in gms:
                        searched_at[m["id"]] = now
                        diag[m["id"]] = {"t": now, "hits": 0, "junk": 0, "other": 0, "kept": 0, "abroad": 0}
                    for it in found:
                        m = next((m for m in gms if sources.is_model(it["title"], m)), None)
                        if not m or it["price"] < m.get("min_price", 500):
                            continue
                        d = diag[m["id"]]
                        d["hits"] += 1
                        mine[m["id"]][0].add(it["id"])
                        mine[m["id"]][1].add((it["title"], it["price"]))
                        if sources.excluded(it["title"], exclude):
                            d["junk"] += 1
                            continue
                        d["kept"] += 1
                        d["abroad"] += it.get("country") not in (None, "", "US")
                        listings.append({**it, "model": m["id"]})
                    for m in gms:
                        searched[m["id"]] = (mine[m["id"]][0], cut, mine[m["id"]][1])
                    for kw in kws:  # how busy each keyword is decides how many share a search next time
                        n = sum(diag[m["id"]]["hits"] for m in gms if model_kw(m) == kw)
                        sizes[kw] = n * (2 if cut else 1) + 5
                if s["auctions"]:
                    kws = list(dict.fromkeys(model_kw(m) for m in models))
                    ends_before = now + s["auction_window_min"] * 60
                    for i in range(0, len(kws), 6):  # a few models per search keeps eBay usage low
                        try:
                            for it in sources.ebay_auctions(tok, kws[i:i + 6], ends_before, s["budget"]):
                                m = sources.match_model(it["title"], models)
                                if m and not sources.excluded(it["title"], exclude):
                                    it["model"] = m["id"]
                                    listings.append(it)
                                    # bids on auctions about to end: a direct sign of how wanted a model is
                                    state.setdefault("bids", {}).setdefault(m["id"], {})[it["id"]] = {"b": it.get("bids", 0), "t": now}
                        except sources.SourceError as e:
                            failed += 1
                            errors.append(f"eBay auctions: {e}")
                        calls[today] = calls.get(today, 0) + 1
                health["ebay"] = "ok" if not failed else f"{failed} searches failed"
            except sources.SourceError as e:
                health["ebay"] = f"error: {e}"
                errors.append(f"eBay login: {e}")
        else:
            health["ebay"] = "no keys yet"
        state["calls"] = {k: v for k, v in calls.items() if k >= time.strftime("%Y-%m-%d", time.gmtime(pac - 7 * DAY))}


    # ---- update price history (one sample per listing; later sightings update it)
    samples = state.setdefault("samples", {})
    fresh_scan = bool(listings) and health.get("ebay") == "ok"
    for mid in list(samples):
        m = by_id.get(mid)
        if not m:
            del samples[mid]
            continue
        samples[mid] = {k: v for k, v in samples[mid].items()
                        if (sources.is_model(v["title"], m) if "title" in v else not fresh_scan)}
    for it in listings:
        if it.get("model") not in by_id or it.get("auction"):  # a running bid isn't a price
            continue
        price = it["price"]
        if it.get("country") not in (None, "", "US"):
            # a listing abroad counts at what it costs a US buyer landed (import fees instead of sales tax),
            # so the market reflects the cheapest way to get one into the US, not just US asking prices
            price = round((price * (1 + s["import_rate"]) + s["import_fixed"]) / (1 + s["buy_tax_rate"]), 2)
        ms = samples.setdefault(it["model"], {})
        old = ms.get(it["id"], {})
        ms[it["id"]] = {"p": price, "t": now, "s": it["source"], "title": it["title"][:120],
                        "f": old.get("f", now), "c": it.get("posted") or old.get("c"),
                        "x": 0 if it.get("country") in (None, "", "US") else 1,
                        "fs": sources.full_set(it.get("text") or it["title"])}
    last_search = state.setdefault("last_search", {})  # model id -> time of its last full, successful search
    for mid, (ids, cut_off, title_price) in searched.items():
        prev = last_search.get(mid)
        last_search[mid] = None if cut_off else now
        if cut_off or not prev:  # eBay only returned the newest N (older ones drop out without selling), or no baseline yet
            continue
        was_there = [(k, v) for k, v in samples.get(mid, {}).items()
                     if not v.get("g") and "title" in v and v["t"] >= prev]  # listings present in the last search
        vanished = [v for k, v in was_there
                    if k not in ids and (v["title"], v["p"]) not in title_price]  # same title+price, new number = relist
        if not ids or len(vanished) > max(3, len(was_there) // 2):
            continue  # an empty or half-empty result is an eBay glitch, not a wave of sales
        for v in vanished:
            v["g"] = now
    # watches you sold (Flips tab) count as real sale prices for their model
    try:
        my_notes = vault.load("notes.enc", {}) or {}
    except Exception:
        my_notes = {}
    for nid, n in my_notes.items():
        mid, sold_for, sold_at = n.get("model"), n.get("sold_for"), n.get("sold_at")
        if n.get("status") == "sold" and mid in by_id and sold_for and sold_at and n.get("title"):
            samples.setdefault(mid, {})["own:" + nid] = {"p": float(sold_for), "t": sold_at, "s": "own", "title": n["title"][:120],
                                                         "f": n.get("bought_at") or sold_at, "c": n.get("bought_at") or sold_at,
                                                         "g": sold_at, "x": 0, "fs": None}
    for mid, ms in samples.items():
        fresh = {k: v for k, v in ms.items() if now - v["t"] <= s["lookback_days"] * DAY}
        if len(fresh) > s["max_samples_per_model"]:
            fresh = dict(sorted(fresh.items(), key=lambda kv: kv[1]["t"])[-s["max_samples_per_model"]:])
        samples[mid] = fresh
    markets = {mid: market_stats(samples.get(mid, {}), now, s["lookback_days"], by_id[mid].get("retail"), s["min_samples"])
               for mid in by_id}
    for mid, mk in markets.items():
        if mk and by_id[mid].get("retail") and "discontinued" not in (by_id[mid].get("retail_note") or ""):
            mk["cap"] = by_id[mid]["retail"] * s["retail_cap"]
    for mid, mk in markets.items():
        if mk:
            mk["speed"] = speed_stats(samples.get(mid, {}), now, mk, s, state.get("bids", {}).get(mid))
    for mid in list(state.get("bids", {})):  # forget old auctions
        state["bids"][mid] = {k: v for k, v in state["bids"][mid].items() if now - v["t"] <= s["lookback_days"] * DAY}
    catalog = state.setdefault("catalog_img", {})  # model id -> eBay catalog stock photo, for models with none saved
    for m in models:
        if not m.get("factory_img") and catalog.get(m["id"]):
            m["factory_img"], m["factory_src"] = catalog[m["id"]]["img"], "ebay"

    # ---- new leads
    seen, seeded = state.setdefault("seen", {}), set(state.get("seeded", []))
    leads = {l["id"]: l for l in doc.get("leads", [])}
    recheck_leads(leads, by_id, markets, s, vault)
    alerts = []
    for it in listings:
        m = by_id.get(it.get("model"))
        if not m or it["id"] in seen:
            continue
        seen[it["id"]] = now
        lead = evaluate(it, m, markets[m["id"]], s)
        if not lead:
            continue
        lead["found"] = now
        lead["quiet"] = (m["id"] not in seeded  # found while a model was still warming up: no push
                         or (lead.get("speed") or {}).get("tier", "learning") not in s["alert_speeds"]
                         or lead["price"] > s["alert_budget"])  # over what you can spend today: dashboard only
        leads[lead["id"]] = lead
        if not lead["quiet"]:
            alerts.append(lead)
    for mid, mk in markets.items():
        if mk and mk["n"] >= s["min_samples"]:
            seeded.add(mid)
    state["seeded"] = sorted(seeded)
    state["seen"] = {k: v for k, v in seen.items() if now - v <= 60 * DAY}

    alerts.sort(key=lambda l: (not l.get("auction"), -l["profit"]))  # auctions first: they're about to end

    # ---- OEM check: read item specifics + description of leads not checked yet
    if ebay_tok:
        alert_ids = {l["id"] for l in alerts}
        state.pop("photo_calls", None)

        def needs_check(l):
            c = l.get("oem_check") or {}
            if c.get("verdict") == "gone":
                return False
            return c.get("v") != oem.VERSION

        todo = sorted((l for l in leads.values() if needs_check(l)),
                      key=lambda l: (l["id"] not in alert_ids, not l.get("auction"), -l["found"]))
        # never let detail lookups eat into the searches still to come today
        per_run = n_search + auction_calls
        budget = s["daily_call_limit"] - calls.get(today, 0) - runs_left * per_run
        n_checks = max(0, min(s["oem_checks_per_run"], budget))
        if n_checks < s["oem_checks_per_run"] and todo:
            health["ebay_budget"] = f"{calls.get(today, 0)} calls used today, saving the rest for searches"
        def save_catalog(m, details):
            cat = details.get("catalog") or {}
            if m and not m.get("factory_img") and cat.get("image") and sources.is_model(cat.get("title", ""), m):
                catalog[m["id"]] = {"img": cat["image"], "title": cat["title"][:120], "t": now}
                m["factory_img"], m["factory_src"] = cat["image"], "ebay"

        # spare calls: look for a catalog photo for models that have none (a couple of listings per scan)
        state.pop("catalog_tries", None)  # old counter, spent before eBay was asked for catalog data
        tries = state.setdefault("catalog_tries2", {})
        probes = []
        for m in models:
            if len(probes) >= 2 or m.get("factory_img") or tries.get(m["id"], 0) >= 12:
                continue
            it = next((x for x in listings if x.get("model") == m["id"] and not x.get("auction")
                       and x["id"] not in tries.get("seen", [])), None)
            if it:
                probes.append((m, it))
        n_probe = max(0, min(len(probes), budget - n_checks))
        for m, it in probes[:n_probe]:
            tries[m["id"]] = tries.get(m["id"], 0) + 1
            tries["seen"] = (tries.get("seen", []) + [it["id"]])[-300:]
            try:
                save_catalog(m, sources.ebay_item_details(ebay_tok, it["id"]))
            except sources.SourceError:
                pass
            calls[today] = calls.get(today, 0) + 1

        for l in todo[:n_checks]:
            try:
                details = sources.ebay_item_details(ebay_tok, l["id"])
                m = by_id.get(l.get("model"))
                l["oem_check"] = oem.check(l["title"], details, m)
                box, papers = box_papers(details.get("aspects") or {})
                if box is not None or papers is not None:
                    l["box"], l["papers"] = box, papers
                    if box and papers:
                        l["full_set"] = True
                    elif box is False and not papers:
                        l["full_set"] = False  # watch only
                save_catalog(m, details)
            except sources.SourceError as e:
                if "HTTP 404" in str(e):
                    l["oem_check"] = {"verdict": "gone", "quotes": [], "had_details": False}
                else:
                    errors.append(f"eBay details: {e}")
            calls[today] = calls.get(today, 0) + 1

        # original boxes for brands with a watch-only lead (cached a week; a few calls at most)
        boxes = state.setdefault("boxes", {})
        want = {brand_of(by_id[l["model"]]) for l in leads.values() if l.get("naked") and l.get("model") in by_id}
        for brand in sorted(b for b in want if now - (boxes.get(b) or {}).get("t", 0) > 7 * DAY)[:3]:
            try:
                found = sources.ebay_box_search(ebay_tok, brand)
                prices = sorted(x["price"] for x in found)
                boxes[brand] = {"t": now, "n": len(prices),
                                "median": round(quantile(prices, 0.5)) if prices else None,
                                "low": round(prices[0]) if prices else None}
            except sources.SourceError as e:
                errors.append(f"eBay boxes: {e}")
            calls[today] = calls.get(today, 0) + 1
    # ---- gold & silver selling under melt value
    metal_alerts, spot = [], {}
    try:
        metal_out, metal_alerts, spot = metals.scan(state, s, now, ebay_tok, state.setdefault("calls", {}), today, errors,
                                                    {k for k, n in my_notes.items() if n.get("status")})
    except Exception as e:
        metal_out = sorted((state.get("metals") or {}).get("leads", {}).values(), key=lambda l: -l["profit"])
        errors.append(f"Gold/silver: {str(e)[:160]}")
    # ---- Pokemon cards: graded slabs and sealed product under market
    card_alerts, card_info = [], {}
    try:
        card_out, card_alerts, card_info = cards.scan(state, s, now, ebay_tok, state.setdefault("calls", {}), today,
                                                      errors, {k for k, n in my_notes.items() if n.get("status")})
    except Exception as e:
        card_out = sorted((state.get("cards") or {}).get("leads", {}).values(), key=lambda l: -l["profit"])
        errors.append(f"Cards: {str(e)[:160]}")
    # ---- graded coins under market
    coin_alerts, coin_info = [], {}
    try:
        coin_out, coin_alerts, coin_info = coins.scan(state, s, now, ebay_tok, state.setdefault("calls", {}), today,
                                                      errors, {k for k, n in my_notes.items() if n.get("status")})
    except Exception as e:
        coin_out = sorted((state.get("coins") or {}).get("leads", {}).values(), key=lambda l: -l["profit"])
        errors.append(f"Coins: {str(e)[:160]}")
    # ---- designer handbags & fine jewelry under market
    luxe_alerts, luxe_info = [], {}
    try:
        luxe_out, luxe_alerts, luxe_info = luxe.scan(state, s, now, ebay_tok, state.setdefault("calls", {}), today,
                                                     errors, {k for k, n in my_notes.items() if n.get("status")})
    except Exception as e:
        luxe_out = sorted((state.get("luxe") or {}).get("leads", {}).values(), key=lambda l: -l["profit"])
        errors.append(f"Bags & jewelry: {str(e)[:160]}")
    state.pop("phones", None)  # the cracked-phones category was retired on 2026-12-08
    state.pop("cheap", None)   # the separate everyday-items scan was folded into the real categories on 2026-12-10
    # ---- Wanted: items someone is hunting for, in any category
    want_alerts, want_info = [], {}
    try:
        want_out, want_alerts, want_info = wanted.scan(state, s, now, ebay_tok, state.setdefault("calls", {}), today,
                                                       errors, my_notes)
    except Exception as e:
        want_out = sorted((state.get("wanted") or {}).get("leads", {}).values(), key=lambda l: -l["found"])
        errors.append(f"Wanted: {str(e)[:160]}")

    sent = 0
    try:
        for l in metal_alerts:
            body = (f"{money(l['price'])} for {l['grams']:g} g {l['label']} - melt {money(l['melt'])}, "
                    f"a buyer pays ~{money(l['you_get'])}\nEst. profit {money(l['profit'])} "
                    f"({l['pct_of_melt'] * 100:.0f}% of melt)\neBay: {l['title'][:90]}"
                    f"{chr(10) + 'Dashboard: ' + dash if dash else ''}")
            notify_lead(topic, l, f"+{money(l['profit'])}: {l['label']} under melt", body, click=l["url"], dashboard=dash or None,
                   priority="high" if l["profit"] >= 150 else "default", tags="coin,moneybag")
            sent += 1
        for l in want_alerts:
            body = (f"{money(l['price'])}" + (f" (your max {money(l['max'])})" if l.get("max") else "")
                    + chr(10) + l["title"][:100] + (chr(10) + "Must have: " + l["must"] if l.get("must") else "")
                    + f"{chr(10) + 'Dashboard: ' + dash if dash else ''}")
            notify(topic, f"Found it{' for ' + l['who'] if l.get('who') else ''}: {l['q'][:50]}", body, click=l["url"],
                   dashboard=dash or None, priority="high", tags="dart")
            sent += 1
        for l in luxe_alerts:
            body = (f"{money(l['price'])} for {l['item']} ({l['group']}) - sells ~{money(l['market'])}\n"
                    f"Est. profit {money(l['profit'])} (pay up to {money(l['max_pay'])}). Buy with Authenticity Guarantee"
                    f"\neBay: {l['title'][:90]}{chr(10) + 'Dashboard: ' + dash if dash else ''}")
            notify_lead(topic, l, f"+{money(l['profit'])}: {l['item']}", body, click=l["url"], dashboard=dash or None,
                   priority="high", tags="handbag,moneybag" if l["type"] == "bag" else "gem,moneybag")
            sent += 1
        for l in coin_alerts:
            body = (f"{money(l['price'])} for {l['item']} {l['group']} - sells ~{money(l['market'])}\n"
                    f"Est. profit {money(l['profit'])} (pay up to {money(l['max_pay'])}). Check the cert number"
                    f"\neBay: {l['title'][:90]}{chr(10) + 'Dashboard: ' + dash if dash else ''}")
            notify_lead(topic, l, f"+{money(l['profit'])}: {l['item']} {l['group']}", body, click=l["url"], dashboard=dash or None,
                   priority="high" if l["profit"] >= 150 else "default", tags="coin,moneybag")
            sent += 1
        for l in card_alerts:
            body = (f"{money(l['price'])} for {l['item']} ({l['group'] if l['type'] == 'slab' else 'sealed'})"
                    f" - sells ~{money(l['market'])}\nEst. profit {money(l['profit'])} (pay up to {money(l['max_pay'])})"
                    f"\neBay: {l['title'][:90]}{chr(10) + 'Dashboard: ' + dash if dash else ''}")
            notify_lead(topic, l, f"+{money(l['profit'])}: {l['item']}", body, click=l["url"], dashboard=dash or None,
                   priority="high" if l["profit"] >= 150 else "default", tags="flower_playing_cards,moneybag")
            sent += 1
        for l in alerts[: s["max_alerts_per_run"]]:
            if l.get("auction"):
                mins = max(0, round(((l.get("ends") or now) - now) / 60))
                body = (f"Ends in {mins} min, {l['bids']} bid{'s' if l['bids'] != 1 else ''}. Current {money(l['price'])} with shipping\n"
                        f"BID UP TO {money(l['max_bid'])} - est. profit {money(l['profit'])} at the current bid\n"
                        f"{l['title'][:90]}{chr(10) + oem.summary(l.get('oem_check')) if l.get('oem_check') else ''}"
                        f"{chr(10) + 'Dashboard: ' + dash if dash else ''}")
                notify(topic, f"AUCTION {mins} min: {l['model_name']}", body, click=l["url"], dashboard=dash or None,
                       priority="urgent", tags="hourglass,watch")
                sent += 1
                continue
            body = (f"{money(l['price'])} asking, sells ~{money(l['market'])}\n"
                    f"Est. profit {money(l['profit'])} ({l['pct_under_market'] * 100:.0f}% under market)"
                    f"{' - box & papers' if l['full_set'] else ''}\neBay: {l['title'][:90]}"
                    f"{chr(10) + oem.summary(l.get('oem_check')) if l.get('oem_check') else ''}"
                    f"{chr(10) + 'Dashboard: ' + dash if dash else ''}")
            notify_lead(topic, l, f"+{money(l['profit'])}: {l['model_name']}", body, click=l["url"], dashboard=dash or None,
                   priority="high" if l["profit"] >= 2 * s["min_profit"] else "default", tags="watch,moneybag")
            sent += 1
        if len(alerts) > sent:
            notify(topic, f"{len(alerts) - sent} more watch leads", "Open the dashboard to see them all.",
                   click=dash or None)
        health.setdefault("ntfy", "ok" if topic else "no topic yet")
    except Exception as e:
        health["ntfy"] = f"error: {e}"
        errors.append(f"ntfy: {e}")

    # ---- Japan: exchange rate once a day; naked leads get box cost and what boxing it nets you
    fx = state.get("fx") or {}
    if now - fx.get("t", 0) > DAY:
        try:
            fx = state["fx"] = {"rate": sources.fx_jpy_usd(), "t": now}
        except Exception as e:
            errors.append(f"Exchange rate: {str(e)[:120]}")
    rate = fx.get("rate") or 0.0065
    for l in leads.values():
        nk, m = l.get("naked"), by_id.get(l.get("model"))
        if not nk or not m:
            continue
        b = (state.get("boxes") or {}).get(brand_of(m)) or {}
        nk["brand"] = brand_of(m)
        nk["box_url"] = "https://www.ebay.com/sch/i.html?_nkw=" + urllib.parse.quote(f"{brand_of(m)} watch box original")
        if b.get("median"):
            nk["box_cost"] = b["median"]
            nk["after_box"] = nk["net_gain"] - b["median"]

    # ---- save
    keep_after = now - s["keep_leads_days"] * DAY
    kept = sorted((l for l in leads.values() if l["found"] >= keep_after), key=lambda l: -l["found"])[:500]
    for l in kept:
        m = by_id.get(l.get("model"))
        if m and m.get("factory_img") and not l.get("factory_img"):
            l["factory_img"], l["factory_src"] = m["factory_img"], m.get("factory_src")
    model_rows = []
    for m in models:
        mk = markets[m["id"]]
        n = mk["n"] if mk else 0
        model_rows.append({
            "id": m["id"], "name": m["name"], "retail": m.get("retail"), "n": n,
            "need": max(0, s["min_samples"] - n),
            "market": round(expected_sale(mk, s)[0]) if mk else None,
            "basis": expected_sale(mk, s)[1] if mk else None,
            "sold_n": mk["sold_n"] if mk else 0, "sold_median": round(mk["sold_median"]) if mk and mk["sold_median"] else None,
            "ask_median": round(mk["median"]) if mk else None,
            "search": diag.get(m["id"]), "speed": mk.get("speed") if mk else None,
            "japan_q": (m.get("refs") or [m["match"][0]])[0], "vintage": bool(m.get("vintage")),
            "max_jpy": japan_max_jpy(expected_sale(mk, s)[0], rate, s) if mk else None, "factory_img": m.get("factory_img"), "factory_src": m.get("factory_src"),
            "p25": round(mk["p25"]) if mk else None, "p75": round(mk["p75"]) if mk else None,
            "max_buy": round(min(s["budget"], (net_after_resale(expected_sale(mk, s)[0], s) - s["min_profit"])
                                 / (1 + s["buy_tax_rate"]))) if mk else None,
        })
    state["runs"] = state.get("runs", 0) + 1
    vault.save("state.enc", state)
    vault.save("leads.enc", {
        "generated": now, "runs": state["runs"], "leads": kept, "models": model_rows,
        "health": health, "errors": errors[:20], "listings_checked": len(listings), "alerts_sent": sent,
        "ebay_calls_today": state.get("calls", {}).get(today, 0), "models_per_scan": n_search,
        "metals": metal_out, "spot": spot, 
        "cards": card_out, "card_info": card_info, "coins": coin_out, "coin_info": coin_info, "luxe": luxe_out, "luxe_info": luxe_info, "wanted": want_out, "wanted_info": want_info,
        "japan": {**s["japan"], "fx": rate, "import_rate": s["import_rate"], "import_fixed": s["import_fixed"]},
        "settings": {k: s[k] for k in ("budget", "min_profit", "resale_shipping", "small_ship", "small_ship_below", "small_deal_max", "small_deal_profit", "mid_deal_margin", "buy_tax_rate", "min_samples", "ask_to_sale",
                                       "min_sold", "sold_to_sale", "resale_tax_rate", "import_rate", "slow_profit_x",
                                       "fee_tiers", "per_order_fee", "vintage_profit_x")},
    })
    print(f"run {state['runs']}: {len(listings)} listings, {len(alerts)} new leads, {sent} alerts, health={health}")
    for e in errors:
        print("ERROR", e)
    if errors and not listings:
        sys.exit(1)  # nothing worked: fail the run so GitHub emails you


if __name__ == "__main__":
    main()
