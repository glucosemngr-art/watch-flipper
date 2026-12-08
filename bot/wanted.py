"""Wanted: items someone is hunting for. Each request is searched on eBay in any category; a listing under its
top price that names every keyword becomes a lead and an alert.

Requests are saved from the dashboard (Lookup tab) into the encrypted notes as "want:<id>" entries:
    {"want": {"q": "arcteryx beta ar jacket", "max": 400, "who": "Mike", "must": "size L", "img": "data:image/jpeg..."},
     "paused": false, "del": false, "u": <ms>}
"""
import re

import sources

DAY = 86400
DEFAULTS = {"enabled": True, "searches_per_scan": 4, "keep_days": 14, "max_alerts": 5, "min_share_of_max": 0.15}
# a listing for the box, the manual, a fake or a part is not the item
JUNK_RX = re.compile(r"\bbox only\b|\bempty box\b|\bmanual only\b|\bfor parts\b|\bnot working\b|\breplica\b|\bfake\b|"
                     r"\bcustom\b|\binspired\b|\bstyle\b|\blook\s*alike\b|\bcase only\b|\bcover only\b|\bsticker\b|\bposter\b", re.I)
STOP = {"the", "a", "an", "and", "or", "of", "for", "with", "in", "on", "new", "used"}


def requests(notes):
    """Active requests: [(id, want)] from the notes."""
    out = []
    for nid, n in (notes or {}).items():
        w = n.get("want") if nid.startswith("want:") else None
        if w and w.get("q") and not n.get("del") and not n.get("paused"):
            out.append((nid, w))
    return out


def words(q):
    return [w for w in re.findall(r"[a-z0-9][a-z0-9'&.-]*", (q or "").lower()) if w not in STOP]


def matches(title, q):
    t = re.sub(r"[^a-z0-9]", "", title.lower())
    return all(re.sub(r"[^a-z0-9]", "", w) in t for w in words(q)) and not JUNK_RX.search(title)


def scan(state, s, now, tok, calls, today, errors, notes):
    """-> (leads for the dashboard, new leads to alert on, info per request)."""
    c = {**DEFAULTS, **(s.get("wanted") or {})}
    st = state.setdefault("wanted", {})
    leads, seen, last = st.setdefault("leads", {}), st.setdefault("seen", {}), st.setdefault("searched", {})
    reqs = dict(requests(notes))
    new = []
    if c["enabled"] and tok and reqs:
        for rid in sorted(reqs, key=lambda r: last.get(r, 0))[: c["searches_per_scan"]]:
            w = reqs[rid]
            top = float(w.get("max") or 0) or 100000
            calls[today] = calls.get(today, 0) + 1
            try:
                found = sources.ebay_search_any(tok, w["q"], max(1, top * c["min_share_of_max"]), top, 100)
            except sources.SourceError as e:
                errors.append(f"eBay wanted ({w['q'][:30]}): {e}")
                continue
            last[rid] = now
            for it in found:
                key = f"{rid}|{it['id']}"
                if key in seen or it.get("auction") or not matches(it["title"], w["q"]):
                    continue
                seen[key] = now
                lead = {"id": f"{it['id']}~{rid[5:]}", "kind": "wanted", "want": rid, "q": w["q"], "who": w.get("who", ""),
                        "must": w.get("must", ""), "max": round(top) if w.get("max") else None, "title": it["title"],
                        "url": it["url"], "image": it.get("image", ""), "price": round(it["price"], 2),
                        "seller": it.get("seller", ""), "seller_score": it.get("seller_score"),
                        "condition": it.get("condition", ""), "found": now,
                        "profit": round(top - it["price"]) if w.get("max") else 0, "suspicious": False}
                leads[lead["id"]] = lead
                new.append(lead)
    # drop leads for requests that were deleted or found long ago; forget old "seen"
    for lid, l in list(leads.items()):
        if l["want"] not in reqs and not (notes.get(l["want"]) or {}).get("paused") or now - l["found"] > c["keep_days"] * DAY:
            del leads[lid]
    for k in [k for k, v in seen.items() if now - v > 60 * DAY]:
        del seen[k]
    for r in [r for r in last if r not in reqs]:
        del last[r]
    info = {rid: {"searched": last.get(rid), "found": sum(1 for l in leads.values() if l["want"] == rid)} for rid in reqs}
    alerts = [l for l in new if l["id"] in leads][: c["max_alerts"]]
    return sorted(leads.values(), key=lambda l: -l["found"]), alerts, info
