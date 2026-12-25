# Test feeds with Exa Snapshot

A feed runs one query each day. For every date in the test, wouldfind requests up to eight results for each query. It records when each exact URL first appears. The test uses Exa’s stored pages and does not create a monitor or send alerts.

## Test one query

```sh
python3 -m wouldfind snapshot "Python 3.14 release news" --days 7
```

One query means one search per day. The first day gives you a starting list. Later days show only links the feed has not shown before. A day without any new links can still have search results. Expand the daily table in the HTML report to see those days.

## Follow a run

- While new searches run, the terminal shows completed searches, the current date and how many responses came from the cache. Use `--quiet` to hide progress. Progress goes to standard error and is off for `--json`.
- The final summary lists the first day, new links, repeat results and any missed or late updates. Use `--all` to print the complete link list. `--html` includes every link even when the terminal shows only a sample.
- **Repeat results** count every return of the same URL after the first, separately for each feed. **Repeat coverage** counts different IDs assigned to the same expected event. The report flags matching titles at different URLs for review. It ignores case and extra spaces when matching titles. It never merges them on title alone.
- The JSON fields `added` and `dropped` describe a switch from the first feed to the second over the full period. They mean only in B and only in A. They do not describe a page appearing or disappearing from the web. For labeled events, the first matching URL on each side determines the change.
- In a one-feed JSON report, `feed` contains totals and `entries` contains first appearances. With two feeds, use `before`, `after` and `changes`. In either case, `summary` contains the derived counts and `searches` includes exact URL frequencies.
- Without expected events, the CLI and HTML leave misses unknown. In JSON, check `expected` before interpreting the missed or late counts.

## Preview two queries

```sh
python3 -m wouldfind snapshot "Python 3.14 release news" "Python 3.14 release news from Python Insider" --days 7
```

With your own queries, the last date defaults to today in UTC. Set `--end YYYY-MM-DD` to fix the last date. Both endpoints count. The cutoff is the start of each day at 00:00 UTC. An afternoon announcement usually cannot appear until at least the following cutoff.

Omit both queries for the README test. It always runs December 7–13, 2026. Exa gives Developer and Growth accounts eight months of history. If the example dates fall outside your window, use two queries and a recent date range. Enterprise access depends on the stored history.

## Run the searches

1. Put `EXA_API_KEY=your_key_here` in `.env` in the current directory. You can copy [.env.example](../.env.example). A key in your shell takes precedence. The tool reads only this variable from the file.
2. Check the dates and estimate. A new week needs 14 Auto searches at $0.007 each, or $0.098. The preview reads no key and makes no network requests.
3. Copy the printed command. It includes the dates, `--go` and the budget for the missing searches. Set `--max-usd` to a smaller amount to stop before the first request if the estimate is too high.

The budget applies to this invocation. It uses Exa’s published price to decide whether to send each request. If Exa reports a higher charge, wouldfind counts it against the remaining budget. It cannot reverse a completed request. Exa determines the final charge.

The tool saves each successful response under `runs/snapshots/` by default. Use `--out runs/another-test` for a separate cache. The files contain your queries, titles, URLs and highlights. Keep them private. A failed request stops the run. The tool never retries automatically or switches to live search.

## Check for a specific update

List the events separately from the results. A URL missing from both queries would otherwise be invisible. For the README test, the [event file](../wouldfind/examples/python-release.json) contains the URL of the original Python Insider announcement.

```json
{
  "events": [
    {
      "name": "Python 3.14.11 on Python Insider",
      "date": "2026-12-08",
      "deadline": "2026-12-10",
      "ids": ["https://blog.python.org/2026/12/python-3153-31411/"]
    }
  ]
}
```

- **Date** is the first date the news was public.
- **Deadline** is the last acceptable daily search. It must be in the test window. It defaults to the event date.
- **IDs** are the exact URLs that count for that event. Add alternatives only if they would satisfy the same need. A copy on another site can count for a news feed. A feed for original announcements may require the publisher’s own page.

If a feed returns a listed URL in a different form, such as `http` instead of `https`, a leading `www.`, a trailing slash or `utm_` tracking parameters, the report lists it under **Possible label mismatches**. It still counts as a miss. Add that form to `ids` if it should count.

The long form below does the same comparison as the README example. Once you have saved those results, you can change the event file or deadline and score the feeds again for free.

```sh
python3 -m wouldfind snapshot \
  "Python 3.14 release news" "Python 3.14 release news from Python Insider" \
  --days 7 --end 2026-12-13 --events wouldfind/examples/python-release.json --check
```

With `--check`, status 0 means the proposed or only feed found every required event by its deadline. Status 1 means at least one miss or late result. Status 2 means the test could not run, including a preview with missing responses. Without `--check`, a successful comparison exits with status 0 even when a feed misses an event.

## Read the results

- **Only in A** lists links that disappear if you switch to B. **Only in B** lists additions. Among links in both feeds, compare the first dates.
- An event counts once when the first acceptable URL appears. Extra matching URLs count as repeats. Other URLs need review unless you explicitly label them irrelevant.
- A miss means none of the accepted URLs appeared in the returned results. The page could be absent from Exa’s archive or outside the first eight. A matching URL alone cannot prove the page contained a particular fact.
- The first search date is an observation at a daily cutoff. It cannot tell you the exact time an alert would have reached a reader. Treat the first day as the starting list of links. Some may have existed long before the test.
- A change to an existing page may keep the same URL. To test separate revisions, use a [dated feed export](feeds.md) with a different ID for each revision.

## Repeat a test without paying twice

Run with the same queries, dates and folder without `--go`. With a full cache, wouldfind runs offline without a key. With missing responses, it previews only the new cost. If you change one query and keep the dates fixed, the other query’s saved results still apply.

Use `--json` to inspect the first appearance of each URL in each feed. Use `--html runs/report.html` to write a standalone report. Choose a new filename each time. To request fresh results, choose a new cache folder. Exa may return different rankings or highlights on a later request for the same date.

## Sources

- Snapshot access, cutoffs and limitations are at <https://exa.ai/docs/search/snapshot>.
- Exa lists the Auto search price at <https://exa.ai/docs/admin/pricing>.
- Python Insider published the release announcement at <https://blog.python.org/2026/12/python-3153-31411/>.
