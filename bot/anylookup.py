"""Lookup for every category: read the words in the photos, decide what kind of thing it is, name it, price it,
and say what the scanner should start tracking.

  ocr_text(images)            words printed on the item (Tesseract, free; installed by lookup.yml)
  detect(text, titles)        "watch" | "coin" | "card" | "luxe"
  lookup_card / lookup_luxe   name + price by grade/condition + Buy It Now listings that pay (coins: coins.lookup)
  track_entry(result)         what to add to the scanner's lists (scan.py reads it from the saved lookup results)
"""
import base64
import io
import json
import re
import urllib.parse
import urllib.request

import cards
import coins
import luxe
import sources

KINDS = ("watch", "coin", "card", "luxe")  # what auto-detect picks from; "other" = anything else (thrift finds)
ALL_KINDS = KINDS + ("other",)
CARD_CATEGORY = "2536"  # Toys & Hobbies > Collectible Card Games

PATTERNS = {
    "coin": re.compile(r"\bcoins?\b|pcgs|ngc|anacs|\bmint\b|\bdollars?\b|\bcents?\b|\bhalf\b|quarter|\bdimes?\b|nickel|penny|"
                       r"morgan|peace|eagle|bullion|\boz\b|troy|\bmedals?\b|\btokens?\b|numismatic|commemorative|liberty|"
                       r"sovereign|\bpesos?\b|\byen\b|francs?\b|rupee|\bin god we trust\b|e pluribus|\bunum\b|\bms ?[67]\d|\bp[rf] ?[67]\d", re.I),
    "card": re.compile(r"pok[eé]mon|\bpsa\b|\bbgs\b|\bcgc\b|\bsgc\b|\bholo\b|\betb\b|elite trainer|booster|\bvmax\b|\bvstar\b|"
                       r"\bgx\b|\bex\b|\bhp\s?\d|\b\d{1,3}/\d{2,3}\b|trading card|\btcg\b|\bpikachu|charizard|umbreon|"
                       r"yu-?gi-?oh|magic the gathering|\bmtg\b|one piece card|topps|panini|rookie|\bauto\b|refractor|prizm", re.I),
    "luxe": re.compile(r"louis vuitton|\blv\b|chanel|herm[eè]s|gucci|prada|\bdior\b|goyard|fendi|celine|balenciaga|bottega|"
                       r"saint laurent|\bysl\b|coach|michael kors|kate spade|tiffany|cartier|van cleef|bvlgari|bulgari|"
                       r"david yurman|\bhandbag|\bpurse\b|\btote\b|crossbody|shoulder bag|wallet|necklace|bracelet|"
                       r"pendant|\bring\b|earrings?|\b(?:14|18|10)k\b|sterling|\b925\b", re.I),
    "watch": re.compile(r"\bwatch(?:es)?\b|wristwatch|chronograph|\bchrono\b|automatic|quartz|\b\d{2}\s?mm\b|bezel|\bdial\b|"
                        r"water resist|\b\d{2,3}\s?m\b|jewels|seiko|rolex|omega|casio|g-shock|citizen|tissot|hamilton|"
                        r"tag heuer|fossil|bulova|invicta|timex|orient|shinola|longines|breitling|tudor|swatch", re.I),
}


# ---------------------------------------------------------------- photo text

def _image(b64):
    from PIL import Image, ImageOps
    img = Image.open(io.BytesIO(base64.b64decode(b64)))
    return ImageOps.exif_transpose(img).convert("RGB")


def shrink_for_ebay(b64, max_side=800):
    """eBay's photo search wants small photos; the dashboard sends bigger ones so the words can be read."""
    try:
        img = _image(b64)
    except Exception:
        return b64
    if max(img.size) <= max_side:
        return b64
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return base64.b64encode(out.getvalue()).decode()


def ocr_text(images):
    """Words printed on the item: labels, slabs, card names and numbers, dial text, coin legends. '' when unavailable."""
    try:
        import pytesseract
        from PIL import ImageOps
    except ImportError:
        return ""
    words, seen = [], set()
    for b64 in images[:4]:
        try:
            img = _image(b64)
            g = ImageOps.autocontrast(ImageOps.grayscale(img))
            if max(g.size) < 1600:
                k = 1600 / max(g.size)
                g = g.resize((int(g.size[0] * k), int(g.size[1] * k)))
            text = " ".join(pytesseract.image_to_string(x, config="--psm 11", timeout=25)
                            for x in (g, ImageOps.invert(g)))  # light-on-dark text too (slabs, dials, coins)
        except Exception:
            continue
        for tok in re.findall(r"[A-Za-z0-9$][A-Za-z0-9$./&'-]*", text):
            tok = tok.strip(".-'")
            low = tok.lower()
            if low in seen or len(tok) < 2:
                continue
            letters = sum(ch.isalpha() for ch in tok)
            real_word = letters >= 3 and re.search(r"[aeiouy]", low) and not re.search(r"(.)\1\1", low) and letters >= len(tok) * 0.6
            code = re.fullmatch(r"(1[6-9]\d\d|20[0-3]\d)(?:-?[a-z]{1,2})?|\d{1,3}/\d{2,3}|\$?\d+(?:\.\d+)?|[a-z]{1,5}\d[a-z0-9.-]{2,}", low)
            if (real_word and len(tok) <= 20) or code:
                seen.add(low)
                words.append(tok)
    return " ".join(words[:40])


# ---------------------------------------------------------------- what is it

PHOTO_VOCAB = {"liberty", "trust", "america", "united", "states", "dollar", "cent", "cents", "half", "quarter", "dime",
               "fine", "silver", "gold", "proof", "privy", "first", "strike", "release", "releases", "early", "delivery",
               "ngc", "pcgs", "anacs", "cacg", "cac", "psa", "bgs", "cgc", "beckett", "pokemon", "tiffany", "rolex", "omega",
               "seiko", "casio", "automatic", "swiss", "made", "japan", "sterling", "925", "14k", "18k", "10k"}


def photo_words(ocr, titles=()):
    """The words from the photo worth showing: years, grades, known words, words that also appear in look-alike
    listings. Drops the gibberish OCR reads off textures and holograms."""
    import coins
    low = (ocr or "").lower()
    out = [g for rx, g in coins.GRADER_PHRASES if rx.search(low)]
    seen_titles = set(re.findall(r"[a-z0-9]+", " ".join(titles).lower()))
    for tok in (ocr or "").split():
        l = tok.lower().strip(".,")
        if l in ("numismatic", "guaranty", "corporation", "company", "professional", "coin", "grading", "service"):
            continue
        keep = (re.fullmatch(r"(1[6-9]\d\d|20[0-3]\d)(-?[a-z]{1,2})?", l) or re.fullmatch(r"(ms|pr|pf|sp|au|xf|vf)-?\d{1,2}", l)
                or (l.isdigit() and 60 <= int(l) <= 70 and out)  # a grade number on a slab
                or l in PHOTO_VOCAB or l in coins.TYPE_WORDS or (len(l) >= 4 and l in seen_titles)
                or re.fullmatch(r"[a-z]{1,5}\d[a-z0-9.-]{2,}", l) and l in seen_titles)  # a model / card number also in listings
        if keep and tok not in out:
            out.append(tok)
    return " ".join(out)


def detect(text, titles):
    """Kind of item from your keywords + the photo's words (strong) and the look-alike listings' titles."""
    score = {k: 3 * len(p.findall(text or "")) for k, p in PATTERNS.items()}
    for t in titles:
        hits = {k: bool(p.search(t)) for k, p in PATTERNS.items()}
        for k, h in hits.items():
            score[k] += h
    if re.search(r"\b(1[789]\d\d|20[0-3]\d)[\s-]*(?:cc|[pdsow])?\b", text or "") and not score["watch"] and not score["card"]:
        score["coin"] += 2
    kind = max(KINDS, key=lambda k: (score[k], -KINDS.index(k)))
    return (kind if score[kind] >= 3 else "other"), score  # weak hints: price it as a general item


# ---------------------------------------------------------------- naming

def best_name(keywords, ocr, titles):
    """(name, how, other names). Your keywords win; then a phrase the look-alikes share, preferring the photo's words."""
    if keywords:
        return keywords, "searching your keywords as typed", []
    boost = {w.lower() for w in ocr.split()}
    picked = []
    if titles:
        name, n, alts = coins.name_from_titles(titles, boost=boost)
        if name:
            return name, f"{n} of {len(titles)} look-alike listings on eBay share this name" + (
                " and it matches words in your photo" if any(w.lower() in boost for w in name.split()) else ""), alts
    if ocr:
        return " ".join(ocr.split()[:6]), "the words printed in your photo", []
    return None, "couldn't tell from the photo; add a few words", picked


def _filter_words(name):
    """Up to 3 words a listing must have to be this item. Set / model numbers count ('151', '404', '501')."""
    filler = coins.FILLER | {"pokemon", "pokémon", "card", "cards", "bag", "handbag", "jewelry", "watch", "sealed",
                             "factory", "console", "generation", "gen", "bowl"}
    low = name.lower().replace("'", "")
    return [w for w in re.findall(r"[a-z0-9/-]{3,}", low) if w not in filler and not re.fullmatch(r"\d{1,2}|(19|20)\d\d", w)][:3]


def _has_all(title, words):
    t = title.lower().replace("'", "")
    return all(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", t) for w in words)


# not the item itself: parts, accessories, empties, sets and lots (unless you searched for one)
NOT_ITEM_RX = re.compile(r"\b(?:case only|cover|cable|replacement|protector|shell|skin|manual|box only|"
                         r"empty|parts|repair|lid only|insert|tips|sticker|decal|adapter|flash|film|only|set of|sets?|"
                         r"lot|bundle of|pieces|\d+\s*pc|pair of|stand only|bag only|dust bag only|reproduction|replica|"
                         r"earbuds?|ear buds?|left|right|single|replac\w*|print ad|ad|advert\w*|brochure|catalog|poster|"
                         r"magazine|untested|as[\s-]is|read description)\b", re.I)


def not_the_item(title, name):
    """True for listings that only mention the item (a case for it, a set that includes it, a part of it)."""
    asked = set(re.findall(r"[a-z]+", name.lower()))
    if any(w in asked for w in re.findall(r"\b(?:no|without|missing)\s+(?:the\s+)?([a-z]+)", title.lower())):
        return True  # "case with NO AIRPODS"
    for m in NOT_ITEM_RX.finditer(title):
        if not set(re.findall(r"[a-z]+", m.group(0).lower())) & asked:
            return True
    first = next(iter(re.findall(r"[a-z0-9]{3,}", name.lower())), "")
    if first and re.search(r"\b(?:for|fits|compatible with)\s+(?:the\s+|a\s+|an\s+)?" + re.escape(first), title, re.I):
        return True  # "Link Cable for Nintendo...", "Flash Bar for Polaroid..."
    if (re.search(r"\bcharging case\b", title, re.I) and not re.search(r"\b(?:with|w/|and|\+)\s[^,;]{0,25}charging case", title, re.I)
            and "case" not in asked):
        return True  # "MagSafe Charging Case - Works Great": the case alone
    return bool(re.search(r"\b\d{3}(?:\s*[-,/]\s*|\s+)\d{3}\b", title)) and not re.search(r"\d{3}(?:\s*[-,/]\s*|\s+)\d{3}", name)


# ---------------------------------------------------------------- cards & luxury pricing

def _grouped_lookup(tok, name, how, alts, s, kind):
    """Search eBay for `name`, group like the scanner does, price each group and every listing."""
    words = _filter_words(name)
    found = [x for x in sources.ebay_search_any(tok, name, 3, 200000) if not x.get("auction")]
    rows = []
    if kind == "card":
        c = {**cards.DEFAULTS, **(s.get("cards") or {})}
        sealed = bool(re.search("|".join(cards.SEALED_KINDS), name, re.I))
        kinds = [k for k in cards.SEALED_KINDS if re.search(k, name, re.I)]
        for it in found:
            t = it["title"].lower()
            if words and not _has_all(it["title"], words):
                continue
            if sealed and (not all(re.search(k, t) for k in kinds)
                           or any(re.search(k, t) for k in cards.SEALED_KINDS if k not in kinds)
                           or re.search(r"\bcase\b|empty|\bhalf\b|\blot\b|art set|code card", t)):
                continue  # a booster box, not a Build & Battle box or a pack; no cases of 6, no empties
            g = cards.group_of(it["title"], "sealed" if sealed else "slab")
            if not g and not sealed and not cards.GRADE_RX.search(it["title"]) and not re.search(
                    r"prox|custom|orica|fake|reprint|\blot\b|bundle of|you pick|random|mystery", t):
                g = "Ungraded"
            if g:
                rows.append((it, g))

        def cost(sale, g):
            ship = c["ship_sealed"] if g in ("sealed", "Pokemon Center") else c["ship_slab"] if g != "Ungraded" else 5
            return sale * (1 + s["resale_tax_rate"]) * c["fee_rate"] + 0.40 + ship
        min_profit, what = c["min_profit"], "card"
    elif kind == "other":  # anything: grouped New / Used, eBay's usual ~13.25% fee, shipping by price
        c = {"ask_to_sale": 0.85}
        for it in found:
            t, cond = it["title"].lower(), (it.get("condition") or "").lower()
            if words and not _has_all(it["title"], words):
                continue
            if re.search(r"parts|not working|broken", t + " " + cond) or not_the_item(it["title"], name):
                continue
            rows.append((it, "New" if cond.startswith("new") and "other" not in cond else "Used"))

        def cost(sale, g):
            return sale * (1 + s["resale_tax_rate"]) * 0.1325 + 0.40 + (8 if sale < 50 else 14 if sale < 200 else 25)
        min_profit, what = 40, "item"
    else:
        c = {**luxe.DEFAULTS, **(s.get("luxe") or {})}
        bag = bool(re.search(r"bag|purse|tote|crossbody|clutch|satchel|backpack|wallet|pochette|speedy|neverfull", name, re.I))
        for it in found:
            if words and not _has_all(it["title"], words) or not_the_item(it["title"], name):
                continue
            g = luxe.group_of(it)
            if g:
                rows.append((it, g))

        def cost(sale, g):
            ship = c["ship"]["bag" if bag else "jewelry"] if sale > 300 else 10
            return luxe.fee(sale * (1 + s["resale_tax_rate"]), c["fee_tiers"]) + ship
        min_profit, what = c["min_profit"], "bag" if bag else "jewelry"

    cc = {"min_samples": 3}
    mk = coins.build_market(rows, cc, min_samples=3)
    grades = sorted(({"group": g, "n": v["n"], "market": round(coins.resale(v, {"ask_to_sale": c["ask_to_sale"]}))}
                     for g, v in mk.items()), key=lambda r: -r["n"])
    listings = []
    for it, g in rows:
        gm = mk.get(g)
        if not gm:
            listings.append({"id": it["id"], "title": it["title"][:140], "price": round(it["price"]), "url": it["url"], "image": it.get("image", ""),
                             "condition": g, "profit": None, "max_buy": None, "deal": False, "too_cheap": False, "ships_from": None})
            continue
        sale = coins.resale(gm, {"ask_to_sale": c["ask_to_sale"]})
        net = sale - cost(sale, g)
        bar = coins.floor(it["price"], min_profit, s)
        profit = net - it["price"] * (1 + s["buy_tax_rate"])
        too_cheap = it["price"] < sale * 0.4
        listings.append({"id": it["id"], "title": it["title"][:140], "price": round(it["price"]), "url": it["url"], "image": it.get("image", ""),
                         "condition": g, "profit": round(profit), "max_buy": round(max(0, (net - bar) / (1 + s["buy_tax_rate"]))),
                         "deal": profit >= bar and not too_cheap, "too_cheap": too_cheap, "ships_from": None})
    listings.sort(key=lambda x: (not x["deal"], -(x["profit"] if x["profit"] is not None else -1e9)))
    main = grades[0]["group"] if grades else None
    market = ({"sale": grades[0]["market"], "basis": f"{main}: {int(c['ask_to_sale'] * 100)}% of the median ask, capped at the 3rd-cheapest",
               "n": grades[0]["n"]} if main else None)
    return {"kind": kind, "type": what, "identified": {"name": name, "how": how, "alts": alts}, "query": name, "market": market,
            "grades": grades[:8], "listings": listings[:30], "min_profit": min_profit}


def lookup_card(tok, name, how, alts, s):
    return _grouped_lookup(tok, name, how, alts, s, "card")


def lookup_luxe(tok, name, how, alts, s):
    return _grouped_lookup(tok, name, how, alts, s, "luxe")


def lookup_other(tok, name, how, alts, s):
    return _grouped_lookup(tok, name, how, alts, s, "other")


# ---------------------------------------------------------------- what it is: facts from the internet

SKIP_SPECS = re.compile(r"bundle|modified|prop 65|non-domestic|unit (?:type|quantity)|^upc$|^ean$|^isbn$|^mpn$|return|"
                        r"california|warning|handmade|personali[sz]e|signed|^theme$|^features?$|^department$|"
                        r"^seller|^country/region of manufacture$", re.I)


def item_facts(tok, result):
    """Item specifics of the listing closest to the market price (eBay's own fields: year, composition, size,
    movement...), plus eBay's catalog name for it when the seller picked one."""
    ls = [x for x in result.get("listings") or [] if x.get("id") and not x.get("too_cheap")]
    if not ls:
        return {}
    sale = (result.get("market") or {}).get("sale")
    pick = min(ls, key=lambda x: abs(x["price"] - sale)) if sale else ls[0]
    try:
        d = sources.ebay_item_details(tok, pick["id"])
    except sources.SourceError:
        return {}
    specs = [[k, v] for k, v in (d.get("aspects") or {}).items()
             if k and v and len(str(v)) <= 60 and not SKIP_SPECS.search(k)][:10]
    cat = d.get("catalog") or {}
    return {"specs": specs, "catalog_title": cat.get("title") or "", "catalog_image": cat.get("image") or ""}


def wiki(name):
    """A short Wikipedia summary of what the item is, when Wikipedia has a page that clearly matches."""
    words = [w for w in re.findall(r"[a-z]{3,}", name.lower()) if w not in coins.FILLER]
    if not words:
        return None
    hdr = {"User-Agent": "LowBuy/1.0 (item lookup)", "Accept": "application/json"}
    try:
        q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": name, "srlimit": 3, "format": "json"})
        with urllib.request.urlopen(urllib.request.Request(f"https://en.wikipedia.org/w/api.php?{q}", headers=hdr), timeout=10) as r:
            hits = json.load(r).get("query", {}).get("search", [])
        for h in hits:
            title = h["title"]
            tw = set(re.findall(r"[a-z]{3,}", title.lower()))
            if len(tw & set(words)) < min(2, len(tw)) or re.search(r"\(disambiguation\)|^list of", title, re.I):
                continue
            url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_"))
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=10) as r:
                s = json.load(r)
            text = (s.get("extract") or "").strip()
            if s.get("type") == "disambiguation" or len(text) < 40:
                continue
            sentences = re.split(r"(?<=[.!?])\s+", text)
            return {"title": s.get("title") or title, "summary": " ".join(sentences[:3])[:600],
                    "url": (s.get("content_urls") or {}).get("mobile", {}).get("page") or f"https://en.wikipedia.org/wiki/{title}"}
    except Exception:
        return None
    return None


# ---------------------------------------------------------------- start tracking what you looked up

def _words_regex(name, kind):
    """Words a listing title must contain to be this item (regex terms, as the scanner's item lists use)."""
    low = name.lower()
    terms = []
    y = re.search(r"\b(1[6-9]\d\d|20[0-3]\d)(?:[\s-]*(cc|[pdsow]))?\b", low)
    if y and kind == "coin":
        terms.append(y.group(1) + (r"[\s-]*" + y.group(2) if y.group(2) and y.group(2) != "p" else r"(?![\s-]*(?:cc|[dsow])\b)"))
    num = re.search(r"\b\d{1,3}/\d{2,3}\b", low)
    if num:
        terms.append(re.escape(num.group(0)))
    for w in _filter_words(re.sub(r"\b(1[6-9]\d\d|20[0-3]\d)(?:[\s-]*(?:cc|[pdsow]))?\b|\b\d{1,3}/\d{2,3}\b", " ", low)):
        if len(terms) >= 3:
            break
        terms.append(re.escape(w))
    return terms


def track_entry(result):
    """What the scanner should add for this lookup, or None (already tracked, unnamed, or a failed lookup)."""
    if result.get("error") or result.get("mode") == "lot":
        return None
    kind = result.get("kind") or "watch"
    ident = result.get("identified") or {}
    name = (ident.get("name") or "").strip()
    if not name or len(name) < 4 or result.get("model_id"):
        return None
    query = re.sub(r"\s+", " ", result.get("query") or name).strip()
    market = (result.get("market") or {}).get("sale")
    if kind == "watch":
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
        ref = next((r for r in re.findall(r"\b[a-z]{0,5}\d[a-z0-9.\-/]{3,}\b", name.lower())
                    if not re.fullmatch(r"\d{1,4}(mm|m)?|(19|20)\d\d", r)), None)
        words = [w for w in re.findall(r"[a-z0-9-]{3,}", name.lower()) if w not in coins.FILLER][:4]
        if not ref and len(words) < 2:
            return None  # "Seiko" alone would match every Seiko
        return {"kind": "watch", "name": name, "model": {
            "id": "lk-" + slug, "name": name, "query": query, "match": [ref] if ref else [" ".join(words)],
            "min_price": max(30, int(market * 0.35)) if market else 50, "kw": "lk" + (ref or words[0]).replace("-", "")[:12],
            "series": "Added from Lookup", "oem": "", "tells": [], "retail_note": "added from Lookup"}}
    terms = _words_regex(name, kind)
    if len(terms) < 2:
        return None
    if kind == "coin":
        raw = bool(result.get("grades")) and result["grades"][0]["group"] == "Ungraded"
        return {"kind": "coin", "name": name, "item": [name, query, terms] + (["raw"] if raw else [])}
    if kind == "card":
        sealed = bool(re.search("|".join(cards.SEALED_KINDS), name, re.I))
        return {"kind": "card", "name": name, "item": [name, query, terms, "sealed" if sealed else "slab"]}
    if kind == "luxe":
        typ = "bag" if result.get("type") == "bag" else "jewelry"
        return {"kind": "luxe", "name": name, "item": [name, query, terms, typ, max(20, int(market * 0.35)) if market else 30]}
    return None
