"""Where listings come from: eBay (Browse API) and r/Watchexchange (Reddit API)."""
import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

UA = "python:watch-flipper:v1.0 (personal deal finder)"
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
    """A term matches when every word in it appears in the text."""
    return all(w in text for w in term.lower().split())


def match_model(text, models):
    t = _norm(text)
    for m in models:
        if any(term_matches(term, t) for term in m["match"]):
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


def ebay_search(token, model, limit=50):
    flt = ",".join([
        "buyingOptions:{FIXED_PRICE}",
        f"price:[{int(model.get('min_price', 500))}..]",
        "priceCurrency:USD",
        "itemLocationCountry:US",
    ])
    q = urllib.parse.urlencode({
        "q": model["query"], "category_ids": EBAY_WATCH_CATEGORY, "filter": flt,
        "sort": "newlyListed", "limit": str(limit),
    })
    d = _request(f"https://api.ebay.com/buy/browse/v1/item_summary/search?{q}",
                 {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
    out = []
    for it in d.get("itemSummaries", []):
        price = it.get("price") or {}
        if price.get("currency") != "USD":
            continue
        cond = it.get("condition") or ""
        if "parts" in cond.lower():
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
        })
    return out


# ---------------------------------------------------------------- Reddit

def reddit_token(client_id, secret):
    auth = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    body = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode()
    d = _request("https://www.reddit.com/api/v1/access_token",
                 {"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"},
                 body, "POST")
    if "access_token" not in d:
        raise SourceError(f"Reddit refused the keys: {d}")
    return d["access_token"]


def reddit_posts(token=None, sub="Watchexchange", limit=100):
    if token:
        d = _request(f"https://oauth.reddit.com/r/{sub}/new?limit={limit}&raw_json=1",
                     {"Authorization": f"Bearer {token}"})
    else:  # no keys: try the public feed (often blocked from cloud servers)
        d = _request(f"https://www.reddit.com/r/{sub}/new.json?limit={limit}&raw_json=1")
    return [c["data"] for c in d.get("data", {}).get("children", [])]


PRICE_RE = re.compile(
    r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*(k\b)?"
    r"|(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*(?:usd\b|\$)",
    re.I,
)


def parse_prices(text):
    out = []
    for m in PRICE_RE.finditer(text or ""):
        num, k = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            continue
        if k:
            v *= 1000
        out.append(v)
    return out


def reddit_listings(posts, models, exclude_words):
    out = []
    for p in posts:
        title = p.get("title", "")
        if not re.search(r"\[\s*wts", title, re.I):
            continue
        if p.get("link_flair_text") and "sold" in p["link_flair_text"].lower():
            continue
        body = p.get("selftext", "")
        model = match_model(title, models)
        if not model or excluded(title, exclude_words):
            continue
        lo = model.get("min_price", 500)
        hi = model.get("retail", 10000) * 3
        price = next((v for v in parse_prices(title) if lo <= v <= hi), None)
        if price is None:
            price = next((v for v in parse_prices(body) if lo <= v <= hi), None)
        if price is None:
            continue
        out.append({
            "id": f"reddit:{p.get('id')}",
            "source": "reddit",
            "model": model["id"],
            "title": title,
            "text": title + " " + body,
            "price": price,
            "url": "https://www.reddit.com" + p.get("permalink", ""),
            "image": p.get("thumbnail") if str(p.get("thumbnail", "")).startswith("http") else "",
            "seller": p.get("author", ""),
            "posted": int(p.get("created_utc") or 0) or None,
        })
    return out
