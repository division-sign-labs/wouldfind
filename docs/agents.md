# Test a research agent

Measure the links that reach a reader. A search agent can run several queries, discard results, change direction or return nothing. For an expected update, the report separates two questions.

- Did any search return a page that covers the update?
- Did the agent put that page in the feed before the deadline?

## If you have logs

Export what your agent actually showed people. Use one row per appearance. Follow the [feed format](feeds.md) and use the date each item reached the reader.

```sh
python3 -m wouldfind feeds runs/agent.jsonl --events runs/events.json
python3 -m wouldfind feeds runs/current.jsonl runs/agent.jsonl --html runs/comparison.html
```

A feed export can tell you that an update was missing. To find out whether the agent saw the page and left it out, record the searches as well.

## Run a process against historical dates

Pass a query, a Python function, or two of either to `backtest`. For each date wouldfind calls your function with a `datetime.date` and a `search(query)` function. The search function sets the Snapshot date and returns a list of page dictionaries with URLs, titles and any highlights. It uses the same request settings and cache as the CLI.

This example reuses the two queries from the [quickstart](../README.md#quickstart). Finish the quickstart first so both sets of results are on disk. Then run this code from the repository root. The process checks a broad query and searches again only if the first query finds no Python Insider pages.

```python
import json
from pathlib import Path
from urllib.parse import urlsplit

from wouldfind import backtest
from wouldfind.report import to_html, to_text, write_report

current = "Python 3.14 release news"
follow_up = "Python 3.14 release news from Python Insider"


def official_posts(day, search):
    for query in (current, follow_up):
        pages = search(query)
        matches = [p for p in pages if urlsplit(p["url"]).hostname == "blog.python.org"]
        if matches:
            return matches
    return []


events = json.loads(Path("wouldfind/examples/python-release.json").read_text())
report = backtest(
    current,
    official_posts,
    names=[current, "Prefer posts from Python Insider"],
    days=7,
    end="2026-12-13",
    max_queries_per_day=2,
    labels=events,
)
print(to_text(report))
write_report("runs/agent.html", to_html(report))
```

To test the agent alone, use `backtest(official_posts, days=7, end="2026-12-13", labels=events)`. For two different agents, pass one function per feed. Use separate state for each agent.

## Connect your own research process

- Replace the search tool your agent uses with the supplied `search` function. The agent chooses the query. Wouldfind sets the cutoff to 00:00 UTC on that day.
- Return the pages or URLs you would publish. Return an empty list if there is nothing to show. Every selected URL must appear in that feed’s search results for that date. The report keeps the first appearance of each exact URL. Use saved exports if your agent sends revisions or deliberately republishes old links.
- Keep evaluation labels outside the agent. Give it the task and date. Do not tell it which future announcements the test checks.
- To display progress, pass `on_progress=callback`. After each feed runs for a day, wouldfind calls `callback(side, day, searches, selected)`. The last two numbers count the day's search calls and distinct selections.
- The runner executes your Python code directly. It cannot control outside tools, stored model knowledge or services that your code calls. Disable live browsing and isolate each run’s memory if you need a historical test.

## Control costs

By default the search function only reads cached responses. A missing response raises an error before any new Exa request. **Your callback still runs.** You control the model it calls and what that model costs.

To allow new Snapshot requests, set `EXA_API_KEY` in your shell or local `.env`. Pass both `go=True` and `max_usd` to `backtest`. The Exa budget covers both feeds together. The per-day search limit applies to each feed separately and defaults to four. A query shared by both feeds on the same day uses one saved response. Both feeds get credit for their logical search.

For example, seven days of one fixed query and up to two searches per day by an agent require at most 21 distinct requests at these settings. At $0.007 per request the estimated Exa cost is at most $0.147 before cache savings. Wouldfind checks the budget before each new request. The final charge depends on Exa.

A failed search stops the test, even if the agent catches the error. This prevents automatic retries from spending more and keeps a failed search from counting as a quiet day. You can reuse the successful searches when you rerun the test.

## Inspect the result

- `report["history"]` stores the queries, URLs returned and URLs selected for each date and feed.
- `report["searches"]` separates search counts from repeated results. The same URL can appear in many searches.
- `report["event_trace"]` shows when a listed URL first appeared in search and when it reached the feed. A retrieval miss can reflect the query, ranking or archive coverage. A selection miss means the agent saw a listed URL and left it out.
- `report["snapshot"]` includes cached requests, new requests and estimated Exa spend. Track model charges separately.

Use the keys `before` and `after` for two feeds, or `feed` for one. Keep reports private if they include sensitive searches.
