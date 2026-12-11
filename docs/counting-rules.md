# Counting rules, and the 13 signals

| Rule | How it works |
|---|---|
| Period | `[from, to)` in UTC dates, 7 to 31 days long. The baseline is the 8 periods of that length before it. So a first sync of the default 150 days covers a period of up to 16 days that ends at the sync. For a longer or older one, the refusal says how many days of history to sync. |
| A person | Not a deleted account, not a Bot account, no login ending in `[bot]`, and not in the TOML bot list. |
| Eligible pull request | By a person, not a draft now, and opened for review. |
| Opened for review | The ready-for-review time if it opened as a draft; otherwise its creation time. |
| First review | The earliest review by another person at or after the open time, and not after a merge or close. |
| Which period | A duration belongs to the period its pull request opened in. A count belongs to its event's period. |
| Review pairs | Each reviewer counts once per pull request, on any pull request, whoever wrote it. |
| Later events | The finding ignores events after the last sync started. So a finding barely shifts while a sync runs. |
| Text | The store holds no title, description, comment or file path. File paths set two flags, and then go. |
| Status | `unusual` at a score of 5.0 or more, either way. `borderline` from 3.5, and `usual` below. A median or a share of fewer than 10 items is `too_few`. So is a baseline with fewer than 6 values. With issues turned off, the two issue signals are `not_available`. |

The 13 signals:

- pull requests opened, and pull requests merged;
- the median time to merge, the median wait for a first review, and the median time from first review to merge;
- reviews done, active reviewers, and the share of review pairs by the two busiest reviewers;
- the share of merges with no review before them, and the share of reviews by bots;
- the median change size;
- issues opened, and issues closed.
