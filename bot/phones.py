"""Phones with a broken screen: buy cracked, put in a good screen, sell as a working used phone.

Each scan runs one eBay search for cracked / for-parts iPhones and Galaxys, keeps listings where the screen is the only
problem named (no iCloud / account lock, no water, board, Face ID, camera or back-glass damage), and prices them:

  profit = working used price (asking median x ask_to_sale, same storage) - eBay fees - shipping out
           - buy price - sales tax - replacement screen (median of OLED / original screens for that model) - supplies

Working prices and screen prices are looked up per model (2 eBay calls), the models most in demand first.
"""
import re

import sources

DAY = 86400

DEFAULTS = {
    "enabled": True,
    "min_profit": 50,
    "max_price": 900,
    "ask_to_sale": 0.85,       # used phones sell for about 85% of what similar ones are listed at
    "fee_rate": 0.1325,        # eBay final value fee for cell phones (on the total incl. the buyer's tax) + $0.40
    "ship_out": 12,            # shipping the fixed phone to your buyer
    "supplies": 10,            # adhesive, tools, the odd screw
    "suspicious_below": 0.20,  # under 20% of the fixed price is almost always locked or not as described
    "searches_per_scan": 1,
    "markets_per_scan": 1,     # models whose working + screen prices get refreshed each scan (2 eBay calls each)
    "checks_per_scan": 2,
    "market_days": 2,          # refresh a model's prices after this long
    "max_alerts": 3,
    "keep_days": 7,
    # [search, which eBay conditions]: "parts" = For parts or not working, "both" = that + Used
    "queries": [["iphone", "parts"], ["iphone cracked screen", "both"], ["samsung galaxy", "parts"],
                ["iphone pro max cracked", "both"], ["galaxy cracked screen", "both"], ["iphone broken screen", "both"],
                ["galaxy ultra cracked", "both"], ["iphone pro cracked", "both"], ["iphone lcd lines", "both"]],
    # refreshed in this order when nothing found is waiting on a price: the models that resell best
    "models": ["iphone 15 pro max", "iphone 14 pro max", "iphone 16 pro max", "iphone 13 pro max", "iphone 15 pro",
               "iphone 16 pro", "iphone 14 pro", "iphone 13 pro", "iphone 15", "iphone 16", "iphone 14", "iphone 13",
               "iphone 17 pro max", "iphone 17 pro", "iphone 17", "galaxy s24 ultra", "galaxy s23 ultra",
               "galaxy s25 ultra", "galaxy s22 ultra", "galaxy s24", "galaxy s23", "galaxy s25", "galaxy s24 plus",
               "galaxy s23 plus", "galaxy s25 plus"],
}
# fallback screen cost when eBay doesn't show enough screens for a model (good OLED / original)
SCREEN_FALLBACK = {"pro max": 160, "pro": 140, "ultra": 200, "": 110, "plus": 130, "mini": 100, "e": 90}

IPHONE_RX = re.compile(r"\biphone\s*(1[3-7])(e|\s*pro\s*max|\s*promax|\s*pro|\s*plus|\s*\+|\s*mini)?(?![\w+])", re.I)
GALAXY_RX = re.compile(r"\bs\s?(2[2-6])(\s*ultra|\s*plus|\s*\+|\s*fe|\s*edge)?(?![\w+])", re.I)
STORAGE_RX = re.compile(r"\b(64|128|256|512)\s*gb\b|\b(1|2)\s*tb\b", re.I)
# the screen is what's broken
SCREEN_RX = re.compile(
    r"crack|shatter|smash|broken\s*(?:front|screen|lcd|oled|display|glass)|"
    r"(?:screen|lcd|oled|display|glass)\s*(?:is\s*)?(?:broken|damaged?|cracked|bad|issues?|lines?|spots?)|"
    r"lines?\s*on\s*(?:the\s*)?(?:screen|display|lcd)|(?:green|pink|white|purple)\s*lines?|dead\s*pixels?|"
    r"lcd\s*bleed|burn[\s-]*in|screen\s*burn|ghost\s*touch", re.I)
# anything else wrong, locked, or not one whole phone
BAD_RX = re.compile(
    r"i\s*cloud|activation|\bfmi\b|find\s*my|blacklist|bad\s*(?:imei|esn)|imei\s*(?:blocked|bad|issue)|blocked|"
    r"financ|\bfrp\b|google\s*lock|account\s*lock|samsung\s*account|knox|\bmdm\b|passcode|password|\blocked\b|"
    r"no\s*power|won'?t\s*(?:turn|power|charge|boot|start)|does\s*n[o']?t\s*(?:turn|power|charge|boot)|"
    r"not\s*(?:turning|powering|charging|booting)|\bdead\b(?!\s*pixel)|boot\s*loop|no\s*boot|black\s*screen|"
    r"no\s*(?:image|display|picture)|water|liquid|\bwet\b|bent|\bboards?\b|logic|motherboard|face\s*id|touch\s*id|"
    r"fingerprint|no\s*service|no\s*signal|baseband|\bcam(?:era)?s?\b|lens|back\s*glass|\bback\b|\brear\b|housing|frame|swollen|"
    r"battery\s*(?:bad|swell|bulg|issue)|speaker|\bmic\b|microphone|no\s*sound|charging\s*port|wi-?fi|bluetooth|"
    r"missing|no\s*screen|screen\s*only|lcd\s*only|parts\s*only|\bfor\s*parts\s*only|\blot\b|bundle|\bx\s?\d\b|"
    r"\d\s?x\b|replica|clone|\bfake\b|dummy|display\s*model|unknown\s*part|non[\s-]*genuine|aftermarket", re.I)
GOOD_RX = re.compile(
    r"\b(?:face\s*id|touch\s*id|fingerprint|cameras?|back(?:\s*glass)?|rear|housing|frame|battery|speakers?|mic|"
    r"microphone|charging(?:\s*port)?|wi-?fi|bluetooth|everything\s*else|all\s*else|rest)"
    r"(?:\s*(?:and|&|,|/)\s*[\w ]{1,20}?)?\s*(?:is\s*|are\s*)?(?:fully\s*)?"
    r"(?:works?|working|functional|good|ok|okay|perfect|great|fine|intact|clean|tested|mint|no\s*cracks?)\b|"
    r"\b(?:no|not|isn'?t|without)\s*(?:i\s*cloud|activation|account|carrier)?\s*(?:lock(?:ed)?|i\s*cloud)\b|"
    r"\bi\s*cloud\s*(?:free|clean|off|removed|unlocked|signed\s*out)\b|\bclean\s*(?:imei|esn)\b|"
    r"\b(?:imei|esn)\s*(?:is\s*)?clean\b|\bpaid\s*off\b|\bfully\s*paid\b", re.I)
# a used listing that isn't a clean working phone (keeps the working-price median honest)
NOT_CLEAN_RX = re.compile(r"as[\s-]*is|\bread\b|issue|problem|damage|faulty|defect|not\s*work|parts|repair|broken", re.I)
# only genuine screens count: cheap "soft / hard OLED" copies make the phone show "unknown part" and sell for less
SCREEN_GOOD_RX = re.compile(r"original|genuine|\boem\b|service\s*pack|pulled|gh82", re.I)
SCREEN_COPY_RX = re.compile(r"soft\s*oled|hard\s*oled|aftermarket|compatible|replica|\bcopy\b|high\s*quality|premium|"
                            r"\bhq\b|\bincell\b|\blcd\b(?!.*(?:original|genuine))", re.I)
MARKET_V = 2  # bump when refresh_market() changes: every model gets re-priced
SCREEN_JUNK_RX = re.compile(r"incell|in-cell|\btft\b|protector|tempered|privacy|back\s*glass|housing|camera|battery|"
                            r"\bflex\b|adhesive|\blot\b|\bx\s?\d\b|pack\s*of|lens|case|cover|repair\s*service|mail[\s-]*in", re.I)


def parse(text):
    """Title -> {model, name, brand, variant, storage} for one supported phone, else None."""
    t = re.sub(r"\s+", " ", text or "")
    if re.search(r"\b(?:s\s?)?(?:1[3-7]|2[2-6])\s*(?:pro\s*max|pro|plus|ultra|\+)?\s*(?:/|&|\bor\b|,)\s*(?:s\s?)?(?:1[3-7]|2[2-6])\b", t, re.I):
        return None  # "13 / 14", "S23 or S24": which one is it?
    found = set()
    for m in IPHONE_RX.finditer(t):
        v = re.sub(r"\s+", " ", (m.group(2) or "").strip().lower()).replace("promax", "pro max").replace("+", "plus")
        found.add(("iphone", f"iphone {m.group(1)}{v if v == 'e' else (' ' + v if v else '')}", v))
    if re.search(r"galaxy|samsung", t, re.I):
        for m in GALAXY_RX.finditer(t):
            v = (m.group(2) or "").strip().lower().replace("+", "plus")
            if v in ("fe", "edge"):
                return None  # lower-demand variants: not tracked
            found.add(("galaxy", f"galaxy s{m.group(1)}{' ' + v if v else ''}", v))
    if len(found) != 1:
        return None  # no supported model, or several ("fits 13/14", two phones)
    brand, model, variant = found.pop()
    sizes = [int(a) if a else int(b) * 1024 for a, b in STORAGE_RX.findall(t)]
    name = " ".join(w.capitalize() if w not in ("iphone",) else "iPhone" for w in model.split())
    name = re.sub(r"\bS(\d)", r"S\1", name.replace("Galaxy s", "Galaxy S"))
    return {"model": model, "name": name, "brand": brand, "variant": variant,
            "storage": min(sizes) if sizes else None}


def clean(text):
    """Drop good news ("Face ID works", "not iCloud locked", "clean IMEI") so it doesn't read as a problem."""
    t = " " + (text or "") + " "
    t = GOOD_RX.sub(" ", t)
    return t


def bad(text):
    """The first non-screen problem named, or None."""
    m = BAD_RX.search(clean(text))
    return m.group(0).strip() if m else None


def broken_ok(text):
    """True when the listing names a screen problem and nothing else."""
    return bool(SCREEN_RX.search(text or "")) and not bad(text)


def _median(v):
    v = sorted(v)
    n = len(v)
    return (v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2) if n else None


def refresh_market(tok, model, m):
    """Working used asking prices by storage, and the going price of a good replacement screen."""
    used = sources.ebay_phone_search(tok, model, [sources.COND_USED], 60, 2500)
    by = {}
    for it in used:
        p = parse(it["title"])
        if not p or p["model"] != model or SCREEN_RX.search(it["title"]) or BAD_RX.search(it["title"]) \
                or NOT_CLEAN_RX.search(it["title"]) or it.get("auction"):
            continue
        by.setdefault(p["storage"] or 0, []).append(it["price"])
    storage = {str(k): {"n": len(v), "median": round(_median(v))} for k, v in by.items() if k}
    every = [x for v in by.values() for x in v]
    screens = []
    for it in sources.ebay_parts_search(tok, f"{model} original screen", 25, 600):
        p = parse(it["title"])
        if p and p["model"] == model and SCREEN_GOOD_RX.search(it["title"]) and not SCREEN_JUNK_RX.search(it["title"]) \
                and not SCREEN_COPY_RX.search(it["title"]):
            screens.append(it["price"])
    floor = 0.7 * SCREEN_FALLBACK.get((parse(model) or {}).get("variant", ""), 140)  # copies sold as "original"
    return {"n": len(every), "storage": storage, "all_median": round(_median(every)) if every else None,
            "screen": round(max(_median(screens), floor)) if len(screens) >= 3 else None, "screen_n": len(screens),
            "v": MARKET_V}


def working_value(mk, storage, m):
    """(what it sells for fixed, how it was priced) or (None, why)."""
    groups = {int(k): g for k, g in (mk.get("storage") or {}).items() if g["n"] >= 4}
    if storage and storage in groups:
        return groups[storage]["median"] * m["ask_to_sale"], f"{groups[storage]['n']} working {storage}GB listed"
    smaller = [k for k in groups if not storage or k <= storage]
    if smaller:  # unknown storage, or too few at this size: price it as the smallest common size (safe side)
        k = min(smaller)
        return groups[k]["median"] * m["ask_to_sale"], f"priced as {k}GB ({groups[k]['n']} listed)"
    return None, "not enough working ones listed"


def evaluate(it, p, mk, s, m):
    value, basis = working_value(mk, p["storage"], m)
    if not value:
        return None
    screen = mk.get("screen") or SCREEN_FALLBACK.get(p["variant"], 140)
    fee = value * (1 + s["resale_tax_rate"]) * m["fee_rate"] + 0.40
    net = value - fee - m["ship_out"]
    cost = it["price"] * (1 + s["buy_tax_rate"]) + screen + m["supplies"]
    profit = net - cost
    if profit < m["min_profit"] or it["price"] > m["max_price"]:
        return None
    return {
        "id": it["id"], "kind": "phone", "title": it["title"], "url": it["url"], "image": it.get("image", ""),
        "price": round(it["price"], 2), "seller": it.get("seller", ""), "seller_score": it.get("seller_score"),
        "condition": it.get("condition", ""), "posted": it.get("posted"), **p,
        "value": round(value), "basis": basis, "screen": round(screen), "screen_est": not mk.get("screen"),
        "fees": round(fee + m["ship_out"]), "profit": round(profit),
        "max_pay": round(max(0, (net - screen - m["supplies"] - m["min_profit"]) / (1 + s["buy_tax_rate"]))),
        "suspicious": it["price"] < value * m["suspicious_below"],
    }


def scan(state, s, now, tok, calls, today, errors, touched):
    """One phones pass. Returns (leads for the dashboard, new leads to alert on, info for the dashboard)."""
    m = {**DEFAULTS, **(s.get("phones") or {})}
    st = state.setdefault("phones", {})
    leads, seen = st.setdefault("leads", {}), st.setdefault("seen", {})
    markets, pending = st.setdefault("markets", {}), st.setdefault("pending", {})
    new = []

    def bump():
        calls[today] = calls.get(today, 0) + 1

    def price(it, p):
        lead = evaluate(it, p, markets[p["model"]], s, m)
        if lead:
            lead["found"] = it.get("found", now)
            leads[lead["id"]] = lead
            new.append(lead)

    if m["enabled"] and tok:
        # 1. newest cracked / for-parts phones
        i = st.get("next", 0)
        for k in range(m["searches_per_scan"]):
            q, which = m["queries"][(i + k) % len(m["queries"])]
            conds = [sources.COND_PARTS] if which == "parts" else [sources.COND_PARTS, sources.COND_USED]
            try:
                for it in sources.ebay_phone_search(tok, q, conds, 30, m["max_price"]):
                    if it["id"] in seen or it.get("auction"):
                        continue
                    seen[it["id"]] = now
                    p = parse(it["title"])
                    if not p or not broken_ok(it["title"]):
                        continue
                    it["found"] = now
                    if p["model"] in markets and now - markets[p["model"]]["t"] < m["market_days"] * DAY:
                        price(it, p)
                    else:
                        pending[it["id"]] = {"it": it, "p": p}
            except sources.SourceError as e:
                errors.append(f"eBay phones ({q}): {e}")
            bump()
        st["next"] = (i + m["searches_per_scan"]) % len(m["queries"])

        # 2. working + screen prices: models with finds waiting first, then the most in-demand / stalest
        waiting = [x["p"]["model"] for x in pending.values()]
        order = sorted(set(waiting) | set(m["models"]),
                       key=lambda md: (md not in waiting, markets.get(md, {}).get("t", 0),
                                       m["models"].index(md) if md in m["models"] else 99))
        due = [md for md in order if now - markets.get(md, {}).get("t", 0) >= m["market_days"] * DAY
               or markets.get(md, {}).get("v") != MARKET_V]
        n_mk = m["markets_per_scan"] + (2 if waiting else 0)  # catch up faster while finds wait on a price
        for md in due[:n_mk]:
            try:
                markets[md] = {**refresh_market(tok, md, m), "t": now}
            except sources.SourceError as e:
                errors.append(f"eBay phone prices ({md}): {e}")
                break
            finally:
                bump()
                bump()
        for pid, x in list(pending.items()):
            md = x["p"]["model"]
            if md in markets and now - markets[md]["t"] < m["market_days"] * DAY:
                price(x["it"], x["p"])
                del pending[pid]
            elif now - x["it"]["found"] > 2 * DAY:
                del pending[pid]

        # 3. read the full listing of the best new ones: the description often says "iCloud locked" or "no Face ID"
        todo = [l for l in sorted(leads.values(), key=lambda l: -l["profit"]) if "check" not in l][: m["checks_per_scan"]]
        for l in todo:
            try:
                d = sources.ebay_item_details(tok, l["id"])
                aspects = d.get("aspects") or {}
                text = " ".join([d.get("condition_note") or "", (d.get("description") or "")[:4000]])
                hit = bad(text)
                l["check"] = "warn" if hit else "ok"
                l["check_note"] = f"Listing mentions \"{hit}\": read it before buying" if hit else ""
                cap = " ".join(v for k, v in aspects.items() if re.search(r"storage|capacity", k, re.I))
                sz = STORAGE_RX.search(cap)
                if sz and not l.get("storage"):
                    l["storage"] = int(sz.group(1)) if sz.group(1) else int(sz.group(2)) * 1024
                    l["storage_from"] = "item specifics"
                lock = " ".join(v for k, v in aspects.items() if re.search(r"lock", k, re.I))
                if lock:
                    l["lock"] = lock[:60]
            except sources.SourceError as e:
                if "404" in str(e):
                    l["check"], l["check_note"] = "gone", "Listing ended"
                else:
                    errors.append(f"eBay phone check: {e}")
                    break
            bump()

    # re-price everything with the latest prices; drop what no longer pays, ended, is old or fails a newer skip rule
    # (unless you're on it)
    for lid, l in list(leads.items()):
        if lid in touched:
            continue
        mk = markets.get(l["model"])
        again = evaluate(l, {k: l.get(k) for k in ("model", "name", "brand", "variant", "storage")}, mk, s, m) if mk else l
        if not again or not broken_ok(l["title"]) or l.get("check") == "gone" or now - l["found"] > m["keep_days"] * DAY:
            del leads[lid]
            continue
        for k in ("value", "basis", "screen", "screen_est", "fees", "profit", "max_pay", "suspicious"):
            l[k] = again[k]
    st["seen"] = {k: v for k, v in seen.items() if now - v <= 30 * DAY}
    alerts = [l for l in new if not l["suspicious"] and l["id"] in leads and l.get("check") != "warn"][: m["max_alerts"]]
    out = sorted(leads.values(), key=lambda l: -l["profit"])[:200]
    mk_rows = []
    for md, mk in sorted(markets.items(), key=lambda kv: (m["models"].index(kv[0]) if kv[0] in m["models"] else 99)):
        p = parse(md) or {"name": md, "variant": ""}
        v, basis = working_value(mk, None, m)
        mk_rows.append({"model": md, "name": p["name"], "value": round(v) if v else None, "basis": basis,
                        "n": mk.get("n", 0), "screen": mk.get("screen") or SCREEN_FALLBACK.get(p["variant"], 140),
                        "screen_est": not mk.get("screen"), "t": mk["t"]})
    info = {"enabled": m["enabled"], "min_profit": m["min_profit"], "fee_rate": m["fee_rate"], "ship_out": m["ship_out"],
            "supplies": m["supplies"], "ask_to_sale": m["ask_to_sale"], "markets": mk_rows, "waiting": len(pending)}
    return out, alerts, info
