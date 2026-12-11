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


def identify(titles, keywords, models):
    """-> dict: name, model (config entry or None), confidence 0-1, how."""
    if keywords:
        m = sources.match_model(keywords, models)
        if m:
            return {"name": m["name"], "model": m, "confidence": 1.0, "how": "your keywords match a tracked model"}
    if titles:
        hits = collections.Counter(m["id"] for m in (sources.match_model(t, models) for t in titles) if m)
        if hits:
            mid, n = hits.most_common(1)[0]
            if n >= 3 and n / len(titles) >= 0.3:
                m = next(x for x in models if x["id"] == mid)
                return {"name": m["name"], "model": m, "confidence": round(n / len(titles), 2),
                        "how": f"{n} of {len(titles)} similar eBay listings are this tracked model"}
        low = [t.lower() for t in titles]
        brands = collections.Counter(next((b for b in BRANDS if b in t), None) for t in low)
        brands.pop(None, None)
        if brands:
            brand, nb = brands.most_common(1)[0]
            with_brand = [t for t in low if brand in t]
            refs = collections.Counter(r.lower().strip(".-/") for t in with_brand for r in set(REF_RX.findall(t)) if _ref_like(r))
            words = collections.Counter(w for t in with_brand for w in set(re.findall(r"[a-z][a-z\-]{2,}", t.replace(brand, " ")))
                                        if w not in STOP)
            parts = [brand.title()]
            top_words = [w for w, c in words.most_common(3) if c >= max(2, 0.3 * len(with_brand))][:2]
            parts += [w.title() for w in top_words]
            ref = next((r for r, c in refs.most_common(3) if c >= max(2, 0.25 * len(with_brand))), None)
            if ref:
                parts.append(ref.upper())
            name = " ".join(parts)
            return {"name": name, "model": None, "confidence": round(nb / len(titles), 2),
                    "how": f"{nb} of {len(titles)} similar eBay listings are {brand.title()}"
                           + (f"; the most common reference is {ref.upper()}" if ref else "")}
    if keywords:
        return {"name": keywords, "model": None, "confidence": 0.0, "how": "searching your keywords as typed"}
    return {"name": None, "model": None, "confidence": 0.0, "how": "couldn't tell from the photo; try adding keywords"}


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
        out.append({"title": it["title"][:140], "price": round(price), "url": it["url"], "image": it.get("image", ""),
                    "condition": it.get("condition", ""), "ships_from": it.get("country") if abroad else None, "profit": round(profit) if profit is not None else None,
                    "max_buy": round(min(max_buy, s["budget"])) if max_buy is not None else None,
                    "deal": bool(sale) and profit >= s["min_profit"] and price <= s["budget"] and not too_cheap,
                    "too_cheap": too_cheap})
    out.sort(key=lambda x: (not x["deal"], -(x["profit"] if x["profit"] is not None else -1e9)))
    return out


def run_coin(req, s, tok):
    """Lookup tab, coin mode: photo and/or 'year type grade' -> what it is, each grade's price, listings that pay."""
    keywords = re.sub(r"\s+", " ", (req.get("keywords") or "")).strip()[:120]
    images = [i for i in (req.get("images") or []) if i][:4]
    similar, seen = [], set()
    for img in images:
        base64.b64decode(img, validate=True)
        for x in sources.ebay_search_by_image(tok, img, 40, category=coins.EBAY_COIN_CATEGORY):
            if x["id"] not in seen:
                seen.add(x["id"])
                similar.append(x)
    result = coins.lookup(tok, keywords, [x["title"] for x in similar], s)
    result.update({"keywords": keywords, "photos": len(images),
                   "similar": [{"title": x["title"][:120], "price": round(x["price"]), "url": x["url"], "image": x["image"]}
                               for x in similar[:8]]})
    return result


def run(req, data_dir, cfg, s, tok):
    if req.get("kind") == "coin":
        return run_coin(req, s, tok)
    models = cfg["models"]
    exclude = cfg.get("exclude", [])
    keywords = re.sub(r"\s+", " ", (req.get("keywords") or "")).strip()[:120]
    images = [i for i in (req.get("images") or [req.get("image")]) if i][:4]
    similar, seen = [], set()
    for img in images:  # one visual search per photo; listings found by several photos count once
        base64.b64decode(img, validate=True)  # reject anything that isn't an image payload
        for x in sources.ebay_search_by_image(tok, img, 40):
            if x["id"] not in seen and not sources.excluded(x["title"], exclude):
                seen.add(x["id"])
                similar.append(x)
    ident = identify([x["title"] for x in similar], keywords, models)
    m = ident["model"]
    query = (m["query"] if m else (keywords or ident["name"])) or ""
    result = {"keywords": keywords, "photos": len(images), "identified": {k: v for k, v in ident.items() if k != "model"},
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
    images = [i for i in (req.get("images") or []) if i][:LOT_MAX]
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
