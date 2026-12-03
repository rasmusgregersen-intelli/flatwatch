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
