# wouldfind

Backtest a change to the Exa query that powers your feed.

Run two queries against the same dates with Exa Snapshot. See which links the new query adds, which it drops and which it finds sooner. Give wouldfind a list of updates you care about and it can flag a miss even when both queries miss it.

## Quickstart

You maintain a feed for Python 3.14 releases. On December 8, 2026, Python Insider announced two versions in one post. Would adding the publisher’s name to your query help you find that post by December 10?

- **Feed A** uses `Python 3.14 release news`.
- **Feed B** uses `Python 3.14 release news from Python Insider`.
- **Target** is the [December 8 announcement](https://blog.python.org/2026/12/python-3153-31411/). The test looks for its exact URL.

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

[Exa Snapshot](https://exa.ai/docs/search/snapshot) requires a Developer, Growth or Enterprise plan. The free Starter plan excludes Snapshot. Put your own key in a file named `.env` in the directory where you run the command. Git ignores this file.

```dotenv
EXA_API_KEY=your_key_here
```

Run the same test with a 10-cent budget. Only `--go` authorizes new searches. The budget uses [Exa’s published Auto price](https://exa.ai/docs/admin/pricing). Exa determines the final charge.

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

Open `runs/report.html` to inspect the two timelines. Once all 14 searches are saved, the same test runs offline without a key. With a partial cache, the preview shows the cost of finishing it. Use a new filename for each HTML report.

## Test your own feed

Put your current query first and the proposed query second. Start with a week. The preview prints a command you can copy to run those exact dates.

```sh
python3 -m wouldfind snapshot "Acme product announcements" "Acme product launches and release notes" --days 7
```

Each feed shows a URL once, on the first day Exa returns it. Different articles about the same event count as separate links. Use an [event list](docs/snapshot.md#check-for-a-specific-update) to group them and set a deadline. Add `--check` to fail a build if Feed B misses a required update or finds it late.

The [Snapshot guide](docs/snapshot.md) covers dates, costs, saved responses and what the results can tell you.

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
