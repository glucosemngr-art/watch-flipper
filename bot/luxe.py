"""Designer handbags and fine jewelry listed under what the same piece goes for.

Same idea as cards.py: a list of iconic pieces (settings.luxe.items) is searched in turn, the longest-waiting first.
One eBay search per piece gives the market and the deals. Listings are grouped by condition (New / Pre-owned), the
market of a group is the median asking price x ask_to_sale, and a listing is a deal when

  profit = market - eBay's fee - insured shipping - price - sales tax  >=  max(min_profit, min_margin x price)

Fakes are the whole game here: replicas, "inspired" pieces, dust bags, boxes, straps, inserts and charms sold under the
famous name are skipped; anything far below market is shown but never alerted; the best new finds get their full
listing read. Buy through eBay's Authenticity Guarantee (bags and jewelry over $500) or verify in person.
"""
import re

import sources

DAY = 86400


def floor(price, normal, s):
    return sources.deal_floor(price, normal, s)

DEFAULTS = {
    "enabled": True,
    "min_profit": 150,
    "min_margin": 0.10,        # at least 10% of the price: authentication and condition risk are real
    "max_price": 150000,
    "ask_to_sale": 0.85,       # pieces sell for about 85% of the median asking price
    "fee_tiers": [[2000, 0.15], [None, 0.09]],  # eBay handbags & fine jewelry: 15% up to $2,000, 9% above
    "ship": {"bag": 35, "jewelry": 20},         # insured, signature required
    "min_samples": 4,
    "suspicious_below": 0.45,  # under 45% of market: almost always fake. Shown, never alerted
    "searches_per_scan": 3,
    "checks_per_scan": 2,
    "auction_searches": 1,    # auction searches per scan (6 items each, rotating)
    "max_alerts": 8,
    "keep_days": 10,
    # [name, eBay search, words that must all be in the title ("a|b" = either), "bag" or "jewelry", lowest real price]
    "items": [
        ["Hermès Birkin 25", "hermes birkin 25", ["herm[eè]s", "birkin", "25"], "bag", 8000],
        ["Hermès Birkin 30", "hermes birkin 30", ["herm[eè]s", "birkin", "30"], "bag", 8000],
        ["Hermès Kelly 28", "hermes kelly 28", ["herm[eè]s", "kelly", "28"], "bag", 7000],
        ["Hermès Constance 18", "hermes constance 18", ["herm[eè]s", "constance", "18"], "bag", 5000],
        ["Chanel Classic Flap Medium", "chanel classic flap medium", ["chanel", "classic|timeless|double flap", "medium|m/l"], "bag", 3500],
        ["Chanel Classic Flap Jumbo", "chanel classic flap jumbo", ["chanel", "classic|timeless|double flap", "jumbo"], "bag", 3500],
        ["Chanel Classic Flap Small", "chanel classic flap small", ["chanel", "classic|timeless|double flap", "small"], "bag", 3000],
        ["Chanel Boy Bag Medium", "chanel boy bag medium", ["chanel", "boy", "medium|old medium"], "bag", 2000],
        ["Louis Vuitton Neverfull MM", "louis vuitton neverfull mm", ["louis vuitton|\\blv\\b", "neverfull", "mm"], "bag", 700],
        ["Louis Vuitton Speedy Bandoulière 25", "louis vuitton speedy bandouliere 25", ["louis vuitton|\\blv\\b", "speedy", "bandouli[eè]re", "25"], "bag", 800],
        ["Louis Vuitton Pochette Métis", "louis vuitton pochette metis", ["louis vuitton|\\blv\\b", "pochette", "m[eé]tis"], "bag", 1200],
        ["Louis Vuitton Keepall 55 Bandoulière", "louis vuitton keepall 55 bandouliere", ["louis vuitton|\\blv\\b", "keepall", "55"], "bag", 1000],
        ["Dior Lady Dior Medium", "lady dior medium", ["dior", "lady dior", "medium"], "bag", 2500],
        ["Dior Saddle Bag", "dior saddle bag", ["dior", "saddle"], "bag", 1500],
        ["Goyard Saint Louis PM", "goyard saint louis pm", ["goyard", "saint louis|st louis|st\\. louis", "pm"], "bag", 900],
        ["Cartier Love Bracelet", "cartier love bracelet 18k", ["cartier", "love", "bracelet"], "jewelry", 3500],
        ["Cartier Juste un Clou Bracelet", "cartier juste un clou bracelet", ["cartier", "juste un clou|clou", "bracelet"], "jewelry", 3500],
        ["Van Cleef Vintage Alhambra Necklace (10 motifs)", "van cleef vintage alhambra 10 motif necklace", ["van cleef|vca", "alhambra", "10"], "jewelry", 6000],
        ["Van Cleef Vintage Alhambra Bracelet (5 motifs)", "van cleef vintage alhambra 5 motif bracelet", ["van cleef|vca", "alhambra", "bracelet"], "jewelry", 3000],
        ["Van Cleef Vintage Alhambra Pendant", "van cleef vintage alhambra pendant", ["van cleef|vca", "alhambra", "pendant"], "jewelry", 1800],
        ["Tiffany T Wire Bracelet 18k", "tiffany t wire bracelet 18k", ["tiffany", "\\bt\\b", "wire", "bracelet"], "jewelry", 1000],
        ["Bulgari Serpenti Viper Bracelet", "bulgari serpenti viper bracelet", ["bulgari|bvlgari", "serpenti", "viper"], "jewelry", 2000],
        ["David Yurman Cable Bracelet", "david yurman cable bracelet", ["david yurman", "cable", "bracelet"], "jewelry", 150],
        # under $100 to buy: sterling Tiffany and Coach that resell for more
        ["Tiffany Return to Tiffany Heart Tag Necklace", "return to tiffany heart tag necklace sterling", ["tiffany", "return to tiffany|heart tag", "necklace|pendant"], "jewelry", 60],
        ["Tiffany Elsa Peretti Open Heart (silver)", "tiffany elsa peretti open heart sterling", ["tiffany", "open heart", "pendant|necklace"], "jewelry", 50],
        ["Coach Tabby Shoulder Bag", "coach tabby shoulder bag", ["coach", "tabby"], "bag", 80],
        ["Coach Willis Bag (vintage)", "coach willis bag vintage", ["coach", "willis"], "bag", 40],
        ["Tiffany 1837 Bracelet (silver)", "tiffany 1837 bracelet sterling", ["tiffany", "1837", "bracelet|cuff|bangle"], "jewelry", 50],
        ["Tiffany Bean Pendant (silver)", "tiffany elsa peretti bean pendant sterling", ["tiffany", "bean"], "jewelry", 50],
        ["Tiffany Atlas Ring (silver)", "tiffany atlas ring sterling", ["tiffany", "atlas", "ring"], "jewelry", 50],
        ["David Yurman Cable Ring (silver)", "david yurman cable ring sterling", ["david yurman", "cable", "ring"], "jewelry", 60],
        ["Coach Cassie Bag", "coach cassie crossbody", ["coach", "cassie"], "bag", 60],
        ["Coach Rogue Bag", "coach rogue bag", ["coach", "rogue"], "bag", 90],
    ],
}

# not the piece itself, not real, or not one piece
JUNK_RX = re.compile(
    r"replica|\bfake\b|inspired|\bdupe\b|\bstyle\b|look\s*a?like|homage|unbranded|faux|vegan|\bpattern\b|\bdiy\b|"
    r"\bgp\b|plated|gold[\s-]*tone|silver[\s-]*tone|gold[\s-]*filled|stainless|\btone\b|"
    r"dust\s*bag\s*only|dustbag\s*only|box\s*only|empty\s*box|receipt\s*only|certificate\s*only|"
    r"papers\s*only|ribbon|shopping\s*bag|paper\s*bag|gift\s*bag|catalog|\bbook\b|magazine|sticker|"
    r"strap\s*only|replacement|strap\s*for|\bfor\s*(?:chanel|lv|louis|hermes|dior|goyard)\b|insert\s*only|organi[sz]er|\bliner\b|"
    r"base\s*shaper|bag\s*charm|\bcharm\b|key\s*(?:chain|ring|holder|pouch)|card\s*holder|wallet|\bpouch\s*only|"
    r"screwdriver|\btwilly\b|\bscarf\b|\brodeo\b|\bpillow\b|\bcandle\b|\bmini\s*me\b|\bnano\b|"
    r"for\s*parts|damaged|\bbroken\b|\btorn\b|\bmold|\bmould|smell|\brepair|\bas\s*is\b|"
    r"\blot\b|\bset\s*of\b|\bx\s?[2-9]\b|\b[2-9]\s?x\b|bundle|rental|\brent\b", re.I)
# a description that admits it
DESC_RX = re.compile(r"replica|\bfake\b|inspired|\bdupe\b|not\s*authentic|cannot\s*guarantee|can't\s*guarantee|"
                     r"no\s*guarantee|unauthenticated|not\s*(?:been\s*)?authenticated|aaa|1:1|mirror\s*quality|"
                     r"damaged|stain|crack|peel|odor|smell|repair|missing", re.I)


def item_matches(title, words):
    t = title.lower()
    return all(re.search(r"(?<![a-z0-9])(?:" + w + r")(?![a-z0-9])", t) for w in words)


def group_of(it):
    """'New' or 'Pre-owned' (eBay's condition field), or None to skip the listing."""
    if JUNK_RX.search(it["title"]):
        return None
    cond = (it.get("condition") or "").lower()
    return "New" if cond.startswith("new") else "Pre-owned"


def fee(sale, tiers):
    total, lo = 0, 0
    for hi, rate in tiers:
        top = sale if hi is None else min(sale, hi)
        if top > lo:
            total += (top - lo) * rate
        if hi is None or sale <= hi:
            break
        lo = hi
    return total + 0.40


def evaluate(it, item, group, mk, s, c):
    """A deal dict, or None."""
    g = (mk or {}).get(group)
    if not g or it["price"] < item[4] or it["price"] > c["max_price"]:
        return None
    sale = g["median"] * c["ask_to_sale"]
    # you can't sell for more than the competition: if 3 others ask less, that's the real price
    if g.get("floor3"):
        sale = min(sale, g["floor3"])
    cost = fee(sale * (1 + s["resale_tax_rate"]), c["fee_tiers"]) + c["ship"][item[3]]
    net = sale - cost
    profit = net - it["price"] * (1 + s["buy_tax_rate"])
    bar = floor(it["price"], max(c["min_profit"], it["price"] * c["min_margin"]), s)
    if profit < bar:
        return None
    return {
        "id": it["id"], "kind": "luxe", "type": item[3], "item": item[0], "group": group, "title": it["title"],
        "url": it["url"], "image": it.get("image", ""), "price": round(it["price"], 2), "seller": it.get("seller", ""),
        "seller_score": it.get("seller_score"), "condition": it.get("condition", ""), "posted": it.get("posted"),
        "market": round(sale), "ask_median": round(g["median"]), "n": g["n"], "fees": round(cost),
        "profit": round(profit), "pct_of_market": round(it["price"] / sale, 3),
        "max_pay": round(max(0, (net - floor(it["price"], c["min_profit"], s)) / (1 + s["buy_tax_rate"]))),
        "suspicious": it["price"] < sale * c["suspicious_below"],
    }


def judge(l, d):
    """Read the full listing: a description that admits it's not authentic, damaged, or missing pieces."""
    text = " ".join([d.get("condition_note") or "", (d.get("description") or "")[:5000]])
    hit = DESC_RX.search(" " + text + " ")
    l["check"] = "warn" if hit else "ok"
    l["check_note"] = f"Listing mentions \"{hit.group(0).strip()}\": read it before buying" if hit else ""


def scan(state, s, now, tok, calls, today, errors, touched):
    """One pass. Returns (leads for the dashboard, new leads to alert on, info for the dashboard)."""
    c = {**DEFAULTS, **(s.get("luxe") or {})}
    items = {it[0]: it for it in c["items"]}
    st = state.setdefault("luxe", {})
    leads, seen, markets = st.setdefault("leads", {}), st.setdefault("seen", {}), st.setdefault("markets", {})
    new = []
    if c["enabled"] and tok:
        order = sorted(items, key=lambda name: (markets.get(name, {}).get("t", 0), list(items).index(name)))
        for name in order[: c["searches_per_scan"]]:
            item = items[name]
            calls[today] = calls.get(today, 0) + 1
            try:
                found = sources.ebay_search_any(tok, item[1], item[4] * 0.4, c["max_price"])
            except sources.SourceError as e:
                errors.append(f"eBay luxury ({name}): {e}")
                continue
            rows = [(it, g) for it in found if not it.get("auction") and item_matches(it["title"], item[2])
                    for g in [group_of(it)] if g]
            by = {}
            for it, g in rows:
                by.setdefault(g, []).append(it["price"])
            mk = {}
            for g, v in by.items():
                m = sources.median(v)
                v = [p for p in v if m * 0.4 <= p <= m * 2.5]  # the $90 "Birkin" and the crocodile one at $250k
                if len(v) >= c["min_samples"]:
                    mk[g] = {"n": len(v), "median": sources.median(v), "low": min(v), "floor3": sorted(v)[2]}
            markets[name] = {"t": now, "groups": mk, "seen": len(rows)}
            for it, g in rows:
                if it["id"] in seen:
                    continue
                seen[it["id"]] = now
                lead = evaluate(it, item, g, mk, s, c)
                if lead:
                    lead["found"] = now
                    leads[lead["id"]] = lead
                    new.append(lead)

        # auctions ending soon, priced like Buy It Now at the current bid + shipping; each gets a max bid
        if c["auction_searches"] and s.get("auctions", True):
            found = sources.auction_pass(tok, st, sources.auction_words(c["items"]), c["auction_searches"],
                                         now + s.get("auction_window_min", 180) * 60, c["max_price"], None, calls, today, errors, "luxury")

            def price_it(it):
                for item in c["items"]:
                    if item_matches(it["title"], item[2]):
                        g = group_of(it)
                        lead = g and evaluate(it, item, g, markets.get(item[0], {}).get("groups"), s, c)
                        if lead:
                            return lead
                return None
            sources.merge_auctions(found, leads, new, now, price_it)
        sources.check_listings(tok, leads, c["checks_per_scan"], judge, errors, calls, today, "luxe")

    for lid, l in list(leads.items()):
        if lid in touched:
            continue
        item = items.get(l["item"])
        again = evaluate(l, item, l["group"], markets.get(l["item"], {}).get("groups"), s, c) \
            if item and group_of(l) == l["group"] else None
        if not again or l.get("check") == "gone" or now - l["found"] > c["keep_days"] * DAY:
            del leads[lid]
            continue
        for k in ("market", "ask_median", "n", "fees", "profit", "pct_of_market", "max_pay", "suspicious"):
            l[k] = again[k]
    sources.auction_upkeep(leads, now)
    out, alerts = sources.wrap_up(leads, new, seen, now, c["max_alerts"])
    alerts = [l for l in alerts if l["price"] <= s.get("alert_budget", 5000)]  # over what you can spend today: dashboard only
    rows = []
    for name, item in items.items():
        mk = markets.get(name)
        if not mk or not mk["groups"]:
            continue
        g = mk["groups"].get("Pre-owned") or next(iter(mk["groups"].values()))
        sale = g["median"] * c["ask_to_sale"]
        net = sale - fee(sale * (1 + s["resale_tax_rate"]), c["fee_tiers"]) - c["ship"][item[3]]
        rows.append({"item": name, "type": item[3], "t": mk["t"],
                     "groups": [{"group": k, "n": v["n"], "market": round(v["median"] * c["ask_to_sale"])}
                                for k, v in sorted(mk["groups"].items())],
                     "pay": round(max(0, min((net - c["min_profit"]) / (1 + s["buy_tax_rate"]),
                                             net / (1 + s["buy_tax_rate"] + c["min_margin"]))))})
    info = {"enabled": c["enabled"], "min_profit": c["min_profit"], "items": rows, "tracked": len(items)}
    return out, alerts, info
