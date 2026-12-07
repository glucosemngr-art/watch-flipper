"""Photo check: Claude looks at the listing photos and compares each part to the factory spec.

Runs only when the ANTHROPIC_API_KEY secret is set. Roughly 5-8 cents per listing on Claude Opus 5.5
(up to 8 photos), capped per day by settings.photo_checks_per_day.
"""
import json
import os

MODEL = "claude-opus-5-5"
PARTS = ["dial", "hands", "bezel", "case", "caseback", "crown", "crystal", "bracelet_or_strap", "movement"]

SCHEMA = {
    "type": "object",
    "properties": {
        "overall": {"type": "string", "enum": ["looks_original", "suspect", "not_original", "cant_tell"]},
        "summary": {"type": "string"},
        "parts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "part": {"type": "string", "enum": PARTS},
                    "status": {"type": "string", "enum": ["matches", "suspect", "wrong", "not_visible"]},
                    "note": {"type": "string"},
                },
                "required": ["part", "status", "note"],
                "additionalProperties": False,
            },
        },
        "ask_seller": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["overall", "summary", "parts", "ask_seller"],
    "additionalProperties": False,
}

SYSTEM = (
    "You check used-watch listing photos for a buyer who flips watches. Compare what you can see in the photos "
    "against the factory specification you are given, part by part, and point out anything that looks like it is "
    "from a different version of the watch, aftermarket, or a different model's part (for example a quartz version "
    "with a part from the automatic version, a swapped bezel insert, sapphire crystal on a watch that came with "
    "mineral, an aftermarket dial or hands, a bracelet that the model never came with, or a caseback from another "
    "reference). Only judge what the photos actually show: if a part isn't visible or the photo is too small, say "
    "not_visible rather than guessing. Use 'wrong' only when you can see a clear mismatch with the spec, and "
    "'suspect' when something looks off but you aren't sure. Keep each note to one short sentence in plain words. "
    "ask_seller lists up to 3 specific photos or questions that would settle the doubts (empty if none)."
)


def enabled():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def check(model, title, images, listing_text=""):
    """Returns the parsed photo verdict dict, or raises on API errors."""
    import anthropic  # imported here so the bot still runs without the package or key

    spec = [f"Model: {model['name']}", f"Series: {model.get('series', '')}", f"Factory spec: {model.get('oem', '')}",
            f"Movement type: {model.get('movement', '')}"]
    if model.get("refs"):
        spec.append("Valid reference numbers: " + ", ".join(model["refs"]))
    spec += [f"- {t}" for t in model.get("tells") or []]
    content = [{"type": "image", "source": {"type": "url", "url": u}} for u in images[:8]]
    content.append({"type": "text", "text": (
        "\n".join(spec) + f"\n\nListing title: {title}\n"
        + (f"Seller's text (may be incomplete): {listing_text[:1500]}\n" if listing_text else "")
        + "\nCompare the photos above with this spec, part by part.")})

    client = anthropic.Anthropic(max_retries=2, timeout=120)
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("photo check declined")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    out = json.loads(text)
    out["images_checked"] = len(content) - 1
    return out


ASK_SYSTEM = (
    "You help someone who buys and resells used watches. Answer their question about the watch in the photos. "
    "Start with a one-sentence answer. Then give at most 5 short bullet points ('- ') on what you actually see that "
    "supports it, naming the photo (photo 1, photo 2...). For authenticity: weigh the details that point each way, "
    "say how sure you are, and name the one check that would settle it (for example opening the caseback). Never "
    "claim certainty from photos alone. Plain words, no headings, no bold, under 150 words."
)


LOT_SYSTEM = (
    "You help someone who flips used watches size up a lot of several watches from a Facebook Marketplace (or similar) "
    "listing. Number every watch you can see in reading order (top-left to bottom-right), across the photos. For each, "
    "one line: '1. (photo N, where) Brand and model or type, how sure - rough used US resale - note', where the note says "
    "automatic/manual/quartz if you can tell and flags anything that matters (looks fake, redial, missing crown or "
    "crystal, needs a service, worth a closer look). If a dial can't be read, say so instead of guessing. Then a line "
    "starting 'Best ones:' naming the 1-3 most valuable and what to ask the seller about them, and a line starting "
    "'Lot:' with a rough total resale range and the most to pay for the whole lot (leave room for services, fees and "
    "duds; often about half the low end). Never call a watch genuine from photos. Plain lines, no headings, no bold, "
    "under 350 words."
)


def ask(images_b64, question, context="", lot=False):
    """Free-form question about the user's own photos. Returns plain text."""
    import anthropic

    content = []
    for i, b64 in enumerate(images_b64[:4], 1):
        content.append({"type": "text", "text": f"Photo {i}:"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}})
    content.append({"type": "text", "text": (f"What the lookup found so far:\n{context}\n\n" if context else "")
                    + f"Question: {question}"})
    client = anthropic.Anthropic(max_retries=2, timeout=120)
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=LOT_SYSTEM if lot else ASK_SYSTEM,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": "high"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("the AI declined to answer this one")
    return next((b.text for b in resp.content if b.type == "text"), "").strip()


def summary(p):
    """One short line for phone alerts."""
    if not p:
        return ""
    label = {"looks_original": "Photos: look original", "suspect": "Photos: something looks off",
             "not_original": "Photos: NOT ORIGINAL", "cant_tell": "Photos: can't tell"}[p["overall"]]
    bad = [x["part"].replace("_", " ") for x in p.get("parts", []) if x["status"] in ("wrong", "suspect")]
    return label + (f" ({', '.join(bad[:3])})" if bad else "")
