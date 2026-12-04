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


VERSION = 2
NOT_AUTO = re.compile(r"\bquartz\b|\bbattery\b|\bsolar\b|eco[\s-]?drive", re.I)
NOT_QUARTZ = re.compile(r"\bautomatic\b|\bautomatik\b|self[\s-]?winding|\bmechanical\b|hand[\s-]?wound|kinetic|spring drive", re.I)
REF_FIELDS = ("reference number", "model number", "mpn", "model")


def _alnum(x):
    return re.sub(r"[^a-z0-9]", "", str(x).lower())


def _term_rx(term):
    return re.compile(r"(?<![a-z0-9])" + re.escape(term.lower()).replace(r"\ ", r"[\s.\-/]*") + r"(?![a-z0-9])", re.I)


def cross_check(model, title, aspects, body):
    """Compare what the listing says against what this model should be.
    Returns (problems, warnings, ref_ok): problems contradict the model outright."""
    problems, warnings = [], []
    if not model:
        return problems, warnings, None
    movement = (model.get("movement") or "").lower()
    head = " ".join([title or ""] + [f"{k}: {v}" for k, v in aspects.items()])

    # 1. Movement: the eBay "Movement" field and the title against the model's movement
    listed_mv = (aspects.get("movement") or "").lower()
    wrong_mv = NOT_AUTO if movement in ("automatic", "manual") else NOT_QUARTZ if movement == "quartz" else None
    if wrong_mv:
        if listed_mv and wrong_mv.search(listed_mv):
            problems.append(f"eBay Movement field says \"{aspects['movement']}\", but this model is {movement}")
        elif wrong_mv.search(title or ""):
            problems.append(f"Title mentions \"{wrong_mv.search(title).group(0)}\", but this model is {movement}")

    # 2. Terms that only fit a different variant, from config (wrong:)
    for term in model.get("wrong") or []:
        rx = _term_rx(term)
        a_term = _alnum(term)
        ref_like = len(a_term) >= 5 and any(ch.isdigit() for ch in a_term)
        if rx.search(head) or (ref_like and a_term in _alnum(head)):
            problems.append(f"Listing says \"{term}\", which doesn't fit an original {model['name']}")
        else:
            m = rx.search(body)
            if m:
                a, b = max(0, m.start() - 50), min(len(body), m.end() + 50)
                warnings.append(f"Description mentions \"{term}\" (doesn't fit an original): …{body[a:b].strip()}…")

    # 3. Reference number: every ref the seller entered must fit the model
    ref_ok = None
    refs = [_alnum(r) for r in model.get("refs") or []]
    if refs:
        for f in REF_FIELDS:
            v = aspects.get(f)
            if not v or not re.search(r"\d", str(v)):
                continue  # "Prospex", "PRX" etc. aren't references
            if any(r in _alnum(v) for r in refs):
                ref_ok = True if ref_ok is None else ref_ok
            elif f != "model":
                ref_ok = False
                problems.append(f"eBay {f.title()} field is \"{v}\", but {model['name']} should be {' / '.join(model['refs'])}")
        title_refs = re.findall(r"\b[a-z]{0,4}\d[\w.\-/]{2,}\b", (title or "").lower())
        if ref_ok is None and any(any(r in _alnum(t) for r in refs) for t in title_refs):
            ref_ok = True
    # drop 'Listing says "x"' lines already covered by a more specific line (Movement / Reference fields)
    specific = [p.lower() for p in problems if not p.startswith("Listing says")]
    problems = [p for p in problems if not p.startswith("Listing says")
                or not any(p.split('"')[1].lower() in sp for sp in specific)]
    return problems, warnings, ref_ok


def check(title, details, model=None):
    """details: {"aspects": {...}, "description": str, "condition_note": str} from eBay (may be empty).
    model: the config entry, for the cross-check (movement, refs, wrong)."""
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

    problems, warnings, ref_ok = cross_check(model, title, aspects, cleaned) if details else ([], [], None)

    if not details:
        verdict = "unknown"
    elif problems:
        verdict = "mismatch"
    elif seller_modified == "yes" or customized == "yes" or flags:
        verdict = "modified"
    elif weak or warnings:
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
        "v": VERSION,
        "verdict": verdict,
        "problems": problems,
        "warnings": warnings,
        "ref_ok": ref_ok,
        "movement": aspects.get("movement"),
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
    s = {"mismatch": "OEM: DOESN'T MATCH THIS MODEL - " + ((c.get("problems") or [""])[0])[:80],
         "modified": "OEM: aftermarket/modified mentioned - check", "check": "OEM: replaced parts or other version mentioned - ask",
         "original": "OEM: no aftermarket mentions", "unknown": "OEM: not checked yet",
         "gone": "Listing ended"}[c["verdict"]]
    if c.get("limited"):
        s += " | limited edition"
    return s
