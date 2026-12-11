"""Where listings come from: eBay (Browse API): Buy It Now listings and ending-soon auctions."""
import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

UA = "python:watch-flipper:v1.0 (personal deal finder)"
EBAY_WATCH_CATEGORY_ALL = "260324"  # Watches, Parts & Accessories (boxes live here)
EBAY_WATCH_CATEGORY = "31387"  # Wristwatches


class SourceError(Exception):
    pass


def _request(url, headers=None, data=None, method=None, timeout=25):
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        if "<" in body[:20]:  # an HTML error page, not useful to show
            body = "blocked" if e.code in (403, 429) else "error page"
        raise SourceError(f"HTTP {e.code} from {urllib.parse.urlparse(url).netloc}: {body}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise SourceError(f"network error reaching {urllib.parse.urlparse(url).netloc}: {e}") from None


def _iso_to_epoch(s):
    if not s:
        return None
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


# ---------------------------------------------------------------- matching

def _norm(text):
    return re.sub(r"\s+", " ", (text or "").lower())


def term_matches(term, text):
    """A term matches when every word in it appears in the text. Reference numbers also match with
    spaces/dashes/dots removed ("SPB-143", "SPB 143J1" and "L37814" all count)."""
    squashed = None
    for w in term.lower().split():
        if w in text:
            continue
        if not any(ch.isdigit() for ch in w):
            return False
        if squashed is None:
            squashed = re.sub(r"[^a-z0-9]", "", text)
        if re.sub(r"[^a-z0-9]", "", w) not in squashed:
            return False
    return True


def is_model(text, m):
    """Title matches one of the model's match terms and none of its 'not' terms (other variants)."""
    t = _norm(text)
    return any(term_matches(term, t) for term in m["match"]) and not any(term_matches(n, t) for n in m.get("not", []))


def match_model(text, models):
    for m in models:
        if is_model(text, m):
            return m
    return None


def excluded(text, words):
    t = _norm(text)
    return any(re.search(r"(?<![a-z])" + re.escape(w.lower()) + r"(?![a-z])", t) for w in words)


FULL_SET_RE = re.compile(r"full set|box\s*(?:&|and|\+|/)\s*papers|\bb\s*&\s*p\b|\bbnp\b|box,? papers|warranty card", re.I)
NO_PAPERS_RE = re.compile(r"no papers|watch only|no box|without (?:box|papers)", re.I)


def full_set(text):
    if NO_PAPERS_RE.search(text or ""):
        return False
    if FULL_SET_RE.search(text or ""):
        return True
    return None  # unknown


# ---------------------------------------------------------------- eBay

def ebay_token(app_id, cert_id):
    auth = base64.b64encode(f"{app_id}:{cert_id}".encode()).decode()
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "scope": "https://api.ebay.com/oauth/api_scope",
    }).encode()
    d = _request("https://api.ebay.com/identity/v1/oauth2/token",
                 {"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"},
                 body, "POST")
    return d["access_token"]


def _parse_summaries(d, keep_parts=False):
    out = []
    for it in d.get("itemSummaries", []):
        price = it.get("price") or {}
        if price.get("currency") != "USD":
            continue
        cond = it.get("condition") or ""
        if "parts" in cond.lower() and not keep_parts:
            continue
        ship = 0.0
        for so in it.get("shippingOptions") or []:
            c = (so.get("shippingCost") or {}).get("value")
            if c is not None:
                ship = float(c)
                break
        item_id = it.get("legacyItemId") or it.get("itemId")
        seller = it.get("seller") or {}
        out.append({
            "country": (it.get("itemLocation") or {}).get("country", ""),
            "id": f"ebay:{item_id}",
            "source": "ebay",
            "title": it.get("title", ""),
            "text": it.get("title", "") + " " + (it.get("shortDescription") or ""),
            "price": round(float(price["value"]) + ship, 2),
            "url": it.get("itemWebUrl", ""),
            "image": (it.get("image") or {}).get("imageUrl", ""),
            "seller": seller.get("username", ""),
            "seller_score": seller.get("feedbackScore"),
            "condition": cond,
            "posted": _iso_to_epoch(it.get("itemCreationDate")),
            "auction": "AUCTION" in (it.get("buyingOptions") or []) and "FIXED_PRICE" not in (it.get("buyingOptions") or []),
        })
    return out


def ebay_search_by_image(token, image_b64, limit=50, category=EBAY_WATCH_CATEGORY):
    """eBay's visual search: listings that look like the photo (any price, Buy It Now or auction)."""
    q = urllib.parse.urlencode({**({"category_ids": category} if category else {}), "limit": str(limit),
                                "filter": "priceCurrency:USD,itemLocationCountry:US"})
    d = _request(f"https://api.ebay.com/buy/browse/v1/item_summary/search_by_image?{q}",
                 {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US", "Content-Type": "application/json"},
                 json.dumps({"image": image_b64}).encode(), "POST")
    return _parse_summaries(d)


def ebay_search(token, model, limit=50, international=True):
    flt = ",".join([
        "buyingOptions:{FIXED_PRICE}",
        f"price:[{int(model.get('min_price', 500))}..]",
        "priceCurrency:USD",
        "deliveryCountry:US" if international else "itemLocationCountry:US",
    ])
    q = urllib.parse.urlencode({
        "q": model["query"], "category_ids": EBAY_WATCH_CATEGORY, "filter": flt,
        "sort": "newlyListed", "limit": str(limit),
    })
    d = _request(f"https://api.ebay.com/buy/browse/v1/item_summary/search?{q}",
                 {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
    return _parse_summaries(d)


def ebay_search_any(token, query, min_price, max_price, limit=200, category=None):
    """Newest Buy It Now listings in any category (or one), sold from the US (gold & silver scrap, jewelry, coins)."""
    q = urllib.parse.urlencode({**({"category_ids": category} if category else {}),
        "q": query,
        "filter": f"buyingOptions:{{FIXED_PRICE}},price:[{int(min_price)}..{int(max_price)}],priceCurrency:USD,"
                  "itemLocationCountry:US",
        "sort": "newlyListed", "limit": str(limit),
    })
    d = _request(f"https://api.ebay.com/buy/browse/v1/item_summary/search?{q}",
                 {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
    return _parse_summaries(d)


def _strip_html(html):
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html or "")
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
            .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))
    return re.sub(r"\s+", " ", text).strip()


def ebay_item_details(token, lead_id):
    """Item specifics, description and condition note for one listing."""
    raw = lead_id.split(":", 1)[1]
    if "|" in raw:
        url = f"https://api.ebay.com/buy/browse/v1/item/{urllib.parse.quote(raw)}?fieldgroups=PRODUCT"
    else:
        url = (f"https://api.ebay.com/buy/browse/v1/item/get_item_by_legacy_id?legacy_item_id={urllib.parse.quote(raw)}"
               "&fieldgroups=PRODUCT")  # PRODUCT adds eBay's catalog entry (stock photo) when the seller picked one
    hdr = {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"}
    try:
        d = _request(url, hdr)
    except SourceError as e:
        if "HTTP 400" not in str(e):
            raise
        d = _request(re.sub(r"[?&]fieldgroups=PRODUCT", "", url), hdr)  # in case eBay rejects the field group
    aspects = {a.get("name", ""): a.get("value", "") for a in d.get("localizedAspects") or []}
    return {
        "aspects": aspects,
        "description": _strip_html(d.get("description") or d.get("shortDescription") or "")[:6000],
        "condition_note": d.get("conditionDescription") or "",
        "images": [u for u in [(d.get("image") or {}).get("imageUrl")]
                   + [(i or {}).get("imageUrl") for i in d.get("additionalImages") or []] if u][:8],
        # eBay's catalog entry for the exact model (when the seller picked one): its stock photo is the maker's
        "catalog": {"title": (d.get("product") or {}).get("title") or "",
                    "image": ((d.get("product") or {}).get("image") or {}).get("imageUrl") or ""},
    }


def fx_jpy_usd():
    """US dollars per yen (European Central Bank rate via frankfurter.dev; free, no key)."""
    d = _request("https://api.frankfurter.dev/v1/latest?base=JPY&symbols=USD", {})
    return float(d["rates"]["USD"])


BOX_SKIP = re.compile(r"winder|storage|display|travel|roll|organi[sz]er|jewel|for \d+ watch|slots?|case for \d|replica|"
                      r"generic|universal|gift box set|watch and box|with watch", re.I)


def ebay_box_search(token, brand, limit=50):
    """Original watch boxes for a brand sold on their own (to turn a 'naked' watch into a boxed one)."""
    q = urllib.parse.urlencode({
        "q": f"{brand} watch box", "category_ids": EBAY_WATCH_CATEGORY_ALL,
        "filter": "buyingOptions:{FIXED_PRICE},price:[8..400],priceCurrency:USD,deliveryCountry:US",
        "sort": "price", "limit": str(limit),
    })
    d = _request(f"https://api.ebay.com/buy/browse/v1/item_summary/search?{q}",
                 {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
    out = []
    for it in _parse_summaries(d):
        t = it["title"].lower()
        if brand.lower() in t and "box" in t and not BOX_SKIP.search(t):
            out.append(it)
    return out


def ebay_auctions(token, keywords, ends_before_epoch, max_bid, limit=200, category=EBAY_WATCH_CATEGORY):
    """Auctions ending before the given time, with the current bid at or under max_bid.
    Several model keywords go in one search using eBay's OR syntax: (a,b,c)."""
    end_iso = datetime.fromtimestamp(ends_before_epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    flt = ",".join([
        "buyingOptions:{AUCTION}",
        f"itemEndDate:[..{end_iso}]",
        f"price:[..{int(max_bid)}]",
        "priceCurrency:USD",
        "itemLocationCountry:US",  # auctions: US only (import charges on top of a bid are hard to judge)
    ])
    q = urllib.parse.urlencode({
        "q": "(" + ",".join(keywords) + ")", **({"category_ids": category} if category else {}), "filter": flt,
        "sort": "endingSoonest", "limit": str(limit),
    })
    d = _request(f"https://api.ebay.com/buy/browse/v1/item_summary/search?{q}",
                 {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
    out = []
    for it in d.get("itemSummaries", []):
        bid = it.get("currentBidPrice") or it.get("price") or {}
        if bid.get("currency") != "USD" or "parts" in (it.get("condition") or "").lower():
            continue
        ship = 0.0
        for so in it.get("shippingOptions") or []:
            c = (so.get("shippingCost") or {}).get("value")
            if c is not None:
                ship = float(c)
                break
        item_id = it.get("legacyItemId") or it.get("itemId")
        seller = it.get("seller") or {}
        out.append({
            "country": (it.get("itemLocation") or {}).get("country", ""),
            "id": f"ebay-auction:{item_id}",
            "source": "ebay",
            "auction": True,
            "title": it.get("title", ""),
            "text": it.get("title", "") + " " + (it.get("shortDescription") or ""),
            "price": round(float(bid["value"]) + ship, 2),
            "shipping": ship,
            "bids": it.get("bidCount", 0),
            "ends": _iso_to_epoch(it.get("itemEndDate")),
            "url": it.get("itemWebUrl", ""),
            "image": (it.get("image") or {}).get("imageUrl", ""),
            "seller": seller.get("username", ""),
            "seller_score": seller.get("feedbackScore"),
            "condition": it.get("condition") or "",
            "posted": _iso_to_epoch(it.get("itemCreationDate")),
        })
    return out


# ---------- shared by the cards and metals passes ----------
DAY = 86400

GENERIC_WORDS = {"bracelet", "necklace", "pendant", "ring", "love", "bag", "medium", "small", "jumbo", "classic", "box",
                 "booster", "elite", "trainer", "bundle", "vmax", "silver", "gold", "half", "dollar", "cent", "shoulder",
                 "sealed", "pokemon", "card", "coin", "eagle", "liberty", "type", "american", "vintage", "pm", "mm"}


def auction_words(items):
    """One plain search word per tracked item (the most telling word of its search), for OR-batched auction searches."""
    out = []
    for it in items:
        w = next((w for w in re.findall(r"[a-z]{4,}", it[1].lower()) if w not in GENERIC_WORDS), None)
        if w:
            out.append(w)
    return list(dict.fromkeys(out))


def deal_floor(price, normal, s):
    """Smallest profit worth a lead. Up to small_deal_max ($100): small_deal_profit ($15). Above it the bar grows with
    the price (mid_deal_margin, 15%) until it reaches the category's normal minimum, so there's no cliff at $101."""
    small = s.get("small_deal_profit", 15)
    if price <= s.get("small_deal_max", 100):
        return min(normal, small)
    return min(normal, max(small, price * s.get("mid_deal_margin", 0.15)))


def auction_upkeep(leads, now):
    """Drop ended auctions; keep each one's max bid in step with its latest price."""
    for lid, l in list(leads.items()):
        if not l.get("auction"):
            continue
        if (l.get("ends") or 0) <= now:
            del leads[lid]
            continue
        l["suspicious"] = False  # a low bid early on is normal, not a sign of a fake
        l["max_bid"] = max(0, round(l.get("max_pay", 0) - (l.get("shipping") or 0)))


def auction_pass(tok, st, words, per_scan, ends_before, max_bid, category, calls, today, errors, what, size=6):
    """Auctions ending soon for a few batches of words (size per search, rotating)."""
    batches = [words[k:k + size] for k in range(0, len(words), size)]
    if not batches or not per_scan:
        return []
    i, out = st.get("auc_next", 0) % len(batches), []
    for b in range(min(per_scan, len(batches))):
        try:
            out += ebay_auctions(tok, batches[(i + b) % len(batches)], ends_before, max_bid, category=category)
        except SourceError as e:
            errors.append(f"eBay {what} auctions: {e}")
        calls[today] = calls.get(today, 0) + 1
    st["auc_next"] = (i + per_scan) % len(batches)
    return out


def as_auction(lead, it):
    """Turn a priced lead into an auction lead: the profit is at the current bid; bid up to max_bid (shipping is extra)."""
    ship = it.get("shipping", 0) or 0
    lead.update({"auction": True, "ends": it.get("ends"), "bids": it.get("bids", 0), "shipping": ship,
                 "max_bid": max(0, round(lead.get("max_pay", 0) - ship)), "suspicious": False})
    return lead


def merge_auctions(found, leads, new, now, price_it):
    """Add / refresh auction leads. price_it(listing) -> lead or None (no longer pays at the current bid)."""
    for it in found:
        if not it.get("ends") or it["ends"] <= now:
            continue
        lead = price_it(it)
        if lead:
            as_auction(lead, it)
            old = leads.get(it["id"])
            lead["found"] = old["found"] if old else now
            for k in ("check", "check_note", "cert"):
                if old and k in old:
                    lead[k] = old[k]
            if not old:
                new.append(lead)
            leads[it["id"]] = lead
        elif it["id"] in leads:
            del leads[it["id"]]




def median(v):
    v = sorted(v)
    n = len(v)
    return (v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2) if n else None


def check_listings(tok, leads, n, judge, errors, calls, today, what):
    """Read the full listing of the n most profitable unchecked leads; judge(lead, details) marks them.
    An ended listing is marked "gone"; any other eBay error stops this pass."""
    for l in sorted((l for l in leads.values() if "check" not in l), key=lambda l: -l["profit"])[:n]:
        try:
            judge(l, ebay_item_details(tok, l["id"]))
        except SourceError as e:
            if "404" not in str(e):
                errors.append(f"eBay {what} check: {e}")
                break
            l["check"], l["check_note"] = "gone", "Listing ended"
        finally:
            calls[today] = calls.get(today, 0) + 1


def wrap_up(leads, new, seen, now, max_alerts):
    """Forget old seen ids; (leads for the dashboard, new clean ones worth an alert)."""
    for k in [k for k, v in seen.items() if now - v > 30 * DAY]:
        del seen[k]
    alerts = [l for l in new if not l["suspicious"] and l["id"] in leads and l.get("check") != "warn"][:max_alerts]
    return sorted(leads.values(), key=lambda l: -l["profit"])[:200], alerts
