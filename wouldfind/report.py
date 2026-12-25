"""Compact terminal reports. Keep machine output and HTML free of terminal codes."""

import os
import shutil
import sys
import textwrap
from datetime import date
from pathlib import Path

from .html_report import to_html
from .summary import (
    choices,
    days_between,
    difference,
    enrich,
    events,
    first_items,
    matched,
    metrics,
    outcome,
)

__all__ = ["to_html", "to_text", "write_report"]


def _flat(text):
    # Headlines can contain line breaks and terminal control characters.
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())


def _clip(value, width):
    value = _flat(value)
    return value if len(value) <= width else value[: max(0, width - 1)].rstrip() + "…"


def _short(day):
    return date.fromisoformat(day).strftime("%b %d")


def _sample(items, limit):
    # Show both the initial set and later discoveries. Keep the full list chronological.
    if len(items) <= limit:
        return items
    return [items[0], *items[-(limit - 1) :]]


def _pair_sample(left, right, width, noun):
    col = (width - 3) // 2
    a, b = _sample(left, 3), _sample(right, 3)
    left_label = f"A only · You lose {len(left)}" if left else "A only · None"
    right_label = f"B only · You gain {len(right)}" if right else "B only · None"
    yield f"{left_label:<{col}}   {right_label}"

    def cell(rows, i):
        if i >= len(rows):
            return ""
        return _clip(f"{_short(rows[i]['date'])}  {rows[i]['title']}", col)

    for i in range(max(len(a), len(b))):
        yield f"{cell(a, i):<{col}}   {cell(b, i)}".rstrip()
    if len(left) > len(a) or len(right) > len(b):
        yield f"Sample of {noun}. Use --all or --html for the full list."


def _details(items, width, full):
    chosen = items if full else _sample(items, 5)
    for item in chosen:
        day = item["date"]
        line = f"{day}  {item['title']}"
        yield _flat(line) if full else _clip(line, width)
        if full and item["url"] and item["url"] != item["title"]:
            yield "  " + _flat(item["url"])
    if len(items) > len(chosen):
        yield f"Showing {len(chosen)} of {len(items)}. Use --all or --html for the full list."


def to_text(report, *, full=False, width=None, color=None):
    if "summary" not in report:
        enrich(report)
    width = max(44, min(width or shutil.get_terminal_size((88, 24)).columns, 110))
    if color is None:
        color = sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.getenv("TERM") != "dumb"

    def bold(text):
        return f"\033[1m{text}\033[0m" if color else text

    sides = list(report["timeline"])
    pair = len(sides) == 2
    snap = report.get("snapshot")
    noun = "links" if snap else "items"
    names = ["A · Current", "B · Proposed"] if pair else ["Feed"]
    heading = "Feed comparison" if pair else "Feed report"
    lines = [bold("wouldfind  /  " + heading)]
    if snap:
        period = (
            snap["start"] if snap["start"] == snap["end"] else f"{snap['start']} to {snap['end']}"
        )
        lines.append(f"{period}  ·  00:00 UTC")
    elif report.get("demo"):
        lines.extend(f"{k}: {_flat(v)}" for k, v in report["context"][:3])
    elif report.get("description"):
        lines.append(_flat(report["description"]))
    lines.append("")
    for label, name in zip(names, choices(report)):
        if label == name:
            continue
        prefix = label + "  "
        lines.extend(
            textwrap.wrap(
                _flat(name), width, initial_indent=prefix, subsequent_indent=" " * len(prefix)
            )
        )
    lines.append("")
    heads = ["Current A", "Proposed B"] if pair else ["Total"]
    key_width = 24 if width < 54 else 27
    size = min(18, (width - key_width) // len(heads))
    header = " " * key_width + "".join(h.rjust(size) for h in heads)
    lines.extend([bold(header), "─" * len(header)])
    for label, row in metrics(report):
        line = f"{label:<{key_width}}" + "".join(str(value).rjust(size) for value in row)
        lines.append(
            bold(line) if label.startswith(("Unique links", "Links in", "Unique items")) else line
        )
    if "searches" in report and any(s["repeated_hits"] for s in report["summary"].values()):
        lines.append("Repeat results count extra appearances of the same URL in search.")
    if report.get("possible_duplicates"):
        lines.append(
            f"Possible duplicates: {len(report['possible_duplicates'])} matching title groups. See --all."
        )
    if report.get("near_misses"):
        lines.extend(["", bold("Possible label mismatches")])
        lines.append("These results differ from a listed URL only in form. They do not count.")
        for miss in report["near_misses"]:
            side = report.get("names", {}).get(miss["side"], miss["side"])
            lines.append(f"{_flat(miss['event'])}  ·  {_flat(side)}  ·  {_short(miss['date'])}")
            lines.append("  listed  " + _flat(miss["listed"]))
            lines.append("  found   " + _flat(miss["found"]))
    if report["expected"]:
        lines.extend(["", bold("Expected updates")])
        for row in events(report):
            lines.append(f"{_flat(row['name'])}  ·  deadline {row['deadline']}")
            info = []
            for idx, k in enumerate(sides):
                item = row[k]
                status = f"{item['date']} ({outcome(row, k)})" if item else "missed"
                label = ["Feed A", "Feed B"][idx] if pair else "Feed"
                info.append(f"{label}: {status}")
            separator = "   " if sum(map(len, info)) + 3 <= width else "\n"
            lines.append(separator.join(info))
            if row.get("trace"):
                trace = row["trace"]
                for k, name in zip(sides, names):
                    if outcome(row, k) != "by deadline":
                        lines.append(f"  {name}: {trace[k]['reason']}.")
            if pair and row["before"] and row["after"]:
                lines.append("B vs A: " + days_between(row["before"]["date"], row["after"]["date"]))
    else:
        source = "labels=" if "history" in report else "--events"
        lines.extend(["", f"Misses: Unknown. Use {source} to check for expected updates."])
    groups = [first_items(rows) for rows in report["timeline"].values()]
    if pair:
        lines.extend(["", bold("If you switch from A to B")])
        lines.extend(f"  {label}: {desc}" for label, desc in difference(report))
        if report["expected"]:
            lines.append(f"  Different {noun} can describe the same event.")
        a, b, common = matched(*groups)
        if a or b:
            if full or width < 68:
                for label, data in [("A only · You lose", a), ("B only · You gain", b)]:
                    if data:
                        lines.extend(["", bold(f"{label} ({len(data)})")])
                        lines.extend(_details(data, width, full))
            else:
                lines.append("")
                lines.extend(_pair_sample(a, b, width, noun))
        if common:
            changed = [(a, b) for a, b in common if a["date"] != b["date"]]
            listing = common if full else changed[:5]
            if listing:
                lines.extend(["", bold("First found by both feeds")])
                lines.append(
                    "A           B           B vs A          Title"
                    if width >= 60
                    else "A           B           B vs A"
                )
                for a, b in listing:
                    delta = days_between(a["date"], b["date"])
                    prefix = f"{a['date']}  {b['date']}  {delta:<14}  "
                    title = _flat(a["title"])
                    if width < 60:
                        lines.extend(
                            [prefix.rstrip(), "  " + (title if full else _clip(title, width - 2))]
                        )
                    else:
                        lines.append(
                            prefix + (title if full else _clip(title, width - len(prefix)))
                        )
                    if full and a["url"]:
                        lines.append("  " + _flat(a["url"]))
                if not full and len(changed) > 5:
                    lines.append(
                        f"Showing 5 of {len(changed)} timing changes. Use --all for all {noun}."
                    )
    else:
        lines.extend(["", bold("First appearances")])
        if groups[0]:
            lines.extend(_details(list(groups[0].values()), width, full))
        else:
            lines.append(f"The feed returned no {noun}.")
    if full and report.get("possible_duplicates"):
        lines.extend(["", bold("Same title at different URLs")])
        for group in report["possible_duplicates"]:
            lines.append(_flat(group["title"]))
            lines.extend("  " + _flat(u) for u in group["urls"])
    if snap:
        lines.extend(
            [
                "",
                f"Mode: {_flat(report.get('description', 'Snapshot'))}",
                (
                    f"Searches: {snap['cached']} cached, {snap['new_requests']} new"
                    f"  ·  Estimated Exa cost this run: ${snap['estimated_usd']}"
                ),
            ]
        )
        if "history" in report:
            lines.append("Model costs are separate.")
    else:
        lines.extend(
            ["", *(_flat(n) for n in report.get("notes", []) if not n.startswith("Matched by"))]
        )
    if not full:
        lines = [
            part
            for line in lines
            for part in (
                textwrap.wrap(line, width, subsequent_indent="  ")
                if len(line) > width and "\033" not in line
                else [line]
            )
        ]
    return "\n".join(lines).rstrip()


def write_report(path, contents):
    target = Path(path)
    target.parent.mkdir(exist_ok=True, parents=True)
    with target.open("x", encoding="utf-8") as stream:
        stream.write(contents + "\n")
