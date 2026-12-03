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
