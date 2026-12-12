"""Lookup accuracy test: items with known answers, run through the real Lookup (live eBay), scored.

Each case: what you'd type (and optionally the words a photo would show), the right name words, the right grade,
and a rough price range a person who knows the market would expect. Scores:
  name   every expected word is in the name Lookup came up with
  kind   auto-detect picked the right category
  grade  the grade asked for is the one priced (coins / cards)
  price  "Sells for" lands inside the expected range (wide on purpose; a miss means look at it by hand)
  clean  share of the listings it priced from that really are the item (all name words in the title)
Writes accuracy/report.json on the data branch (or prints it locally).

  python bot/accuracy.py            # needs EBAY_APP_ID / EBAY_CERT_ID (GitHub secrets on the runner)
"""
import base64
import json
import os
import sys
import time
import urllib.error

import yaml

sys.path.insert(0, os.path.dirname(__file__))
import anylookup  # noqa: E402
import lookup  # noqa: E402
import scan  # noqa: E402
import sources  # noqa: E402

# (typed words, photo words, expected kind, words the name must have, grade, low, high)
CASES = [
    # coins
    ("1986 american silver eagle ms69", "", "coin", ["1986", "eagle"], "MS69", 40, 160),
    ("1881-s morgan dollar pcgs ms65", "", "coin", ["1881", "morgan"], "PCGS MS65", 150, 500),
    ("2009 ms69", "2009 EAGLE 69 NUMISMATIC GUARANTY CORPORATION", "coin", ["2009", "eagle"], "MS69", 40, 160),
    ("", "PROFESSIONAL COIN GRADING SERVICE 1885-O $1 MS64 MORGAN", "coin", ["1885", "morgan"], "MS64", 70, 250),
    ("1964 kennedy half dollar", "", "coin", ["1964", "kennedy"], None, 8, 45),
    ("2021 type 2 silver eagle ngc ms70", "", "coin", ["2021", "eagle"], "NGC MS70", 50, 220),
    ("1921 peace dollar", "", "coin", ["1921", "peace"], None, 30, 160),
    ("2023 gold eagle 1/10 oz", "", "coin", ["2023", "gold", "eagle"], None, 200, 700),
    # cards
    ("charizard base set unlimited 4/102 psa 9", "", "card", ["charizard"], None, 400, 5000),
    ("umbreon vmax 215/203 alt art psa 10", "", "card", ["umbreon", "215"], None, 900, 4000),
    ("pokemon 151 booster bundle sealed", "", "card", ["151", "booster", "bundle"], None, 25, 160),
    ("evolving skies booster box sealed", "", "card", ["evolving", "skies", "box"], None, 500, 3000),
    # bags & jewelry
    ("louis vuitton neverfull mm monogram", "", "luxe", ["neverfull"], None, 800, 2300),
    ("tiffany return to tiffany heart tag necklace sterling", "", "luxe", ["tiffany", "heart"], None, 90, 350),
    ("coach tabby shoulder bag 26", "", "luxe", ["coach", "tabby"], None, 120, 450),
    ("cartier love bracelet 18k yellow gold", "", "luxe", ["cartier", "love"], None, 3500, 9500),
    # watches
    ("seiko skx007", "", "watch", ["skx007"], None, 180, 600),
    ("casio ga-2100", "", "watch", ["ga-2100"], None, 45, 140),
    ("omega seamaster 300m 2254.50", "", "watch", ["seamaster"], None, 1700, 3800),
    ("rolex submariner 16610", "", "watch", ["16610"], None, 6500, 13500),
    # anything else (thrift)
    ("pyrex butterprint 404 bowl", "", "other", ["pyrex", "butterprint"], None, 18, 90),
    ("nintendo game boy color console", "", "other", ["game", "boy", "color"], None, 35, 130),
    ("apple airpods pro 2nd generation", "", "other", ["airpods", "pro"], None, 60, 200),
    ("kitchenaid artisan stand mixer 5 quart", "", "other", ["kitchenaid", "mixer"], None, 110, 380),
    ("levis 501 vintage made in usa jeans", "", "other", ["501"], None, 25, 160),
    ("vintage polaroid sx-70 camera", "", "other", ["polaroid", "sx-70"], None, 60, 300),
]


def score(case, r, secs):
    typed, photo, kind, words, grade, lo, hi = case
    ident = r.get("identified") or {}
    name = " ".join(x for x in (ident.get("name"), r.get("catalog_title"), r.get("model_name")) if x).lower()
    sale = (r.get("market") or {}).get("sale")
    main = [x for x in r.get("listings") or [] if not grade or x.get("condition") == r.get("grade")]
    clean = (sum(all(w in x["title"].lower() for w in words) for x in main) / len(main)) if main else None
    out = {
        "typed": typed, "photo": photo, "kind": r.get("kind"), "name": ident.get("name") or r.get("model_name"),
        "grade": r.get("grade"), "sells_for": sale, "pay_up_to": r.get("pay_up_to"), "basis": (r.get("market") or {}).get("basis"),
        "expected": f"{lo}-{hi}", "listings": len(r.get("listings") or []), "secs": round(secs, 1), "error": r.get("error"),
        "ok_kind": r.get("kind") == kind,
        "ok_name": all(w in name for w in words),
        "ok_grade": (r.get("grade") == grade) if grade else None,
        "ok_price": (lo <= sale <= hi) if sale else False,
        "clean": round(clean, 2) if clean is not None else None,
        "sample": [[x["title"][:80], x["price"], x.get("condition")] for x in main[:4]],
    }
    checks = [out["ok_kind"], out["ok_name"], out["ok_price"]] + ([out["ok_grade"]] if grade else [])
    out["pass"] = all(checks) and (clean is None or clean >= 0.7)
    return out


def main():
    with open("config.yml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    s = {**scan.DEFAULTS, **(cfg.get("settings") or {})}
    tok = sources.ebay_token(os.environ["EBAY_APP_ID"], os.environ["EBAY_CERT_ID"])
    rows = []
    real_ocr = anylookup.ocr_text
    for case in CASES:
        typed, photo = case[0], case[1]
        anylookup.ocr_text = lambda images, _p=photo: _p  # the words a photo of it would show
        t0 = time.time()
        try:
            r = lookup.run({"keywords": typed, "kind": "auto", "images": []}, "datadir", cfg, s, tok)
        except Exception as e:
            r = {"error": f"{type(e).__name__}: {e}"}
        rows.append(score(case, r, time.time() - t0))
        print(("PASS " if rows[-1]["pass"] else "MISS ") + json.dumps({k: rows[-1][k] for k in
              ("typed", "kind", "name", "grade", "sells_for", "expected", "clean", "error")}, ensure_ascii=False))
    anylookup.ocr_text = real_ocr
    passed = sum(r["pass"] for r in rows)
    report = {"t": int(time.time()), "passed": passed, "total": len(rows), "cases": rows}
    text = json.dumps(report, ensure_ascii=False, indent=1)
    print(f"{passed}/{len(rows)} passed")
    if not os.environ.get("GH_TOKEN"):
        print(text)
        return
    body = {"message": "accuracy report", "branch": "data", "content": base64.b64encode(text.encode()).decode()}
    for attempt in range(5):
        try:
            try:
                body["sha"] = lookup.gh_api("GET", "accuracy/report.json")["sha"]
            except urllib.error.HTTPError:
                body.pop("sha", None)
            lookup.gh_api("PUT", "accuracy/report.json", body)
            break
        except urllib.error.HTTPError as e:
            if e.code not in (409, 422) or attempt == 4:
                raise
            time.sleep(3 + attempt * 3)


if __name__ == "__main__":
    main()
