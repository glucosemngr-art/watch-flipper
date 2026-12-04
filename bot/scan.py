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
import urllib.request

import yaml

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


def market_stats(samples, now, lookback_days):
    vals = sorted(s["p"] for s in samples.values() if now - s["t"] <= lookback_days * DAY)
    if not vals:
        return None
    q1, q3 = quantile(vals, 0.25), quantile(vals, 0.75)
    iqr = q3 - q1
    kept = [v for v in vals if q1 - 1.5 * iqr <= v <= q3 + 1.5 * iqr] or vals
    return {"median": quantile(kept, 0.5), "p25": quantile(kept, 0.25), "p75": quantile(kept, 0.75), "n": len(kept)}


def round_down(x, step=25):
    return int(math.floor(x / step) * step)


def evaluate(listing, model, market, s):
    """Return a lead dict if the listing is a deal, else None."""
    if not market or market["n"] < s["min_samples"]:
        return None
    sale = market["median"] * s["ask_to_sale"]  # what it should actually sell for
    net = sale * (1 - s["fee_rate"]) - s["resale_shipping"]
    price = listing["price"]
    if price > s["budget"]:
        return None
    tax = s["buy_tax_rate"] if listing["source"] == "ebay" else 0.0  # eBay adds sales tax at checkout
    profit = net - price * (1 + tax)
    if profit < s["min_profit"] or price < sale * s["too_good_floor"]:
        return None
    max_buy = min((net - s["min_profit"]) / (1 + tax), s["budget"])
    walk = int(min(price, max_buy))  # most you should pay: never more than asking
    opening = round_down(min(price, walk) * s["opening_ratio"])
    retail = model.get("retail")
    fs = sources.full_set(listing.get("text") or listing["title"])
    return {
        "id": listing["id"], "source": listing["source"], "model": model["id"], "model_name": model["name"],
        "title": listing["title"], "url": listing["url"], "image": listing.get("image", ""),
        "seller": listing.get("seller", ""), "seller_score": listing.get("seller_score"),
        "condition": listing.get("condition", ""), "posted": listing.get("posted"),
        "price": round(price), "market": round(sale), "max_buy": round(max_buy), "profit": round(profit),
        "pct_under_market": round(1 - price / sale, 3),
        "pct_under_retail": round(1 - price / retail, 3) if retail else None,
        "full_set": fs, "open_offer": opening, "walk_away": walk,
        "call_line": (f"Hi, is your {model['name']} still available? I'm a serious buyer and can move fast. "
                      f"{'' if fs else 'Does it come with the box and papers? '}When was it last serviced? "
                      f"Would you take ${opening:,}?"),
    }


# ---------------------------------------------------------------- alerts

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
    "budget": 1400, "buy_tax_rate": 0.07, "min_profit": 100, "fee_rate": 0.13, "resale_shipping": 30, "min_samples": 8, "lookback_days": 60,
    "ask_to_sale": 0.95, "too_good_floor": 0.45, "opening_ratio": 0.88, "max_alerts_per_run": 8,
    "keep_leads_days": 45, "max_samples_per_model": 300, "ebay_results_per_model": 50,
}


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

    if a.test_alert:
        try:
            notify(topic, "Watch Flipper is connected",
                   "Test alert: your phone will get deals here." + (f"\nDashboard: {dash}" if dash else ""),
                   click=dash or None, dashboard=dash or None, tags="white_check_mark")
            health["ntfy"] = "ok"
        except Exception as e:
            health["ntfy"] = f"error: {e}"
            errors.append(f"ntfy: {e}")

    # ---- collect listings
    listings = []
    if a.mock:
        with open(a.mock, encoding="utf-8") as f:
            listings = json.load(f)
        health["ebay"] = health["reddit"] = "mock"
    else:
        today = time.strftime("%Y-%m-%d", time.gmtime(now))
        calls = state.setdefault("calls", {})
        if env("EBAY_APP_ID") and env("EBAY_CERT_ID"):
            try:
                tok = sources.ebay_token(env("EBAY_APP_ID"), env("EBAY_CERT_ID"))
                failed = 0
                for m in models:
                    try:
                        for it in sources.ebay_search(tok, m, s["ebay_results_per_model"]):
                            if sources.excluded(it["title"], exclude):
                                continue
                            if not any(sources.term_matches(t, sources._norm(it["title"])) for t in m["match"]):
                                continue
                            it["model"] = m["id"]
                            listings.append(it)
                    except sources.SourceError as e:
                        failed += 1
                        errors.append(f"eBay {m['id']}: {e}")
                    calls[today] = calls.get(today, 0) + 1
                health["ebay"] = "ok" if not failed else f"{failed} searches failed"
            except sources.SourceError as e:
                health["ebay"] = f"error: {e}"
                errors.append(f"eBay login: {e}")
        else:
            health["ebay"] = "no keys yet"
        state["calls"] = {k: v for k, v in calls.items() if k >= time.strftime("%Y-%m-%d", time.gmtime(now - 7 * DAY))}

        try:
            tok = None
            if env("REDDIT_CLIENT_ID") and env("REDDIT_CLIENT_SECRET"):
                tok = sources.reddit_token(env("REDDIT_CLIENT_ID"), env("REDDIT_CLIENT_SECRET"))
            posts = sources.reddit_posts(tok)
            listings += sources.reddit_listings(posts, models, exclude)
            health["reddit"] = "ok" if tok else "ok (no keys, public feed)"
        except sources.SourceError as e:
            if env("REDDIT_CLIENT_ID"):
                health["reddit"] = f"error: {e}"
                errors.append(f"Reddit: {e}")  # only a real failure if keys were given
            else:
                health["reddit"] = "no keys yet (Reddit blocks the bot without them; eBay works on its own)"

    # ---- update price history (one sample per listing; later sightings update it)
    samples = state.setdefault("samples", {})
    for it in listings:
        if it.get("model") not in by_id:
            continue
        ms = samples.setdefault(it["model"], {})
        ms[it["id"]] = {"p": it["price"], "t": now, "s": it["source"]}
    for mid, ms in samples.items():
        fresh = {k: v for k, v in ms.items() if now - v["t"] <= s["lookback_days"] * DAY}
        if len(fresh) > s["max_samples_per_model"]:
            fresh = dict(sorted(fresh.items(), key=lambda kv: kv[1]["t"])[-s["max_samples_per_model"]:])
        samples[mid] = fresh
    markets = {mid: market_stats(samples.get(mid, {}), now, s["lookback_days"]) for mid in by_id}

    # ---- new leads
    seen, seeded = state.setdefault("seen", {}), set(state.get("seeded", []))
    leads = {l["id"]: l for l in doc.get("leads", [])}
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
        lead["quiet"] = m["id"] not in seeded  # found while a model was still warming up: no push
        leads[lead["id"]] = lead
        if not lead["quiet"]:
            alerts.append(lead)
    for mid, mk in markets.items():
        if mk and mk["n"] >= s["min_samples"]:
            seeded.add(mid)
    state["seeded"] = sorted(seeded)
    state["seen"] = {k: v for k, v in seen.items() if now - v <= 60 * DAY}

    alerts.sort(key=lambda l: -l["profit"])
    sent = 0
    try:
        for l in alerts[: s["max_alerts_per_run"]]:
            body = (f"{money(l['price'])} asking, sells ~{money(l['market'])}\n"
                    f"Est. profit {money(l['profit'])} ({l['pct_under_market'] * 100:.0f}% under market)"
                    f"{' - box & papers' if l['full_set'] else ''}\n{l['source'].capitalize()}: {l['title'][:90]}"
                    f"{chr(10) + 'Dashboard: ' + dash if dash else ''}")
            notify(topic, f"+{money(l['profit'])}: {l['model_name']}", body, click=l["url"], dashboard=dash or None,
                   priority="high" if l["profit"] >= 2 * s["min_profit"] else "default", tags="watch,moneybag")
            sent += 1
        if len(alerts) > sent:
            notify(topic, f"{len(alerts) - sent} more watch leads", "Open the dashboard to see them all.",
                   click=dash or None)
        health.setdefault("ntfy", "ok" if topic else "no topic yet")
    except Exception as e:
        health["ntfy"] = f"error: {e}"
        errors.append(f"ntfy: {e}")

    # ---- save
    keep_after = now - s["keep_leads_days"] * DAY
    kept = sorted((l for l in leads.values() if l["found"] >= keep_after), key=lambda l: -l["found"])[:500]
    model_rows = []
    for m in models:
        mk = markets[m["id"]]
        n = mk["n"] if mk else 0
        model_rows.append({
            "id": m["id"], "name": m["name"], "retail": m.get("retail"), "n": n,
            "need": max(0, s["min_samples"] - n),
            "market": round(mk["median"] * s["ask_to_sale"]) if mk else None,
            "ask_median": round(mk["median"]) if mk else None,
            "p25": round(mk["p25"]) if mk else None, "p75": round(mk["p75"]) if mk else None,
            "max_buy": round(min(s["budget"], (mk["median"] * s["ask_to_sale"] * (1 - s["fee_rate"])
                                                - s["resale_shipping"] - s["min_profit"]) / (1 + s["buy_tax_rate"]))) if mk else None,
        })
    state["runs"] = state.get("runs", 0) + 1
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    vault.save("state.enc", state)
    vault.save("leads.enc", {
        "generated": now, "runs": state["runs"], "leads": kept, "models": model_rows,
        "health": health, "errors": errors[:20], "listings_checked": len(listings), "alerts_sent": sent,
        "ebay_calls_today": state.get("calls", {}).get(today, 0),
        "settings": {k: s[k] for k in ("budget", "min_profit", "fee_rate", "resale_shipping", "buy_tax_rate", "min_samples", "ask_to_sale")},
    })
    print(f"run {state['runs']}: {len(listings)} listings, {len(alerts)} new leads, {sent} alerts, health={health}")
    for e in errors:
        print("ERROR", e)
    if errors and not listings:
        sys.exit(1)  # nothing worked: fail the run so GitHub emails you


if __name__ == "__main__":
    main()
