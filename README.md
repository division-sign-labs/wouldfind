# wouldfind

**Improve search queries and feeds by backtesting them with Exa Snapshot.**

We’re starting with search feeds. Replay a query or [your own research agent](docs/agents.md) on past dates. Test one feed or compare two side by side. See which links readers would have received each day and how much the searches would have cost. Supply a list of expected updates to see what each feed missed.

**We plan to train an open-source adaptive query model** that uses each search response to decide what to search for next. We could use wouldfind to evaluate it against a fixed set of queries. With the same search budget, which approach finds more expected updates on time?

<a name="next-steps"></a>
**Next steps for the model**

- [ ] Publish datasets from our research agent that show each round’s queries, results, and new facts. <https://github.com/division-sign-labs/wouldfind/issues/1>
- [ ] Release the model. It will filter results against your criteria and, on request, extract and reconcile facts across rounds. <https://github.com/division-sign-labs/wouldfind/issues/2>

## Quickstart

You maintain a feed for Python 3.14 releases. On December 8, 2026, Python Insider announced two versions in one post. Would adding the publisher’s name to your query help you find that post by December 10?

- **Feed A** uses `Python 3.14 release news`.
- **Feed B** uses `Python 3.14 release news from Python Insider`.
- **Target** is the exact URL of the December 8 announcement. <https://blog.python.org/2026/12/python-3153-31411/>

### Preview the searches for free

Use Python 3.9 or later. The preview needs no API key or extra packages.

```sh
git clone https://github.com/division-sign-labs/wouldfind.git
cd wouldfind
python3 -m wouldfind snapshot
```

The preview shows the queries, dates and estimated cost. On the first run you should see these lines.

```text
Dates: 2026-12-07 to 2026-12-13 at 00:00 UTC
Search: Exa Snapshot, up to 8 results per feed each day
Requests: 14 total, 0 cached, 14 new
Estimated cost: $0.098 for new searches
```

### Run the test with your Exa key

Exa Snapshot requires a Developer, Growth or Enterprise plan. The free Starter plan excludes Snapshot. See <https://exa.ai/docs/search/snapshot>.

Put your key in a file named `.env` in the directory where you run the command. Git ignores this file.

```dotenv
EXA_API_KEY=your_key_here
```

Run the same test with a 10-cent budget. Only `--go` authorizes new searches. The estimate uses Exa’s Auto price. Exa determines the final charge. See <https://exa.ai/docs/admin/pricing>.

```sh
python3 -m wouldfind snapshot --go --max-usd 0.10
```

Read the two dates under **Python 3.14.11 on Python Insider**. Each date is the first daily search that returned the target URL. A result after December 10 at 00:00 UTC counts as late. A miss means the URL never appeared in that feed’s top eight results during the test.

The rest of the report shows what else changed. Check the links you would lose before switching to Feed B.

### Replay the saved results for free

```sh
python3 -m wouldfind snapshot
python3 -m wouldfind snapshot --html runs/report.html
```

Open `runs/report.html` to see the two queries and results side by side. Once all 14 searches are saved, the same test runs offline without a key. With a partial cache, the preview shows the cost of finishing it. Use a new filename for each HTML report.

## Test one feed

Give wouldfind one query to see what a reader would get in a week.

```sh
python3 -m wouldfind snapshot "Acme product announcements" --days 7
```

The report separates the links present on day one from links first seen later. It counts days with no new links and shows which pages kept returning. A link that appears in 30 daily searches contributes one feed item and 29 repeat results.

## Compare two feeds

Put the current query first and the proposed query second. The preview prints a command you can copy to run the same dates.

```sh
python3 -m wouldfind snapshot "Acme product announcements" "Acme product launches and release notes" --days 7
```

| Where a link appears | If you switch from A to B |
| --- | --- |
| Only in A | You stop seeing this link. |
| Only in B | You start seeing this link. |
| In both | Compare the first dates to see which query found it sooner. |

Two articles can describe the same event. To measure misses, supply a separate [list of expected updates](docs/snapshot.md#check-for-a-specific-update) and the URLs that count for each one. Use `--check` to fail a build if the proposed or only feed misses a required update or finds it late.

The terminal shows progress and a short comparison. Use `--all` for every link, `--html runs/comparison.html` for a side-by-side report or `--json` for the data. See the [Snapshot guide](docs/snapshot.md) for details.

## Test an agent

If your agent chooses its own queries, pass it a dated search function through the [Python API](docs/agents.md). It can run follow-up searches and choose what to publish. The report separates pages the agent never retrieved from pages it found and left out.

If you already have logs, review one export or compare two.

```sh
python3 -m wouldfind feeds runs/agent.jsonl
python3 -m wouldfind feeds runs/current.jsonl runs/agent.jsonl
```

## Try it without an Exa account

The optional offline example compares two filters on the same seven saved posts. A fictional API provider announced a lower request limit only on its status page. The first command shows what a documentation-only feed misses. The second adds the status page.

```sh
python3 -m wouldfind demo
python3 -m wouldfind demo --fixed --check
```

## Other comparisons

- [Compare two feed exports or replay local filters](docs/feeds.md) using RSS, Atom, JSON, JSON Lines or CSV.
- [Compare two searches on a single date](docs/queries.md#compare-two-queries) to inspect changes in rank.
- [Compare two prompts](docs/queries.md#compare-two-prompts) on the same saved results.
- [Test alert rules](docs/queries.md#test-a-monitor) for missed updates and repeated notifications.

## Install the command

The source checkout works as is. To use `wouldfind` from any directory, install it in a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
wouldfind snapshot
```

Run the tests from the repository root with `python3 -m unittest`. They make no network requests.

## License

[MIT](LICENSE)
