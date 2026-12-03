# state

Watcher state written by the GitHub Actions run, not edited by hand.

- `seen.json`: IDs of Flatfox listings already handled, so each listing is
  notified once. Created by the first real run (which marks every existing
  listing as seen) and committed back by the workflow's "Gem state" step.
- `commute.json`: public-transport minutes to the two offices per listing pk
  (`{"<pk>": {"work_min": 18, "kat_min": 24}}`), from transport.opendata.ch.
  Looked up only for listings that would otherwise notify, and only cached when
  both lookups succeeded; failed lookups are retried. Created by the first run
  that needs a lookup and committed back by the workflow's "Gem state" step.

Delete `seen.json` to make the next run start over as a first run.
