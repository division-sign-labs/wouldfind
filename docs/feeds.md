# How to compare feeds

Choose one input for each version of your feed. Use the same time period for both versions. Include days when nothing happened.

## Try a public RSS feed

Download Python Insider once. Compare two filters on the same titles and summaries. This step needs an internet connection for the download and no Exa account.

```sh
mkdir -p runs
curl -fsSL https://blog.python.org/rss.xml -o runs/python.xml
printf '%s\n' '{"name":"Full name","include":["Python 3.14"]}' > runs/full.json
printf '%s\n' '{"name":"Version","include":["3.14"]}' > runs/version.json
python3 -m wouldfind replay runs/python.xml runs/full.json runs/version.json
```

A single headline can list several Python versions. A filter that requires the exact phrase `Python 3.14` can miss a headline that lists another version first. Look through the added stories for false matches. The feed changes over time, so your counts will vary.

This tests two text filters after collection. To change which pages a search engine retrieves, [compare two Snapshot queries](snapshot.md).

## Review a single feed

```sh
python3 -m wouldfind feeds current.jsonl --html runs/current.html
python3 -m wouldfind replay history.jsonl current.json --events events.json --check
```

A single export shows the first date each ID appeared and the number of times it repeated. To count missed or late events, supply a separate list of expected events. Without an observation schedule a missing day could be a gap in the archive. Only Snapshot reports count days with no new links.

## Compare two exports

```sh
python3 -m wouldfind feeds old.csv new.csv --events events.json --html report.html
```

Each record represents an appearance in the feed. The tool sorts records by date and keeps the input order within a day. A single RSS file often contains only recent stories. Use a saved history if you need to measure an earlier period.

- JSON Lines uses one object per line. JSON uses an array of objects. CSV uses the same field names as column headers. Use UTF-8.
- Supply `date` as YYYY-MM-DD, `title` and either `id` or `url`. Optional fields are `source` and `text`.
- Use the same ID in both feeds for the same story. If you omit it, the exact URL becomes the ID. Give a new ID to a revision that deserves separate attention, even if the URL stays the same.
- RSS 2.0 uses the GUID or link. Atom uses the entry ID or link. Publication dates, or update dates when needed, stand in for observation dates. Times with offsets convert to UTC days. An undated entry needs a dated JSON or CSV export instead.
- The tool reads local files. It does not fetch URLs in feeds or render HTML in entries.

## Replay two rules

If you want to change the filter itself, give both versions the same archive. Include stories the original filter rejected. A record of published items alone cannot tell you what a looser filter would have added.

```sh
python3 -m wouldfind replay wouldfind/examples/history.jsonl \
  wouldfind/examples/current.json wouldfind/examples/fixed.json \
  --events wouldfind/examples/events.json --check
```

Here is one possible rule.

```json
{
  "name": "Release notes",
  "sources": ["API documentation", "Service status page"],
  "include": ["API", "request limit"],
  "exclude": ["tutorial"],
  "unique_by": "url",
  "limit_per_day": 5
}
```

Leave out any filter you do not need. An empty object keeps every record.

- `sources` matches whole source names without regard to capitalization.
- `include` keeps items with any phrase in the title or text. `exclude` rejects items with any excluded phrase. Both ignore capitalization.
- `unique_by` keeps the first appearance across the entire period for each exact `id`, `url` or `title`. It defaults to `none`. Take care with URL matching if a publisher updates a page in place.
- `limit_per_day` caps the number of items shown in one day. The first matching items win. An item blocked by the cap can appear on a later day.

## Decide which events mattered

Build this list separately from the output. Save it as `events.json`. The example below expects a launch and a later change. It treats one known story as unrelated.

```json
{
  "events": [
    {
      "name": "Public launch",
      "date": "2026-06-01",
      "deadline": "2026-06-02",
      "ids": ["release-note", "press-coverage"]
    },
    {
      "name": "Plan changed",
      "date": "2026-06-05",
      "ids": []
    }
  ],
  "irrelevant": ["unrelated-story"]
}
```

The first appearance of any matching ID counts for the event. Additional appearances count as repeats. Each ID belongs to at most one event. When an event has no matching records in either feed, include it with an empty list. It counts as a miss for both.

The event date is the first day you could have known the news. The deadline defaults to that date. An item on the deadline is on time. Late events count as found and are reported separately. A record before its event date signals an inconsistent test case.

Only IDs you mark as irrelevant count as irrelevant. Other unmatched items need review. Without labels, the tool simply compares IDs, first appearance dates and repeated IDs. It cannot infer all the events a feed should have caught.

## Read the report

The console lists every expected event and the first appearances that changed. The totals include all appearances. An earlier or later item shows the day difference between the two feeds. A changed item first appeared on the same day with different content or a different representative story.

- `--json` prints the complete report, including both timelines. The signed `days` field is the second date minus the first. A negative value means earlier.
- `--html report.html` writes a new local file. It will not overwrite an existing file.
- `--check` requires expected events. It exits with status 1 for a missed or late event in the second or only feed, even if the first feed also missed it. The command exits with status 2 for invalid input. A successful report without a check exits with status 0.

Keep private exports, prompts and reports in the ignored `runs/` folder.
