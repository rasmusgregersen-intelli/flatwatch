# Session

## Landed

- Quiz 2026-12-04 (HB filter): 3/3 right; missed: none; alignment: No, it matches.
- 2026-12-04 0a0f272, pushed: HB distance over `hard_filters.max_hb_km` 3.0 km is a hard filter (verdict out); exactly 3.0 stays, missing coordinates only warn. Owner got notifications at 3.1 and 3.5 km. Checks: `flatscore.py --selftest` "ok 75.5", `flatwatch.py --selftest` "selftest ok", new assert fails with the check removed, `evaluate()` on SAMPLE moved to 3.35 km -> out. Sonnet critic found nothing.
- Read this one: `0a0f272` `flatscore.py` (+11/-4), because it adds a hard filter that silently drops listings. Safety fact: the only notify path in run() is gated on verdict send/review (flatwatch.py:452, grep `verdict`), so out never sends.
- Quiz 2026-12-04 (bbox): 3/3 right; missed: none; alignment: No, it matches.
- 2026-12-04 3adbf6b, pushed: search box north edge 47.40 -> 47.41 (3 km around HB needs 47.4048). Checks: `flatwatch.py --selftest` "selftest ok"; live pins 299 with 47.41 vs 256 with 47.40, cap 400 (1 snapshot).
- Read this one: `3adbf6b` `config.json` (+1/-1), because it is the only diff and changes what the pull sees. Safety fact: pins stay under `max_count` 400, so nothing is truncated (live count 299, `load_config` + `search_url` on the real API).
- Quiz 2026-12-04: 2/3 right; missed: how the PLZ filter was lifted (f666693, config `area_scores.other` 40, the check in flatscore.py still exists); alignment: No, it matches.
- 2026-12-04 f666693, pushed: shorter ntfy notification (emoji title, plus/minus/warnings/travel/code blocks, Point line only in the log), `--preview <pk>`, HB distance 1.5-3.0 km, floor >= 2 with lift = 1.0, `area_scores.other` 40, search east 8.60. Checks: `flatscore.py --selftest` "ok 75.5", `flatwatch.py --selftest` "selftest ok", `--preview 86376567` review 62.9 (was out), state md5 unchanged.
- 2026-12-04 8c23eee, pushed: travel line always ends "· HB x.x km". Check: `flatwatch.py --selftest` "selftest ok"; GitHub test-listing run 47311702114 on 8c23eee sent 2 TEST notifications; the owner confirmed on the phone.
- Measurement 2026-12-04 (live API, 1 snapshot, 216 pins): 26 listings out on PLZ alone, 8 send/review-worthy; with east 8.60, 15 rescued, 3 pass the 30-min commute limit. First cron run on f666693 (47308735831): 36 new east-box pins, 0 notified.
- Read this one: `f666693` `flatwatch.py` (+224/-57 incl. selftest), because it replaces build_notification and adds plus_minus/--preview. Safety fact: every caller unpacks the same 5-tuple (grep `build_notification(`: 7 calls, signature line 319); the test-listing path ran green on GitHub (47311702114). The normal run() notify path (line 453) has not sent live yet.

## In flight

- assumption unchecked: the 43 extra north-strip pins are not in state/seen.json and may send a one-off batch of alerts (3adbf6b). Check: next cron run's log.
- assumption unchecked: the 'rejsetid fejlede' lines in `flatwatch.py --selftest` are deliberate failure cases, not a regression.
- assumption unchecked: `area_scores.other` 40 brings at most ~3 extra notifications a day (config.json, f666693). Check: count TEST-free notifications per day in the Actions logs after a week.
- assumption unchecked: code word + furniture together render as one ✉️ block (flatwatch.py build_notification); only the selftest covers it, no live listing seen.
- owner to read: f666693 config.json (how `other` 40 lifts the PLZ filter without code change).
- Note: ~/flatwatch is an old download without git; the repo is ~/projects/flatwatch.

## Stale notes fixed

- README.md HB sentence updated inside 0a0f272 (hard filter over 3,0 km); grep for 3,0 km / zero_km found nothing else stale.
- README.md: search box sentence now names the north edge 47,41.
- None needed: README.md was updated inside f666693 and 8c23eee (grep for 2.5 km, 4.0 km, 8.56, "forkert område", "Point:" found no stale line).
