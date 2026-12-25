"""Run with python3 -m wouldfind from the folder containing README.md."""

import argparse
import json
import sys
from pathlib import Path

from . import feed_cli, snapshot
from .compare import compare_prompts, compare_queries, ranked, results

EXAMPLES = Path(__file__).resolve().parent / "examples"


def load_pair(files, defaults):
    if not files:
        files = [EXAMPLES / name for name in defaults]
        print("Offline example. These are hand-prepared records.")
    if len(files) != 2:
        raise ValueError("Provide both input files or neither.")
    return [json.loads(Path(path).read_text(encoding="utf-8")) for path in files]


def label(page):
    return page.get("title") or page["url"]


def queries(args):
    if args.search:
        from .search import capture_pair

        if args.files:
            raise ValueError("Use saved files or --search, not both")
        args.files = capture_pair(args.search, args.as_of, args.out, go=args.go)
        if args.files is None:
            return 0
    elif args.go or args.out or args.as_of is not None:
        raise ValueError("--go, --out and --as-of require --search")
    a, b = map(results, load_pair(args.files, ["brand.json", "product.json"]))
    diff = compare_queries(a, b)
    print(f"A: {a['query']}\nB: {b['query']}")
    if a.get("as_of"):
        print("Cutoff:", a["as_of"])
    else:
        print("No fixed cutoff. The search index might have changed.")
    if not a.get("task"):
        print("Check that both queries target the same question.")
    print(
        f"Shared URLs: {len(diff['shared'])}   Only A: {len(diff['only_a'])}   Only B: {len(diff['only_b'])}"
    )
    for key, name in (("only_a", "Only A"), ("only_b", "Only B")):
        for rank, page in diff[key]:
            print(f"{name} #{rank}  {label(page)}")
            if args.urls:
                print(page["url"])
    for (old, left), (new, right) in diff["shared"]:
        changes = [k for k in ("title", "text", "highlights") if left.get(k) != right.get(k)]
        note = "  Changed: " + ", ".join(changes) if changes else ""
        print(f"Both #{old} -> #{new}  {label(right)}{note}")
        if args.urls:
            print(right["url"])
    missing = [url for url in args.require if url not in ranked(b)]
    for url in missing:
        print("Missing from B:", url)
    return int(bool(missing))


def prompts(args):
    a, b = load_pair(args.files, ["prompt-a.json", "prompt-b.json"])
    diff = compare_prompts(a, b)
    print(f"Same question and {len(a['results'])} saved records. Input ID {diff['input'][:12]}")
    print(a["task"])
    for name, capture in [("A", a), ("B", b)]:
        print(f"{name}: {capture['prompt']}\n   {capture['output']}")
    print("Output changed." if diff["changed"] else "Same output.")
    for required in args.require:
        if required not in b["output"]:
            print("Missing from B:", required)
    return int(any(required not in b["output"] for required in args.require))


def alerts(args):
    from .alert_example import RULES, load_records, required_events
    from .alerts import replay

    records, events = load_records(), required_events()
    runs = {n: replay(rule, records, events) for n, rule in RULES.items()}
    for name, r in runs.items():
        print(
            f"{name:<8}  {len(r.sent)} sent   {len(r.on_time)}/{len(events)} on time   "
            f"{len(r.repeats)} repeats   {len(r.review)} for review"
        )
    for name, r in runs.items():
        for kind, group in (("MISSED", r.missed), ("LATE", r.late)):
            for event in group:
                print(f"{kind}  {name}  {event.first_day}  {event.name}")
    return int(bool(args.check) and not runs[args.check].passed)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="wouldfind",
        description="Backtest one or two feeds with Exa Snapshot. Run without arguments to preview the example.",
    )
    subs = parser.add_subparsers(dest="command", required=True)
    feed_cli.register(subs)
    snapshot.register(subs)
    for name, action, obj in (("queries", queries, "URL"), ("prompts", prompts, "text")):
        cmd = subs.add_parser(name, help=f"Compare saved {name} or run an offline example.")
        cmd.add_argument("files", nargs="*", help="Two JSON files, A then B")
        cmd.add_argument(
            "--require",
            action="append",
            default=[],
            help=f"Exit 1 if B lacks this exact {obj}. Repeatable.",
        )
        if name == "queries":
            cmd.add_argument(
                "--search", nargs=2, metavar=("A", "B"), help="Preview two new Exa queries"
            )
            cmd.add_argument("--go", action="store_true", help="Send the two paid search requests")
            cmd.add_argument("--out", help="New folder for the two raw responses")
            cmd.add_argument("--as-of", help="Snapshot cutoff date, YYYY-MM-DD in UTC")
            cmd.add_argument("--urls", action="store_true", help="Show full URLs")
        cmd.set_defaults(action=action)
    cmd = subs.add_parser("alerts", help="Replay the alert example.")
    cmd.add_argument(
        "--check", choices=("topic", "url", "official"), help="Exit 1 for a missing or late event."
    )
    cmd.set_defaults(action=alerts)
    args = parser.parse_args((sys.argv[1:] if argv is None else argv) or ["snapshot"])
    try:
        return args.action(args)
    except KeyboardInterrupt:
        print("Interrupted. Completed searches are still saved.", file=sys.stderr)
        return 130
    except (KeyError, OSError, ValueError, TypeError, AttributeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
