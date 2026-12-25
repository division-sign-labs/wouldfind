# Test searches, prompts and alerts

Run the examples from the repository root. For the feed backtest, see the [quickstart](../README.md).

## Compare two queries

Run `python3 -m wouldfind queries` to compare two hand-prepared result lists. The prompt replies below are also hand-written.

Suppose you need the official notices for a single brand’s grill brushes. The brand search also finds a gas grill. The product search also finds a competing brand. Both return three results.

```text
Shared URLs: 2   Only A: 1   Only B: 1
Only A #2  Cuisinart gas grill recalled
Only B #3  Walmart recalls Expert Grill brushes
```

Try the brand and product together. This drops the gas grill and keeps both notices about the brushes.

```sh
python3 -m wouldfind queries wouldfind/examples/brand.json wouldfind/examples/both.json --urls
```

To compare your own results, supply two JSON files shaped like [brand.json](../wouldfind/examples/brand.json). Use the same question, cutoff, provider and settings for both searches. You can also pass two saved Exa files that each contain a `request` and a `data` response with `results`. Save each query’s own response. A single response can’t tell you what a different search would have found.

The comparison uses exact URLs and keeps the first rank of each URL. If you know a page must survive a change, add `--require URL`. The command exits with status 1 if that URL is absent from the second search. Without a required page, the report shows differences and leaves the choice to you.

## Try two new searches

Preview the two requests before sending them.

```sh
python3 -m wouldfind queries --search "Cuisinart" "Cuisinart grill brush" --as-of 2026-10-31
```

This example uses the start of October 31 in UTC. Choose a date within your plan’s history. Omit `--as-of` to compare live searches.

To run the searches, set `EXA_API_KEY` in `.env` or in your shell and add `--go --out runs/run1` to the command. This sends two paid Exa Auto requests. Each asks for up to eight results with highlights. Choose a new output folder. If a request fails, earlier successful responses stay there. The tool never switches to live search on a Snapshot error.

Rerun the comparison for free with `python3 -m wouldfind queries runs/run1/a.json runs/run1/b.json`. Keep the files private if they contain sensitive queries or results.

- <https://exa.ai/docs/search/snapshot>
- <https://exa.ai/docs/admin/pricing>

## Compare two prompts

If the prompt writes the search query, run both versions on the same question with the same date and search budget. Compare their saved searches as above.

If the prompt reads the results, give both versions exactly the same evidence. In the example, one answer reports the number of brushes added to a recall. The other also gives the total, which is what the question asks.

```sh
python3 -m wouldfind prompts wouldfind/examples/prompt-a.json wouldfind/examples/prompt-b.json --require '3,625,800'
```

The command checks the saved question, date, ordered results, model and settings for differences. Include the model settings in each file so the tool can check them. It prints both answers. The optional check looks for exact text in the second answer. A matching number alone does not prove the answer is correct.

Use [prompt-a.json](../wouldfind/examples/prompt-a.json) as a template for saved outputs. To run two new prompts in your own Python code, pass a function that calls your model.

```python
import json
from pathlib import Path
from wouldfind.compare import run_prompts, compare_prompts


def test_prompts(ask, model):
    source = json.loads(Path("wouldfind/examples/both.json").read_text())
    source["task"] = "How many brushes did the expanded recall cover in total?"
    a, b = run_prompts(
        source,
        ["Give the number in the update.", "Give the total and the increase separately."],
        ask,
        model=model,
    )
    return a["output"], b["output"], compare_prompts(a, b)
```

For saved Exa results, load a capture as the source and add its question to the top-level `task` field first. Your function receives `ask(prompt, evidence_json, model, settings)` and returns the answer as a string. It controls any provider calls and costs. The tool passes identical evidence to each call. For a model that gives different answers on repeated runs, try each prompt several times.

## Test a monitor

A rule that sends one alert per topic removes four repeats in the example. It also hides the second notice about the same product. Try these two checks.

```sh
python3 -m wouldfind alerts --check topic
python3 -m wouldfind alerts --check official
```

The first exits with status 1. The second passes. The test requires an alert for the original recall and another for the expansion. It assumes the monitor saw each report on its publication date. It sends no messages.

For your own test, adapt [alert_example.py](../wouldfind/alert_example.py). Use actual observation dates. Keep a separate list of expected events and deadlines. Include events the search missed, even when they have no matching record. The first alert for each event determines whether it arrived on time. Later matches count as repeats. Unexpected alerts go to review.

The optional `from_searches` function in [alerts.py](../wouldfind/alerts.py) converts dated search results into records. It keeps one result per URL per day. Use individual records instead if same-day revisions matter.

## Run the tests

```sh
python3 -m unittest
```

The tool can also fetch web results from Exa. It has no scheduler or alert delivery service. Source URLs for the examples are in the JSON files and [alerts.csv](../wouldfind/examples/alerts.csv).
