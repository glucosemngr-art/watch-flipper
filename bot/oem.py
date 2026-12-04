"""Reads a listing's details for signs of aftermarket or non-original parts, and limited editions.

This is a text check of what the seller wrote. It can't see the photos, so a clean result
means "the seller didn't mention anything", not "guaranteed original".
"""
import re

# Seller statements that the watch is original. Removed before searching so that
# "no aftermarket parts" doesn't count as a mention of aftermarket parts.
ORIGINAL_CLAIMS = re.compile(
    r"\b(?:no|zero|without|never had(?: any)?|free of|not)\s+(?:any\s+)?"
    r"(?:after[\s-]?market|mods?|modifications?|non[\s-]?original|replacement)(?:\s+(?:parts?|pieces?))?"
    r"|\b(?:not|never|un)[\s-]?(?:been\s+)?modified\b|\bunmodified\b"
    r"|\b(?:all|100\s*%|fully|completely|entirely)\s+(?:original|oem|factory|genuine|stock)\b"
    r"|\boriginal\s+(?:and|&)\s+(?:un)?(?:touched|unpolished)\b",
    re.I)

# Strong signs a part isn't original.
MODIFIED = re.compile(
    r"after[\s-]?market|non[\s-]?original|not\s+original|non[\s-]?oem|not\s+oem|\bgeneric\b|\bcustom(?:ized)?\b"
    r"|\bmodd?ed\b|\bmod\b|\bmods\b|\bmodified\b|\bupgraded?\b|\bfranken|\bredial(?:ed)?\b|refinished\s+dial"
    r"|re-?painted\s+dial|homage\s+(?:dial|hands|bezel)|\bswapped\b",
    re.I)

# Weaker signs: legitimate but worth asking about (parts replaced, maybe with genuine service parts).
CHECK = re.compile(
    r"replace(?:d|ment)\s+(?:dial|hands?|bezel|insert|crystal|crown|movement|case|caseback|stem)"
    r"|service\s+(?:dial|hands)|re-?lum(?:e|ed)|polished|new\s+(?:crystal|bezel|insert|dial|hands)",
    re.I)

STRAP_WORDS = re.compile(r"strap|band|nato|rubber|leather|bracelet|buckle|clasp|deployant", re.I)

LIMITED = re.compile(
    r"limited\s+edition|\bltd\.?\s*ed(?:ition)?\b|\bone\s+of\s+\d+\b|\b1\s+of\s+\d+\b|one[\s-]of[\s-]a[\s-]kind"
    r"|\bunique\s+piece\b|\bpiece\s+unique\b|numbered\s+(?:case\s?back|edition|piece)"
    r"|\b\d{1,4}\s*/\s*\d{2,5}\s*(?:pieces|pcs|made|produced|worldwide|limited)",
    re.I)
LE_SHORT = re.compile(r"\bLE\b")  # "LE" in capitals only: lowercase "le" is usually just a word


def _snippets(text, rx, width=40, limit=4):
    out = []
    for m in rx.finditer(text):
        a, b = max(0, m.start() - width), min(len(text), m.end() + width)
        out.append(("…" if a else "") + text[a:b].strip() + ("…" if b < len(text) else ""))
        if len(out) >= limit:
            break
    return out


def _strap_only(text, m):
    """True when an 'aftermarket' mention is about the strap (common and harmless)."""
    near = text[max(0, m.start() - 30): m.end() + 30]
    return bool(STRAP_WORDS.search(near))


def check(title, details):
    """details: {"aspects": {...}, "description": str, "condition_note": str} from eBay (may be empty)."""
    aspects = {k.lower(): v for k, v in (details.get("aspects") or {}).items()}
    raw = " ".join([title or "", aspects.get("modification description") or "", details.get("condition_note") or "",
                    details.get("description") or ""])
    text = re.sub(r"\s+", " ", raw)
    claims = bool(ORIGINAL_CLAIMS.search(text))
    cleaned = ORIGINAL_CLAIMS.sub(" ", text)

    flags, strap = [], []
    for m in MODIFIED.finditer(cleaned):
        (strap if _strap_only(cleaned, m) else flags).append(m)
    weak = list(CHECK.finditer(cleaned))

    seller_modified = (aspects.get("modified item") or "").strip().lower()
    customized = (aspects.get("customized") or "").strip().lower()

    if not details:
        verdict = "unknown"
    elif seller_modified == "yes" or customized == "yes" or flags:
        verdict = "modified"
    elif weak:
        verdict = "check"
    else:
        verdict = "original"

    quotes = []
    for m in flags[:3]:
        a, b = max(0, m.start() - 40), min(len(cleaned), m.end() + 40)
        quotes.append(cleaned[a:b].strip())
    for m in weak[:2]:
        a, b = max(0, m.start() - 40), min(len(cleaned), m.end() + 40)
        quotes.append(cleaned[a:b].strip())

    lim_aspect = (aspects.get("limited edition") or "").strip()
    lim_text = _snippets(cleaned, LIMITED, 30, 1) or _snippets(title or "", LE_SHORT, 30, 1)
    limited = lim_aspect if lim_aspect and lim_aspect.lower() not in ("no", "n/a", "none") else (lim_text[0] if lim_text else None)

    return {
        "verdict": verdict,
        "quotes": quotes,
        "strap_note": bool(strap),
        "seller_says_original": claims,
        "modified_field": aspects.get("modified item"),
        "mod_description": aspects.get("modification description"),
        "ref": aspects.get("reference number") or aspects.get("model number") or aspects.get("mpn"),
        "listed_model": aspects.get("model"),
        "limited": limited,
        "had_details": bool(details),
    }


def summary(c):
    """One short line for phone alerts."""
    if not c:
        return ""
    s = {"modified": "OEM: aftermarket/modified mentioned - check", "check": "OEM: replaced parts mentioned - ask",
         "original": "OEM: no aftermarket mentions", "unknown": "OEM: not checked yet",
         "gone": "Listing ended"}[c["verdict"]]
    if c.get("limited"):
        s += " | limited edition"
    return s
