"""Build two feeds from Exa Snapshot, one observation per day."""

import json
import os
import shlex
import tempfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from .compare import results
from .feeds import Item, label_index, parse_day
from .formats import read_json
from .search import call_exa, exa_key, request

AUTO_COST = Decimal("0.007")
EXAMPLE_QUERIES = ("Python 3.14 release news", "Python 3.14 release news from Python Insider")
EXAMPLE_END = "2026-12-13"


def index_path(root, payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return root / (sha256(raw).hexdigest() + ".json")


def validate(pack, payload):
    if pack.get("request") != payload:
        raise ValueError("Cached request does not match the planned search")
    if pack.get("data", {}).get("warnings") or pack.get("data", {}).get("notices"):
        raise ValueError("Exa flagged a response. Stopped without falling back to live search.")
    return results(pack)["results"]


def _save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, delete=False, encoding="utf-8"
    ) as f:
        temp = Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.link(temp, path)  # Never replace a concurrent capture.
        finally:
            temp.unlink(missing_ok=True)


def _price(value):
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Expected a nonnegative dollar amount") from exc
    if not result.is_finite() or result < 0:
        raise ValueError("Expected a nonnegative dollar amount")
    return result


def plan(queries, days, end, folder):
    if len(queries) != 2 or queries[0].strip() == queries[1].strip():
        raise ValueError("Provide two different queries")
    if days < 1:
        raise ValueError("--days must be positive")
    last = parse_day(end) if end else datetime.now(timezone.utc).date()
    try:
        first = last - timedelta(days=days - 1)
    except OverflowError as exc:
        raise ValueError("Invalid date range") from exc
    if last > datetime.now(timezone.utc).date():
        raise ValueError("Use an end date in the past or today")
    jobs = []
    for i in range(days):
        day = first + timedelta(days=i)
        for side, query in enumerate(queries):
            payload = request(query, day.isoformat())
            path = index_path(Path(folder), payload)
            jobs.append((side, day, payload, path))
    missing = sum(not path.is_file() for _, _, _, path in jobs)
    return jobs, {
        "start": first.isoformat(),
        "end": last.isoformat(),
        "requests": len(jobs),
        "cached": len(jobs) - missing,
        "new_requests": missing,
        "estimated_usd": f"{AUTO_COST * missing:.3f}",
    }


def build(jobs, info, *, max_usd=None, send=call_exa):
    """Fetch missing responses only. A fully cached comparison needs no credentials."""
    key = None
    if info["new_requests"]:
        if max_usd is None or _price(max_usd) < _price(info["estimated_usd"]):
            raise ValueError(f"Supply --max-usd of at least {info['estimated_usd']} for this plan")
        # Catch a corrupt partial cache or an invalid destination before a paid request.
        for _, _, payload, path in jobs:
            if path.exists():
                validate(read_json(path), payload)
        key = exa_key()
        root = jobs[0][3].parent
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=root):
            pass
    feeds, seen = [[], []], [set(), set()]
    spend = Decimal(0)
    for side, day, payload, path in jobs:
        if path.is_file():
            pages = validate(read_json(path), payload)
        else:
            if key is None or spend + AUTO_COST > _price(max_usd):
                raise ValueError("Budget reached or cache changed. Preview again to resume.")
            response = send(payload, key)
            pack = {
                "request": payload,
                "data": response,
                "observed_at": datetime.now(timezone.utc).isoformat(),
            }
            pages = validate(pack, payload)
            _save(path, pack)
            reported = response.get("costDollars") or {}
            amount = reported.get("total") if isinstance(reported, dict) else None
            spend += _price(amount) if amount is not None else AUTO_COST
            if spend > _price(max_usd):
                raise ValueError("Reported cost exceeded the estimate. Stopped further searches.")
        for page in pages:
            url = page["url"]
            if url in seen[side]:
                continue
            seen[side].add(url)
            source = urlsplit(url).hostname or ""
            snippets = page.get("highlights") or []
            text = "\n".join(snippets) if isinstance(snippets, list) else str(snippets)
            feeds[side].append(Item(url, day, page.get("title") or url, url, source, text))
    return feeds


def _inputs(args):
    if args.queries:
        if len(args.queries) != 2:
            raise ValueError("Supply both queries, or omit both for the Python release example")
        labels = read_json(args.events) if args.events else None
        return [q.strip() for q in args.queries], args.days, args.end, labels
    if args.end or args.days != 7 or args.events:
        raise ValueError("Supply two queries to change the example dates or expected events")
    events = Path(__file__).parent / "examples" / "python-release.json"
    return list(EXAMPLE_QUERIES), 7, EXAMPLE_END, read_json(events)


def _run_command(args, info):
    """Return a copyable command, pinning relative dates to this preview."""
    command = ["python3", "-m", "wouldfind", "snapshot"]
    if args.queries:
        command.extend([*args.queries, "--days", str(args.days), "--end", info["end"]])
    if args.out != "runs/snapshots":
        command.extend(["--out", args.out])
    if args.events:
        command.extend(["--events", args.events])
    if args.html:
        command.extend(["--html", args.html])
    if args.check:
        command.append("--check")
    return shlex.join([*command, "--go", "--max-usd", info["estimated_usd"]])


def snapshot(args):
    from .feed_cli import display

    queries, days, end, labels = _inputs(args)
    _, expected, _ = label_index({} if labels is None else labels)
    if args.check and not expected:
        raise ValueError("--check needs at least one expected event")
    if args.html and Path(args.html).exists():
        raise ValueError("Choose a new path for the report")
    jobs, info = plan(queries, days, end, args.out)
    for name, _, due in expected.values():
        if not jobs[0][1] <= due <= jobs[-1][1]:
            raise ValueError(f"The check for {name} needs a deadline within the search dates")
    context = [
        ("Feed A", queries[0]),
        ("Feed B", queries[1]),
        ("Dates", f"{info['start']} to {info['end']} at 00:00 UTC"),
        ("Search", "Exa Snapshot, up to 8 results per feed each day"),
    ]
    if not args.queries:
        event = labels["events"][0]
        context[:0] = [
            ("Goal", "Which query finds the Python 3.14.11 release post by December 10?"),
            ("Target", event["ids"][0]),
            ("Published", event["date"]),
            ("Deadline", event["deadline"] + " at 00:00 UTC"),
        ]
    elif expected:
        context.append(("Targets", f"{len(expected)} expected events from {args.events}"))
    context.extend(
        [
            (
                "Requests",
                f"{info['requests']} total, {info['cached']} cached, {info['new_requests']} new",
            ),
            ("Estimated cost", f"${info['estimated_usd']} for new searches"),
            ("Cache", args.out),
        ]
    )
    preview = bool(info["new_requests"] and not args.go)
    details = {"preview": preview, "queries": queries, **info}
    if preview:
        if args.json:
            print(json.dumps({**details, "events": (labels or {}).get("events", [])}, indent=2))
        else:
            print("Mode: Preview. No requests sent.")
            for key, value in context:
                print(f"{key}: {value}")
            print("\nKey: Set EXA_API_KEY in .env or your shell. Snapshot needs a paid plan.")
            print("Run:", _run_command(args, info))
        return 2 if args.check else 0
    a, b = build(jobs, info, max_usd=args.max_usd)
    mode = "New Exa Snapshot results" if info["new_requests"] else "Offline replay"
    context.insert(0, ("Mode", mode))
    notes = ["Dates show the first daily search that returned each URL."]
    left, right = ({item.id: item.day for item in feed} for feed in (a, b))
    shared = left.keys() & right.keys()
    urls = {
        "only_a": len(left.keys() - right.keys()),
        "only_b": len(right.keys() - left.keys()),
        "shared": len(shared),
        "b_earlier": sum(right[url] < left[url] for url in shared),
        "b_later": sum(right[url] > left[url] for url in shared),
    }
    extra = {"snapshot": details, "context": context, "urls": urls}
    return display(args, a, b, labels, ("Feed A", "Feed B"), mode, notes, extra)


def register(subs):
    from .feed_cli import output_options

    parser = subs.add_parser(
        "snapshot",
        help="Backtest two queries with daily Exa Snapshot searches.",
        description="Provide two feed queries or omit both for the Python release example.",
    )
    parser.add_argument("queries", nargs="*", metavar="QUERY", help="Current and proposed queries.")
    parser.add_argument(
        "--days", type=int, default=7, help="Number of daily cutoffs, including the end date."
    )
    parser.add_argument(
        "--end", help="Last cutoff in YYYY-MM-DD. Custom queries default to today UTC."
    )
    parser.add_argument(
        "--out", default="runs/snapshots", help="Directory for private search captures."
    )
    parser.add_argument("--go", action="store_true", help="Allow new paid search requests.")
    parser.add_argument(
        "--max-usd", help="Budget for missing searches at the advertised base price."
    )
    parser.add_argument("--events", help="Optional labels. Use exact URLs as IDs.")
    output_options(parser)
    parser.set_defaults(action=snapshot)
