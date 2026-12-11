"""Gold & silver: eBay listings selling for less than their metal is worth by weight.

Each scan runs one search from a rotating list (gold scrap, karat gold by the gram, sterling lots, 90% coin silver...),
reads purity and weight from the title, skips plated/filled/costume pieces, and values the metal at today's spot price
(gold-api.com, Yahoo Finance as a backup). A deal must leave profit after what a gold buyer or refiner actually pays
(settings.metals.gold_payout / silver_payout of melt), sales tax and the cost of selling it on.
"""
import json
import re
import urllib.request

import sources

TROY_G = 31.1035
DAY = 86400

DEFAULTS = {
    "enabled": True,
    "gold_payout": 0.85,      # share of melt value a gold buyer / refiner pays you
    "silver_payout": 0.80,    # silver scrap pays a little less
    "sell_cost": 15,          # insured shipping to a refiner, or your time selling locally ($)
    "min_profit": 40,
    "min_margin": 0.15,       # and at least 15% on what you pay: thin melt margins vanish on a wrong weight
    "max_price": 1500,
    "searches_per_scan": 1,   # eBay searches per scan (the list below rotates; each comes back every ~2 hours)
    "checks_per_scan": 3,     # new deals whose full listing gets read (item specifics + description)
    "auction_searches": 1,    # auction searches per scan (one query each, rotating)
    "suspicious_below": 0.35,  # under 35% of melt is almost always plated or a wrong weight: shown, never alerted
    "max_alerts": 3,
    "keep_days": 10,
    "queries": ["14k gold grams", "10k gold grams", "18k gold grams", "gold scrap lot", "14k gold scrap",
                "22k gold", "sterling silver grams", "sterling silver scrap lot", "925 silver lot grams",
                "90% silver coins face value", "sterling silver flatware", "999 fine silver",
                "1 oz gold bar", "american gold eagle 1 oz", "gold maple leaf 1 oz", "10 oz silver bar",
                "100 oz silver bar"],
}

KARAT = {"24": .999, "22": .9167, "21": .875, "18": .75, "14": .585, "10": .417, "9": .375}
GOLD_STAMP = {"999": .999, "916": .9167, "917": .9167, "750": .75, "585": .585, "583": .583, "417": .417, "416": .417,
              "375": .375}
KARAT_RX = re.compile(r"\b(24|22|21|18|14|10|9)\s*(?:k|kt|karat|carat|ct)\b", re.I)
STAMP_RX = re.compile(r"\b(999|916|917|750|585|583|417|416|375)\b")
SILVER_RX = [
    (re.compile(r"\b(?:\.?999|fine)\s*(?:fine\s*)?silver\b|\bsilver\b.*(?<![\d.])\.?999\b", re.I), .999),
    (re.compile(r"\bsterling\b|(?<![\d.])\.?925\b", re.I), .925),
    (re.compile(r"\b90\s*%\s*(?:silver|coin)|\bjunk silver\b|\bcoin silver\b", re.I), .90),
    (re.compile(r"\b(?:830|835)\s*silver\b|\bsilver\s*(?:830|835)\b", re.I), .83),
    (re.compile(r"\b800\s*silver\b|\bsilver\s*800\b", re.I), .80),
]
# not solid precious metal, or the weight is mostly something else
FAKE_RX = re.compile(
    r"plat(?:ed|e|ing)\b|gold[\s-]*fill|\bg\.?f\.?\b|\bgp\b|\bhge\b|\brgp\b|\begp\b|gold[\s-]*tone|silver[\s-]*tone|"
    r"vermeil|gold over|over (?:sterling|silver|brass|copper|bronze)|layered|bonded|\bclad\b|rolled gold|costume|faux|"
    r"imitation|replica|\bfake\b|not (?:real|solid|gold|silver)|nickel silver|german silver|silverplate|\bepns?\b|"
    r"alpaca|tibetan|stainless|tungsten|titanium|brass|copper|bronze|\bwatch(?:es)?\b|\bpens?\b|unmarked|untested|"
    r"un-tested|\bpossibly\b|\bmaybe\b|unknown|\?|"
    r"pearl|jade|turquoise|\bbeads?\b|beaded|onyx|coral|lapis|amber|shell|cameo|enamel|resin|wood|leather|\bcord\b|"
    r"rubber|glass|crystal|marcasite|ceramic|weighted|hollow handle|knife|knives|"
    # e-waste "gold recovery" (pins, boards, connectors), watches and tools
    r"\bpcb\b|circuit|connector|recovery|e-?waste|\bcpus?\b|\bpins\b|fingers|\bboards?\b|processor|"
    r"pocket|\bcase\b|movement|jewels|\bdial\b|elgin|waltham|crowbar|\btool\b|"
    # things whose weight is mostly NOT the metal: boxes (wood or velvet lined), glass jars with silver lids, mounted
    # pieces, mirrors and brushes, frames, book covers ("box chain" is a chain style: that's fine)
    r"\bbox(?:es)?\b(?![\s-]*(?:chain|link|clasp|style))|\bcasket|\blined\b|mounted|overlay|\blids?\b|\btops?\b|"
    r"vanity|dresser|mirror|brush|\bcomb\b|frame|cut\s*glass|\bjars?\b|inkwell|\bholders?\b|compact|purse|"
    r"\bmesh\b|snuff|trinket|humidor|cigar|music|\bclocks?\b|\bbooks?\b|\bbibles?\b", re.I)
# a gold title that also names silver/steel is a two-metal piece (mostly silver, gold accents): skip it
MIXED_RX = re.compile(r"\bsilver\b|\bsterling\b|\b925\b|\bsteel\b|\btwo[\s-]*tone\b|\bwith gold\b", re.I)
STONE_RX = re.compile(r"diamond|ruby|sapphire|emerald|\bcz\b|cubic|zirconia|\bgems?\b|gemstone|\bstones?\b|opal|garnet|"
                      r"topaz|amethyst|aquamarine|peridot|tanzanite|citrine|moissanite", re.I)
# gold bars and government coins name their fineness, not a karat
GOLD_BULLION_RX = re.compile(r"\.?9999|\bfine gold\b|\bgold (?:bar|round|ingot|bullion)\b|"
                             r"\b(?:eagle|maple ?leaf|krugerrand|buffalo|philharmonic|britannia|kangaroo)\b", re.I)
PARSER_V = 5  # bump when parse() changes: saved deals get re-read from their titles
WEIGHT_RX = re.compile(r"(?<![\d.,])(?:(\d+)\s*/\s*(\d+)|(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+))\s*(kgs?|kilos?|grams?|gms?|grs?|g|dwt|ozt|troy\s*oz|"
                       r"t\.?\s*oz|oz\.?\s*t|ounces?|oz)\b\.?", re.I)
TOTAL_RX = re.compile(r"(?:total|tw|t\.w\.|lot|weighs?|weight)\W{0,3}\s*$", re.I)
FACE_RX = re.compile(r"\$\s*(\d+(?:\.\d+)?)\s*(?:in\s*)?(?:face|fv)\b", re.I)
BULLION_RX = re.compile(r"\b(?:bar|round|bullion|coin|ingot|\.?999|fine)\b", re.I)
# government bullion coins: "1/10 oz" is the pure gold/silver in it, not the coin's total weight
FINE_COIN_RX = re.compile(r"\b(?:eagle|maple ?leaf|krugerrand|buffalo|philharmonic|panda|britannia|kangaroo|kookaburra|"
                          r"libertad|bullion)\b", re.I)



def floor(price, normal, s):
    return sources.deal_floor(price, normal, s)

def _grams(num, unit, bullion):
    u = unit.lower().replace(" ", "").replace(".", "")
    if u.startswith("kg") or u.startswith("kilo"):
        return num * 1000
    if u == "dwt":
        return num * 1.55517
    if u in ("ozt", "troyoz", "toz", "ozt"):
        return num * TROY_G
    if u.startswith("oz") or u.startswith("ounce"):
        return num * (TROY_G if bullion else 28.3495)  # plain "oz" on jewelry: the smaller (safer) ounce
    return num  # grams


def parse(text):
    """Title -> {metal, purity, label, grams, pure_g, stones} or None when it isn't clearly solid gold or silver."""
    t = " " + re.sub(r"\s+", " ", text or "") + " "
    if FAKE_RX.search(t):
        return None
    golds = [KARAT[m.group(1)] for m in KARAT_RX.finditer(t)]
    if re.search(r"\bgold\b", t, re.I):
        golds += [GOLD_STAMP[m.group(1)] for m in STAMP_RX.finditer(t)]
        if not golds and GOLD_BULLION_RX.search(t):
            golds = [.999]
    silvers = [p for rx, p in SILVER_RX if rx.search(t)]
    if golds and MIXED_RX.search(t):
        return None
    if golds and silvers or not (golds or silvers):
        return None  # mixed metals or no clear purity
    metal = "gold" if golds else "silver"
    purity = min(golds or silvers)  # several karats in one lot: count it all at the lowest
    label = (f"{round(purity * 24)}k gold" if metal == "gold" and purity < .99 else "24k gold" if metal == "gold"
             else "sterling" if purity == .925 else "fine silver" if purity == .999 else f"{round(purity * 100)}% silver")
    bullion = bool(BULLION_RX.search(t) or FINE_COIN_RX.search(t))

    pure_g = None
    face = FACE_RX.search(t)
    if metal == "silver" and purity == .90 and face:  # pre-1965 US coins: $1 face = 0.715 troy oz of silver
        pure_g = float(face.group(1)) * 0.715 * TROY_G
        grams = pure_g / purity
    else:
        found, ounces = [], False
        for m in WEIGHT_RX.finditer(t):
            ounces = ounces or "o" in m.group(4).lower()
            if re.search(r"\bsize\W*$", t[:m.start()], re.I):
                return None  # "size 63.3 grams" = ring size 6 + 3.3 g run together: can't tell
            num = int(m.group(1)) / int(m.group(2)) if m.group(1) else float(m.group(3).replace(",", ""))
            g = _grams(num, m.group(4), bullion)
            found.append((g, bool(TOTAL_RX.search(t[:m.start()]))))
        totals = [g for g, tot in found if tot]
        distinct = sorted({round(g, 2) for g, _ in found})
        if totals:
            grams = max(totals)
        elif len(distinct) == 1:
            grams = distinct[0]
        else:
            return None  # no weight, or several weights we can't add up safely
        if ounces and FINE_COIN_RX.search(t):
            pure_g = grams
        if not 0.3 <= grams <= (1000 if metal == "gold" else 20000):
            return None
    stones = bool(STONE_RX.search(t))
    if pure_g is None:
        pure_g = grams * purity * (0.8 if stones else 1)  # stones weigh something: count 20% less metal
    return {"metal": metal, "purity": purity, "label": label, "grams": round(grams, 2), "pure_g": round(pure_g, 3),
            "stones": stones}


def evaluate(it, p, spot, s, m):
    """Price a parsed listing against melt value. Returns a lead dict or None."""
    oz_price = spot.get(p["metal"])
    if not oz_price:
        return None
    melt = p["pure_g"] / TROY_G * oz_price
    payout = m["gold_payout"] if p["metal"] == "gold" else m["silver_payout"]
    you_get = melt * payout
    cost = it["price"] * (1 + s["buy_tax_rate"])
    profit = you_get - cost - m["sell_cost"]
    bar = floor(it["price"], max(m["min_profit"], cost * m["min_margin"]), s)
    if profit < bar or it["price"] > m["max_price"]:
        return None
    return {
        "id": it["id"], "kind": "metal", "title": it["title"], "url": it["url"], "image": it.get("image", ""),
        "price": round(it["price"], 2), "seller": it.get("seller", ""), "seller_score": it.get("seller_score"),
        "condition": it.get("condition", ""), "posted": it.get("posted"),
        **p, "melt": round(melt), "you_get": round(you_get), "profit": round(profit),
        "pct_of_melt": round(it["price"] / melt, 3) if melt else None,
        "max_pay": round(max(0, (you_get - m["sell_cost"] - floor(it["price"], m["min_profit"], s)) / (1 + s["buy_tax_rate"]))),
        "suspicious": it["price"] < melt * m["suspicious_below"],
    }


def judge(l, d):
    """Item specifics and description can say "plated" or "filled", or a lower karat than the title."""
    specs = " ".join(f"{k}: {v}" for k, v in (d.get("aspects") or {}).items()
                     if re.search(r"metal|purity|material|fineness|type", k, re.I))
    if FAKE_RX.search(" " + specs + " "):
        l["check"], l["check_note"] = "bad", "Item specifics say it isn't solid: " + specs[:120]
        return
    hit = FAKE_RX.search(" " + (d.get("description") or "")[:4000] + " ")
    l["check"] = "warn" if hit else "ok"
    l["check_note"] = f"Description mentions \"{hit.group(0)}\": read it before buying" if hit else ""
    pur = re.search(r"\b(24|22|21|18|14|10|9)\s*k", specs, re.I) if l["metal"] == "gold" else None
    if pur and KARAT[pur.group(1)] < l["purity"]:
        l["check"], l["check_note"] = "warn", f"Item specifics say {pur.group(1)}k: priced at {pur.group(1)}k"
        l["pure_g"] = round(l["pure_g"] * KARAT[pur.group(1)] / l["purity"], 3)
        l["purity"], l["label"] = KARAT[pur.group(1)], f"{pur.group(1)}k gold"


def fetch_spot():
    """US dollars per troy ounce: {'gold': ..., 'silver': ...}."""
    out = {}
    for metal, sym, yahoo in (("gold", "XAU", "GC=F"), ("silver", "XAG", "SI=F")):
        try:
            d = json.loads(urllib.request.urlopen(f"https://api.gold-api.com/price/{sym}", timeout=15).read())
            out[metal] = float(d["price"])
        except Exception:
            req = urllib.request.Request(f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo}?range=1d&interval=1d",
                                         headers={"User-Agent": "Mozilla/5.0"})
            d = json.loads(urllib.request.urlopen(req, timeout=15).read())
            out[metal] = float(d["chart"]["result"][0]["meta"]["regularMarketPrice"])
    return out


def scan(state, s, now, ebay_tok, calls, today, errors, touched):
    """One metals pass. Returns (leads for the dashboard, new leads to alert on, spot dict)."""
    m = {**DEFAULTS, **(s.get("metals") or {})}
    st = state.setdefault("metals", {})
    spot = st.get("spot") or {}
    if now - spot.get("t", 0) > 1800:
        try:
            spot = st["spot"] = {**fetch_spot(), "t": now}
        except Exception as e:
            errors.append(f"Gold/silver price: {str(e)[:120]}")
    fresh_spot = now - spot.get("t", 0) < 2 * DAY
    leads = st.setdefault("leads", {})
    seen = st.setdefault("seen", {})
    new = []
    if m["enabled"] and ebay_tok and fresh_spot:
        i = st.get("next", 0)
        for k in range(m["searches_per_scan"]):
            q = m["queries"][(i + k) % len(m["queries"])]
            try:
                found = sources.ebay_search_any(ebay_tok, q, 20, m["max_price"])
                for it in found:
                    if it["id"] in seen or it.get("auction"):
                        continue
                    seen[it["id"]] = now
                    p = parse(it["title"])
                    lead = p and evaluate(it, p, spot, s, m)
                    if lead:
                        lead["found"], lead["query"], lead["pv"] = now, q, PARSER_V
                        leads[lead["id"]] = lead
                        new.append(lead)
            except sources.SourceError as e:
                errors.append(f"eBay metals ({q}): {e}")
            calls[today] = calls.get(today, 0) + 1
        st["next"] = (i + m["searches_per_scan"]) % len(m["queries"])
        if m["auction_searches"] and s.get("auctions", True):  # gold & silver auctions ending soon
            found = sources.auction_pass(ebay_tok, st, m["queries"], m["auction_searches"], now + s.get("auction_window_min", 180) * 60,
                                         m["max_price"], None, calls, today, errors, "metals", size=1)

            def price_it(it):
                p = parse(it["title"])
                lead = p and evaluate(it, p, spot, s, m)
                if lead:
                    lead["query"], lead["pv"] = "auction", PARSER_V
                return lead
            sources.merge_auctions(found, leads, new, now, price_it)
        # read the full listing of new deals: item specifics and description can say "plated" or "filled"
        sources.check_listings(ebay_tok, leads, m["checks_per_scan"], judge, errors, calls, today, "metal")
    # today's spot for everything we're keeping; drop what no longer pays, ended, or is old (unless you're working on it)
    for lid, l in list(leads.items()):
        if l.get("pv") != PARSER_V:  # saved by an older parser: read the title again
            p = parse(l["title"])
            if not p and lid not in touched:
                del leads[lid]
                continue
            l.update(p or {}, pv=PARSER_V)
        if lid in touched:
            continue
        again = evaluate(l, {k: l[k] for k in ("metal", "purity", "label", "grams", "pure_g", "stones")}, spot, s, m) if fresh_spot else l
        if not again or l.get("check") in ("bad", "gone") or now - l["found"] > m["keep_days"] * DAY:
            del leads[lid]
            continue
        for k in ("melt", "you_get", "profit", "pct_of_melt", "max_pay", "suspicious"):
            l[k] = again[k]
    sources.auction_upkeep(leads, now)
    out, alerts = sources.wrap_up(leads, new, seen, now, m["max_alerts"])
    return out, alerts, {**{k: v for k, v in spot.items()}, "payout": {"gold": m["gold_payout"], "silver": m["silver_payout"]},
                         "sell_cost": m["sell_cost"], "min_profit": m["min_profit"], "enabled": m["enabled"]}
