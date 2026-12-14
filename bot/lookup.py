"""Lookup: identify a watch from a photo and/or keywords, then find eBay listings with profit.

Run by .github/workflows/lookup.yml when the dashboard's Lookup tab sends a request.
Reads  <data>/lookup/req-<id>.json   {"keywords": str, "images": [base64 jpeg, ...] (up to 4), "t": epoch}
Writes lookup/<id>.json to the data branch (GitHub contents API), or to <data>/lookup/ when testing locally.
"""
import argparse
import base64
import collections
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

import yaml

import anylookup
import coins
import scan
import sources
from vault import Vault

BRANDS = ["grand seiko", "seiko", "omega", "rolex", "tudor", "tag heuer", "tissot", "hamilton", "longines", "oris", "sinn",
          "nomos", "junghans", "doxa", "christopher ward", "mido", "citizen", "casio", "g-shock", "orient", "bulova",
          "breitling", "cartier", "iwc", "panerai", "zenith", "certina", "rado", "glycine", "squale", "baltic", "timex",
          "swatch", "movado", "raymond weil", "frederique constant", "ball", "victorinox", "luminox", "marathon",
          "steinhart", "islander", "monta", "farer", "laco", "stowa", "damasko", "bell & ross", "breguet", "blancpain",
          "jaeger-lecoultre", "audemars piguet", "patek philippe", "vacheron constantin", "a. lange", "heuer", "eterna",
          "zodiac", "fortis", "alpina", "maurice lacroix", "edox", "u-boat", "invicta", "fossil", "shinola"]
STOP = set("""men's mens women's womens ladies watch watches wristwatch automatic auto quartz date day steel stainless
black blue white green silver grey gray gold dial bracelet strap rubber leather new used pre-owned preowned authentic
genuine original box papers with and the of for on in a mm swiss made japan vintage excellent condition rare full set
mint wrist diver divers dive chronograph chrono rose ss pvd two tone""".split())
REF_RX = re.compile(r"\b[a-z]{0,5}\d[a-z0-9.\-/]{3,}\b", re.I)
ID_RX = re.compile(r"^[0-9a-z-]{6,40}$")


def _ref_like(tok):
    t = tok.lower().strip(".-/")
    if re.fullmatch(r"\d{1,4}(mm|m|ft|s|atm|bar|jewels?)?", t) or re.fullmatch(r"(19|20)\d\ds?", t):
        return False
    return len(re.sub(r"[^a-z0-9]", "", t)) >= 5


BRANDS += ["gucci", "michael kors", "guess", "coach", "kate spade", "anne klein", "emporio armani", "armani", "hugo boss",
           "diesel", "nixon", "skagen", "mvmt", "esq", "caravelle", "wittnauer", "waltham", "elgin", "benrus", "croton",
           "stauer", "ingersoll", "swiss army", "tommy hilfiger", "lacoste", "versace", "burberry", "chanel", "dior", "fendi",
           "ferragamo", "ebel", "concord", "baume & mercier", "gruen", "lucien piccard", "michele", "vivienne westwood",
           "marc jacobs", "dkny", "nine west", "timex", "geneva", "relic", "akribos", "stuhrling", "citizen", "seiko",
           "lorus", "pulsar", "accutron", "hublot", "chopard", "piaget", "ulysse nardin", "girard perregaux", "bvlgari",
           "bulgari", "montblanc", "tissot", "tudor", "rado", "glashutte", "bremont", "christopher ward", "g-shock", "casio"]
BRANDS = sorted(dict.fromkeys(BRANDS), key=lambda b: -len(b))  # longest first: "grand seiko" before "seiko"
BRAND_RX = {b: re.compile(r"(?<![a-z])" + re.escape(b) + r"(?![a-z])") for b in BRANDS}
STOP |= {"men", "women", "woman", "man", "lady", "unisex", "watch", "analog", "wristwatch", "tested", "working", "battery",
         "needs", "great", "nice", "running", "brand", "style", "tone", "two", "s"}


def brand_in(text):
    low = (text or "").lower().replace("’", "'")
    return next((b for b in BRANDS if BRAND_RX[b].search(low)), None)


def _name_from(brand, with_brand, keywords=""):
    """Brand + the model words and reference most of its look-alikes share ('Gucci 9000L')."""
    refs = collections.Counter(r.lower().strip(".-/") for t in with_brand for r in set(REF_RX.findall(t)) if _ref_like(r))
    words = collections.Counter(w for t in with_brand for w in set(re.findall(r"[a-z][a-z\-]{2,}", t.replace(brand, " ")))
                                if w not in STOP)
    parts = [keywords] if keywords else [brand.title()]
    have = (keywords or brand).lower()
    parts += [w.title() for w, c in words.most_common(4) if c >= max(2, 0.3 * len(with_brand)) and w not in have][:2]
    ref = next((r for r, c in refs.most_common(3) if c >= max(2, 0.25 * len(with_brand)) and r not in have), None)
    if ref:
        parts.append(ref.upper())
    return " ".join(parts), ref


def identify(titles, keywords, models, ocr=""):
    """-> dict: name, model (config entry or None), confidence 0-1, how.
    What you typed wins, then a brand printed on the dial, then what most look-alike listings agree on.
    When the look-alikes don't agree, it says so instead of guessing."""
    if keywords:
        m = sources.match_model(keywords, models)
        if m:
            return {"name": m["name"], "model": m, "confidence": 1.0, "how": "your keywords match a tracked model"}
    hint = brand_in(keywords) or brand_in(ocr)
    low = [t.lower().replace("’", "'") for t in titles]
    if hint:
        low = [t for t in low if BRAND_RX[hint].search(t)]  # only look-alikes of the brand you typed / the dial shows
    if low:
        hits = collections.Counter(m["id"] for m in (sources.match_model(t, models) for t in low) if m)
        if hits:
            mid, n = hits.most_common(1)[0]
            if n >= 3 and n / len(low) >= 0.3:
                m = next(x for x in models if x["id"] == mid)
                return {"name": m["name"], "model": m, "confidence": round(n / len(low), 2),
                        "how": f"{n} of {len(low)} similar {'%s ' % hint.title() if hint else ''}listings are this tracked model"}
    if hint:
        src = "your keywords" if brand_in(keywords) else "the dial"
        if len(low) >= 2:
            name, ref = _name_from(hint, low, keywords)
            return {"name": name, "model": None, "confidence": 0.8,
                    "how": f"{hint.title()} from {src}; {len(low)} look-alike {hint.title()} listings" + (f", most say {ref.upper()}" if ref else "")}
        return {"name": keywords or hint.title(), "model": None, "confidence": 0.6,
                "how": f"{hint.title()} from {src}" + ("; no look-alike listings of that brand to narrow the model" if titles else "")}
    if keywords:
        return {"name": keywords, "model": None, "confidence": 0.5, "how": "searching your keywords as typed"}
    if titles:
        brands = collections.Counter(brand_in(t) for t in low)
        brands.pop(None, None)
        top = brands.most_common(3)
        if top and top[0][1] >= 3 and top[0][1] / len(low) >= 0.25 and (len(top) == 1 or top[0][1] >= 2 * top[1][1]):
            brand, nb = top[0]
            name, ref = _name_from(brand, [t for t in low if BRAND_RX[brand].search(t)])
            return {"name": name, "model": None, "confidence": round(nb / len(low), 2),
                    "how": f"{nb} of {len(low)} similar eBay listings are {brand.title()}" + (f"; most say {ref.upper()}" if ref else "")}
        maybe = ", ".join(b.title() for b, _ in top) or "no brand stands out"
        return {"name": None, "model": None, "confidence": 0.0, "alts": [b.title() for b, _ in top],
                "how": f"Not sure from the photo (look-alikes are mixed: {maybe}). Type the brand on the dial, or take a sharp close-up of the dial."}
    return {"name": None, "model": None, "confidence": 0.0, "how": "couldn't tell from the photo; type the brand on the dial"}


def price_listings(listings, sale, s):
    out = []
    for it in listings:
        price = it["price"]
        abroad = it.get("country") not in (None, "", "US")
        tax = s["import_rate"] if abroad else s["buy_tax_rate"]
        fixed = s["import_fixed"] if abroad else 0
        profit = scan.net_after_resale(sale, s) - price * (1 + tax) - fixed if sale else None
        max_buy = (scan.net_after_resale(sale, s) - s["min_profit"] - fixed) / (1 + tax) if sale else None
        too_cheap = bool(sale) and price < sale * s["too_good_floor"]
        out.append({"id": it["id"], "title": it["title"][:140], "price": round(price), "url": it["url"], "image": it.get("image", ""),
                    "condition": it.get("condition", ""), "ships_from": it.get("country") if abroad else None, "profit": round(profit) if profit is not None else None,
                    "max_buy": round(min(max_buy, s["budget"])) if max_buy is not None else None,
                    "deal": bool(sale) and profit >= s["min_profit"] and price <= s["budget"] and not too_cheap,
                    "too_cheap": too_cheap})
    out.sort(key=lambda x: (not x["deal"], -(x["profit"] if x["profit"] is not None else -1e9)))
    return out


def _similar(tok, images, category, exclude=()):
    """Look-alike listings for each photo (eBay's visual search); one listing found by several photos counts once."""
    out, seen = [], set()
    for img in images:
        for x in sources.ebay_search_by_image(tok, img, 40, category=category):
            if x["id"] not in seen and not sources.excluded(x["title"], exclude):
                seen.add(x["id"])
                out.append(x)
    return out


def _strip(similar):
    return [{"title": x["title"][:120], "price": round(x["price"]), "url": x["url"], "image": x["image"]} for x in similar[:8]]


# what selling on eBay costs, per kind: (fee share, shipping by sale price), and the profit a flip should leave
SELL_COST = {"coin": (0.1325, [(300, 6), (2000, 15), (None, 40)]), "card": (0.1325, [(100, 5), (None, 15)]),
             "luxe": (0.15, [(300, 10), (None, 30)]), "watch": (0.15, [(300, 10), (None, 30)]),
             "other": (0.1325, [(50, 8), (200, 14), (None, 25)])}
MIN_PROFIT = {"coin": 30, "card": 40, "luxe": 150, "watch": 100, "other": 40}


def pay_up_to(sale, kind, s):
    """Most to pay (before sales tax) so reselling at `sale` on eBay still leaves the profit bar: the in-store number."""
    rate, ship = SELL_COST.get(kind, SELL_COST["other"])
    net = sale - sale * (1 + s["resale_tax_rate"]) * rate - 0.40 - next(c for top, c in ship if top is None or sale < top)
    buy = net / (1 + s["buy_tax_rate"])
    for _ in range(6):  # the bar depends on the price paid: settle it
        buy = (net - sources.deal_floor(buy, MIN_PROFIT.get(kind, 40), s)) / (1 + s["buy_tax_rate"])
    return max(0, round(buy))


KIND_NAME = {"watch": "Watch", "coin": "Coin", "card": "Trading card", "luxe": "Bag / jewelry", "other": "Item"}


def run(req, data_dir, cfg, s, tok):
    """One lookup, any category: read the photo's words, work out what it is, name it, price it, track it."""
    keywords = re.sub(r"\s+", " ", (req.get("keywords") or "")).strip()[:120]
    images = [i for i in (req.get("images") or [req.get("image")]) if i][:4]
    for img in images:
        base64.b64decode(img, validate=True)  # reject anything that isn't an image payload
    ocr = anylookup.ocr_text(images)
    small = [anylookup.shrink_for_ebay(i) for i in images]
    kind, detected = req.get("kind") or "auto", None
    any_similar = []
    if kind not in anylookup.ALL_KINDS:
        if small and not keywords:
            any_similar = _similar(tok, small[:1], None)
        kind, score = anylookup.detect(" ".join([keywords, ocr]), [x["title"] for x in any_similar])
        detected = KIND_NAME[kind] + ("" if not any(score.values()) else
                                      f" (from {'your keywords and ' if keywords else ''}{'the words in your photo and ' if ocr else ''}what it looks like)")
    if kind == "watch":
        r = run_watch({**req, "images": small, "keywords": keywords}, data_dir, cfg, s, tok, ocr)
    elif kind == "coin":
        similar = _similar(tok, small, coins.EBAY_COIN_CATEGORY)
        r = coins.lookup(tok, keywords, [x["title"] for x in similar], s, ocr=ocr)
        r["similar"] = _strip(similar)
    else:
        similar = _similar(tok, small, anylookup.CARD_CATEGORY) if kind == "card" else (any_similar or _similar(tok, small, None))
        name, how, alts = anylookup.best_name(keywords, ocr, [x["title"] for x in similar])
        if not name:
            r = {"kind": kind, "identified": {"name": None, "how": how}, "listings": [], "market": None, "query": ""}
        else:
            r = {"card": anylookup.lookup_card, "luxe": anylookup.lookup_luxe}.get(kind, anylookup.lookup_other)(tok, name, how, alts, s)
        r["similar"] = _strip(similar)
    titles = [x["title"] for x in (r.get("similar") or [])] + [x["title"] for x in r.get("listings") or []]
    r.update({"kind": kind, "keywords": keywords, "photos": len(images), "photo_text": anylookup.photo_words(ocr, titles),
              "detected": detected})
    if (r.get("market") or {}).get("sale"):
        r["pay_up_to"] = pay_up_to(r["market"]["sale"], kind, s)
    name = (r.get("identified") or {}).get("name")
    if name:
        r.update(anylookup.item_facts(tok, r))
        r["about"] = anylookup.wiki(r.get("catalog_title") or name)
    r["track"] = anylookup.track_entry(r)
    return r


def run_watch(req, data_dir, cfg, s, tok, ocr=""):
    models = cfg["models"]
    exclude = cfg.get("exclude", [])
    keywords = re.sub(r"\s+", " ", (req.get("keywords") or "")).strip()[:120]
    images = [i for i in (req.get("images") or [req.get("image")]) if i][:4]
    similar = _similar(tok, images, sources.EBAY_WATCH_CATEGORY, exclude)
    by_text = sources.match_model(ocr, models) if ocr and not keywords else None
    ident = ({"name": by_text["name"], "model": by_text, "confidence": 1.0, "how": "the words in your photo match a tracked model"}
             if by_text else identify([x["title"] for x in similar], keywords, models, ocr))
    m = ident["model"]
    query = (m["query"] if m else (keywords or ident["name"])) or ""
    result = {"keywords": keywords, "photos": len(images),
              "identified": {k: v for k, v in ident.items() if k != "model"},
              "model_id": m["id"] if m else None, "query": query,
              "similar": [{"title": x["title"][:120], "price": round(x["price"]), "url": x["url"], "image": x["image"]}
                          for x in similar[:8]]}
    if m:
        for k in ("series", "oem", "retail", "retail_note", "factory_img", "factory_page", "tells", "movement", "refs"):
            result[k] = m.get(k)
    if not query:
        result["listings"], result["market"] = [], None
        return result

    search_model = m or {"query": query, "min_price": 75}
    found = [x for x in sources.ebay_search(tok, search_model, 100) if not sources.excluded(x["title"], exclude)]
    if m:
        found = [x for x in found if sources.is_model(x["title"], m)]

    # market: the bot's own numbers for a tracked model, otherwise asking prices in this search
    market = None
    if m:
        leads = Vault(data_dir, os.environ.get("PASSPHRASE", "")).load("leads.enc", {})
        row = next((r for r in leads.get("models", []) if r["id"] == m["id"]), None)
        if row and row.get("factory_img") and not result.get("factory_img"):
            result["factory_img"], result["factory_src"] = row["factory_img"], row.get("factory_src")
        if row and row.get("market") and not row.get("need"):
            market = {"sale": row["market"], "basis": "tracked model: " + ("probable sales" if str(row.get("basis", "")).startswith("sales")
                                                                               else "asking prices x " + str(s["ask_to_sale"])),
                      "n": row.get("sold_n") if str(row.get("basis", "")).startswith("sales") else row.get("n")}
    if not market and len(found) >= 5:
        landed = [((x["price"] * (1 + s["import_rate"]) + s["import_fixed"]) / (1 + s["buy_tax_rate"])
                   if x.get("country") not in (None, "", "US") else x["price"]) for x in found]
        kept = scan._trimmed(landed)
        market = {"sale": round(scan.quantile(kept, 0.5) * s["ask_to_sale"]),
                  "basis": f"{int(s['ask_to_sale'] * 100)}% of the median asking price in this search", "n": len(kept)}
    result["market"] = market
    result["listings"] = price_listings(found, market["sale"] if market else None, s)[:30]
    return result


LOT_MAX = 10
LOT_KEEP = 0.70  # most to pay for a lot: 70% of what the watches net after eBay fees (room for profit + duds)
LOT_LUX = 1500   # pricier watches in a Facebook lot are often fakes: listed, but left out of the lot price


def run_lot(req, data_dir, cfg, s, tok):
    """A Facebook lot, one photo per watch: eBay's visual search on each photo -> what it is, what it sells for."""
    models, exclude = cfg["models"], cfg.get("exclude", [])
    rows = {r["id"]: r for r in Vault(data_dir, os.environ.get("PASSPHRASE", "")).load("leads.enc", {}).get("models", [])}
    images = [anylookup.shrink_for_ebay(i) for i in (req.get("images") or []) if i][:LOT_MAX]
    items = []
    for n, img in enumerate(images, 1):
        base64.b64decode(img, validate=True)
        similar = [x for x in sources.ebay_search_by_image(tok, img, 40) if not sources.excluded(x["title"], exclude)]
        ident = identify([x["title"] for x in similar], "", models)
        m, sale, basis = ident["model"], None, ""
        row = rows.get(m["id"]) if m else None
        if row and row.get("market") and not row.get("need"):
            sale, basis = row["market"], "tracked model"
        else:  # asking prices of the look-alikes that share the name we settled on (rough)
            name = (ident.get("name") or "").lower()
            words = [w for w in re.findall(r"[a-z0-9]{3,}", name)][:2]
            same = [x["price"] for x in similar if words and all(w in x["title"].lower() for w in words)]
            if len(same) >= 4:
                sale = round(scan.quantile(scan._trimmed(same), 0.5) * s["ask_to_sale"])
                basis = f"rough: {len(same)} look-alike listings"
        net = round(scan.net_after_resale(sale, s)) if sale else None
        items.append({"n": n, "name": ident.get("name"), "how": ident.get("how"), "confidence": ident.get("confidence"),
                      "model_id": m["id"] if m else None, "vintage": bool(m and m.get("vintage")),
                      "sale": sale, "net": net, "basis": basis,
                      "match": [{"title": x["title"][:100], "price": round(x["price"]), "url": x["url"], "image": x["image"]}
                                for x in similar[:3]]})
    priced = [i for i in items if i["net"] and i["sale"] <= LOT_LUX]
    total = sum(i["net"] for i in priced)
    return {"mode": "lot", "photos": len(images), "items": items, "lot_net": total,
            "lot_max": round(total * LOT_KEEP / 5) * 5 if priced else None, "lot_keep": LOT_KEEP,
            "unpriced": sum(1 for i in items if not i["net"]), "lux": sum(1 for i in items if i["net"] and i["sale"] > LOT_LUX)}


def gh_api(method, path, body=None):
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/contents/{path}"
    req = urllib.request.Request(url + ("?ref=data" if method == "GET" else ""), method=method,
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}",
                                          "Accept": "application/vnd.github+json", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


def publish(rid, result, local_dir):
    text = json.dumps(result, ensure_ascii=False)
    if not os.environ.get("GH_TOKEN"):  # local test
        with open(os.path.join(local_dir, "lookup", f"{rid}.json"), "w", encoding="utf-8") as f:
            f.write(text)
        return
    for attempt in range(5):  # the scan loop also writes this branch; retry if it moved under us
        try:
            gh_api("PUT", f"lookup/{rid}.json", {"message": f"lookup {rid}", "branch": "data",
                                                  "content": base64.b64encode(text.encode()).decode()})
            break
        except urllib.error.HTTPError as e:
            if e.code not in (409, 422) or attempt == 4:
                raise
            time.sleep(2 + attempt * 2)
    try:  # remove the uploaded photo now that it's processed
        cur = gh_api("GET", f"lookup/req-{rid}.json")
        gh_api("DELETE", f"lookup/req-{rid}.json", {"message": f"lookup {rid} done", "branch": "data", "sha": cur["sha"]})
    except urllib.error.HTTPError:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--config", default="config.yml")
    a = ap.parse_args()
    if not ID_RX.match(a.id):
        sys.exit("bad lookup id")
    with open(a.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    s = {**scan.DEFAULTS, **(cfg.get("settings") or {})}
    result = {"id": a.id, "done": int(time.time())}
    try:
        with open(os.path.join(a.data, "lookup", f"req-{a.id}.json"), encoding="utf-8") as f:
            req = json.load(f)
        tok = sources.ebay_token(os.environ["EBAY_APP_ID"], os.environ["EBAY_CERT_ID"])
        result.update(run_lot(req, a.data, cfg, s, tok) if req.get("mode") == "lot" else run(req, a.data, cfg, s, tok))
    except FileNotFoundError:
        result["error"] = "The photo didn't reach GitHub. Try again."
    except sources.SourceError as e:
        result["error"] = f"eBay: {e}"
    except Exception as e:  # always answer the dashboard, even on a bug
        result["error"] = f"Lookup failed: {type(e).__name__}: {str(e)[:200]}"
    publish(a.id, result, a.data)
    print(json.dumps({k: v for k, v in result.items() if k not in ("listings", "similar")}, ensure_ascii=False)[:800])


if __name__ == "__main__":
    main()
