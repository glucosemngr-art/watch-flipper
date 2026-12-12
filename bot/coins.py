"""Coins: PCGS / NGC graded US coins listed under what the same coin in the same grade goes for ($20 - $80,000).

A list of liquid coins, each one date + mint mark (settings.coins.items), is searched in turn, the longest-waiting
first. One eBay search per coin gives both the market and the deals: listings are grouped by grader + grade
(PCGS MS65, NGC PF70 Ultra Cameo, PCGS MS64 DMPL...), the market of a group is the median asking price x ask_to_sale,
capped at the 3rd-cheapest ask (you can't sell above the competition), and a listing is a deal when

  profit = market - eBay's coin fee - insured shipping - price - sales tax  >=  min_profit

Raw coins, "details" / Genuine / cleaned grades, replicas, lots, rolls and sets are skipped. Anything far below the
market is shown but never alerted (fake slabs are common), and the best new finds get their full listing read.
Also used by the Lookup tab (lookup.py) to price any coin you type or photograph.
"""
import collections
import re

import sources

DAY = 86400
EBAY_COIN_CATEGORY = "11116"  # Coins & Paper Money

DEFAULTS = {
    "enabled": True,
    "min_profit": 30,
    "min_price": 20,
    "max_price": 80000,
    "ask_to_sale": 0.85,
    "fee_tiers": [[7500, 0.1325], [None, 0.0235]],  # eBay coins & paper money: 13.25% up to $7,500, 2.35% above
    "ship": [[300, 6], [2000, 15], [None, 40]],     # bubble mailer / insured box / registered + insurance
    "min_samples": 4,
    "suspicious_below": 0.40,  # under 40% of market: fake slab or typo. Shown, never alerted
    "searches_per_scan": 3,
    "checks_per_scan": 2,
    "auction_searches": 1,    # auction searches per scan (6 items each, rotating)
    "max_alerts": 8,
    "keep_days": 7,
    # [name, eBay search, words that must all be in the title (regex, "a|b" = either)]
    "items": [
        # Morgan dollars
        ["1881-S Morgan Dollar", "1881-s morgan dollar pcgs ngc", [r"1881[\s-]*s", "morgan"]],
        ["1921 Morgan Dollar", "1921 morgan dollar pcgs ngc", [r"1921(?![\s-]*[ds]\b)", "morgan"]],
        ["1885-O Morgan Dollar", "1885-o morgan dollar pcgs ngc", [r"1885[\s-]*o", "morgan"]],
        ["1904-O Morgan Dollar", "1904-o morgan dollar pcgs ngc", [r"1904[\s-]*o", "morgan"]],
        ["1882-CC Morgan Dollar", "1882-cc morgan dollar pcgs ngc", [r"1882[\s-]*cc", "morgan"]],
        ["1884-CC Morgan Dollar", "1884-cc morgan dollar pcgs ngc", [r"1884[\s-]*cc", "morgan"]],
        ["1878 8TF Morgan Dollar", "1878 8tf morgan dollar pcgs ngc", [r"1878", r"8\s*tf|8\s*tail", "morgan"]],
        ["1893-S Morgan Dollar", "1893-s morgan dollar pcgs ngc", [r"1893[\s-]*s", "morgan"]],
        ["1889-CC Morgan Dollar", "1889-cc morgan dollar pcgs ngc", [r"1889[\s-]*cc", "morgan"]],
        ["1895 Morgan Dollar (proof)", "1895 morgan dollar proof pcgs ngc", [r"1895(?![\s-]*[os]\b)", "morgan"]],
        # Peace dollars
        ["1922 Peace Dollar", "1922 peace dollar pcgs ngc", [r"1922(?![\s-]*[ds]\b)", "peace"]],
        ["1923 Peace Dollar", "1923 peace dollar pcgs ngc", [r"1923(?![\s-]*[ds]\b)", "peace"]],
        ["1921 Peace Dollar (high relief)", "1921 peace dollar pcgs ngc", [r"1921(?![\s-]*[ds]\b)", "peace"]],
        ["1928 Peace Dollar", "1928 peace dollar pcgs ngc", [r"1928(?![\s-]*[ds]\b)", "peace"]],
        # halves, quarters, dimes, nickels, cents
        ["1943 Walking Liberty Half", "1943 walking liberty half pcgs ngc", [r"1943(?![\s-]*[ds]\b)", "walking liberty"]],
        ["1916 Walking Liberty Half", "1916 walking liberty half pcgs ngc", [r"1916(?![\s-]*[ds]\b)", "walking liberty"]],
        ["1963 Franklin Half", "1963 franklin half pcgs ngc", [r"1963(?![\s-]*[ds]\b)", "franklin"]],
        ["1964 Kennedy Half", "1964 kennedy half pcgs ngc", [r"1964(?![\s-]*[ds]\b)", "kennedy"]],
        ["1932-D Washington Quarter", "1932-d washington quarter pcgs ngc", [r"1932[\s-]*d", "washington"]],
        ["1945 Mercury Dime", "1945 mercury dime pcgs ngc", [r"1945(?![\s-]*[ds]\b)", "mercury"]],
        ["1916-D Mercury Dime", "1916-d mercury dime pcgs ngc", [r"1916[\s-]*d", "mercury"]],
        ["1937 Buffalo Nickel", "1937 buffalo nickel pcgs ngc", [r"1937(?![\s-]*[ds]\b)", "buffalo"]],
        ["1937-D 3-Legged Buffalo Nickel", "1937-d 3 legged buffalo nickel pcgs ngc", [r"1937[\s-]*d", r"3[\s-]*leg", "buffalo"]],
        ["1909 Indian Head Cent", "1909 indian head cent pcgs ngc", [r"1909(?![\s-]*s\b)", "indian"]],
        ["1909-S VDB Lincoln Cent", "1909-s vdb lincoln cent pcgs ngc", [r"1909[\s-]*s", "vdb"]],
        ["1955 Doubled Die Lincoln Cent", "1955 doubled die lincoln cent pcgs ngc", [r"1955", r"doubled\s*die|ddo|double\s*die"]],
        ["1914-D Lincoln Cent", "1914-d lincoln cent pcgs ngc", [r"1914[\s-]*d", "lincoln|wheat"]],
        # modern bullion graded
        ["1986 American Silver Eagle", "1986 american silver eagle pcgs ngc", [r"1986", "silver eagle|\\base\\b"]],
        ["1995-W American Silver Eagle (proof)", "1995-w silver eagle proof pcgs ngc", [r"1995[\s-]*w", "silver eagle|\\base\\b"]],
        ["2021 Type 2 American Silver Eagle", "2021 silver eagle type 2 pcgs ngc", [r"2021", "silver eagle|\\base\\b", r"type\s*2|t-?2\b"]],
        ["2024 American Silver Eagle", "2024 american silver eagle pcgs ngc", [r"2024", "silver eagle|\\base\\b"]],
        ["1/10 oz American Gold Eagle", "1/10 oz american gold eagle pcgs ngc", [r"1/10", "gold eagle|\\bage\\b|\\$5"]],
        ["1 oz American Gold Eagle", "1 oz american gold eagle pcgs ngc", [r"\b1\s*oz|\$50", "gold eagle|\\bage\\b"]],
        # classic gold
        ["$20 Saint-Gaudens Double Eagle", "saint gaudens $20 gold double eagle pcgs ngc", [r"saint|st\.?\s*gaudens", r"\$20|double\s*eagle|twenty"]],
        ["$20 Liberty Double Eagle", "liberty $20 gold double eagle pcgs ngc", [r"liberty", r"\$20|double\s*eagle|twenty"]],
        ["$10 Indian Head Eagle", "indian head $10 gold eagle pcgs ngc", [r"indian", r"\$10|ten\s*dollar"]],
        ["$5 Indian Head Half Eagle", "indian head $5 gold half eagle pcgs ngc", [r"indian", r"\$5|half\s*eagle|five\s*dollar"]],
        ["$2.5 Indian Head Quarter Eagle", "indian head $2.5 gold quarter eagle pcgs ngc", [r"indian", r"\$2\.?50?|quarter\s*eagle"]],
        ["$5 Liberty Half Eagle", "liberty $5 gold half eagle pcgs ngc", [r"liberty", r"\$5|half\s*eagle|five\s*dollar"]],
        ["1907 High Relief Saint-Gaudens", "1907 high relief saint gaudens pcgs ngc", [r"1907", r"high\s*relief"]],
    ],
}

GRADE_RX = re.compile(r"\b(PCGS|NGC|ANACS|CACG|ICG)\b.{0,25}?\b(MS|PR|PF|SP|AU|XF|EF|VF|F|VG|G|AG)[\s-]?(\d{1,2})(\+?)(?!\d)", re.I)
GRADE_FIRST_RX = re.compile(r"\b(MS|PR|PF|SP|AU|XF|EF|VF|VG|AG)[\s-]?(\d{1,2})(\+?)(?!\d).{0,25}?\b(PCGS|NGC|ANACS|CACG|ICG)\b", re.I)
EXTRA_RX = [(re.compile(r"(?<![a-z])D\s*CAM(?![a-z])|deep\s*cameo", re.I), "DCAM"), (re.compile(r"ultra\s*cameo|\bUCAM\b", re.I), "UC"),
            (re.compile(r"(?<![a-z])DMPL(?![a-z])|deep\s*mirror", re.I), "DMPL"), (re.compile(r"(?<!D)\bPL\b|proof[\s-]*like", re.I), "PL"),
            (re.compile(r"(?<![a-z])FBL(?![a-z])|full\s*bell", re.I), "FBL"), (re.compile(r"(?<![a-z])FB(?![a-z])|full\s*bands", re.I), "FB"),
            (re.compile(r"(?<![a-z])FS(?![a-z])|full\s*steps", re.I), "FS"), (re.compile(r"(?<![a-z])RD(?![a-z])|\bred\b(?!\s*book)", re.I), "RD"),
            (re.compile(r"(?<![a-z])RB(?![a-z])|red[\s-]*brown", re.I), "RB"), (re.compile(r"\bCAC\b", re.I), "CAC"),
            (re.compile(r"first\s*(?:day\s*of\s*issue|strike)|early\s*releases?", re.I), "FS-label")]
# not one real graded coin
JUNK_RX = re.compile(
    r"replica|\bcopy\b|tribute|novelty|\btoken\b|\bmedal\b|colori[sz]ed|painted|gold[\s-]*plated|gilded|layered|clad\s*copy|"
    r"(?:unc|au|xf|vf|bu|ms|proof|pf|pr)\s*details|details\s*grade|(?:pcgs|ngc)\s*genuine|cleaned|damaged|holed|\bbent\b|scratched|altered|corroded|environmental|polished|tooled|"
    r"\blots?\b|\brolls?\b|\bset\b|\bx\s?[2-9]\b|\b[2-9]\s?x\b|you\s*pick|choose|random|mystery|\bbag\b|"
    r"\braw\b|ungraded|not\s*graded|slab\s*only|empty\s*slab|holder\s*only|label\s*only|\bbox\s*only|coa\s*only|"
    r"chinese|fantasy|restrike|reproduction|\bpattern\b", re.I)
# Lookup also prices ungraded coins, medals and tokens (roughly: condition varies), so it skips only the clearly-not-it
LOOKUP_JUNK_RX = re.compile(r"replica|\bcopy\b|novelty|colori[sz]ed|painted|gold[\s-]*plated|\blots?\b|\brolls?\b|"
                            r"\bx\s?[2-9]\b|\b[2-9]\s?x\b|you\s*pick|choose|random|mystery|empty\s*slab|holder\s*only|\bbox\s*only|"
                            r"coa\s*only|cleaned|damaged|holed|details", re.I)
DESC_RX = re.compile(r"replica|\bcopy\b|not\s*authentic|counterfeit|fake|cleaned|damaged|details|cracked\s*(?:slab|holder)|"
                     r"tamper|regrade|crack(?:ed)?\s*out", re.I)
TYPES = ["morgan", "peace", "walking liberty", "franklin", "kennedy", "mercury", "barber", "seated liberty", "standing liberty",
         "washington", "buffalo", "jefferson", "indian head", "lincoln", "wheat", "flying eagle", "silver eagle", "gold eagle",
         "saint gaudens", "st gaudens", "double eagle", "half eagle", "quarter eagle", "trade dollar", "eisenhower", "ike",
         "maple leaf", "krugerrand", "britannia", "panda", "libertad", "philharmonic", "buffalo gold", "commemorative"]
TYPE_WORDS = {w for t in TYPES for w in t.split()} | {"eagle", "liberty", "silver", "gold", "platinum", "privy", "proof",
                                                    "bicentennial", "statehood", "kookaburra", "koala", "dime", "nickel", "quarter"}
GRADER_PHRASES = [(re.compile(r"numismatic\s+guaranty", re.I), "NGC"), (re.compile(r"professional\s+coin\s+grading", re.I), "PCGS")]


def type_words(text):
    """Coin-type words in some text ('2009 EAGLE 69 NUMISMATIC...' -> ['eagle'])."""
    return [w for w in dict.fromkeys(re.findall(r"[a-z]{4,}", (text or "").lower())) if w in TYPE_WORDS]


YEAR_RX = re.compile(r"\b(1[789]\d\d|20[0-3]\d)(?:[\s-]*(cc|[pdsow]))?\b", re.I)


def item_matches(title, words):
    t = title.lower()
    return all(re.search(r"(?<![a-z0-9])(?:" + w + r")(?![a-z0-9])", t) for w in words)


def grade_of(title):
    """'PCGS MS65', 'NGC PF70 UC', 'PCGS MS64 DMPL CAC'... or None (raw, problem coin, or unclear)."""
    if JUNK_RX.search(title):
        return None
    found = GRADE_RX.findall(title) + [(g, k, n, plus) for k, n, plus, g in GRADE_FIRST_RX.findall(title)]
    grades = {(g.upper(), ("PR" if k.upper() == "PF" else "XF" if k.upper() == "EF" else k.upper()) + n + plus)
              for g, k, n, plus in found if 1 <= int(n) <= 70}
    if len(grades) != 1:
        return None  # not graded, or two grades named ("PCGS MS65 or NGC MS66")
    grader, grade = grades.pop()
    extras = []
    for rx, tag in EXTRA_RX:
        if tag in ("FS-label",):
            continue  # first-strike labels are marketing: priced with the plain grade
        if rx.search(title) and not (tag == "PL" and "DMPL" in extras) and not (tag == "FB" and "FBL" in extras):
            extras.append(tag)
    return " ".join([grader, grade] + extras)


def group_for(title, item):
    """Group of a listing for one tracked item: its grade, or "Ungraded" for items added from Lookup that mostly sell raw."""
    g = grade_of(title)
    if g or len(item) < 4 or item[3] != "raw":
        return g
    if LOOKUP_JUNK_RX.search(title) or GRADE_RX.search(title) or GRADE_FIRST_RX.search(title):
        return None
    return "Ungraded"


def tiered(amount, tiers):
    total, lo = 0.0, 0.0
    for hi, rate in tiers:
        top = amount if hi is None else min(amount, hi)
        if top > lo:
            total += (top - lo) * rate
        if hi is None or amount <= hi:
            break
        lo = hi
    return total


def ship_cost(sale, c):
    return next(cost for hi, cost in c["ship"] if hi is None or sale <= hi)


def floor(price, normal, s):
    return sources.deal_floor(price, normal, s)


def build_market(rows, c, min_samples=None):
    """rows: [(listing, group)] -> {group: {n, median, low, floor3}} for groups with enough prices."""
    by = collections.defaultdict(list)
    for it, g in rows:
        by[g].append(it["price"])
    mk = {}
    for g, v in by.items():
        m = sources.median(v)
        v = sorted(p for p in v if m * 0.4 <= p <= m * 2.5)  # the $5 "Morgan" that is a copy, the $9000 one in a lot
        if len(v) >= (min_samples or c["min_samples"]):
            mk[g] = {"n": len(v), "median": sources.median(v), "low": v[0], "floor3": v[min(2, len(v) - 1)]}
    return mk


def resale(g, c):
    """What it should sell for: the median ask x ask_to_sale, never above the 3rd-cheapest competing ask."""
    return min(g["median"] * c["ask_to_sale"], g.get("floor3") or 1e12)


def evaluate(it, item_name, group, mk, s, c):
    """A deal dict, or None."""
    g = (mk or {}).get(group)
    if not g or not (c["min_price"] <= it["price"] <= c["max_price"]):
        return None
    sale = resale(g, c)
    fee = tiered(sale * (1 + s["resale_tax_rate"]), c["fee_tiers"]) + 0.40
    cost = fee + ship_cost(sale, c)
    net = sale - cost
    profit = net - it["price"] * (1 + s["buy_tax_rate"])
    bar = floor(it["price"], c["min_profit"], s)
    if profit < bar:
        return None
    return {
        "id": it["id"], "kind": "coin", "item": item_name, "group": group, "title": it["title"],
        "url": it["url"], "image": it.get("image", ""), "price": round(it["price"], 2), "seller": it.get("seller", ""),
        "seller_score": it.get("seller_score"), "condition": it.get("condition", ""), "posted": it.get("posted"),
        "market": round(sale), "ask_median": round(g["median"]), "n": g["n"], "fees": round(cost),
        "profit": round(profit), "pct_of_market": round(it["price"] / sale, 3),
        "max_pay": round(max(0, (net - bar) / (1 + s["buy_tax_rate"]))),
        "suspicious": it["price"] < sale * c["suspicious_below"],
    }


def judge(l, d):
    """Cert number and grade in the item specifics, 'cleaned' / 'details' / 'copy' in the description."""
    aspects = d.get("aspects") or {}
    text = " ".join([d.get("condition_note") or "", (d.get("description") or "")[:4000]])
    hit = DESC_RX.search(" " + text + " ")
    cert = next((v for k, v in aspects.items() if re.search(r"cert", k, re.I)), "")
    grade = " ".join(v for k, v in aspects.items() if re.search(r"^grade$", k, re.I))
    want = l["group"].split()[1]
    if grade and not re.search(re.escape(re.sub(r"^(MS|PR|PF|SP|AU|XF|VF|F|VG|G|AG)", "", want).rstrip("+")) + r"\b", grade):
        l["check"], l["check_note"] = "warn", f"Item specifics say grade {grade[:30]}: check it"
    elif hit:
        l["check"], l["check_note"] = "warn", f"Listing mentions \"{hit.group(0).strip()}\": read it before buying"
    else:
        l["check"], l["check_note"] = "ok", ""
    if cert:
        l["cert"] = re.sub(r"[^0-9A-Za-z-]", "", str(cert))[:20]


def search(tok, query, c):
    return sources.ebay_search_any(tok, query, c["min_price"] * 0.4, c["max_price"] * 2.5, category=EBAY_COIN_CATEGORY)


FILLER = set("""a an the of and with in on from for to by at or see photos photo pics picture look l@@k wow nice beautiful gorgeous
rare scarce key date dates coin coins piece pieces lot free shipping ship fast us usa u.s. united states america american's
bu unc uncirculated brilliant choice gem superb toned toning original details graded certified authentic genuine real
pcgs ngc anacs cacg icg cac slab slabbed holder new old vintage antique estate collection collector collectible
great good fine very high grade condition circulated sale sell selling state ms pr pf proof dcam cameo ultra deep
item items one only #""".split())


def _tokens(title):
    t = title.lower().replace("st.", "st").replace("saint-", "saint ")
    t = re.sub(r"\b(?:pcgs|ngc|anacs|cacg|icg)\b.{0,25}?\b(?:ms|pr|pf|sp|au|xf|ef|vf|f|vg|g|ag)[\s-]?\d{1,2}\+?", " ", t)
    t = re.sub(r"\b(?:ms|pr|pf|sp|au|xf|ef|vf|vg|ag)[\s-]?\d{1,2}\+?(?!\d)", " ", t)
    t = re.sub(r"\b(1[789]\d\d|20[0-3]\d)\s+(cc|[pdsow])\b", r"\1-\2", t)  # "1881 s" -> "1881-s"
    toks = re.findall(r"\$?\d+(?:[./-]\d+)*(?:-[a-z]{1,2})?|[a-z][a-z'&.-]*", t)
    return [w.strip(".-'") for w in toks if w.strip(".-'") and w.strip(".-'") not in FILLER and not re.fullmatch(r"\d{6,}", w)]


def _nice(words):
    out = []
    for w in words:
        if re.fullmatch(r"(1[789]\d\d|20[0-3]\d)-[a-z]{1,2}", w):
            out.append(w.upper())
        elif w[:1].isdigit() or w.startswith("$"):
            out.append(w)
        else:
            out.append(w.upper() if len(w) <= 3 and w in ("vdb", "ddo", "ddr", "ike", "rcm", "gsa", "cc") else w.title())
    return " ".join(out)


def name_from_titles(titles, boost=()):
    """The coin's name, read off eBay listings that look like your photo: the longest phrase most of them share,
    plus the most common date. -> (name, how many titles have it, [other names])."""
    toks = [_tokens(t) for t in titles]
    if not toks:
        return None, 0, []
    need = max(2, round(0.25 * len(toks)))
    counts = collections.Counter()
    for tk in toks:
        grams = set()
        words = [w for w in tk if not YEAR_RX.fullmatch(w.split("-")[0])]  # dates differ, the name doesn't
        for n in range(1, 6):
            for i in range(len(words) - n + 1):
                g = tuple(words[i:i + n])
                if not all(re.fullmatch(r"\d+", w) for w in g):
                    grams.add(g)
        counts.update(grams)
    cands = [(g, k) for g, k in counts.items() if k >= need]
    if not cands:
        return None, 0, []
    boost = {b.lower() for b in boost}
    score = lambda gk: gk[1] * (1 + 0.6 * (len(gk[0]) - 1)) * (1.5 if any(w in boost for w in gk[0]) else 1)
    cands.sort(key=score, reverse=True)
    picked = []
    for g, k in cands:  # drop phrases that are just a piece of a better one
        if any(" ".join(g) in " ".join(p) for p, _ in picked):
            continue
        picked.append((g, k))
        if len(picked) == 4:
            break
    best, k = picked[0]
    years = collections.Counter()
    for tk in toks:
        if " ".join(best) in " ".join(tk):
            y = next((w for w in tk if YEAR_RX.fullmatch(w.split("-")[0]) or YEAR_RX.fullmatch(w)), None)
            if y:
                years[y] += 1
    year = next((y for y, c in years.most_common(1) if c >= max(2, 0.4 * k)), "")
    name = (_nice([year]) + " " if year else "") + _nice(list(best))
    return name, k, [_nice(list(g)) for g, _ in picked[1:]]


def identify(titles):
    """Best guess at the coin from eBay titles (photo search): '1881-S Morgan', or None."""
    low = [t.lower().replace("st.", "st").replace("saint-", "saint ") for t in titles]
    types = collections.Counter(next((ty for ty in TYPES if ty in t), None) for t in low)
    types.pop(None, None)
    if not types:
        return None, 0
    ty, n = types.most_common(1)[0]
    years = collections.Counter()
    for t in low:
        if ty in t:
            m = YEAR_RX.search(t)
            if m:
                years[m.group(1) + ("-" + m.group(2).upper() if m.group(2) and m.group(2).lower() != "p" else "")] += 1
    year = next((y for y, k in years.most_common(1) if k >= max(2, 0.3 * n)), "")
    return (f"{year} {ty.title()}".strip(), n)


def scan(state, s, now, tok, calls, today, errors, touched):
    """One coins pass. Returns (leads for the dashboard, new leads to alert on, info for the dashboard)."""
    c = {**DEFAULTS, **(s.get("coins") or {})}
    items = {it[0]: it for it in c["items"]}
    st = state.setdefault("coins", {})
    leads, seen, markets = st.setdefault("leads", {}), st.setdefault("seen", {}), st.setdefault("markets", {})
    new = []
    if c["enabled"] and tok:
        order = sorted(items, key=lambda name: (markets.get(name, {}).get("t", 0), list(items).index(name)))
        for name in order[: c["searches_per_scan"]]:
            item = items[name]
            try:
                found = search(tok, item[1], c)
            except sources.SourceError as e:
                errors.append(f"eBay coins ({name}): {e}")
                calls[today] = calls.get(today, 0) + 1
                continue
            calls[today] = calls.get(today, 0) + 1
            rows = []
            for it in found:
                if it.get("auction") or not item_matches(it["title"], item[2]):
                    continue
                g = group_for(it["title"], item)
                if g:
                    rows.append((it, g))
            mk = build_market(rows, c)
            markets[name] = {"t": now, "groups": mk, "seen": len(rows)}
            for it, g in rows:
                if it["id"] in seen:
                    continue
                seen[it["id"]] = now
                lead = evaluate(it, name, g, mk, s, c)
                if lead:
                    lead["found"] = now
                    leads[lead["id"]] = lead
                    new.append(lead)

        # auctions ending soon, priced like Buy It Now at the current bid + shipping; each gets a max bid
        if c["auction_searches"] and s.get("auctions", True):
            found = sources.auction_pass(tok, st, sources.auction_words(c["items"]), c["auction_searches"],
                                         now + s.get("auction_window_min", 180) * 60, c["max_price"], EBAY_COIN_CATEGORY, calls, today, errors, "coins")

            def price_it(it):
                for item in c["items"]:
                    if item_matches(it["title"], item[2]):
                        g = group_for(it["title"], item)
                        lead = g and evaluate(it, item[0], g, markets.get(item[0], {}).get("groups"), s, c)
                        if lead:
                            return lead
                return None
            sources.merge_auctions(found, leads, new, now, price_it)
        sources.check_listings(tok, leads, c["checks_per_scan"], judge, errors, calls, today, "coin")

    for lid, l in list(leads.items()):
        if lid in touched:
            continue
        still = l["item"] in items and group_for(l["title"], items[l["item"]]) == l["group"]
        again = evaluate(l, l["item"], l["group"], markets.get(l["item"], {}).get("groups"), s, c) if still else None
        if not again or l.get("check") == "gone" or now - l["found"] > c["keep_days"] * DAY:
            del leads[lid]
            continue
        for k in ("market", "ask_median", "n", "fees", "profit", "pct_of_market", "max_pay", "suspicious"):
            l[k] = again[k]
    sources.auction_upkeep(leads, now)
    out, alerts = sources.wrap_up(leads, new, seen, now, c["max_alerts"])
    rows = []
    for name in items:
        mk = markets.get(name)
        if not mk or not mk["groups"]:
            continue
        groups = sorted(mk["groups"].items(), key=lambda kv: -kv[1]["n"])[:4]
        rows.append({"item": name, "t": mk["t"], "groups": [{"group": g, "n": v["n"], "market": round(resale(v, c))} for g, v in groups]})
    info = {"enabled": c["enabled"], "min_profit": c["min_profit"], "fee_tiers": c["fee_tiers"], "ship": c["ship"],
            "items": rows, "tracked": len(items)}
    return out, alerts, info


BARE_GRADE_RX = re.compile(r"(?<![a-z])(MS|PR|PF|SP|AU|XF|EF|VF|VG|AG)[\s-]?(\d{1,2})(\+?)(?!\d)", re.I)
GRADER_RX = re.compile(r"\b(PCGS|NGC|ANACS|CACG|ICG)\b", re.I)


LABEL_WORDS = {"professional", "coin", "grading", "service", "numismatic", "guaranty", "corporation", "company",
               "certified", "pcgs", "ngc", "anacs", "cacg", "icg", "cac", "secure", "plus", "authentic", "genuine"}


def want_of(text):
    """The grade someone asked for: ("PCGS" or None, "MS69") from 'pcgs ms69', 'ms 69', 'NGC PF70 UC'... or None."""
    if not text:
        return None
    g = grade_of(text)
    if g:
        grader, grade = g.split()[:2]
        return grader, grade
    m = BARE_GRADE_RX.search(text)
    if not m or not 1 <= int(m.group(2)) <= 70:
        return None
    k = m.group(1).upper()
    grader = GRADER_RX.search(text)
    return (grader.group(1).upper() if grader else None,
            ("PR" if k == "PF" else "XF" if k == "EF" else k) + m.group(2) + m.group(3))


def grade_matches(group, want):
    """'NGC MS69 FS' matches ('PCGS'?, 'MS69'): same grade number, same grader if one was asked for."""
    p = (group or "").split()
    return len(p) >= 2 and p[1] == want[1] and (want[0] is None or p[0] == want[0])


METAL_RX = re.compile(r"\b(gold|silver|platinum|palladium)\b", re.I)
SIZE_RX = re.compile(r"\b(1/10|1/4|1/2|1|2|5|10)\s*-?\s*(?:troy\s*)?oz\b|\b(tenth|quarter|half)[\s-]*ounce\b", re.I)


def variant_of(text):
    """(metal, size) named in a title: ('gold', '1/10'), ('silver', ''), ('', '')..."""
    m = METAL_RX.search(text or "")
    z = SIZE_RX.search(text or "")
    size = (z.group(1) or {"tenth": "1/10", "quarter": "1/4", "half": "1/2"}[z.group(2).lower()]) if z else ""
    return (m.group(1).lower() if m else ""), size


def same_variant(rows, ask):
    """Keep the listings of one metal (and one size for gold): what was asked for, else what most listings are.
    A 2009 Silver Eagle and a 2009 $50 Gold Eagle share a year and a grade but are $60 vs $4,500."""
    if not rows:
        return rows
    metal_of = lambda it: variant_of(it["title"])[0] or "silver"  # bullion titles that don't say are almost always silver
    want_metal = variant_of(ask)[0] or collections.Counter(metal_of(it) for it, _ in rows).most_common(1)[0][0]
    rows = [(it, g) for it, g in rows if metal_of(it) == want_metal]
    if want_metal != "silver" and rows:
        size_of = lambda it: variant_of(it["title"])[1] or "1"
        want_size = variant_of(ask)[1] or collections.Counter(size_of(it) for it, _ in rows).most_common(1)[0][0]
        rows = [(it, g) for it, g in rows if size_of(it) == want_size]
    return rows


def lookup(tok, keywords, image_titles, s, ocr=""):
    """Lookup tab, coins: what the coin is, what each grade sells for, and the Buy It Now listings that pay."""
    c = {**DEFAULTS, **(s.get("coins") or {})}
    alts, label = [], grade_of(ocr) if ocr else None  # a PCGS / NGC label in the photo gives the grade
    if keywords:
        name, how = keywords, "searching your keywords as typed"
        # "1991 ms69" says only the year and grade: add what kind of coin it is from the photo, or from the look-alikes
        if not type_words(keywords) and not [w for w in re.findall(r"[a-z]{4,}", keywords.lower()) if w not in FILLER]:
            extra = type_words(ocr) or type_words(name_from_titles(image_titles)[0] or "")
            if extra:
                name = keywords = f"{keywords} {' '.join(extra[:3])}"
                how = f"your words, plus “{' '.join(extra[:3])}” from {'your photo' if type_words(ocr) else 'look-alike listings'}"
    else:
        name, n, alts = name_from_titles(image_titles, boost=ocr.split())
        how = f"{n} of {len(image_titles)} look-alike listings on eBay share this name" if name else ""
        if name and any(w.lower() in name.lower().split() for w in ocr.split() if len(w) > 3):
            how += " and it matches words in your photo"
        if not name:
            name, n = identify(image_titles)
            how = f"{n} of {len(image_titles)} look-alike listings on eBay are {name}" if name else ""
        if not name and ocr:
            name = " ".join(w for w in ocr.split() if not re.fullmatch(r"\d{7,}|\$\d+", w) and w.lower() not in LABEL_WORDS
                            and not BARE_GRADE_RX.fullmatch(w))[:60]
            how = "the words printed in your photo"
    if not name:
        return {"identified": {"name": None, "confidence": 0, "how": "couldn't tell the coin from the photo; add the year and type"},
                "listings": [], "market": None, "query": ""}
    # the grade asked for: typed ("ms69", "pcgs ms69") first, else the grade on the slab label in the photo
    want = want_of(keywords) or (lambda w: w and (None, w[1]))(want_of(ocr))  # photo: the grade, any grader
    want_label = " ".join(x for x in want if x) if want else None
    plain = GRADE_FIRST_RX.sub(" ", GRADE_RX.sub(" ", keywords or name))
    plain = BARE_GRADE_RX.sub(" ", plain)
    plain = re.sub(r"\s+", " ", GRADER_RX.sub(" ", plain) if want else plain).strip()
    query = plain
    words = [w for w in re.findall(r"[a-z]{4,}", plain.lower()) if w not in ("pcgs", "graded", "coin", "dollar", "cent", "half")
             and w not in LABEL_WORDS][:2]
    yr = YEAR_RX.search(plain)
    # search with the grade in it (so that grade fills the results), then the plain name for the other grades
    found, ids = [], set()
    for q in ([f"{plain} {want_label}", plain] if want else [plain]):
        for x in search(tok, q, c):
            if not x.get("auction") and x["id"] not in ids:
                ids.add(x["id"])
                found.append(x)
    rows = []
    for it in found:
        t = it["title"].lower()
        if words and not all(w in t for w in words):
            continue
        if yr and yr.group(1) not in t:
            continue
        g = grade_of(it["title"]) or ("Ungraded" if not want and not LOOKUP_JUNK_RX.search(it["title"])
                                      and not GRADE_RX.search(it["title"]) and not GRADE_FIRST_RX.search(it["title"]) else None)
        if g:
            rows.append((it, g))
    rows = same_variant(rows, f"{keywords or name} {ocr}")
    if want:  # every PCGS / NGC slab of the asked grade priced together (designations like FS or DCAM included)
        rows = [(it, want_label if grade_matches(g, want) else g) for it, g in rows]
    mk = build_market(rows, c, min_samples=3)
    grades = sorted(({"group": g, "n": v["n"], "market": round(resale(v, c))} for g, v in mk.items()),
                    key=lambda r: (r["group"] != want_label, -r["n"]))
    main = (want_label if want_label in mk else None) if want else (grades[0]["group"] if grades else None)
    listings = []
    for it, g in rows:
        if want and g != want_label:
            continue
        lead = evaluate(it, name, g, mk, s, {**c, "min_profit": -1e9, "min_price": 0})  # price every listing
        gm = mk.get(g)
        listings.append({"id": it["id"], "title": it["title"][:140], "price": round(it["price"]), "url": it["url"], "image": it.get("image", ""),
                         "condition": g, "profit": lead["profit"] if lead else None,
                         "max_buy": lead["max_pay"] if lead else None,
                         "deal": bool(lead) and lead["profit"] >= floor(it["price"], c["min_profit"], s) and not lead["suspicious"],
                         "too_cheap": bool(lead and lead["suspicious"]), "ships_from": None,
                         "no_market": not gm})
    listings.sort(key=lambda x: (not x["deal"], -(x["profit"] if x["profit"] is not None else -1e9)))
    market = ({"sale": round(resale(mk[main], c)), "basis": f"{main}: {int(c['ask_to_sale'] * 100)}% of the median ask, "
               "capped at the 3rd-cheapest", "n": mk[main]["n"]} if main else None)
    if want and not main:
        market = None  # not enough listings of that grade: say so instead of pricing a different grade
    return {"kind": "coin", "identified": {"name": name, "how": how + (f" · your photo shows {label}" if label and not keywords else ""), "alts": alts},
            "query": query, "market": market, "grades": grades[:8], "grade": want_label, "listings": listings[:30],
            "min_profit": c["min_profit"]}
