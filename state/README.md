# state

Watcher state written by the GitHub Actions run, not edited by hand.

- `seen.json`: IDs of Flatfox listings already handled, so each listing is
  notified once. Created by the first real run (which marks every existing
  listing as seen) and committed back by the workflow's "Gem state" step.

Delete `seen.json` to make the next run start over as a first run.
