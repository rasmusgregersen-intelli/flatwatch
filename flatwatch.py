#!/usr/bin/env python3
"""Flatfox-watcher: henter nye lejeannoncer, scorer dem med flatscore.py og sender en ntfy-notifikation.

Sender aldrig noget til Flatfox. Du trykker selv på send.

Brug:
    python flatwatch.py               normal kørsel (bruges af GitHub Actions)
    python flatwatch.py --dump        vis hvad API'et returnerer og hvordan første annonce scores (ingen notifikation, ingen state)
    python flatwatch.py --dry-run     som normal kørsel, men uden notifikationer og uden at gemme state
    python flatwatch.py --test-notify send en testbesked til dit ntfy-topic
    python flatwatch.py --selftest    offline-test af mapper, filtre og beskedudkast

Miljøvariabler: NTFY_TOPIC (påkrævet for notifikationer), NTFY_SERVER (valgfri, standard https://ntfy.sh)
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import flatscore

HERE = Path(__file__).resolve().parent
STATE_PATH = HERE / "state" / "seen.json"
CONFIG_PATH = HERE / "config.json"
API = "https://flatfox.ch/api/v1"
UA = "flatwatch/1.0 (personlig lejlighedsalarm)"
MAX_SEEN = 6000

# Annoncer med disse ord frasorteres uden notifikation.
SKIP_RE = re.compile(
    r"\btausch|wohnungstausch|tauschwohnung|\bswap\b|apartment exchange"
    r"|\b(?:3|drei|three)[ -]?(?:monat|month)|kurzzeit|short[- ]term|max(?:\.|imum)? \d+ (?:months|monate)",
    re.I,
)
NO_DISHWASHER_RE = re.compile(r"ohne (?:geschirrspüler|geschirrspuler|abwaschmaschine)|kein(?:e|en)? (?:geschirrspüler|abwaschmaschine)|no dishwasher|without (?:a )?dishwasher", re.I)
DISHWASHER_RE = re.compile(r"geschirrspüler|geschirrspuler|abwaschmaschine|dishwasher|lave-vaisselle|lavastoviglie", re.I)
FURNITURE_RE = re.compile(r"möbel|moebel|furniture|ablöse|abloese|einrichtung übernehmen|inventar", re.I)
IWV_RE = re.compile(r"\bI ?WILL ?VISIT\w*\b", re.I)
CODEWORD_RE = re.compile(r"(?:stichwort|keyword|code ?word|codewort|passwort|password|secret word|code)\W{1,6}([A-Z0-9]{5,})\b")
EN_WORDS_RE = re.compile(r"\b(the|and|with|apartment|available|please|kitchen|bathroom|floor|rent|from)\b", re.I)


# ----------------------------------------------------------------------------- HTTP

def http_get_json(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (403, 404):
                break
        except Exception as e:  # netværk, timeout, JSON
            last = e
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET {url} fejlede: {last}")


def ntfy(title, message, click=None, priority=3, tags=None):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print("[ntfy] NTFY_TOPIC mangler, springer notifikation over:", title)
        return False
    body = {"topic": topic, "title": title, "message": message, "priority": priority, "tags": tags or []}
    if click:
        body["click"] = click
        body["actions"] = [{"action": "view", "label": "Åbn på Flatfox", "url": click}]
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    req = urllib.request.Request(
        server + "/", data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": UA}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()
    return True


# ----------------------------------------------------------------------------- Flatfox

def load_config():
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    score_cfg = flatscore.load_config(None)
    for key, val in cfg.get("score", {}).items():
        if isinstance(val, dict) and isinstance(score_cfg.get(key), dict):
            score_cfg[key].update(val)
        else:
            score_cfg[key] = val
    return cfg, score_cfg


def search_url(cfg):
    return f"{API}/pin/?" + urllib.parse.urlencode(cfg["search"])


def extract_pks(data):
    items = data.get("results", []) if isinstance(data, dict) else data
    pks = []
    for it in items:
        pk = it.get("pk") if isinstance(it, dict) else it
        if isinstance(pk, int):
            pks.append(pk)
    return pks


def fetch_listings(pks):
    out = []
    for i in range(0, len(pks), 40):
        chunk = pks[i:i + 40]
        q = "limit=0&" + "&".join(f"pk={p}" for p in chunk)
        data = http_get_json(f"{API}/public-listing/?{q}")
        out.extend(data.get("results", []) if isinstance(data, dict) else data)
    return out


def listing_text(x):
    return f"{x.get('description_title') or ''} {x.get('description') or ''}"


def map_listing(x):
    """flatscore.from_flatfox plus nogle tilføjelser: Kreis 5 og opvaskemaskine fra tekst."""
    listing, meta = flatscore.from_flatfox(x)
    text = listing_text(x)
    if x.get("zipcode") == 8005:
        listing["area"] = "kreis5"
    if listing["dishwasher"] == "unknown":
        if NO_DISHWASHER_RE.search(text):
            listing["dishwasher"] = "no"
        elif DISHWASHER_RE.search(text):
            listing["dishwasher"] = "yes"
    return listing, meta


def is_candidate(x):
    """Frasorter det, der ikke er en lejlighed til leje, eller som er tausch/korttidsleje."""
    if x.get("offer_type") not in (None, "RENT"):
        return "ikke leje"
    if x.get("object_category") not in (None, "APARTMENT"):
        return "ikke lejlighed"
    if SKIP_RE.search(listing_text(x)):
        return "tausch/korttid i teksten"
    return None


def find_codeword(text):
    m = IWV_RE.search(text)
    if m:
        return m.group(0).upper().replace(" ", "")
    m = CODEWORD_RE.search(text)
    return m.group(1) if m else None


def special_flags(x):
    text = listing_text(x)
    flags = {}
    code = find_codeword(text)
    if code:
        flags["code"] = code
    if FURNITURE_RE.search(text):
        flags["furniture"] = True
    return flags


def draft_message(x, flags):
    """Kort tillæg til din gemte standardbesked på Flatfox. Samme sprog som annoncen."""
    english = len(EN_WORDS_RE.findall(listing_text(x))) >= 4
    code = flags.get("code")
    if english:
        parts = ["Hello,"]
        if code:
            parts.append(f"{code}.")
        parts.append("I would like to view the apartment.")
        if flags.get("furniture"):
            parts.append("I am also interested in buying the furniture you are selling.")
    else:
        parts = ["Guten Tag,"]
        if code:
            parts.append(f"{code}.")
        parts.append("Ich würde die Wohnung gerne besichtigen.")
        if flags.get("furniture"):
            parts.append("Ich hätte auch Interesse, die Möbel zu übernehmen.")
    return " ".join(parts)


def build_notification(x, listing, meta, result, flags):
    verdict = result["verdict"]
    rooms = listing["rooms"]
    rooms_s = f"{rooms:g} Zi" if rooms else "? Zi"
    sqm_s = f"{listing['sqm']} m²" if listing["sqm"] else "? m²"
    rent_s = f"CHF {listing['rent']:,}".replace(",", "'") if listing["rent"] else "CHF ?"
    title = f"{'SEND' if verdict == 'send' else 'Tjek'} {result['total']:.0f} | {rent_s} | {rooms_s}, {sqm_s}"
    lines = [
        meta.get("address") or "(adresse mangler)",
        f"Etage: {listing['floor'] if listing['floor'] is not None else '?'} | balkon: {'ja' if listing['balcony'] else 'nej'} | "
        f"opvask: {listing['dishwasher']} | vask: {listing['washing']}",
        f"Indflytning: {listing['move_in'] or 'ikke angivet'} | område: {listing['area']}",
    ]
    if result["warnings"]:
        lines.append("Obs: " + "; ".join(result["warnings"]))
    if meta.get("priority_lock_until"):
        lines.append(f"Prioritetslås til {meta['priority_lock_until']}")
    if flags:
        bits = []
        if flags.get("code"):
            bits.append(f"annoncen kræver ordet {flags['code']} i beskeden")
        if flags.get("furniture"):
            bits.append("møbler/ablöse nævnt")
        lines.append("Særligt: " + ", ".join(bits))
        lines.append("Udkast til besked (sæt foran din standardbesked):")
        lines.append(draft_message(x, flags))
    return title, "\n".join(lines), meta["url"], (4 if verdict == "send" else 3), ["house"] if verdict == "send" else ["mag"]


def evaluate(x, score_cfg):
    reason = is_candidate(x)
    if reason:
        return None, f"skip: {reason}"
    listing, meta = map_listing(x)
    result = flatscore.score_listing(listing, score_cfg)
    return (listing, meta, result), None


# ----------------------------------------------------------------------------- state

def load_state():
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return None


def save_state(state):
    seen = state["seen"]
    if len(seen) > MAX_SEEN:
        for k in list(seen)[: len(seen) - MAX_SEEN]:
            del seen[k]
    STATE_PATH.parent.mkdir(exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_PATH)


# ----------------------------------------------------------------------------- kommandoer

def run(dry=False):
    cfg, score_cfg = load_config()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    state = load_state()
    first_run = state is None
    state = state or {"seen": {}}
    try:
        pks = extract_pks(http_get_json(search_url(cfg)))
    except Exception as e:
        print("FEJL:", e)
        if not dry and state.get("last_error") != today:
            state["last_error"] = today
            try:
                ntfy("Flatfox-watcher fejler", str(e)[:300], priority=3, tags=["warning"])
            except Exception as e2:
                print("ntfy fejlede også:", e2)
            save_state(state)
        return 1
    print(f"{len(pks)} annoncer i søgningen")
    new = [p for p in pks if str(p) not in state["seen"]]

    if first_run:
        print(f"Første kørsel: markerer {len(new)} eksisterende annoncer som set uden notifikationer")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for p in new:
            state["seen"][str(p)] = now
        if not dry:
            save_state(state)
            try:
                ntfy("Flatfox-watcher er i gang", f"{len(new)} eksisterende annoncer er markeret som set. Du får besked om nye.", tags=["white_check_mark"])
            except Exception as e:
                print("ntfy fejlede:", e)
        return 0

    print(f"{len(new)} nye")
    sent = 0
    for x in fetch_listings(new) if new else []:
        pk = str(x.get("pk"))
        ev, skip = evaluate(x, score_cfg)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if skip:
            print(pk, skip)
            state["seen"][pk] = now
            continue
        listing, meta, result = ev
        print(pk, result["verdict"], result["total"], meta.get("address"), result["hard"] or "")
        if result["verdict"] in ("send", "review"):
            title, msg, click, prio, tags = build_notification(x, listing, meta, result, special_flags(x))
            if dry:
                print("  [dry-run]", title, "\n  " + msg.replace("\n", "\n  "), "\n  ", click)
            else:
                try:
                    ntfy(title, msg, click, prio, tags)
                    sent += 1
                except Exception as e:
                    print("  ntfy fejlede, prøver igen næste kørsel:", e)
                    continue  # ikke markeret som set
        state["seen"][pk] = now
    if not dry:
        state.pop("last_error", None)
        save_state(state)
    print(f"{sent} notifikationer sendt")
    return 0


def dump():
    cfg, score_cfg = load_config()
    url = search_url(cfg)
    print("Søge-URL:", url)
    data = http_get_json(url)
    print("Svar-type:", type(data).__name__, "| nøgler:", list(data)[:10] if isinstance(data, dict) else f"liste med {len(data)}")
    pks = extract_pks(data)
    print("Antal pks:", len(pks))
    if isinstance(data, list) and data:
        print("Første pin:", json.dumps(data[0], ensure_ascii=False)[:400])
    if not pks:
        return 1
    for x in fetch_listings(pks[:3]):
        print("\n--- annonce", x.get("pk"))
        print("nøgler:", sorted(x.keys()))
        print("attributes:", [a.get("name") for a in x.get("attributes", [])])
        ev, skip = evaluate(x, score_cfg)
        if skip:
            print(skip)
            continue
        listing, meta, result = ev
        print("mapped:", json.dumps(listing, ensure_ascii=False))
        print("score:", result["total"], result["verdict"], result["hard"], result["warnings"])
        print("flags:", special_flags(x))
    return 0


SAMPLE = {
    "pk": 1, "offer_type": "RENT", "object_category": "APARTMENT", "zipcode": 8055, "latitude": 47.37, "longitude": 8.51,
    "public_address": "Höfliweg 9, 8055 Zürich", "url": "/en/flat/hoefliweg-9/1/", "price_display": 2300,
    "number_of_rooms": "2.5", "surface_living": 64, "floor": 4, "moving_date_type": "dat", "moving_date": "2027-02-01",
    "year_built": 1965, "description_title": "Penthouse with terrace",
    "description": "Bright apartment with terrace and kitchen with dishwasher. Please write IWILLVISIT in your message. The tenant sells the furniture.",
    "attributes": [{"name": "balconygarden"}, {"name": "washingmachine"}], "agency": {"name": "X AG"},
}


def selftest():
    cfg, score_cfg = load_config()
    ev, skip = evaluate(SAMPLE, score_cfg)
    assert ev and not skip, skip
    listing, meta, result = ev
    assert listing["dishwasher"] == "yes" and listing["balcony"] and listing["washing"] == "unit", listing
    flags = special_flags(SAMPLE)
    assert flags == {"code": "IWILLVISIT", "furniture": True}, flags
    title, msg, click, prio, tags = build_notification(SAMPLE, listing, meta, result, flags)
    assert "IWILLVISIT" in msg and "furniture" in msg and click.startswith("https://flatfox.ch"), msg
    print(title, "\n" + msg)
    for text, expect in [("Tauschwohnung in Zürich", True), ("Zeitlich befristet auf 3 Monate", True), ("Schöne 3-Zimmer-Wohnung", False)]:
        x = {**SAMPLE, "description": text, "description_title": ""}
        assert bool(SKIP_RE.search(listing_text(x))) == expect, text
    assert evaluate({**SAMPLE, "description": "Wohnung ohne Geschirrspüler"}, score_cfg)[0][2]["verdict"] == "out"
    assert evaluate({**SAMPLE, "zipcode": 8005, "description": "Kitchen with dishwasher"}, score_cfg)[0][0]["area"] == "kreis5"
    assert extract_pks([{"pk": 5}, {"pk": 6}]) == [5, 6] and extract_pks({"results": [{"pk": 7}]}) == [7]
    print("\nselftest ok")
    return 0


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--selftest":
        sys.exit(selftest())
    elif arg == "--dump":
        sys.exit(dump())
    elif arg == "--dry-run":
        sys.exit(run(dry=True))
    elif arg == "--test-notify":
        ntfy("Test fra Flatfox-watcher", "Hvis du ser den her, virker notifikationerne.", tags=["white_check_mark"])
        print("sendt")
    else:
        sys.exit(run())
