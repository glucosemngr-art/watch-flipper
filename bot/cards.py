"""Pokemon cards: graded slabs and sealed product listed under what the same thing goes for.

A list of in-demand cards and sealed products (settings.cards.items) is searched in turn, the longest-waiting first.
One eBay search per item gives both the market and the deals: listings are grouped by exactly what they are
(PSA 10, BGS 9.5, CGC Pristine 10... or the sealed product), the market of a group is the median asking price of its
listings x ask_to_sale, and a listing is a deal when

  profit = market - eBay's trading-card fee - shipping it on - price - sales tax  >=  min_profit

Proxies, customs, fakes, non-English, lots, raw cards, opened / resealed / empty boxes are skipped. Anything far below the
market is shown but never alerted (almost always fake), and the best new finds get their full listing read.
"""
import re

import sources

DAY = 86400


def floor(price, normal, s):
    return sources.deal_floor(price, normal, s)

DEFAULTS = {
    "enabled": True,
    "min_profit": 40,
    "max_price": 1500,
    "ask_to_sale": 0.85,       # cards sell for about 85% of the median asking price of the same card + grade
    "fee_rate": 0.1325,        # eBay trading cards: 13.25% of the total incl. the buyer's tax, + $0.40 an order
    "ship_slab": 6,            # bubble mailer with tracking
    "ship_sealed": 15,         # boxed, insured
    "min_samples": 4,          # listings of the same card + grade needed for a market price
    "suspicious_below": 0.40,  # under 40% of market: almost always fake or a typo. Shown, never alerted
    "searches_per_scan": 3,
    "checks_per_scan": 2,
    "auction_searches": 1,    # auction searches per scan (6 items each, rotating)
    "max_alerts": 3,
    "keep_days": 7,
    # [name, eBay search, words that must all be in the title, "slab" or "sealed"]
    "items": [
        ["Umbreon VMAX alt art 215 (Evolving Skies)", "umbreon vmax 215 psa", ["umbreon", "vmax", "215"], "slab"],
        ["Charizard ex SIR 199 (151)", "charizard ex 199 151 psa", ["charizard", "199"], "slab"],
        ["Charizard ex SIR 223 (Obsidian Flames)", "charizard ex 223 obsidian psa", ["charizard", "223"], "slab"],
        ["Charizard VMAX 074 (Champion's Path)", "charizard vmax 074 champions path psa", ["charizard", "074"], "slab"],
        ["Charizard holo 4/102 (Base Set)", "charizard base set 4/102 psa", ["charizard", "4/102"], "slab"],
        ["Umbreon ex SIR 161 (Prismatic Evolutions)", "umbreon ex 161 prismatic psa", ["umbreon", "161"], "slab"],
        ["Pikachu ex SIR 238 (Surging Sparks)", "pikachu ex 238 surging sparks psa", ["pikachu", "238"], "slab"],
        ["Pikachu VMAX 188 (Vivid Voltage)", "pikachu vmax 188 vivid voltage psa", ["pikachu", "vmax", "188"], "slab"],
        ["Rayquaza VMAX alt art 218 (Evolving Skies)", "rayquaza vmax 218 psa", ["rayquaza", "218"], "slab"],
        ["Sylveon VMAX alt art 212 (Evolving Skies)", "sylveon vmax 212 psa", ["sylveon", "212"], "slab"],
        ["Giratina V alt art 186 (Lost Origin)", "giratina v 186 lost origin psa", ["giratina", "186"], "slab"],
        ["Lugia V alt art 186 (Silver Tempest)", "lugia v 186 silver tempest psa", ["lugia", "186"], "slab"],
        ["Gengar VMAX alt art 271 (Fusion Strike)", "gengar vmax 271 psa", ["gengar", "271"], "slab"],
        ["Espeon VMAX alt art 270 (Fusion Strike)", "espeon vmax 270 psa", ["espeon", "270"], "slab"],
        ["Mew ex SIR 232 (Paldean Fates)", "mew ex 232 paldean fates psa", ["mew", "232"], "slab"],
        ["Evolving Skies booster box", "evolving skies booster box sealed", ["evolving skies", "booster box"], "sealed"],
        ["Evolving Skies ETB", "evolving skies elite trainer box sealed", ["evolving skies", "elite trainer|etb"], "sealed"],
        ["Prismatic Evolutions ETB", "prismatic evolutions elite trainer box sealed", ["prismatic", "elite trainer|etb"], "sealed"],
        ["Prismatic Evolutions booster bundle", "prismatic evolutions booster bundle sealed", ["prismatic", "booster bundle"], "sealed"],
        ["151 Ultra Premium Collection", "pokemon 151 ultra premium collection sealed", ["151", "ultra premium|upc"], "sealed"],
        ["151 ETB", "pokemon 151 elite trainer box sealed", ["151", "elite trainer|etb"], "sealed"],
        ["Surging Sparks booster box", "surging sparks booster box sealed", ["surging sparks", "booster box"], "sealed"],
        ["Lost Origin booster box", "lost origin booster box sealed", ["lost origin", "booster box"], "sealed"],
        ["Brilliant Stars booster box", "brilliant stars booster box sealed", ["brilliant stars", "booster box"], "sealed"],
        ["Crown Zenith ETB", "crown zenith elite trainer box sealed", ["crown zenith", "elite trainer|etb"], "sealed"],
        ["Hidden Fates ETB", "hidden fates elite trainer box sealed", ["hidden fates", "elite trainer|etb"], "sealed"],
        # under $100 to buy: sealed product that resells over what it costs
        ["Paldean Fates ETB", "paldean fates elite trainer box sealed", ["paldean fates", "elite trainer|etb"], "sealed"],
        ["151 booster bundle", "pokemon 151 booster bundle sealed", ["151", "booster bundle"], "sealed"],
        ["Crown Zenith booster bundle", "crown zenith booster bundle sealed", ["crown zenith", "booster bundle"], "sealed"],
        ["Shrouded Fable ETB", "shrouded fable elite trainer box sealed", ["shrouded fable", "elite trainer|etb"], "sealed"],
        ["Celebrations ETB", "pokemon celebrations elite trainer box sealed", ["celebrations", "elite trainer|etb"], "sealed"],
        ["Hidden Fates tin", "hidden fates tin sealed", ["hidden fates", "tins?"], "sealed"],
        ["Surging Sparks booster bundle", "surging sparks booster bundle sealed", ["surging sparks", "booster bundle"], "sealed"],
        ["Paldean Fates booster bundle", "paldean fates booster bundle sealed", ["paldean fates", "booster bundle"], "sealed"],
        ["Obsidian Flames ETB", "obsidian flames elite trainer box sealed", ["obsidian flames", "elite trainer|etb"], "sealed"],
        ["Temporal Forces ETB", "temporal forces elite trainer box sealed", ["temporal forces", "elite trainer|etb"], "sealed"],
        ["Twilight Masquerade ETB", "twilight masquerade elite trainer box sealed", ["twilight masquerade", "elite trainer|etb"], "sealed"],
        ["Stellar Crown ETB", "stellar crown elite trainer box sealed", ["stellar crown", "elite trainer|etb"], "sealed"],
        ["Journey Together ETB", "journey together elite trainer box sealed", ["journey together", "elite trainer|etb"], "sealed"],
        ["Shining Fates ETB", "shining fates elite trainer box sealed", ["shining fates", "elite trainer|etb"], "sealed"],
        # grails: vintage and gold stars, four and five figures graded
        ["Lugia 1st Edition 9/111 (Neo Genesis)", "lugia 1st edition neo genesis 9/111 psa", ["lugia", "9/111", "1st"], "slab"],
        ["Shining Charizard 107/105 (Neo Destiny)", "shining charizard 107/105 psa", ["shining charizard", "107"], "slab"],
        ["Charizard Gold Star 100/100 (Dragon Frontiers)", "charizard gold star dragon frontiers psa", ["charizard", "gold star|star"], "slab"],
        ["Umbreon Gold Star 17/17 (POP Series 5)", "umbreon gold star pop 5 psa", ["umbreon", "gold star|star", "17"], "slab"],
        ["Rayquaza Gold Star 107/107 (Deoxys)", "rayquaza gold star deoxys psa", ["rayquaza", "gold star|star", "107"], "slab"],
        ["Blastoise holo 2/102 (Base Set)", "blastoise base set 2/102 psa", ["blastoise", "2/102"], "slab"],
        ["Venusaur holo 15/102 (Base Set)", "venusaur base set 15/102 psa", ["venusaur", "15/102"], "slab"],
    ],
}

GRADE_RX = re.compile(r"\b(PSA|BGS|CGC|SGC|TAG|Beckett)\s*(?:gem\s*mint|gem\s*mt|mint|pristine|gm|mt|nm-?mt|nm)?\s*"
                      r"(10|9\.5|[1-9](?:\.5)?)\b", re.I)
MIN_GRADE = 8
PRISTINE_RX =re.compile(r"pristine", re.I)
BLACK_RX = re.compile(r"black\s*label", re.I)
# not the real thing, not one item, not English, or not graded
JUNK_RX = re.compile(
    r"prox(?:y|ies)|custom|orica|fan[\s-]*art|replica|\bfake\b|\breprint\b|unofficial|metal|gold\s*(?:plated|foil|card)|"
    r"jumbo|oversized?|digital|code\s*card|online\s*code|\bptcgo\b|tcg\s*live|sticker|\bcoins?\b|playmat|sleeves|"
    r"art\s*print|poster|\bframed?\b|keychain|plush|figure|display\s*(?:only|case|stand)|acrylic|magnetic|"
    r"\blot\b|bundle\s*of|\bx\s?[2-9]\b|\b[2-9]\s?x\b|\bset\s*of\b|\bcase\b|\bmixed\b|you\s*pick|choose|random|mystery|"
    r"japan(?:ese)?|\bjpn?\b|korean|chinese|\bthai\b|german|french|italian|spanish|portuguese|indonesian|"
    r"\bempty\b|no\s*packs|opened|unsealed|resealed|no\s*shrink|without\s*shrink|box\s*only|damaged|crushed|dented|"
    r"\braw\b|ungraded|not\s*graded|(?:psa|bgs|cgc)\s*(?:10\s*)?(?:ready|worthy|quality)|ready\s*(?:to|for)\s*(?:grade|grading|psa)|"
    r"candidate|potential|contender|gradable|\btopper\b|"
    r"should\s*grade|could\s*grade|\bpossible\b|\bnm\b(?!-?mt)|near\s*mint|"
    r"\bs(?:v)?\d{1,2}[a-z]\b|"  # Japanese set codes (sv2a, s6a, sv8a)
    r"\bslab\s*only\b|empty\s*slab|label\s*only|sealed\s*case|read\s*desc", re.I)


# sealed product types: a title naming two of them ("ETB ... booster box topper") is unclear, so it's skipped
SEALED_KINDS = [r"booster\s*box", r"elite\s*trainer|\betb\b", r"booster\s*bundle", r"ultra\s*premium|\bupc\b",
                r"booster\s*pack|\bblister\b", r"\btins?\b", r"collection\s*box|(?<!ultra )premium\s*collection", r"build\s*(?:&|and)\s*battle"]

# sealed: things sold *with* a product name that aren't the product (the promo card from an ETB, its sleeves,
# dice or dividers, an empty box, a half box, a single pack)
SEALED_JUNK_RX = re.compile(
    r"promo|black\s*star|\bsvp\s*\d|accessor(?:y|ies)|\bhalf\b|deck\s*box|card\s*box|dividers?|\bdice\b|\bpins?\b|"
    r"\b\d{2}\s*-?\s*card\b|art\s*card|\bsingles?\b|pack\s*only|\bloose\b|\bwrappers?\b|replacement|\bportfolio\b|binder|"
    r"\bcode\b|\bmini\s*tin\b|\bdisplay\b", re.I)
# slabs: reprints of the same card number (Celebrations "Classic Collection" Charizard 4/102, McDonald's...)
SLAB_JUNK_RX = re.compile(r"celebrations|classic\s*collection|25th|mcdonald|world\s*champ|\bwcd\b|\bstamped\b|\bpre-?release\b", re.I)

# what in a description is worth a warning (descriptions talk about sleeves, cases and mailers: those are fine)
DESC_RX = re.compile(r"prox(?:y|ies)|custom|orica|replica|\bfake\b|reprint|not\s*authentic|unofficial|resealed|re-?sealed|"
                     r"repack|opened|unsealed|no\s*shrink|\bempty\b|damaged|crushed|dented|japanese|korean|chinese|"
                     r"cracked\s*(?:slab|case)|tamper", re.I)


def item_matches(title, words):
    t = title.lower()
    return all(re.search(r"(?<![a-z0-9])(?:" + w + r")(?![a-z0-9])", t) for w in words)


def group_of(title, kind):
    """What exactly the listing is: 'PSA 10', 'CGC Pristine 10', 'BGS 9.5'... or 'sealed'. None = skip it."""
    if JUNK_RX.search(title):
        return None
    if kind == "sealed":
        if GRADE_RX.search(title) or SEALED_JUNK_RX.search(title) or sum(bool(re.search(k, title, re.I)) for k in SEALED_KINDS) > 1:
            return None
        return "Pokemon Center" if re.search(r"pok[eé]mon\s*center|\bpc\s*(?:etb|exclusive)", title, re.I) else "sealed"
    if SLAB_JUNK_RX.search(title):
        return None
    grades = {(g.upper().replace("BECKETT", "BGS"), n) for g, n in GRADE_RX.findall(title)}
    if len(grades) != 1:
        return None  # not graded, or two grades named ("PSA 9 or BGS 9.5", "PSA 9 cracked to BGS 10")
    grader, n = grades.pop()
    if float(n) < MIN_GRADE:
        return None  # low grades sell slowly and their prices are all over the place
    extra = " Pristine" if grader == "CGC" and PRISTINE_RX.search(title) else \
        " Black Label" if grader == "BGS" and BLACK_RX.search(title) else ""
    return f"{grader}{extra} {n}"


def evaluate(it, item, group, mk, s, c):
    """A deal dict, or None."""
    g = (mk or {}).get(group)
    if not g:
        return None
    sale = g["median"] * c["ask_to_sale"]
    # you can't sell for more than the competition: if 3 others ask less, that's the real price
    if g.get("floor3"):
        sale = min(sale, g["floor3"])
    ship = c["ship_sealed"] if item[3] == "sealed" else c["ship_slab"]
    fee = sale * (1 + s["resale_tax_rate"]) * c["fee_rate"] + 0.40
    net = sale - fee - ship
    profit = net - it["price"] * (1 + s["buy_tax_rate"])
    bar = floor(it["price"], c["min_profit"], s)
    if profit < bar or it["price"] > c["max_price"]:
        return None
    return {
        "id": it["id"], "kind": "card", "type": item[3], "item": item[0], "group": group, "title": it["title"],
        "url": it["url"], "image": it.get("image", ""), "price": round(it["price"], 2), "seller": it.get("seller", ""),
        "seller_score": it.get("seller_score"), "condition": it.get("condition", ""), "posted": it.get("posted"),
        "market": round(sale), "ask_median": round(g["median"]), "n": g["n"], "fees": round(fee + ship),
        "profit": round(profit), "pct_of_market": round(it["price"] / sale, 3),
        "max_pay": round(max(0, (net - bar) / (1 + s["buy_tax_rate"]))),
        "suspicious": it["price"] < sale * c["suspicious_below"],
    }


def judge(l, d):
    """Cert number, grade in the item specifics, "resealed" / "opened" in the description."""
    aspects = d.get("aspects") or {}
    text = " ".join([d.get("condition_note") or "", (d.get("description") or "")[:4000]])
    hit = DESC_RX.search(" " + text + " ")
    cert = next((v for k, v in aspects.items() if re.search(r"cert", k, re.I)), "")
    grade = " ".join(v for k, v in aspects.items() if re.search(r"grader|^grade$", k, re.I))
    if l["type"] == "slab" and grade and not re.search(r"\b" + re.escape(l["group"].split()[-1]) + r"\b", grade):
        l["check"], l["check_note"] = "warn", f"Item specifics say {grade[:40]}: check the grade"
    elif hit:
        l["check"], l["check_note"] = "warn", f"Listing mentions \"{hit.group(0).strip()}\": read it before buying"
    else:
        l["check"], l["check_note"] = "ok", ""
    if cert:
        l["cert"] = str(cert)[:20]


def scan(state, s, now, tok, calls, today, errors, touched):
    """One cards pass. Returns (leads for the dashboard, new leads to alert on, info for the dashboard)."""
    c = {**DEFAULTS, **(s.get("cards") or {})}
    items = {it[0]: it for it in c["items"]}
    st = state.setdefault("cards", {})
    leads, seen, markets = st.setdefault("leads", {}), st.setdefault("seen", {}), st.setdefault("markets", {})
    new = []
    if c["enabled"] and tok:
        order = sorted(items, key=lambda name: (markets.get(name, {}).get("t", 0), list(items).index(name)))
        for name in order[: c["searches_per_scan"]]:
            item = items[name]
            try:
                found = sources.ebay_search_any(tok, item[1], 10, 20000)
            except sources.SourceError as e:
                errors.append(f"eBay cards ({name}): {e}")
                calls[today] = calls.get(today, 0) + 1
                continue
            calls[today] = calls.get(today, 0) + 1
            rows = []
            for it in found:
                if it.get("auction") or not item_matches(it["title"], item[2]):
                    continue
                g = group_of(it["title"], item[3])
                if g:
                    rows.append((it, g))
            by = {}
            for it, g in rows:
                by.setdefault(g, []).append(it["price"])
            mk = {}
            for g, v in by.items():
                # drop the odd ones out first: the $25 "ETB" that is a promo card, the $5000 "lot of 12"
                m = sources.median(v)
                v = [p for p in v if m * 0.4 <= p <= m * 2.5]
                if len(v) >= c["min_samples"]:
                    mk[g] = {"n": len(v), "median": sources.median(v), "low": min(v), "floor3": sorted(v)[2]}
            markets[name] = {"t": now, "groups": mk, "seen": len(rows)}
            for it, g in rows:
                if it["id"] in seen:
                    continue
                seen[it["id"]] = now
                lead = evaluate(it, item, g, mk, s, c)
                if lead:
                    lead["found"] = now
                    leads[lead["id"]] = lead
                    new.append(lead)


        # auctions ending soon, priced like Buy It Now at the current bid + shipping; each gets a max bid
        if c["auction_searches"] and s.get("auctions", True):
            found = sources.auction_pass(tok, st, sources.auction_words(c["items"]), c["auction_searches"],
                                         now + s.get("auction_window_min", 180) * 60, c["max_price"], None, calls, today, errors, "cards")

            def price_it(it):
                for item in c["items"]:
                    if item_matches(it["title"], item[2]):
                        g = group_of(it["title"], item[3])
                        lead = g and evaluate(it, item, g, markets.get(item[0], {}).get("groups"), s, c)
                        if lead:
                            return lead
                return None
            sources.merge_auctions(found, leads, new, now, price_it)
        # read the full listing of the best new ones: cert number, grade, "resealed" / "opened" in the description
        sources.check_listings(tok, leads, c["checks_per_scan"], judge, errors, calls, today, "card")

    # re-price with the latest market; drop what no longer pays, ended, is old, or was taken off the list
    for lid, l in list(leads.items()):
        if lid in touched:
            continue
        item = items.get(l["item"])
        still = item and group_of(l["title"], item[3]) == l["group"]  # the rules may have changed since it was saved
        again = evaluate(l, item, l["group"], markets.get(l["item"], {}).get("groups"), s, c) if still else None
        if not again or l.get("check") == "gone" or now - l["found"] > c["keep_days"] * DAY:
            del leads[lid]
            continue
        for k in ("market", "ask_median", "n", "fees", "profit", "pct_of_market", "max_pay", "suspicious"):
            l[k] = again[k]
    sources.auction_upkeep(leads, now)
    out, alerts = sources.wrap_up(leads, new, seen, now, c["max_alerts"])
    rows = []
    for name, item in items.items():
        mk = markets.get(name)
        if not mk:
            continue
        groups = sorted(mk["groups"].items(), key=lambda kv: -kv[1]["n"])[:4]
        rows.append({"item": name, "type": item[3], "t": mk["t"],
                     "groups": [{"group": g, "n": v["n"], "market": round(v["median"] * c["ask_to_sale"])} for g, v in groups]})
    info = {"enabled": c["enabled"], "min_profit": c["min_profit"], "fee_rate": c["fee_rate"], "ask_to_sale": c["ask_to_sale"],
            "ship_slab": c["ship_slab"], "ship_sealed": c["ship_sealed"], "items": rows, "tracked": len(items)}
    return out, alerts, info
