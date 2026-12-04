# Questions

Open questions for the owner, one entry each, in this shape:

```
### N. <question in one line>
- Context: one line on where this came from.
- Recommended: the answer Claude would give, and why, in one or two lines.
- Flips if: the number or test that would change that answer.
- If unanswered: what happens by default.
```

## Open

## Answered

### 11. Should listings without coordinates be filtered out by the 3 km HB rule?
- Context: 0a0f272 made over 3 km a hard filter; hb_km is None when Flatfox gives no lat/lon.
- Recommended: no, keep them with the neutral score and the "Afstand til HB mangler" warning; a missing pin is not evidence of distance, and the commute filter already drops far-off ones.
- Flips if: such listings notify and turn out to be far away more than once.
- If unanswered: they stay in, with the warning.
- Answer (2026-12-04): keep with warning, as built in 0a0f272.

### 10. Widen the search box north from 47.40 to 47.41?
- Context: a 3 km circle around HB reaches 47.4048; 47.40 cut a 0.54 km cap.
- Recommended: yes; covers the full 3 km with ~0.6 km margin, live pins 256 -> 299 (cap 400).
- Flips if: pins approach max_count 400.
- If unanswered: north Wipkingen/Unterstrass stay outside the pull.
- Answer (2026-12-04): yes, applied in 3adbf6b, pushed.

### 9. Commit the HB-distance travel line and push it to main?
- Context: branch hb-line; travel line now ends "· HB 0.9 km" (or "HB ?").
- Recommended: yes; `selftest ok`, `ok 75.5`, `--preview 86605010` shows "dig 12 min · Katharina 19 min · HB 0.9 km".
- Flips if: the owner wants the distance on another line.
- If unanswered: stays uncommitted, phone keeps the old travel line.
- Answer (2026-12-04): commit and push.

### 8. Commit the notification/HB/elevator/PLZ change and push it to main?
- Context: branch notify-format in ~/projects/flatwatch-notify; owner asked to see a live preview before the commit.
- Recommended: yes, one commit, rebase on the Actions state commits, push to main so the next cron run uses it; selftests pass (`ok 75.5`, `selftest ok`) and `--preview 86376567` shows the new format.
- Flips if: the preview format is not what the owner wants.
- If unanswered: the change stays uncommitted and GitHub keeps running the old format.
- Answer (2026-12-04): commit and push.

### 6. What area score should listings outside the established PLZs get?
- Context: the PLZ hard filter fires only when the area score is 0; live check 2026-12-04 found 26 listings out on PLZ alone, 8 of them send/review-worthy.
- Recommended: `area_scores.other` = 40 in config.json: no hard filter, but the established areas (55-90) still lead by 2-5 total points; the 30-min commute filter does the cutting.
- Flips if: the rescued listings flood the phone (more than ~3 extra notifications a day).
- If unanswered: PLZ filter stays, listings east of the Limmat stay filtered out.
- Answer (2026-12-04): 40.

### 7. Widen the search box east from 8.56 to 8.60?
- Context: east=8.56 cuts Seefeld/Hirslanden/Witikon before scoring; widening adds 36 pins, 7 more send/review-worthy, but most fail Katharina's 30-min limit.
- Recommended: yes, 8.60; the commute filter removes the far ones, and only new listings cost transport lookups.
- Flips if: transport API errors or rate limits rise after widening.
- If unanswered: box stays at 8.56.
- Answer (2026-12-04): yes, 8.60.

### 1. Commit the travel-time change and push it to main?
- Context: the subagent's git commands were refused by the harness, so its finished change sits uncommitted in its worktree.
- Recommended: yes; both selftests pass (`selftest ok`, `ok 76.4`) and the live simulation made 48 transport calls, all for notify-worthy listings. The dry-run on GitHub needs the code pushed.
- Flips if: the diff review turns up a behaviour change outside the commute path.
- If unanswered: the change stays uncommitted and the workflow stays disabled.
- Answer (2026-12-03): yes, commit and push.

### 2. Which point is the Intellishore office on Manessestrasse?
- Context: /v1/locations gave only a street-level hit (47.369107,8.5282) with no house number.
- Recommended: give the house number so the lookup lands on the door; street-level can be a few hundred metres off, which matters near the 30-minute limit.
- Flips if: no listing's work_min is within ~3 minutes of 30 (today the max is 26).
- If unanswered: the street-level point stays.
- Answer (2026-12-03): street-level point is fine.

### 3. How to measure distance to Zürich HB?
- Context: the owner wants closeness to the main station to count in the score.
- Recommended: straight line (haversine) from the listing's coordinates to HB coordinates hardcoded in `config.json`; no API, no rate limit, no failure mode.
- Flips if: straight-line ranking disagrees with transit time for listings near the 2.5-4.0 km band.
- If unanswered: distance is not scored.
- Answer (2026-12-03): straight line (haversine), no API.

### 4. How does distance count?
- Context: distance could be folded into the location part or stand as its own part.
- Recommended: its own part "distance" with weight 10, so the Point line shows it; weights sum to 110 and points are still normalised to 100.
- Flips if: the added weight changes verdicts on listings the owner would have judged the other way.
- If unanswered: distance is not scored.
- Answer (2026-12-03): new part, weight 10 of 110.

### 5. Slope?
- Context: where the distance part gives full points and where it reaches zero.
- Recommended: 10 points up to 2.5 km, falling linearly to 0 at 4.0 km (`distance.full_km`, `distance.zero_km`).
- Flips if: listings the owner wants fall beyond the zero point.
- If unanswered: 2.5 km and 3.5 km.
- Answer (2026-12-03): 10 points up to 2.5 km, 0 at 4.0 km (owner moved the zero from 3.5 to 4 km so southern Altstetten keeps some points).
