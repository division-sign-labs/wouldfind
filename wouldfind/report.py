"""Plain text and self-contained HTML views of the same feed comparison."""

from html import escape
from pathlib import Path
from urllib.parse import urlsplit


def _summary(report):
    expected = report["expected"]
    for key in ("before", "after"):
        stats = report[key]
        parts = [f"{stats['items']} item" + ("" if stats["items"] == 1 else "s")]
        if expected:
            caught = expected - stats["missed"]
            parts.extend([f"{caught}/{expected} events", f"{stats['late']} late"])
        parts.append(f"{stats['repeats']} repeat" + ("" if stats["repeats"] == 1 else "s"))
        if report["has_labels"]:
            parts.append(f"{stats['irrelevant']} irrelevant")
            if stats["unreviewed"]:
                parts.append(f"{stats['unreviewed']} unreviewed")
        yield report["names"][key], " · ".join(parts)


def _when(change):
    delta = change["days"]
    if delta:
        return f"{abs(delta)} day{'s' if abs(delta) != 1 else ''} {change['change']}"
    if change["change"] == "dropped" and change["category"] == "required":
        return "missed"
    return change["change"]


def _day(row, side):
    return row[side]["date"] if row[side] else "absent"


def _caption(row, labels):
    if labels and row["category"] != "required":
        return row["name"] + " (" + row["category"] + ")"
    return row["name"]


def _heading(report):
    if "context" in report:
        return [f"{label}: {value}" for label, value in report["context"]]
    return [report["description"]]


def _outcomes(report):
    """Show every expected event, even when both feeds agree."""
    for row in report["changes"]:
        if row["category"] != "required":
            continue
        yield f"{row['name']} · deadline {row['deadline']}"
        for side in ("before", "after"):
            name = side.title() if report.get("demo") else report["names"][side]
            item = row[side]
            if item:
                timing = "late" if item["date"] > row["deadline"] else "by deadline"
                yield f"  {name}: {item['date']} ({timing})"
            else:
                yield f"  {name}: missed"
        if row["days"]:
            yield f"  Change: {_when(row)}"


def _urls(report):
    u = report["urls"]
    return [
        f"URLs only in A: {u['only_a']} · Only in B: {u['only_b']} · In both: {u['shared']}",
        f"Of the shared URLs, B found {u['b_earlier']} earlier and {u['b_later']} later.",
    ]


def to_text(report):
    lines = _heading(report) + [""]
    if report["expected"]:
        lines.extend(_outcomes(report))
        lines.append("")
    if "urls" in report:
        lines.extend(_urls(report))
    else:
        for side, (name, summary) in zip(("Before", "After"), _summary(report)):
            lines.append(f"{side if report.get('demo') else name}: {summary}")
    differences = [
        row
        for row in report["changes"]
        if row["change"] != "same" and row["category"] != "required"
    ]
    if differences:
        lines.extend(["", "Other changes" if report["expected"] else "First appearances"])
        for row in differences:
            when = _when(row)
            dates = f"{_day(row, 'before')} -> {_day(row, 'after')}"
            lines.append(f"  {when:<16} {dates}   {_caption(row, report['has_labels'])}")
            if "urls" in report:
                item = row["after"] or row["before"]
                if item["url"] != row["name"]:
                    lines.append(f"    {item['url']}")
    elif not report["expected"]:
        lines.append("No changes to first appearances.")
    if report["notes"]:
        lines.extend(["", *report["notes"]])
    return "\n".join(lines)


def _link(item):
    label = escape(item["title"])
    url = item["url"]
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"https", "http"} and parsed.hostname:
            return (
                label + ' · <a rel="noreferrer" href="' + escape(url) + '">' + escape(url) + "</a>"
            )
    except ValueError:
        pass
    return label


def to_html(report):
    e = escape
    parts = [
        """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>wouldfind · Feed comparison</title>
<style>
body {background:#fff;color:#181818;font:17px/1.55 system-ui,sans-serif;max-width:49rem;margin:3rem auto;padding:0 1.25rem}
h1,h2,h3{line-height:1.25} h1{font-size:1.75rem} h2{font-size:1.3rem;margin:1.7em 0 .6em}
p,li{overflow-wrap:anywhere}li{margin:.5rem 0}ul{padding-left:1.3rem}
a{color:inherit;font-size:.92em;text-underline-offset:.2em}
code{font-size:1rem;overflow-wrap:normal}
@media print {li{break-inside:avoid}}
</style></head><body><main><h1>Feed comparison</h1>"""
    ]
    parts.append("<p>" + "<br>".join(e(line) for line in _heading(report)) + "</p>")
    if report["expected"]:
        parts.append("<h2>Expected updates</h2>")
        parts.append("<p>" + "<br>".join(e(line) for line in _outcomes(report)) + "</p>")
    if "urls" in report:
        parts.append("<p>" + "<br>".join(e(line) for line in _urls(report)) + "</p>")
    for name, summary in _summary(report):
        parts.append(f"<p><strong>{e(name)}</strong><br>{e(summary)}</p>")
    parts.append("<h2>First appearances</h2><ul>")
    for row in report["changes"]:
        name = _caption(row, report["has_labels"])
        dates = f"{_day(row, 'before')} → {_day(row, 'after')}"
        parts.append(f"<li>{e(name)} · {e(_when(row))}<br>{dates}</li>")
    if not report["changes"]:
        parts.append("<li>Neither feed had any items.</li>")
    parts.append("</ul>")
    for note in report["notes"]:
        if note.startswith("python3 -m wouldfind "):
            parts.append(f"<p><code>{e(note)}</code></p>")
        else:
            parts.append(f"<p>{e(note)}</p>")
    parts.append("<h2>What each feed showed</h2>")
    for key, items in report["timeline"].items():
        parts.append("<h3>" + e(report["names"][key]) + "</h3><ul>")
        for item in items:
            source = e(item["source"]) + " · " if item["source"] else ""
            story = e(item["title"]) if report.get("demo") else _link(item)
            parts.append(f"<li><time>{item['date']}</time> · {source}{story}</li>")
        if not items:
            parts.append("<li>No items.</li>")
        parts.append("</ul>")
    parts.append("</main></body></html>")
    return "\n".join(parts)


def write_report(path, contents):
    target = Path(path)
    target.parent.mkdir(exist_ok=True, parents=True)
    with target.open("x", encoding="utf-8") as stream:
        stream.write(contents + "\n")
