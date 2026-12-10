"""Under $100: fast-selling everyday items (electronics, games, tools, kitchen, clothing, LEGO) listed under market.

A list of products that resell quickly (settings.cheap.items) is searched in turn, the longest-waiting first. One eBay
search per product gives both the market and the deals: listings are grouped by condition (New / Used / Refurbished),
the market of a group is the median asking price of its listings x ask_to_sale, and a listing is a deal when

  profit = market - eBay's fee - shipping it on - price - sales tax  >=  min_profit   and   price <= max_price

Broken, parts-only, box-only, single-earbud, case-only, lots and replicas are skipped. Anything far below the market is
shown but never alerted (almost always fake, broken or a typo), and the best new finds get their full listing read.
"""
import re

import sources

DAY = 86400

DEFAULTS = {
    "enabled": True,
    "min_profit": 25,
    "max_price": 100,          # what you can spend on one flip
    "ask_to_sale": 0.85,       # things sell for about 85% of the median asking price of the same thing + condition
    "fee_rate": 0.136,         # eBay most categories: 13.6% of the total incl. the buyer's tax, + $0.40 an order
    "min_samples": 6,          # listings of the same product + condition needed for a market price
    "suspicious_below": 0.35,  # under 35% of market: almost always fake, broken or a typo. Shown, never alerted
    "searches_per_scan": 4,
    "checks_per_scan": 2,
    "max_alerts": 3,
    "keep_days": 5,
    # [name, eBay search, words that must all be in the title, category, shipping it on ($)]
    "items": [
        # electronics
        ["Nintendo Switch Lite", "nintendo switch lite console", ["switch lite"], "Games", 12],
        ["Nintendo 3DS XL", "nintendo 3ds xl console", ["3ds xl"], "Games", 10],
        ["Nintendo DS Lite", "nintendo ds lite console", ["ds lite"], "Games", 8],
        ["Game Boy Advance SP", "game boy advance sp console", ["advance sp|gba sp"], "Games", 8],
        ["PS Vita", "ps vita console", ["vita"], "Games", 10],
        ["Meta Quest 2", "meta oculus quest 2 128gb", ["quest 2"], "Electronics", 15],
        ["Kindle Paperwhite", "kindle paperwhite 11th generation", ["paperwhite"], "Electronics", 8],
        ["Apple Watch SE", "apple watch se 40mm 44mm gps", ["apple watch", "se"], "Electronics", 8],
        ["Apple Pencil 2nd gen", "apple pencil 2nd generation", ["apple pencil", "2nd|2 gen|second"], "Electronics", 6],
        ["Sony WH-1000XM4", "sony wh-1000xm4 headphones", ["1000xm4"], "Electronics", 10],
        ["Bose QuietComfort 45", "bose quietcomfort 45 headphones", ["quietcomfort 45|qc45|qc 45"], "Electronics", 10],
        ["Beats Studio Pro", "beats studio pro headphones", ["studio pro"], "Electronics", 10],
        ["GoPro HERO9", "gopro hero 9 black", ["hero ?9"], "Electronics", 8],
        ["Canon PowerShot ELPH", "canon powershot elph digital camera", ["elph"], "Electronics", 8],
        ["Sony Cyber-shot", "sony cyber-shot digital camera dsc", ["cyber-?shot"], "Electronics", 8],
        ["iPod Classic", "ipod classic 160gb", ["ipod classic"], "Electronics", 8],
        ["TI-84 Plus CE", "ti-84 plus ce calculator", ["84 plus ce"], "Electronics", 8],
        # video games
        ["Zelda: Tears of the Kingdom", "zelda tears of the kingdom switch", ["tears of the kingdom"], "Games", 5],
        ["Pokemon HeartGold", "pokemon heartgold ds", ["pokemon", "heartgold|heart gold"], "Games", 5],
        ["Pokemon Emerald", "pokemon emerald gba authentic", ["pokemon", "emerald"], "Games", 5],
        ["Pokemon Platinum", "pokemon platinum ds", ["pokemon", "platinum"], "Games", 5],
        # tools
        ["Milwaukee M18 impact driver", "milwaukee m18 fuel impact driver 2953", ["m18", "impact"], "Tools", 15],
        ["DeWalt 20V impact driver", "dewalt 20v max impact driver dcf887", ["dcf887|dcf850"], "Tools", 15],
        ["Milwaukee M12 ratchet", "milwaukee m12 fuel ratchet", ["m12", "ratchet"], "Tools", 12],
        # kitchen & home
        ["KitchenAid Artisan mixer", "kitchenaid artisan stand mixer 5 qt", ["kitchenaid", "artisan"], "Home", 35],
        ["Ninja Creami", "ninja creami ice cream maker", ["creami"], "Home", 25],
        ["Vitamix 5200", "vitamix 5200 blender", ["vitamix", "5200"], "Home", 25],
        ["Dyson V8", "dyson v8 cordless vacuum", ["dyson", "v8"], "Home", 25],
        # clothing
        ["Carhartt Detroit jacket", "carhartt detroit jacket j97", ["carhartt", "detroit"], "Clothing", 15],
        ["Patagonia Retro-X fleece", "patagonia retro-x fleece jacket", ["retro-?x"], "Clothing", 12],
        ["Arc'teryx Atom hoody", "arcteryx atom hoody", ["arc", "atom"], "Clothing", 10],
        ["North Face Nuptse", "north face nuptse 1996 puffer", ["nuptse"], "Clothing", 15],
        # LEGO (sealed, retired)
        ["LEGO 21325 Medieval Blacksmith", "lego 21325 medieval blacksmith new sealed", ["21325"], "LEGO", 18],
        ["LEGO 10497 Galaxy Explorer", "lego 10497 galaxy explorer new sealed", ["10497"], "LEGO", 18],
        ["LEGO 21318 Tree House", "lego 21318 tree house new sealed", ["21318"], "LEGO", 20],
        ["LEGO 10281 Bonsai Tree", "lego 10281 bonsai tree new sealed", ["10281"], "LEGO", 12],
    ],
}

# broken, incomplete, not the thing itself, more than one, or not real
JUNK_RX = re.compile(
    r"for\s*parts|parts\s*only|not\s*working|broken|\bas[\s-]*is\b|repair|cracked|damaged|untested|no\s*power|"
    r"read\s*(?:desc|description)|icloud|activation\s*lock|locked|blacklist|\bbad\s*esn\b|"
    r"box\s*only|empty\s*box|case\s*only|charging\s*case|\bcase\s*(?:for|cover)\b|\bcover\b|\bskin\b|protector|"
    r"replacement|\bshell\b|housing|charger\s*only|battery\s*only|\bbare\s*tool\b.*\bkit\b|manual\s*only|"
    r"\bleft\b(?:\s*side)?\s*(?:only|earbud|ear)|\bright\b(?:\s*side)?\s*(?:only|earbud|ear)|single\s*(?:earbud|ear)|"
    r"\blot\b|bundle\s*of|\bx\s?[2-9]\b|\bset\s*of\b|wholesale|you\s*pick|choose|random|mystery|"
    r"replica|\bfake\b|repro(?:duction)?|\bcustom\b|bootleg|\bclone\b|compatible\s*with|\bfor\s*(?:nintendo|sony|apple|kitchenaid|dyson)\b|"
    r"cartridge\s*only|manual\s*only|art\s*only|\bdigital\s*code\b|\btoddler\b", re.I)

# what in a description is worth a warning
DESC_RX = re.compile(r"for\s*parts|not\s*working|broken|crack|repair|doesn'?t\s*work|won'?t\s*(?:turn|charge|power)|"
                     r"\bas[\s-]*is\b|icloud|activation\s*lock|locked|missing|untested|reproduction|repro\b|"
                     r"no\s*returns.*(?:issue|problem)|\bdefect", re.I)


def item_matches(title, words):
    t = title.lower()
    return all(re.search(r"(?<![a-z0-9])(?:" + w + r")(?![a-z0-9])", t) for w in words)


def group_of(it):
    """'New', 'Used' or 'Refurbished'. None = skip it."""
    if JUNK_RX.search(it["title"]):
        return None
    c = (it.get("condition") or "").lower()
    if "parts" in c:
        return None
    if "refurb" in c:
        return "Refurbished"
    if c.startswith("new") or "open box" in c:
        return "New"
    if c:
        return "Used"
    return None


def evaluate(it, item, group, mk, s, c):
    """A deal dict, or None."""
    g = (mk or {}).get(group)
    if not g:
        return None
    sale = g["median"] * c["ask_to_sale"]
    ship = item[4]
    fee = sale * (1 + s["resale_tax_rate"]) * c["fee_rate"] + 0.40
    net = sale - fee - ship
    profit = net - it["price"] * (1 + s["buy_tax_rate"])
    if profit < c["min_profit"] or it["price"] > c["max_price"]:
        return None
    return {
        "id": it["id"], "kind": "cheap", "type": item[3], "item": item[0], "group": group, "title": it["title"],
        "url": it["url"], "image": it.get("image", ""), "price": round(it["price"], 2), "seller": it.get("seller", ""),
        "seller_score": it.get("seller_score"), "condition": it.get("condition", ""), "posted": it.get("posted"),
        "market": round(sale), "ask_median": round(g["median"]), "n": g["n"], "fees": round(fee + ship),
        "profit": round(profit), "pct_of_market": round(it["price"] / sale, 3),
        "max_pay": round(min(c["max_price"], max(0, (net - c["min_profit"]) / (1 + s["buy_tax_rate"])))),
        "suspicious": it["price"] < sale * c["suspicious_below"],
    }


def judge(l, d):
    """Broken / locked / missing parts in the description or condition note."""
    text = " ".join([d.get("condition_note") or "", (d.get("description") or "")[:4000]])
    hit = DESC_RX.search(" " + text + " ")
    if hit:
        l["check"], l["check_note"] = "warn", f"Listing mentions \"{hit.group(0).strip()}\": read it before buying"
    else:
        l["check"], l["check_note"] = "ok", ""


def scan(state, s, now, tok, calls, today, errors, touched):
    """One under-$100 pass. Returns (leads for the dashboard, new leads to alert on, info for the dashboard)."""
    c = {**DEFAULTS, **(s.get("cheap") or {})}
    items = {it[0]: it for it in c["items"]}
    st = state.setdefault("cheap", {})
    leads, seen, markets = st.setdefault("leads", {}), st.setdefault("seen", {}), st.setdefault("markets", {})
    new = []
    if c["enabled"] and tok:
        order = sorted(items, key=lambda name: (markets.get(name, {}).get("t", 0), list(items).index(name)))
        for name in order[: c["searches_per_scan"]]:
            item = items[name]
            try:
                found = sources.ebay_search_any(tok, item[1], 5, max(400, c["max_price"] * 4))
            except sources.SourceError as e:
                errors.append(f"eBay under $100 ({name}): {e}")
                calls[today] = calls.get(today, 0) + 1
                continue
            calls[today] = calls.get(today, 0) + 1
            rows = []
            for it in found:
                if it.get("auction") or not item_matches(it["title"], item[2]):
                    continue
                g = group_of(it)
                if g:
                    rows.append((it, g))
            by = {}
            for it, g in rows:
                by.setdefault(g, []).append(it["price"])
            mk = {}
            for g, v in by.items():
                m = sources.median(v)
                v = [p for p in v if m * 0.4 <= p <= m * 2.5]  # drop the odd ones out first
                if len(v) >= c["min_samples"]:
                    mk[g] = {"n": len(v), "median": sources.median(v), "low": min(v)}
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

        sources.check_listings(tok, leads, c["checks_per_scan"], judge, errors, calls, today, "under $100")

    # re-price with the latest market; drop what no longer pays, ended, is old, or was taken off the list
    for lid, l in list(leads.items()):
        if lid in touched:
            continue
        item = items.get(l["item"])
        still = item and group_of(l) == l["group"]
        again = evaluate(l, item, l["group"], markets.get(l["item"], {}).get("groups"), s, c) if still else None
        if not again or l.get("check") == "gone" or now - l["found"] > c["keep_days"] * DAY:
            del leads[lid]
            continue
        for k in ("market", "ask_median", "n", "fees", "profit", "pct_of_market", "max_pay", "suspicious"):
            l[k] = again[k]
    out, alerts = sources.wrap_up(leads, new, seen, now, c["max_alerts"])
    info = {"enabled": c["enabled"], "min_profit": c["min_profit"], "max_price": c["max_price"], "tracked": len(items),
            "searched": sum(1 for n in items if n in markets)}
    return out, alerts, info
