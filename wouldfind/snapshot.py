"""Build one or two feeds from Exa Snapshot, one observation per day."""

import json
import os
import shlex
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from .compare import results
from .feeds import Item, label_index, parse_day
from .formats import read_json
from .progress import Progress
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


def dates(days, end):
    if type(days) is not int or days < 1:
        raise ValueError("--days must be positive")
    today = datetime.now(timezone.utc).date()
    last = parse_day(end) if end else today
    if last > today:
        raise ValueError("Use an end date in the past or today")
    try:
        first = last - timedelta(days=days - 1)
    except OverflowError as exc:
        raise ValueError("Invalid date range") from exc
    return [first + timedelta(days=i) for i in range(days)]


def plan(queries, days, end, folder):
    if len(queries) not in (1, 2) or len({q.strip() for q in queries}) != len(queries):
        raise ValueError("Provide one query or two different queries")
    window = dates(days, end)
    jobs = []
    for day in window:
        for side, query in enumerate(queries):
            payload = request(query, day.isoformat())
            jobs.append((side, day, payload, index_path(Path(folder), payload)))
    missing = sum(not path.is_file() for _, _, _, path in jobs)
    return jobs, {
        "start": window[0].isoformat(),
        "end": window[-1].isoformat(),
        "requests": len(jobs),
        "cached": len(jobs) - missing,
        "new_requests": missing,
        "estimated_usd": f"{AUTO_COST * missing:.3f}",
    }


def check_window(labels, first, last):
    _, expected, _ = label_index({} if labels is None else labels)
    for name, _, due in expected.values():
        if not first <= due <= last:
            raise ValueError(f"The check for {name} needs a deadline within the search dates")
    return expected


def as_item(page, day):
    url = page["url"]
    source = urlsplit(url).hostname or ""
    snippets = page.get("highlights") or []
    text = "\n".join(snippets) if isinstance(snippets, list) else str(snippets)
    return Item(url, day, page.get("title") or url, url, source, text)


class Store:
    """Share cached responses and a single spending limit across dates and feeds."""

    def __init__(self, folder, *, go=False, max_usd=None, send=call_exa):
        self.root = Path(folder)
        self.limit = _price(max_usd) if go and max_usd is not None else None
        if go and self.limit is None:
            raise ValueError("Set max_usd to limit new Exa searches")
        self.send = send
        self.spent = Decimal(0)
        self.key = None
        self.cached = self.new = 0

    def fetch(self, payload, path):
        if path.is_file():
            pages = validate(read_json(path), payload)
            self.cached += 1
            return pages
        if self.limit is None:
            raise ValueError("Missing saved search. No paid requests allowed.")
        if self.spent + AUTO_COST > self.limit:
            raise ValueError("Budget reached. Saved results are available for replay.")
        if self.key is None:
            self.key = exa_key()
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.root):
                pass
        response = self.send(payload, self.key)
        pack = {
            "request": payload,
            "data": response,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
        pages = validate(pack, payload)
        _save(path, pack)
        self.new += 1
        reported = response.get("costDollars") or {}
        amount = reported.get("total") if isinstance(reported, dict) else None
        self.spent += _price(amount) if amount is not None else AUTO_COST
        if self.spent > self.limit:
            raise ValueError("Reported cost exceeded the estimate. Stopped further searches.")
        return pages


class Observations:
    """Track repeated search hits separately from what a reader would see."""

    def __init__(self):
        self.calls = self.cached = self.hits = 0
        self.frequency = Counter()
        self.items = {}

    def record(self, pages, cached):
        self.calls += 1
        self.cached += int(cached)
        self.hits += len(pages)
        self.frequency.update(page["url"] for page in pages)

    def keep(self, item):
        self.items.setdefault(item.id, item)

    def stats(self):
        return {
            "calls": self.calls,
            "cached": self.cached,
            "new": self.calls - self.cached,
            "hits": self.hits,
            "frequency": dict(self.frequency),
        }


def build(jobs, info, *, max_usd=None, send=call_exa, stats=None, progress=None):
    """Fetch missing responses only. A fully cached comparison needs no credentials."""
    if info["new_requests"]:
        if max_usd is None or _price(max_usd) < _price(info["estimated_usd"]):
            raise ValueError(f"Supply --max-usd of at least {info['estimated_usd']} for this plan")
        for _, _, payload, path in jobs:
            if path.exists():
                validate(read_json(path), payload)
    store = Store(jobs[0][3].parent, go=bool(info["new_requests"]), max_usd=max_usd, send=send)
    feeds = [Observations() for _ in range(1 + max(job[0] for job in jobs))]
    names = ["Feed"] if len(feeds) == 1 else ["A", "B"]
    if progress:
        progress.start(info["cached"])
    try:
        for side, day, payload, path in jobs:
            if progress and not path.is_file():
                progress.searching(names[side], day)
            old = store.cached
            pages = store.fetch(payload, path)
            feed = feeds[side]
            feed.record(pages, store.cached > old)
            for page in pages:
                if page["url"] not in feed.items:
                    feed.keep(as_item(page, day))
            if progress:
                progress.advance(names[side], day, store.cached)
    except (Exception, KeyboardInterrupt):
        if progress:
            progress.finish(stopped=True)
        raise
    if progress:
        progress.finish()
    if stats is not None:
        stats.update(
            zip(
                ("feed",) if len(feeds) == 1 else ("before", "after"),
                (feed.stats() for feed in feeds),
            )
        )
    return [list(feed.items.values()) for feed in feeds]


def _inputs(args):
    if args.queries:
        if len(args.queries) > 2:
            raise ValueError(
                "Supply one query, two queries, or none for the Python release example"
            )
        labels = read_json(args.events) if args.events else None
        return [q.strip() for q in args.queries], args.days, args.end, labels
    if args.end or args.days != 7 or args.events:
        raise ValueError("Supply your own query to change the example dates or expected events")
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
    for flag in ("check", "all", "quiet"):
        if getattr(args, flag):
            command.append(f"--{flag}")
    return shlex.join([*command, "--go", "--max-usd", info["estimated_usd"]])


def snapshot(args):
    from .feed_cli import display

    queries, days, end, labels = _inputs(args)
    jobs, info = plan(queries, days, end, args.out)
    expected = check_window(labels, jobs[0][1], jobs[-1][1])
    if args.check and not expected:
        raise ValueError("--check needs at least one expected event")
    if args.html and Path(args.html).exists():
        raise ValueError("Choose a new path for the report")
    names = ["Feed"] if len(queries) == 1 else ["Feed A", "Feed B"]
    context = [
        *zip(names, queries),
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
    details = {
        "preview": preview,
        "queries": queries,
        "uncached_usd": f"{AUTO_COST * info['requests']:.3f}",
        **info,
    }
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
    stats = {}
    progress = Progress(info["requests"], quiet=args.quiet or args.json or not info["new_requests"])
    feeds = build(jobs, info, max_usd=args.max_usd, stats=stats, progress=progress)
    # A concurrent run may have supplied a cache entry since the preview.
    details["cached"] = sum(s["cached"] for s in stats.values())
    details["new_requests"] = sum(s["new"] for s in stats.values())
    details["estimated_usd"] = f"{AUTO_COST * details['new_requests']:.3f}"
    mode = "New Exa Snapshot results" if details["new_requests"] else "Offline replay"
    context.insert(0, ("Mode", mode))
    notes = ["Dates show the first daily search that returned each URL."]
    extra = {"snapshot": details, "context": context, "searches": stats}
    return display(
        args, feeds[0], feeds[1] if len(feeds) == 2 else None, labels, names, mode, notes, extra
    )


def register(subs):
    from .feed_cli import output_options

    parser = subs.add_parser(
        "snapshot",
        help="Backtest one feed or compare two with Exa Snapshot.",
        description="Provide one or two feed queries, or omit them for the Python release example.",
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
    parser.add_argument("--quiet", action="store_true", help="Hide search progress on stderr.")
    output_options(parser)
    parser.set_defaults(action=snapshot)
