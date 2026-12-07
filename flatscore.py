"""Lejlighedsscore for Zürich-jagten.

Kilde til sandheden for scoringen. Artifacten "Lejlighedsscore" er kun en visning til at justere vægte;
den eksporterer en config-JSON, som load_config() læser.

Brug:
    python flatscore.py listing.json [config.json]
    python flatscore.py --selftest

listing.json:
    rent (CHF inkl.), rooms, sqm, floor (0 = stue), move_in (ISO-dato), area
    (wiedikon | altwiedikon | enge | altstetten | kreis4 | other), building
    (altbau | saniert | mid | neubau | unknown), dishwasher (yes | no | unknown),
    washing (unit | shared | none), landlord (mgmt | private | takeover),
    work_min, kat_min (valgfri; minutter med offentlig transport til de to kontorer),
    hb_km (valgfri; km i luftlinje til Zürich HB; over max_hb_km er et hårdt filter), balcony, lift, temporary (bool)

Husleje scorer to gange: pr. m² ("price") og absolut ("rent": fuld til rent_full_chf, lineært til 0 ved rent_cap_chf).
"""
import json
import sys

DEFAULT_CONFIG = {
    "weights": {"balcony": 20, "location": 20, "distance": 10, "price": 15, "rent": 20, "size": 10,
                "floor": 10, "date": 10, "building": 10, "standard": 5},
    "distance": {"full_km": 1.5, "zero_km": 3.0},  # luftlinje til Zürich HB: fuld score til og med full_km, 0 fra zero_km; over hard_filters.max_hb_km er hårdt filter
    "thresholds": {"send": 70, "review": 55},
    "rent_cap_chf": 2500,  # hårdt loft: over er "out"
    "rent_full_chf": 2000,  # fuld husleje-score til og med; lineært ned til 0 ved rent_cap_chf
    "area_scores": {"wiedikon": 90, "altwiedikon": 85, "enge": 90, "altstetten": 70, "kreis4": 60, "other": 0},
    "hard_filters": {"min_rooms": 2, "min_sqm": 45, "dishwasher_required": True,
                     "latest_move_in": "2027-06-01", "no_temporary": True, "max_commute_min": 30,
                     "max_hb_km": 3.0},
}

BUILDING = {"altbau": 1.0, "saniert": 0.9, "mid": 0.6, "neubau": 0.3, "unknown": 0.6}
LANDLORD = {"mgmt": 1.0, "private": 0.7, "takeover": 0.6}
WASHING = {"unit": 1.0, "shared": 0.5, "none": 0.0}


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _floor_score(floor, lift):
    if floor is None:
        return 0.5
    if floor <= 0:
        s = 0.3
    elif floor == 1:
        s = 0.8
    elif floor == 2:
        s = 1.0
    elif floor == 3:
        s = 0.85
    elif floor == 4:
        s = 0.7
    elif floor == 5:
        s = 0.55
    else:
        s = 0.45
    if lift and floor >= 2:  # elevator: alle etager fra 2. sal og op får fuld score
        s = 1.0
    return s


def _date_score(iso):
    if not iso:
        return 0.5
    if iso < "2026-12-01":
        return 0.4
    if iso < "2027-02-01":
        return 0.7
    if iso <= "2027-04-30":
        return 1.0
    return 0.7


def _commute_score(minutes):
    return 0.5 if minutes is None else _clamp(1 - (minutes - 10) / 30, 0, 1)


def _distance_score(km, d):
    """1.0 til og med full_km, lineært ned til 0.0 ved zero_km. Ukendt afstand er neutral. Over max_hb_km sorterer det hårde filter fra."""
    return 0.5 if km is None else _clamp((d["zero_km"] - km) / (d["zero_km"] - d["full_km"]), 0, 1)


def load_config(path=None):
    """Læs config fra artifactens eksport. Manglende nøgler falder tilbage til standard."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if path:
        with open(path, encoding="utf-8") as f:
            user = json.load(f)
        for key, val in user.items():
            if isinstance(val, dict) and isinstance(cfg.get(key), dict):
                cfg[key].update(val)
            else:
                cfg[key] = val
    return cfg


def score_listing(L, cfg=None):
    """Returnerer {total, verdict, hard, warnings, parts}. verdict: send | review | skip | out."""
    cfg = cfg or DEFAULT_CONFIG
    hf = cfg["hard_filters"]
    areas = cfg["area_scores"]
    hard, warns = [], []

    rent, rooms, sqm = L.get("rent"), L.get("rooms"), L.get("sqm")
    dish = L.get("dishwasher", "unknown")
    area = L.get("area", "other")
    move_in = L.get("move_in")

    if rent is not None and rent > cfg["rent_cap_chf"]:
        hard.append(f"Husleje {rent} CHF over loftet på {cfg['rent_cap_chf']} CHF")
    if rooms is not None and rooms < hf["min_rooms"]:
        hard.append(f"Under {hf['min_rooms']} værelser")
    if sqm is not None and sqm < hf["min_sqm"]:
        hard.append(f"Under {hf['min_sqm']} m²")
    if hf["dishwasher_required"] and dish == "no":
        hard.append("Ingen opvaskemaskine")
    if areas.get(area, 0) == 0:
        hard.append("Området er uden for de fire")
    if move_in and move_in > hf["latest_move_in"]:
        hard.append(f"Indflytning efter {hf['latest_move_in']}")
    if hf["no_temporary"] and L.get("temporary"):
        hard.append("Midlertidig udlejning")
    for key, who in (("work_min", "arbejde"), ("kat_min", "Katharina")):
        if L.get(key) is not None and L[key] > hf["max_commute_min"]:
            hard.append(f"Rejsetid til {who} {L[key]} min over {hf['max_commute_min']} min")
    if L.get("hb_km") is not None and L["hb_km"] > hf["max_hb_km"]:  # præcis max_hb_km er ok; ukendt afstand giver kun advarsel
        hard.append(f"{L['hb_km']} km fra HB, over {hf['max_hb_km']} km")
    if hf["dishwasher_required"] and dish == "unknown":
        warns.append("Opvaskemaskine ikke nævnt: tjek tekst eller spørg udlejer")
    if rent is None or not sqm:
        warns.append("Husleje eller areal mangler: prisscore er neutral")
    if L.get("work_min") is None or L.get("kat_min") is None:
        warns.append("Rejsetid mangler: pendlerscore er neutral")
    if L.get("hb_km") is None:
        warns.append("Afstand til HB mangler: afstandsscore er neutral")
    if area == "kreis4":
        warns.append("Kreis 4: tjek afstand til Langstrasse på kortet")

    per_sqm = rent / sqm if rent is not None and sqm else None
    price_s = 0.5 if per_sqm is None else _clamp(1 - (per_sqm - 30) / 20, 0, 1)
    rent_s = 0.5 if rent is None else _clamp((cfg["rent_cap_chf"] - rent) / (cfg["rent_cap_chf"] - cfg["rent_full_chf"]), 0, 1)
    size_s = 0.5 if sqm is None else _clamp((sqm - 45) / 30, 0, 1)
    commute = (_commute_score(L.get("work_min")) + _commute_score(L.get("kat_min"))) / 2
    loc_s = 0.5 * (areas.get(area, 0) / 100) + 0.5 * commute
    std_s = 0.5 * WASHING.get(L.get("washing", "none"), 0) + 0.5 * LANDLORD.get(L.get("landlord", "mgmt"), 0.6)

    raw = {
        "balcony": 1.0 if L.get("balcony") else 0.0,
        "location": loc_s,
        "distance": _distance_score(L.get("hb_km"), cfg["distance"]),
        "price": price_s,
        "rent": rent_s,
        "size": size_s,
        "floor": _floor_score(L.get("floor"), L.get("lift")),
        "date": _date_score(move_in),
        "building": BUILDING.get(L.get("building", "unknown"), 0.6),
        "standard": std_s,
    }
    weights = cfg["weights"]
    wsum = sum(weights[k] for k in raw) or 1
    exact = {k: raw[k] * weights[k] / wsum * 100 for k in raw}
    parts = {k: {"score": round(raw[k], 3), "points": round(exact[k], 1)} for k in raw}
    total = sum(exact.values())

    if hard:
        verdict = "out"
    elif total >= cfg["thresholds"]["send"]:
        verdict = "review" if dish == "unknown" else "send"
    elif total >= cfg["thresholds"]["review"]:
        verdict = "review"
    else:
        verdict = "skip"
    return {"total": round(total, 1), "verdict": verdict, "hard": hard, "warnings": warns, "parts": parts}


ZENTRAL = {
    "rent": 2189, "rooms": 2.5, "sqm": 62, "floor": 2, "move_in": "2026-12-01", "area": "wiedikon",
    "building": "unknown", "dishwasher": "yes", "washing": "shared", "landlord": "takeover",
    "balcony": True, "lift": True, "temporary": False, "hb_km": 2.0,
}


def _selftest():
    r = score_listing(ZENTRAL)
    assert r["total"] == 73.5 and r["verdict"] == "send", r
    assert score_listing({**ZENTRAL, "dishwasher": "unknown"})["verdict"] == "review"
    assert score_listing({**ZENTRAL, "dishwasher": "no"})["verdict"] == "out"
    assert score_listing({**ZENTRAL, "rent": 2600})["verdict"] == "out"
    # husleje: fuld score til og med 2000, lineært til 0 ved loftet 2500; 2400 er en ulempe der vælter send til review
    rs = lambda rent: score_listing({**ZENTRAL, "rent": rent})
    assert [rs(x)["parts"]["rent"]["score"] for x in (1800, 2000, 2400, 2500)] == [1, 1, 0.2, 0]
    assert rs(2400)["verdict"] == "review" and score_listing({**ZENTRAL, "rent": None})["parts"]["rent"]["score"] == 0.5
    assert score_listing({**ZENTRAL, "area": "other"})["verdict"] == "out"
    k4 = score_listing({**ZENTRAL, "area": "kreis4"})
    assert k4["verdict"] != "out" and k4["total"] < r["total"], k4
    assert score_listing({**ZENTRAL, "move_in": "2027-08-01"})["verdict"] == "out"
    assert score_listing({**ZENTRAL, "floor": 0, "balcony": False, "building": "neubau"})["total"] < r["total"]
    # HB-afstand: 10/10 til og med 1.5 km, lineært til 0 ved 3.0 km, neutral 0.5 plus advarsel uden koordinater
    dist = lambda km: score_listing({**ZENTRAL, "hb_km": km})
    assert [dist(km)["parts"]["distance"]["score"] for km in (0, 1.5, 2.25, 3.0, 6.0)] == [1, 1, 0.5, 0, 0]
    assert r["parts"]["distance"]["points"] == 5.1 and not any("HB" in w for w in r["warnings"]), r  # 2.0 km: 0.667 * 7.69
    assert dist(None)["parts"]["distance"]["score"] == 0.5 and any("HB" in w for w in dist(None)["warnings"])
    assert round(dist(1.5)["total"] - dist(3.0)["total"], 1) == 7.7  # vægt 10 af 130
    # over 3.0 km er et hårdt filter; præcis 3.0 og ukendt afstand er ikke
    far = dist(3.1)
    assert far["verdict"] == "out" and any("HB" in h for h in far["hard"]), far
    assert dist(3.0)["verdict"] != "out" and dist(None)["verdict"] != "out"
    # etage: elevator giver fuld score fra 2. sal; uden elevator uændret
    fl = lambda floor, lift: _floor_score(floor, lift)
    assert fl(5, True) == 1.0 and fl(5, False) == 0.55 and fl(2, True) == 1.0 and fl(1, True) == 0.8 and fl(0, True) == 0.3
    print("ok", r["total"])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        _selftest()
    elif len(sys.argv) > 1:
        with open(sys.argv[1], encoding="utf-8") as f:
            listing = json.load(f)
        cfg = load_config(sys.argv[2] if len(sys.argv) > 2 else None)
        print(json.dumps(score_listing(listing, cfg), indent=2, ensure_ascii=False))
    else:
        print(__doc__)


# ---------------------------------------------------------------------------
# Flatfox-mapper: https://flatfox.ch/api/v1/public-listing/?limit=0&pk=...&pk=...
# (pks kommer fra /api/v1/pin/ med samme filtre som søgesiden)
# ---------------------------------------------------------------------------
import re
from datetime import datetime, timezone

# "nachmieter" er med vilje ikke her: overtagelse af kontrakt er ikke midlertidig udlejning.
TEMP_RE = re.compile(r"untermiete|zwischenmiete|sublet|befristet|wochenaufenthalt|weekdays only|pendler|fixed[- ]term|unter/nachmiete", re.I)
NEUBAU_RE = re.compile(r"neubau|erstvermietung|newly built|neu gebaut|completed in 20\d\d", re.I)
SANIER_RE = re.compile(r"sanier|renov", re.I)
TAKEOVER_RE = re.compile(r"nachmieter|take over|übernahme|übernehmen|taking over", re.I)
SHARED_WASH_RE = re.compile(r"shared washing|gemeinsame waschmaschine|waschküche|washing machine in the basement|waschmaschine im keller", re.I)


def classify_area(zipcode, lat):
    if zipcode == 8002:
        return "enge"
    if zipcode in (8003, 8045, 8055):
        return "altwiedikon" if lat is not None and lat < 47.3695 else "wiedikon"
    if zipcode in (8047, 8048):
        return "altstetten"
    if zipcode == 8004:
        return "kreis4"
    return "other"


def from_flatfox(x, now=None):
    """Mapper en API-record til flatscore-formatet. Returnerer (listing, meta)."""
    now = now or datetime.now(timezone.utc).astimezone()
    text = f"{x.get('description_title') or ''} {x.get('description') or ''}"
    attrs = {a["name"] for a in x.get("attributes", [])}
    year = x.get("year_built")
    year = year if year and year < 2100 else None
    renov = x.get("year_renovated")

    if year is not None and year < 1946:
        building = "altbau"
    elif year is not None and year >= 2000 or NEUBAU_RE.search(text) and not SANIER_RE.search(text):
        building = "neubau"
    elif (renov or SANIER_RE.search(text)) and (year is None or year < 1990):
        building = "saniert" if (year is not None or renov) else "unknown"
    elif year is not None and year < 1990:
        building = "mid"
    else:
        building = "unknown"

    if "washingmachine" in attrs:
        washing = "unit"
    elif "tumbler" in attrs or SHARED_WASH_RE.search(text):
        washing = "shared"
    else:
        washing = "none"

    if x.get("agency") and x["agency"].get("name"):
        landlord = "mgmt"
    elif TAKEOVER_RE.search(text):
        landlord = "takeover"
    else:
        landlord = "private"

    mdt = x.get("moving_date_type")
    if mdt == "dat" and x.get("moving_date"):
        move_in = x["moving_date"]
    elif mdt == "imm":
        move_in = now.strftime("%Y-%m-%d")
    else:
        move_in = None

    listing = {
        "rent": x.get("price_display"),
        "rooms": float(x["number_of_rooms"]) if x.get("number_of_rooms") else None,
        "sqm": x.get("surface_living") or None,
        "floor": x.get("floor"),
        "move_in": move_in,
        "area": classify_area(x.get("zipcode"), x.get("latitude")),
        "building": building,
        "dishwasher": "yes" if "dishwasher" in attrs else "unknown",
        "washing": washing,
        "landlord": landlord,
        "balcony": "balconygarden" in attrs,
        "lift": "lift" in attrs,
        "temporary": bool(x.get("is_temporary")) or bool(TEMP_RE.search(text)),
    }
    lock = x.get("flatfox_priority_exclusive_until")
    locked = bool(lock) and datetime.fromisoformat(lock) > now
    meta = {"pk": x.get("pk"), "address": x.get("public_address"), "url": "https://flatfox.ch" + (x.get("url") or ""),
            "priority_lock_until": lock if locked else None}
    return listing, meta
