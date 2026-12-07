#!/usr/bin/env python3
"""Flatfox-watcher: henter nye lejeannoncer, scorer dem med flatscore.py og sender en ntfy-notifikation.

Sender aldrig noget til Flatfox. Du trykker selv på send.

Brug:
    python flatwatch.py               normal kørsel (bruges af GitHub Actions)
    python flatwatch.py --dump        vis hvad API'et returnerer og hvordan første annonce scores (ingen notifikation, ingen state)
    python flatwatch.py --dry-run     som normal kørsel, men uden notifikationer og uden at gemme state
    python flatwatch.py --test-notify send en testbesked til dit ntfy-topic
    python flatwatch.py --test-listing send 1-2 rigtige nuværende annoncer som "TEST ..." (rører ikke state)
    python flatwatch.py --preview <pk>  vis notifikationen for én annonce med rejsetid, også ved skip/out (sender ikke, rører ikke state)
    python flatwatch.py --selftest    offline-test af mapper, filtre og beskedudkast

Miljøvariabler: NTFY_TOPIC (påkrævet for notifikationer), NTFY_SERVER (valgfri, standard https://ntfy.sh)
"""
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import flatscore

HERE = Path(__file__).resolve().parent
STATE_PATH = HERE / "state" / "seen.json"
COMMUTE_PATH = HERE / "state" / "commute.json"
CONFIG_PATH = HERE / "config.json"
API = "https://flatfox.ch/api/v1"
TRANSPORT_API = "https://transport.opendata.ch/v1"
COMMUTE_PAUSE = 0.5  # sekunder mellem live-kald; API'et er rate-limited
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
DURATION_RE = re.compile(r"(\d+)d(\d+):(\d+):\d+$")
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


def parse_duration(s):
    """'00d00:43:00' -> 43 (hele minutter)."""
    d, h, m = map(int, DURATION_RE.match(s).groups())
    return d * 1440 + h * 60 + m


def next_tuesday(today=None):
    """Næste tirsdag efter i dag, aldrig i dag selv."""
    today = today or datetime.now(timezone.utc).date()
    return today + timedelta(days=(1 - today.weekday()) % 7 or 7)


def commute_min(lat, lon, dest, date):
    """Minutter med offentlig transport til dest ("lat,lon"), ankomst 08:00. None hvis opslaget fejler."""
    try:
        q = urllib.parse.urlencode({"from": f"{lat},{lon}", "to": dest, "date": date, "time": "08:00", "isArrivalTime": 1, "limit": 1})
        return parse_duration(http_get_json(f"{TRANSPORT_API}/connections?{q}")["connections"][0]["duration"])
    except Exception as e:  # netværk, ingen forbindelse, uventet format
        print("  rejsetid fejlede:", e)
        return None


def commute_times(x, cfg, cache):
    """Rejsetider for en annonce, cache først. Kun fuldt lykkede opslag caches, så fejl prøves igen."""
    pk = str(x.get("pk"))
    if pk in cache:
        return cache[pk]
    date = next_tuesday().isoformat()
    work = commute_min(x.get("latitude"), x.get("longitude"), cfg["commute"]["work"], date)
    time.sleep(COMMUTE_PAUSE)
    kat = commute_min(x.get("latitude"), x.get("longitude"), cfg["commute"]["kat"], date)
    times = {"work_min": work, "kat_min": kat}
    if work is not None and kat is not None:
        cache[pk] = times
    return times


def ntfy(title, message, click=None, priority=3, tags=None):
    """Et tryk på notifikationen åbner hele beskeden i ntfy-appen; click bliver kun til knappen "Åbn på Flatfox"."""
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print("[ntfy] NTFY_TOPIC mangler, springer notifikation over:", title)
        return False
    body = {"topic": topic, "title": title, "message": message, "priority": priority, "tags": tags or []}
    if click:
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


def haversine_km(lat1, lon1, lat2, lon2):
    """Afstand i luftlinje i km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


def map_listing(x, hb=None):
    """flatscore.from_flatfox plus nogle tilføjelser: Kreis 5, opvaskemaskine fra tekst og km i luftlinje til hb (lat, lon)."""
    listing, meta = flatscore.from_flatfox(x)
    lat, lon = x.get("latitude"), x.get("longitude")
    listing["hb_km"] = None if hb is None or lat is None or lon is None else round(haversine_km(lat, lon, *hb), 2)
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


POINT_LABELS = {"balcony": "balkon", "location": "beliggenhed", "distance": "HB-afstand", "price": "pris", "rent": "husleje", "size": "størrelse",
                "floor": "etage", "date": "indflytning", "building": "bygning", "standard": "standard"}


def points_line(result, score_cfg):
    """'Point: balkon 20/20, ...': point pr. del af scoren ud af delens maks (vægt omregnet til 100)."""
    weights = score_cfg["weights"]
    wsum = sum(weights[k] for k in result["parts"]) or 1
    f = lambda v: f"{round(v, 1):g}"  # samme afrunding for point og maks, så point aldrig overstiger maks
    return "Point: " + ", ".join(f"{POINT_LABELS[k]} {f(p['points'])}/{f(weights[k] * 100 / wsum)}" for k, p in result["parts"].items())


PLUS_AT, MINUS_AT = 0.75, 0.40  # rå score (0-1) fra og med/til og med hvilken en del bliver til et plus/minus
AREA_NAMES = {"wiedikon": "Wiedikon", "altwiedikon": "Alt-Wiedikon", "enge": "Enge", "altstetten": "Altstetten",
              "kreis4": "Kreis 4", "kreis5": "Kreis 5", "other": "uden for de fire"}
FIXED_WEIGHT = 10  # opvaskemaskine og elevator har ingen egen vægt i scoren; samme vægt som etage


DA_MONTHS = ("jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec")


def short_date(iso):
    """'2026-12-17T23:59:59+01:00' -> '17. dec' (datoen som i ISO-strengen, ingen tidszoneomregning)."""
    d = datetime.fromisoformat(iso)
    return f"{d.day}. {DA_MONTHS[d.month - 1]}"


def plus_minus(listing, result, score_cfg, limit=5):
    """(plusser, minusser): tekster til notifikationen, højst limit af hver.

    Hver del læses fra result["parts"][k]["score"]; samlede dele (beliggenhed, standard) ud fra deres delsignalers egen
    rå score og halv vægt. Plus ved >= PLUS_AT, minus ved <= MINUS_AT, ellers udeladt.
    Rangering: delens vægt gange afstanden fra grænsen, stærkest først."""
    wt, parts = score_cfg["weights"], result["parts"]
    L, rows = listing, []
    km, sqm, rent, fl = L.get("hb_km"), L.get("sqm"), L.get("rent"), L.get("floor")

    def add(weight, raw, plus, minus):  # plus/minus: tekst eller None
        rows.append((weight, raw, plus, minus))

    add(wt["balcony"], parts["balcony"]["score"], "Balkon", "Ingen balkon")
    area = L.get("area", "other")
    name = AREA_NAMES.get(area, area)
    add(wt["location"] / 2, score_cfg["area_scores"].get(area, 0) / 100, f"Godt område ({name})", f"Svagt område ({name})")
    for key, who, plus, minus in (("work_min", "arbejde", "Kort til arbejde", "Lang rejse til arbejde"),
                                  ("kat_min", "Katharina", "Kort til Katharina", "Lang rejse for Katharina")):
        if L.get(key) is not None:
            add(wt["location"] / 2, flatscore._commute_score(L[key]), f"{plus} ({L[key]} min)", f"{minus} ({L[key]} min)")
    if km is not None:
        add(wt["distance"], parts["distance"]["score"], f"Tæt på HB ({km:.1f} km)", f"Langt fra HB ({km:.1f} km)")
    if rent is not None and sqm:
        add(wt["price"], parts["price"]["score"], f"Billigt pr. m² ({rent / sqm:.0f} CHF)", f"Dyrt pr. m² ({rent / sqm:.0f} CHF)")
    if rent is not None:
        r = f"CHF {rent:,}".replace(",", "'")
        add(wt["rent"], parts["rent"]["score"], f"Lav husleje ({r})", f"Høj husleje ({r})")
    if sqm:
        add(wt["size"], parts["size"]["score"], f"Rummeligt ({sqm} m²)", f"Småt ({sqm} m²)")
    if fl is not None:
        add(wt["floor"], parts["floor"]["score"], f"God etage ({fl}. sal)", "Stueetage" if fl <= 0 else f"Etage {fl} uden elevator")
    if L.get("move_in"):
        add(wt["date"], parts["date"]["score"], f"God indflytningsdato ({L['move_in']})", f"Skæv indflytningsdato ({L['move_in']})")
    if L.get("building") in flatscore.BUILDING:
        label = L["building"].capitalize()
        add(wt["building"], parts["building"]["score"], label, label)
    add(wt["standard"] / 2, flatscore.WASHING.get(L.get("washing", "none"), 0), "Egen vaskemaskine", "Ingen vaskemaskine")
    add(wt["standard"] / 2, flatscore.LANDLORD.get(L.get("landlord", "mgmt"), 0.6), "Professionel udlejer", None)
    if L.get("dishwasher") == "yes":  # hårdt filter, ikke en del af scoren: ja er et plus
        add(FIXED_WEIGHT, 1.0, "Opvaskemaskine", None)
    if L.get("lift"):
        add(FIXED_WEIGHT, 1.0, "Elevator", None)

    plus = sorted(((w * (r - PLUS_AT), t) for w, r, t, _ in rows if t and r >= PLUS_AT), reverse=True)
    minus = sorted(((w * (MINUS_AT - r), t) for w, r, _, t in rows if t and r <= MINUS_AT), reverse=True)
    return [t for _, t in plus[:limit]], [t for _, t in minus[:limit]]


def build_notification(x, listing, meta, result, flags, score_cfg):
    """Ren tekst: titel, krop, klik-url, prioritet og ntfy-tags (ingen: emojien står i titlen).
    Kroppen er blokke adskilt af en tom linje: adresse, nøgletal, plusser, minusser, advarsler, rejsetid, kodeord/udkast."""
    verdict = result["verdict"]
    title = f"{'🏠' if verdict == 'send' else '🔍'} {result['total']:.0f}/100 · {'SEND' if verdict == 'send' else 'Tjek'}"
    fl = listing["floor"]
    rooms, sqm, rent = listing["rooms"], listing["sqm"], listing["rent"]
    facts = " · ".join([
        f"CHF {rent:,}".replace(",", "'") if rent else "CHF ?",
        f"{rooms:g} Zi" if rooms else "? Zi",
        f"{sqm} m²" if sqm else "? m²",
        "etage ?" if fl is None else "stue" if fl == 0 else f"{fl}. sal",
    ])
    plus, minus = plus_minus(listing, result, score_cfg)
    warns = list(result["warnings"])
    if meta.get("priority_lock_until"):
        warns.append(f"Prioritetslås til {short_date(meta['priority_lock_until'])}")
    w, k = listing.get("work_min"), listing.get("kat_min")
    q = lambda m: "?" if m is None else m
    hb = "?" if listing.get("hb_km") is None else f"{listing['hb_km']:.1f} km"
    travel = ("rejsetid ukendt" if w is None and k is None else f"dig {q(w)} min · Katharina {q(k)} min") + f" · HB {hb}"
    blocks = [
        meta.get("address") or "(adresse mangler)",
        facts,
        "\n".join("➕ " + t for t in plus),
        "\n".join("➖ " + t for t in minus),
        "\n".join("⚠️ " + t for t in warns),
        travel,
    ]
    if flags:
        lines = []
        if flags.get("code"):
            lines.append(f"✉️ Kodeord: {flags['code']}")
        if flags.get("furniture"):
            lines.append(("" if flags.get("code") else "🪑 ") + "Møbler/ablöse nævnt i annoncen")  # med kodeord er blokken ✉️
        lines.append(draft_message(x, flags))
        blocks.append("\n".join(lines))
    return title, "\n\n".join(b for b in blocks if b), meta["url"], (4 if verdict == "send" else 3), []


def evaluate(x, score_cfg, cfg=None, cache=None):
    """Scorer uden rejsetid. Kun hvis det giver send/review og cache er givet, slås rejsetid op og der scores igen."""
    reason = is_candidate(x)
    if reason:
        return None, f"skip: {reason}"
    listing, meta = map_listing(x, score_cfg["distance"].get("hb"))
    result = flatscore.score_listing(listing, score_cfg)
    if cache is not None and result["verdict"] in ("send", "review"):
        listing.update(commute_times(x, cfg, cache))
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


def load_commute(path=COMMUTE_PATH):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_commute(cache, path=COMMUTE_PATH):
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    tmp.replace(path)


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
    cache = load_commute()
    for x in fetch_listings(new) if new else []:
        pk = str(x.get("pk"))
        ev, skip = evaluate(x, score_cfg, cfg, cache)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if skip:
            print(pk, skip)
            state["seen"][pk] = now
            continue
        listing, meta, result = ev
        print(pk, result["verdict"], result["total"], meta.get("address"), result["hard"] or "",
              f"rejse {listing.get('work_min')}/{listing.get('kat_min')} min" if "work_min" in listing else "")
        if result["verdict"] in ("send", "review"):
            title, msg, click, prio, tags = build_notification(x, listing, meta, result, special_flags(x), score_cfg)
            print("  " + points_line(result, score_cfg))  # point står kun i loggen, ikke i beskeden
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
        save_commute(cache)
    print(f"{sent} notifikationer sendt")
    return 0


def test_listing():
    """Sender de bedste nuværende send/review-annoncer (og den bedste med særlige forhold) som "TEST ...".
    Rører hverken seen.json eller commute.json: rejsetid slås kun op for de 1-2 valgte, i en kasseret cache."""
    cfg, score_cfg = load_config()
    try:
        pks = extract_pks(http_get_json(search_url(cfg)))
        cands = []
        for x in fetch_listings(pks):
            ev, _ = evaluate(x, score_cfg)
            if ev and ev[2]["verdict"] in ("send", "review"):
                cands.append((ev[2]["total"], x))
    except Exception as e:
        print("FEJL:", e)
        return 1
    print(f"{len(pks)} annoncer i søgningen, {len(cands)} med send/tjek uden rejsetid")
    cands.sort(key=lambda c: -c[0])
    picks = cands[:1]
    flagged = next((c for c in cands if special_flags(c[1])), None)
    if flagged is None:
        print("ingen med særlige forhold lige nu")
    elif flagged not in picks:
        picks.append(flagged)
    sent = 0
    for _, x in picks:
        ev, _ = evaluate(x, score_cfg, cfg, {})
        listing, meta, result = ev
        if result["verdict"] not in ("send", "review"):
            print(x.get("pk"), "springes over: scorer", result["verdict"], "med rejsetid", result["hard"])
            continue
        title, msg, click, prio, tags = build_notification(x, listing, meta, result, special_flags(x), score_cfg)
        try:
            if ntfy("TEST " + title, msg, click, prio, tags):
                sent += 1
                print("sendt:", "TEST " + title, "| pk", x.get("pk"))
        except Exception as e:
            print("ntfy fejlede:", e)
    if not sent:
        print("FEJL: ingen testbesked sendt")
        return 1
    return 0


def preview(pk):
    """Henter én annonce, scorer den med rejsetid og printer notifikationen, også ved skip/out. Sender ikke og gemmer ikke:
    rejsetid slås op i en in-memory-kopi af cachen, som kasseres."""
    cfg, score_cfg = load_config()
    try:
        found = fetch_listings([int(pk)])
    except Exception as e:
        print("FEJL:", e)
        return 1
    if not found:
        print("FEJL: ingen annonce med pk", pk)
        return 1
    x, cache = found[0], dict(load_commute())
    ev, skip = evaluate(x, score_cfg, cfg, cache)
    if skip:
        print(pk, skip)
        return 1
    listing, meta, result = ev
    if "work_min" not in listing:  # evaluate() slår kun rejsetid op ved send/review; preview altid
        listing.update(commute_times(x, cfg, cache))
        result = flatscore.score_listing(listing, score_cfg)
    title, msg, click, prio, tags = build_notification(x, listing, meta, result, special_flags(x), score_cfg)
    print("verdict:", result["verdict"], result["total"], "| prioritet", prio)
    if result["hard"]:
        print("hårde filtre:", "; ".join(result["hard"]))
    print(f"\ntitel: {title}\n\n{msg}\n\nklik: {click}\n\n{points_line(result, score_cfg)}")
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


def selftest_commute(cfg, score_cfg):
    global http_get_json, COMMUTE_PAUSE
    real_get, real_pause = http_get_json, COMMUTE_PAUSE
    calls, mins = [], {cfg["commute"]["work"]: 18, cfg["commute"]["kat"]: 24}

    def fake(url, tries=3):
        calls.append(url)
        dest = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["to"][0]
        return {"connections": [{"duration": f"00d00:{mins[dest]:02d}:00"}]}

    def broken(url, tries=3):
        calls.append(url)
        raise RuntimeError("netværk nede")

    http_get_json, COMMUTE_PAUSE = fake, 0
    try:
        assert parse_duration("00d00:43:00") == 43 and parse_duration("00d01:05:00") == 65 and parse_duration("01d00:00:00") == 1440
        assert next_tuesday(datetime(2026, 12, 3).date()).isoformat() == "2026-12-08"  # torsdag
        assert next_tuesday(datetime(2026, 12, 8).date()).isoformat() == "2026-12-15"  # tirsdag: aldrig i dag
        # hårdt filter ved over 30 min, for hvert kontor for sig; præcis 30 er ok
        base = {**flatscore.ZENTRAL, "work_min": 30, "kat_min": 30}
        assert flatscore.score_listing(base, score_cfg)["verdict"] != "out"
        for key in ("work_min", "kat_min"):
            r = flatscore.score_listing({**base, key: 31}, score_cfg)
            assert r["verdict"] == "out" and "min over 30 min" in r["hard"][0], r
        # live opslag: send/review -> to kald, cachet, andet opslag rammer cachen
        cache = {}
        (listing, meta, result), _ = evaluate(SAMPLE, score_cfg, cfg, cache)
        assert len(calls) == 2 and f"date={next_tuesday().isoformat()}" in calls[0] and "time=08%3A00" in calls[0] and "isArrivalTime=1" in calls[0]
        assert (listing["work_min"], listing["kat_min"]) == (18, 24) and cache == {"1": {"work_min": 18, "kat_min": 24}}
        assert result["verdict"] in ("send", "review")
        assert "\n\ndig 18 min · Katharina 24 min · HB 2.4 km" in build_notification(SAMPLE, listing, meta, result, {}, score_cfg)[1]
        # cache-hit: ingen HTTP
        calls.clear()
        evaluate(SAMPLE, score_cfg, cfg, cache)
        assert calls == []
        # over 30 min efter opslag: scores ud
        mins[cfg["commute"]["work"]] = 45
        assert evaluate({**SAMPLE, "pk": 2}, score_cfg, cfg, {})[0][2]["verdict"] == "out"
        # halv fejl: kun det ene opslag lykkes -> intet caches, så det prøves igen
        cache = {}
        del mins[cfg["commute"]["kat"]]  # fake giver KeyError for kat
        evaluate({**SAMPLE, "pk": 5}, score_cfg, cfg, cache)
        assert cache == {}, cache
        # fejl: advarsel, ikke filtreret, intet caches, "rejsetid ukendt" i beskeden
        http_get_json, calls[:] = broken, []
        cache = {}
        (listing, meta, result), _ = evaluate(SAMPLE, score_cfg, cfg, cache)
        assert result["verdict"] in ("send", "review") and not result["hard"] and cache == {}
        assert any("Rejsetid" in w for w in result["warnings"]) and listing["work_min"] is None
        assert "\n\nrejsetid ukendt · HB 2.4 km" in build_notification(SAMPLE, listing, meta, result, {}, score_cfg)[1]
        # uparsbart svar tæller som fejl
        http_get_json = lambda url, tries=3: {"connections": []}
        assert evaluate({**SAMPLE, "pk": 3}, score_cfg, cfg, {})[0][0]["work_min"] is None
        # annoncer der scorer ud/skip eller frasorteres giver aldrig opslag
        http_get_json, calls[:] = fake, []
        poor = {**SAMPLE, "pk": 4, "floor": 0, "attributes": [], "price_display": 2500, "surface_living": 46, "year_built": 2015, "agency": None}
        for x in ({**SAMPLE, "description": "Wohnung ohne Geschirrspüler"}, {**SAMPLE, "price_display": 2600}, {**SAMPLE, "description": "Tauschwohnung"}, poor):
            ev, _ = evaluate(x, score_cfg, cfg, {})
            assert ev is None or ev[2]["verdict"] in ("out", "skip"), ev
        assert evaluate(poor, score_cfg, cfg, {})[0][2]["verdict"] == "skip"
        assert calls == [], calls
    finally:
        http_get_json, COMMUTE_PAUSE = real_get, real_pause


def selftest_points(score_cfg, listing, meta, result):
    """points_line er kun til loggen: den må ikke stå i beskeden, men skal stadig give point/maks pr. del."""
    assert "Point:" not in build_notification(SAMPLE, listing, meta, result, {}, score_cfg)[1]
    line = points_line(result, score_cfg)
    parts = re.findall(r"([A-Za-zæøå-]+) (\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)", line)
    assert line.startswith("Point: ") and "\n" not in line
    assert [p[0] for p in parts] == ["balkon", "beliggenhed", "HB-afstand", "pris", "husleje", "størrelse", "etage", "indflytning", "bygning", "standard"], line
    assert [float(p[2]) for p in parts] == [15.4, 15.4, 7.7, 11.5, 15.4, 7.7, 7.7, 7.7, 7.7, 3.8], line  # vægt * 100 / 130
    assert all(float(p[1]) <= float(p[2]) for p in parts) and parts[0][1] == "15.4", line  # SAMPLE har balkon
    assert parts[2][1] == "2.9", line  # SAMPLE ligger 2.44 km fra HB: score 0.373
    # maks følger den anvendte config: balkon 40 af sum 150 = 26.7
    heavy = {**score_cfg, "weights": {**score_cfg["weights"], "balcony": 40}}
    assert "balkon 26.7/26.7," in points_line(flatscore.score_listing(listing, heavy), heavy)
    for bw in range(1, 61):  # afrunding: point må aldrig overstige maks, uanset vægte
        cfg_w = {**score_cfg, "weights": {**score_cfg["weights"], "balcony": bw}}
        line = points_line(flatscore.score_listing(listing, cfg_w), cfg_w)
        assert all(float(a) <= float(b) for a, b in re.findall(r"(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)", line)), (bw, line)


def selftest_format(score_cfg, listing, meta, result):
    """Titel, blokrækkefølge og plus/minus-linjer."""
    title, msg, click, prio, tags = build_notification(SAMPLE, listing, meta, result, special_flags(SAMPLE), score_cfg)
    assert short_date("2026-12-17T23:59:59+01:00") == "17. dec" and short_date("2027-03-01") == "1. mar"
    assert "⚠️ Prioritetslås til 17. dec" in build_notification(SAMPLE, listing, {**meta, "priority_lock_until": "2026-12-17T23:59:59+01:00"}, result, {}, score_cfg)[1]
    assert re.fullmatch(r"[🏠🔍] \d+/100 · (SEND|Tjek)", title) and tags == [], (title, tags)
    assert title == f"{'🏠' if result['verdict'] == 'send' else '🔍'} {result['total']:.0f}/100 · {'SEND' if result['verdict'] == 'send' else 'Tjek'}"
    blocks = msg.split("\n\n")
    assert blocks[0] == "Höfliweg 9, 8055 Zürich" and blocks[1] == "CHF 2'300 · 2.5 Zi · 64 m² · 4. sal", blocks
    assert blocks[2].startswith("➕ ") and blocks[3].startswith("➖ ") and blocks[4].startswith("⚠️ "), blocks
    assert blocks[-1].startswith("✉️ Kodeord: IWILLVISIT\nMøbler/ablöse") and "🪑" not in blocks[-1] and "furniture" in blocks[-1], blocks[-1]
    assert "🪑 Møbler/ablöse" in build_notification(SAMPLE, listing, meta, result, {"furniture": True}, score_cfg)[1]
    assert "➕ Balkon" in msg and "➕ Opvaskemaskine" in msg and "➖ Langt fra HB (2.4 km)" in msg, msg
    assert "Point" not in msg and "➕ Elevator" not in msg
    # etage-tekst: stue og ukendt
    flo = lambda f: build_notification(SAMPLE, {**listing, "floor": f}, meta, result, {}, score_cfg)[1].split("\n\n")[1]
    assert flo(0).endswith("· stue") and flo(None).endswith("· etage ?") and flo(2).endswith("· 2. sal")
    # plusser/minusser: tærskler, tekster, grænse på 5 og rækkefølge
    pm = lambda limit=99, **kw: plus_minus({**listing, **kw}, flatscore.score_listing({**listing, **kw}, score_cfg), score_cfg, limit)
    assert "Elevator" in pm(lift=True)[0] and "Elevator" not in pm(lift=False)[0]
    assert "Ingen balkon" in pm(balcony=False)[1] and "Balkon" not in pm(balcony=False)[0]
    assert "Ingen vaskemaskine" in pm(washing="none")[1] and "Egen vaskemaskine" in pm(washing="unit")[0]
    assert "Småt (53 m²)" in pm(sqm=53)[1] and "Rummeligt (70 m²)" in pm(sqm=70)[0] and not any("m²)" in t for t in sum(pm(sqm=60), []) if t.startswith(("Småt", "Rummeligt")))
    assert "Dyrt pr. m² (44 CHF)" in pm(rent=2200, sqm=50)[1] and "Stueetage" in pm(floor=0)[1] and "Neubau" in pm(building="neubau")[1]
    assert "Altbau" in pm(building="altbau")[0] and "Tæt på HB (1.2 km)" in pm(hb_km=1.2)[0]
    assert "Kort til arbejde (15 min)" in pm(work_min=15)[0] and "Lang rejse for Katharina (28 min)" in pm(kat_min=28)[1]
    assert not any("Opvaskemaskine" in t for t in sum(pm(dishwasher="unknown"), []))
    many_p, many_m = pm(5, lift=True, balcony=True, building="altbau", hb_km=0.5, work_min=10, kat_min=10, washing="unit", landlord="mgmt", floor=3)
    assert len(many_p) == 5 and many_p[0] == "Balkon", many_p  # højeste vægt gange afstand fra grænsen først
    assert len(pm(5, balcony=False, hb_km=5, sqm=46, rent=2500, floor=0, building="neubau", washing="none", work_min=40, kat_min=40)[1]) == 5


def selftest_distance(score_cfg):
    hb = score_cfg["distance"]["hb"]
    assert haversine_km(*hb, *hb) == 0
    assert 0.99 < haversine_km(hb[0] + 0.009, hb[1], *hb) < 1.01  # 0.009 breddegrader er ca. 1 km
    (listing, meta, result), _ = evaluate(SAMPLE, score_cfg)
    assert listing["hb_km"] == 2.44 and result["parts"]["distance"]["score"] == 0.373, listing
    assert "➖ Langt fra HB (2.4 km)" in build_notification(SAMPLE, listing, meta, result, {}, score_cfg)[1]
    at = lambda km: flatscore.score_listing({**listing, "hb_km": km}, score_cfg)["parts"]["distance"]["score"]
    assert [at(km) for km in (1.5, 2.25, 3.0, 5.0)] == [1, 0.5, 0, 0]
    # uden koordinater: neutral 0.5, advarsel, og ingen HB-plus/minus i beskeden
    (listing, meta, result), _ = evaluate({**SAMPLE, "latitude": None, "longitude": None}, score_cfg)
    assert listing["hb_km"] is None and result["parts"]["distance"]["score"] == 0.5, listing
    assert any("HB" in w for w in result["warnings"]), result["warnings"]
    msg = build_notification(SAMPLE, listing, meta, result, {}, score_cfg)[1]
    assert "\n\nrejsetid ukendt · HB ?" in msg, msg
    assert "HB (" not in msg and "HB-afstand 3.8/7.7" in points_line(result, score_cfg), msg
    assert "Afstand til HB mangler" in msg
    # uden hb i config men med annoncens koordinater: samme neutrale udfald, intet crash
    no_hb = {**score_cfg, "distance": {k: v for k, v in score_cfg["distance"].items() if k != "hb"}}
    (listing, meta, result), _ = evaluate(SAMPLE, no_hb)
    assert listing["hb_km"] is None and result["parts"]["distance"]["score"] == 0.5, listing
    assert any("Afstand til HB mangler" in w for w in result["warnings"]), result["warnings"]


def selftest_ntfy():
    """Et tryk skal åbne ntfy, ikke Flatfox: intet "click" i JSON-kroppen, men stadig view-knappen."""
    import contextlib, io
    sent = []

    def fake_urlopen(req, timeout=None):
        sent.append((req.full_url, json.loads(req.data)))
        return contextlib.closing(io.BytesIO(b"{}"))

    real_open, real_env = urllib.request.urlopen, {k: os.environ.get(k) for k in ("NTFY_TOPIC", "NTFY_SERVER")}
    urllib.request.urlopen = fake_urlopen
    os.environ.update(NTFY_TOPIC="selftest-topic", NTFY_SERVER="http://ntfy.invalid")
    try:
        assert ntfy("t", "m", "https://flatfox.ch/x/", 4, ["house"]) is True
        assert ntfy("t2", "m2") is True
    finally:
        urllib.request.urlopen = real_open
        for k, v in real_env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    (url, body), (_, plain) = sent
    assert url == "http://ntfy.invalid/" and body["topic"] == "selftest-topic" and body["message"] == "m", sent
    assert "click" not in body and "click" not in plain and "actions" not in plain, sent
    assert body["actions"] == [{"action": "view", "label": "Åbn på Flatfox", "url": "https://flatfox.ch/x/"}], body


def selftest_testlisting(cfg, score_cfg):
    import contextlib, io, tempfile
    global http_get_json, ntfy, COMMUTE_PAUSE, STATE_PATH, COMMUTE_PATH
    saved = http_get_json, ntfy, COMMUTE_PAUSE, STATE_PATH, COMMUTE_PATH
    snap = lambda: [p.stat().st_mtime_ns if p.exists() else None for p in (STATE_PATH.parent, STATE_PATH, COMMUTE_PATH)]
    real_before = snap()  # save_commute() har COMMUTE_PATH som default-argument, så også de rigtige filer tjekkes
    plain = "Bright apartment with kitchen with dishwasher."
    mk = lambda pk, floor, desc=plain: {**SAMPLE, "pk": pk, "floor": floor, "description": desc}
    best = mk(11, 2)                                     # højest, ingen særlige forhold
    flag_lo, flag_hi = mk(12, 4, SAMPLE["description"]), mk(15, 3, SAMPLE["description"])
    low = mk(13, 0)                                      # lavest, ingen flag
    out = mk(14, 2, "Wohnung ohne Geschirrspüler. IWILLVISIT")  # flag, men out
    totals = {x["pk"]: evaluate(x, score_cfg)[0][2]["total"] for x in (best, flag_lo, flag_hi, low)}
    assert totals[11] > totals[15] > totals[12] > totals[13], totals
    assert evaluate(out, score_cfg)[0][2]["verdict"] == "out" and special_flags(out)
    calls, sent = [], []

    def make_get(listings):
        def fake(url, tries=3):
            calls.append(url)
            if "/pin/" in url:
                return {"results": [{"pk": x["pk"]} for x in listings]}
            if "/public-listing/" in url:
                return {"results": listings}
            return {"connections": [{"duration": "00d00:20:00"}]}
        return fake

    def run_case(listings):
        calls[:] = []
        sent[:] = []
        globals()["http_get_json"] = make_get(listings)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert test_listing() == 0
        transport = [u for u in calls if u.startswith(TRANSPORT_API)]
        return buf.getvalue(), transport

    with tempfile.TemporaryDirectory() as tmp:
        STATE_PATH, COMMUTE_PATH, COMMUTE_PAUSE = Path(tmp) / "seen.json", Path(tmp) / "commute.json", 0
        ntfy = lambda title, message, click=None, priority=3, tags=None: sent.append((title, message)) or True
        try:
            out_txt, transport = run_case([low, flag_lo, out, best, flag_hi])
            assert len(sent) == 2 and all(t.startswith("TEST ") for t, _ in sent), sent
            assert "pk 11" in out_txt and "pk 15" in out_txt and "pk 12" not in out_txt and "pk 14" not in out_txt, out_txt
            assert "IWILLVISIT" in sent[1][1] and "IWILLVISIT" not in sent[0][1], sent
            assert len(transport) == 4, transport  # 2 pr. valgt annonce, ingen for fejningen
            # ingen med særlige forhold: kun én annonce, to kald
            out_txt, transport = run_case([low, best])
            assert len(sent) == 1 and "ingen med særlige forhold lige nu" in out_txt and len(transport) == 2, (out_txt, transport)
            # den bedste har selv særlige forhold: sendes kun én gang
            out_txt, transport = run_case([flag_lo, low])
            assert len(sent) == 1 and len(transport) == 2 and "ingen med" not in out_txt, (out_txt, transport)
            # ntfy giver False (intet topic): ingen "sendt:", rc 1
            ntfy = lambda *a, **k: False
            calls[:] = []
            globals()["http_get_json"] = make_get([low, best])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                assert test_listing() == 1
            assert "sendt:" not in buf.getvalue() and "FEJL: ingen testbesked sendt" in buf.getvalue(), buf.getvalue()
            assert not STATE_PATH.exists() and not COMMUTE_PATH.exists() and not list(Path(tmp).iterdir())
        finally:
            http_get_json, ntfy, COMMUTE_PAUSE, STATE_PATH, COMMUTE_PATH = saved
    assert snap() == real_before, "test_listing rørte ved state/"


def selftest():
    cfg, score_cfg = load_config()
    ev, skip = evaluate(SAMPLE, score_cfg)
    assert ev and not skip, skip
    listing, meta, result = ev
    assert listing["dishwasher"] == "yes" and listing["balcony"] and listing["washing"] == "unit", listing
    flags = special_flags(SAMPLE)
    assert flags == {"code": "IWILLVISIT", "furniture": True}, flags
    title, msg, click, prio, tags = build_notification(SAMPLE, listing, meta, result, flags, score_cfg)
    assert "IWILLVISIT" in msg and "furniture" in msg and click.startswith("https://flatfox.ch"), msg
    print(title, "\n" + msg)
    for text, expect in [("Tauschwohnung in Zürich", True), ("Zeitlich befristet auf 3 Monate", True), ("Schöne 3-Zimmer-Wohnung", False)]:
        x = {**SAMPLE, "description": text, "description_title": ""}
        assert bool(SKIP_RE.search(listing_text(x))) == expect, text
    assert evaluate({**SAMPLE, "description": "Wohnung ohne Geschirrspüler"}, score_cfg)[0][2]["verdict"] == "out"
    assert evaluate({**SAMPLE, "zipcode": 8005, "description": "Kitchen with dishwasher"}, score_cfg)[0][0]["area"] == "kreis5"
    assert extract_pks([{"pk": 5}, {"pk": 6}]) == [5, 6] and extract_pks({"results": [{"pk": 7}]}) == [7]
    # området uden for de fire er ikke længere et hårdt filter (area_scores.other i config.json), men scorer lavere
    areas = {a: flatscore.score_listing({**listing, "area": a}, score_cfg) for a in ("wiedikon", "altwiedikon", "enge", "other")}
    assert areas["other"]["verdict"] != "out" and not any("uden for de fire" in h for h in areas["other"]["hard"]), areas["other"]
    assert all(areas[a]["total"] > areas["other"]["total"] for a in ("wiedikon", "altwiedikon", "enge")), {a: r["total"] for a, r in areas.items()}
    assert cfg["search"]["east"] == 8.60
    selftest_points(score_cfg, listing, meta, result)
    selftest_format(score_cfg, listing, meta, result)
    selftest_distance(score_cfg)
    selftest_ntfy()
    selftest_commute(cfg, score_cfg)
    selftest_testlisting(cfg, score_cfg)
    print("\nselftest ok")
    return 0


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--selftest":
        sys.exit(selftest())
    elif arg == "--preview":
        sys.exit(preview(sys.argv[2]) if len(sys.argv) > 2 else print("brug: --preview <pk>") or 2)
    elif arg == "--dump":
        sys.exit(dump())
    elif arg == "--dry-run":
        sys.exit(run(dry=True))
    elif arg == "--test-listing":
        sys.exit(test_listing())
    elif arg == "--test-notify":
        ntfy("Test fra Flatfox-watcher", "Hvis du ser den her, virker notifikationerne.", tags=["white_check_mark"])
        print("sendt")
    else:
        sys.exit(run())
