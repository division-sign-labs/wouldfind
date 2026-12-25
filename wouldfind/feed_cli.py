"""Run and compare local feed histories."""

import json
from pathlib import Path

from .feeds import apply_rule, compare_feeds
from .formats import load_feed, read_json
from .report import to_html, to_text, write_report
from .summary import enrich

EXAMPLES = Path(__file__).resolve().parent / "examples"


def display(args, a, b, labels, names, description, notes, extra=None):
    report = compare_feeds(a, b, labels)
    if args.check and not report["expected"]:
        raise ValueError("--check needs at least one expected event")
    if not report["expected"]:
        notes.append(
            "Matched by exact ID or URL. Supply an event list to measure misses and delays."
        )
    report.update(names=dict(zip(report["timeline"], names)), description=description, notes=notes)
    if extra:
        report.update(extra)
    if report["expected"]:
        report["expected_events"] = labels["events"]
    enrich(report)
    if args.html:
        write_report(args.html, to_html(report))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(to_text(report, full=args.all))
    if args.html and not args.json:
        print(f"\nReport saved to {args.html}")
    target = report["feed" if b is None else "after"]
    return int(args.check and (target["missed"] + target["late"]) > 0)


def labels_for(args):
    return read_json(args.events) if args.events else None


def compare(args):
    a, dates_a = load_feed(args.before)
    b, dates_b = load_feed(args.after) if args.after else (None, None)
    notes = []
    if "publication dates" in (dates_a, dates_b):
        notes.append(
            "RSS and Atom use publication or update dates. These can differ from when a reader saw an item."
        )
    return display(
        args,
        a,
        b,
        labels_for(args),
        [Path(file).name for file in [args.before, args.after] if file],
        "Saved feed exports" if args.after else "Saved feed export",
        notes,
    )


def replay(args):
    demo = args.command == "demo"
    if demo:
        history = EXAMPLES / "history.jsonl"
        before = EXAMPLES / ("proposed.json" if args.fixed else "current.json")
        after = EXAMPLES / ("fixed.json" if args.fixed else "proposed.json")
        labels = read_json(EXAMPLES / "events.json")
    else:
        history, before, after = args.history, args.before, args.after
        labels = labels_for(args)
    items, dates = load_feed(history)
    rules = [read_json(before)]
    if after:
        rules.append(read_json(after))
    a = apply_rule(items, rules[0])
    b = apply_rule(items, rules[1]) if after else None
    names = [rule.get("name", Path(path).name) for rule, path in zip(rules, (before, after))]
    if any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError("Use a nonempty string for each rule name")
    notes = []
    extra = {"demo": demo}
    if demo:
        desc = "Your app uses Orbit, a fictional API."
        extra["context"] = [
            ("Scenario", desc),
            ("Goal", "See each API change once, on the day Orbit announces it."),
            ("Input", f"{len(items)} saved posts from June 1–7, 2026"),
            ("Before", names[0]),
            ("After", names[1]),
        ]
        if args.fixed:
            notes.extend(
                [
                    "Added: Orbit’s status page reported the lower request limit on June 4.",
                    "Source: The two other changes appeared in the API documentation.",
                ]
            )
        else:
            notes.extend(
                [
                    "Miss: Orbit lowered the number of requests your app could send on June 4.",
                    "Reason: Orbit posted the new limit only on its service status page.",
                    "Next: Add the status page to the feed.",
                    "python3 -m wouldfind demo --fixed --check",
                ]
            )
    else:
        desc = f"Replayed {len(items)} records from {Path(history).name} using {dates}."
        if dates == "publication dates":
            notes.append("Publication dates may not reflect when a reader saw an item.")
    return display(args, a, b, labels, names, desc, notes, extra)


def output_options(parser):
    parser.add_argument(
        "--json", action="store_true", help="Print a structured report with both timelines."
    )
    parser.add_argument(
        "--html", metavar="PATH", help="Write a standalone report to a new HTML file."
    )
    parser.add_argument(
        "--all", action="store_true", help="Print the full list of items in the terminal."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit 1 if the proposed or only feed misses a required event or finds it late.",
    )


def register(subs):
    cmd = subs.add_parser("demo", help="Try an offline example with a fictional API.")
    cmd.add_argument(
        "--fixed",
        action="store_true",
        help="Compare the documentation feed with one that also reads the status page.",
    )
    output_options(cmd)
    cmd.set_defaults(action=replay)
    for name, help_text in [
        ("feeds", "Review one saved feed or compare two exports."),
        ("replay", "Run one or two filters on saved feed history."),
    ]:
        cmd = subs.add_parser(name, help=help_text)
        if name == "replay":
            cmd.add_argument("history", help="Saved history in JSONL, JSON, CSV, RSS or Atom.")
        what = "filter JSON" if name == "replay" else "feed export"
        cmd.add_argument("before", help=f"Original {what}.")
        cmd.add_argument("after", nargs="?", help=f"Proposed {what} for comparison.")
        cmd.add_argument(
            "--events", metavar="PATH", help="File of expected events and optional irrelevant IDs."
        )
        output_options(cmd)
        cmd.set_defaults(action=replay if name == "replay" else compare)
