"""Compare saved searches and reproduce an evidence set for a prompt test."""

import json
from hashlib import sha256


def results(raw):
    """Read an example file or an Exa {request, data} capture."""
    if "request" in raw:
        request = raw["request"]
        if raw.get("error") or raw["data"].get("error"):
            raise ValueError("The search failed. A failed request is not an empty result.")
        raw = {
            "task": raw.get("task", ""),
            "provider": "Exa",
            "query": request["query"],
            "as_of": request.get("contents", {}).get("snapshotAsOf"),
            "settings": {k: v for k, v in request.items() if k != "query"},
            "results": raw["data"]["results"],
        }
    if not isinstance(raw.get("results"), list):
        raise TypeError("Expected a list of results")
    for page in raw["results"]:
        if not isinstance(page.get("url"), str) or not page["url"].strip():
            raise ValueError("Each result needs a URL")
    return raw


def comparable(a, b, fields):
    for field in fields:
        if a.get(field) != b.get(field):
            raise ValueError(f"Different {field} values. Hold this fixed for this comparison.")


def ranked(bundle):
    by_url = {}
    for rank, page in enumerate(bundle["results"], 1):
        by_url.setdefault(page["url"], (rank, page))
    return by_url


def compare_queries(first, second):
    """Return shared URLs, rank changes and URLs unique to each request."""
    a, b = results(first), results(second)
    comparable(a, b, ("task", "as_of", "provider", "settings"))
    left, right = ranked(a), ranked(b)
    return {
        "only_a": [left[u] for u in left if u not in right],
        "only_b": [right[u] for u in right if u not in left],
        "shared": [(left[u], right[u]) for u in left if u in right],
    }


def freeze(source):
    """Use the same ordered evidence and question in both model calls."""
    bundle = results(source)
    if not bundle.get("task"):
        raise ValueError("Supply the question in task")
    return json.dumps(
        {k: bundle.get(k) for k in ("task", "as_of", "results")},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def run_prompts(source, prompts, ask, *, model, settings=None):
    """The caller supplies ask(prompt, frozen_json, model, settings) -> str."""
    frozen = freeze(source)
    captures = []
    for prompt in prompts:
        options = json.loads(json.dumps(settings or {}))
        output = ask(prompt, frozen, model, dict(options))
        if not isinstance(output, str):
            raise TypeError("ask must return a string")
        captures.append(
            dict(json.loads(frozen), prompt=prompt, output=output, model=model, settings=options)
        )
    return captures


def compare_prompts(a, b):
    for capture in (a, b):
        for key in ("model", "prompt", "output"):
            if not isinstance(capture.get(key), str) or not capture[key].strip():
                raise ValueError(f"Each prompt record needs a nonempty {key}")
    comparable(a, b, ("model", "settings"))
    frozen = freeze(a)
    if frozen != freeze(b):
        raise ValueError("Different evidence, dates or question. Reuse the same saved input.")
    return {"input": sha256(frozen.encode()).hexdigest(), "changed": a["output"] != b["output"]}
