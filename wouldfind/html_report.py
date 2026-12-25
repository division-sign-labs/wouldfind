"""Standalone HTML. No scripts, remote fonts, images or external stylesheets."""

from collections import defaultdict
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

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


def _date(value):
    parsed = date.fromisoformat(value)
    return f'<time datetime="{parsed}">{parsed:%b} {parsed.day}, {parsed.year}</time>'


def _url(url):
    try:
        parsed = urlsplit(url)
        valid = (
            parsed.scheme in {"https", "http"}
            and parsed.hostname
            and not parsed.username
            and not any(c.isspace() or not c.isprintable() for c in url)
        )
    except ValueError:
        valid = False
    if not valid:
        return ""
    return f'<a class="url" rel="noreferrer" href="{escape(url)}">{escape(url)}</a>'


def _story(item, demo=False):
    link = "" if demo else _url(item["url"])
    title = "" if link and item["url"] == item["title"] else escape(item["title"])
    source = ""
    if item["source"] and (not link or demo):
        source = f"<small>{escape(item['source'])}</small>"
    return f'<span class="story">{title}{source}</span>{link}'


def _table(css, label, headings, rows):
    head = "".join(f'<th scope="col">{col}</th>' for col in headings)
    return (
        f'<table class="{css}" aria-label="{escape(label)}"><thead><tr>{head}</tr></thead>'
        + "<tbody>"
        + "".join(rows)
        + "</tbody></table>"
    )


def _heading(report, sides, pair):
    snap = report.get("snapshot")
    kind = "Exa Snapshot" if snap else "Saved feeds"
    title = "Feed comparison" if pair else "Feed report"
    yield f'<header id="top"><strong>wouldfind</strong><span>{kind}</span></header>'
    yield f"<h1>{title}</h1>"
    if snap:
        duration = (date.fromisoformat(snap["end"]) - date.fromisoformat(snap["start"])).days + 1
        dates = _date(snap["start"])
        if duration > 1:
            dates += f" – {_date(snap['end'])} &nbsp;·&nbsp; {duration} days"
        yield f'<p class="lead">{dates} &nbsp;·&nbsp; Daily at 00:00 UTC</p>'
    elif report.get("demo"):
        yield f"<p>{escape(report['description'])}</p>"
        yield (
            "<ul>"
            + "".join(
                f"<li><strong>{escape(k)}</strong> · {escape(v)}</li>"
                for k, v in report["context"][1:3]
            )
            + "</ul>"
        )
    else:
        yield f'<p class="lead">{escape(report.get("description", ""))}</p>'
    unit = "query" if snap and "history" not in report else "feed"
    titles = [f"A · Current {unit}", f"B · Proposed {unit}"] if pair else [unit.capitalize()]
    heads = "".join(f'<th class="{tag}" scope="col">{v}</th>' for tag, v in zip("ab", titles))
    cells = "".join(f'<td class="{tag}">{escape(v)}</td>' for tag, v in zip("ab", choices(report)))
    yield (
        f'<table class="queries" aria-label="Feed definitions"><thead><tr>{heads}</tr></thead>'
        f"<tbody><tr>{cells}</tr></tbody></table>"
    )


def _impact(report):
    yield "<h2>If you switch from A to B</h2><ul>"
    for title, explanation in difference(report):
        yield f"<li><strong>{escape(title)}</strong> · {escape(explanation)}</li>"
    yield "</ul>"
    u = report.get("urls", report.get("ids"))
    anchors = []
    if u["only_a"] or u["only_b"]:
        anchors.append('<a href="#exclusive">Compare side by side ↓</a>')
    if u["shared"]:
        anchors.append('<a href="#shared">Compare first dates ↓</a>')
    if report["expected"]:
        yield '<p class="note">Different pages can describe the same update. The counts above compare exact links or item IDs.</p>'
    if anchors:
        yield "<nav>" + " &nbsp; · &nbsp; ".join(anchors) + "</nav>"


def _scorecard(report, sides, heads):
    rows = []
    for label, values in metrics(report):
        cells = "".join(f'<td class="{tag}">{v}</td>' for tag, v in zip("ab", values))
        emph = ' class="emph"' if label.startswith(("Unique", "Links in")) else ""
        rows.append(f'<tr{emph}><th scope="row">{label}</th>{cells}</tr>')
    yield "<h2>What each feed found</h2>" if len(sides) > 1 else "<h2>What the feed found</h2>"
    yield _table("summary", "Feed totals", ["Measure", *heads], rows)
    if "searches" in report and any(s["repeated_hits"] for s in report["summary"].values()):
        yield (
            '<p class="note"><strong>Repeat results</strong> count extra appearances of the same URL in search. '
            "The feed shows each selected URL once.</p>"
        )
    if not report["expected"]:
        source = "labels=" if "history" in report else "--events"
        yield (
            '<p class="note"><strong>Misses remain unknown.</strong> Supply expected updates '
            f"with <code>{source}</code> to check which ones the feed missed.</p>"
        )


def _targets(report, sides, heads):
    rows = []
    for event in events(report):
        cells = []
        for key in sides:
            item = event[key]
            status = outcome(event, key)
            when = _date(item["date"]) if item else ""
            style = "ontime" if status == "by deadline" else status
            reason = ""
            if event.get("trace") and status != "by deadline":
                trace = event["trace"]
                reason = f"<small>{escape(trace[key]['reason'])}</small>"
            cells.append(
                f'<td>{when}<span class="tag {style}">{status.capitalize()}</span>{reason}</td>'
            )
        label = escape(event["name"])
        details = f"Deadline · {_date(event['deadline'])}"
        if len(sides) > 1 and all(event[k] for k in sides):
            details += " · B vs A: " + days_between(event["before"]["date"], event["after"]["date"])
        rows.append(
            f'<tr><th scope="row">{label}<small>{details}</small></th>{"".join(cells)}</tr>'
        )
    yield "<h2>Expected updates</h2>"
    yield _table("result", "First date found and deadline", ["Update", *heads], rows)
    if report.get("expected_events"):
        yield "<details><summary>Which links count for each update?</summary><ul>"
        for event in report["expected_events"]:
            urls = "".join(
                _url(value) or f"<code>{escape(value)}</code> " for value in event["ids"]
            )
            yield f"<li><strong>{escape(event['name'])}</strong> · {_date(event['date'])}{urls or ' · No matching IDs supplied'}</li>"
        yield "</ul></details>"


def _exclusive(left, right, demo, unit):
    grouped = defaultdict(lambda: [[], []])
    for idx, items in enumerate((left, right)):
        for item in items:
            grouped[item["date"]][idx].append(item)
    yield f'<h2 id="exclusive">{unit.capitalize()} only one feed found</h2>'
    yield (
        "<p>Each column lists its own results by the day they first appeared. "
        "Items on the same day can describe different events.</p>"
    )
    yield (
        f'<table class="lists" aria-label="Unique to each feed"><thead><tr>'
        f'<th class="a" scope="col">A only · You lose {len(left)}</th>'
        f'<th class="b" scope="col">B only · You gain {len(right)}</th></tr></thead>'
    )
    for day, (a, b) in sorted(grouped.items()):
        yield f'<tbody><tr><th scope="rowgroup" colspan="2">{_date(day)}</th></tr><tr>'
        for items in [a, b]:
            if items:
                yield (
                    "<td><ul>"
                    + "".join(f"<li>{_story(x, demo)}</li>" for x in items)
                    + "</ul></td>"
                )
            else:
                yield '<td><span class="none">None on this date</span></td>'
        yield "</tr></tbody>"
    yield "</table>"


def _shared(both, demo, unit):
    yield f'<h2 id="shared">{unit.capitalize()} both feeds found</h2>'
    rows = []
    for a, b in both:
        delta = days_between(a["date"], b["date"])
        title = _story(a, demo)
        if a["title"] != b["title"] or a["url"] != b["url"]:
            title = "<small>A</small>" + title + "<small>B</small>" + _story(b, demo)
        elif a["text"] != b["text"]:
            title += "<small>The saved text differs.</small>"
        rows.append(
            f'<tr><th scope="row">{title}</th><td>{_date(a["date"])}</td>'
            f"<td>{_date(b['date'])}</td><td>{delta}</td></tr>"
        )
    yield _table("shared", "Shared results", ["First appearance", "A", "B", "B vs A"], rows)


def _single(items, demo, unit):
    yield f"<h2>When each {unit[:-1]} first appeared</h2>"
    if not items:
        yield "<p>The feed had no results in this period.</p>"
        return
    rows = [
        f'<tr><th scope="row">{_date(item["date"])}</th><td>{_story(item, demo)}</td></tr>'
        for item in items.values()
    ]
    yield _table("single", "Feed by date", ["First seen", unit[:-1].capitalize()], rows)


def _near_miss_details(report):
    if not report.get("near_misses"):
        return
    yield "<h3>Possible label mismatches</h3>"
    yield "<p>These results differ from a listed URL only in form. They do not count.</p><ul>"
    for miss in report["near_misses"]:
        side = report.get("names", {}).get(miss["side"], miss["side"])
        listed, found = (_url(u) or escape(u) for u in (miss["listed"], miss["found"]))
        yield (
            f"<li>{escape(miss['event'])} · {escape(side)} · {_date(miss['date'])}"
            f"<br>Listed: {listed}<br>Found: {found}</li>"
        )
    yield "</ul>"


def _duplicate_details(report, sides, heads):
    if report.get("possible_duplicates"):
        yield "<h3>Possible duplicates</h3>"
        yield "<p>These titles match at different URLs. Review them before combining stories.</p><ul>"
        for group in report["possible_duplicates"]:
            yield (
                f"<li>{escape(group['title'])}" + "".join(_url(u) for u in group["urls"]) + "</li>"
            )
        yield "</ul>"
    lookup = report.get("searches") or report["summary"]
    counts = [lookup[k]["frequency"] for k in sides]
    repeated = sorted(
        {key for group in counts for key, count in group.items() if count > 1},
        key=lambda key: (-max(group.get(key, 0) for group in counts), key),
    )
    if not repeated:
        return
    kind = "URLs" if "searches" in report else "item IDs"
    yield f"<details><summary>Repeated {kind} ({len(repeated)})</summary>"
    yield "<p>Counts include the first appearance. A zero means that feed never returned the item.</p>"
    rows = []
    for key in repeated:
        display = _url(key) or escape(key)
        cells = "".join(f"<td>{freq.get(key, 0)}</td>" for freq in counts)
        rows.append(f'<tr><th scope="row">{display}</th>{cells}</tr>')
    yield _table("summary", "Result frequency", ["Total appearances", *heads], rows)
    yield "</details>"


def _run_details(report, sides, heads):
    snap = report.get("snapshot")
    if snap:
        if snap["start"] != snap["end"]:
            dates = report["summary"][sides[0]]["new_by_day"]
            yield "<details><summary>New links by day, including quiet days</summary>"
            rows = []
            for day in dates:
                cells = "".join(
                    f"<td>{report['summary'][k]['new_by_day'][day]}</td>" for k in sides
                )
                rows.append(f'<tr><th scope="row">{_date(day)}</th>{cells}</tr>')
            yield _table("summary", "New links by day", ["First seen", *heads], rows)
            yield "</details>"
        if report.get("history"):
            yield "<details><summary>Searches and selections</summary>"
            rows = []
            for turn in zip(*(report["history"][side] for side in sides)):
                row = f'<tr><th scope="row">{_date(turn[0]["date"])}</th>'
                for record in turn:
                    queries = "".join("<li>" + escape(q) + "</li>" for q in record["queries"])
                    selected = set(record["selected"])
                    omitted = [u for u in record["retrieved"] if u not in selected]
                    row += f"<td>{len(selected)} of {len(record['retrieved'])} links selected<ul>{queries}</ul>"
                    if omitted:
                        row += f"<details><summary>Left out ({len(omitted)})</summary>"
                        row += "".join(_url(u) for u in omitted) + "</details>"
                    row += "</td>"
                rows.append(row + "</tr>")
            yield _table("single", "Search decisions", ["Date", *heads], rows)
            yield "</details>"
        yield "<details><summary>Search settings and cost</summary><dl>"
        fields = [
            ("Mode", report["description"]),
            ("Search", "Exa Snapshot · up to 8 results per search"),
            (
                "Requests",
                f"{snap['requests']} total · {snap['cached']} cached · {snap['new_requests']} new",
            ),
            ("Estimated Exa cost", f"${snap['estimated_usd']} this run"),
            ("Without saved results", f"${snap['uncached_usd']} at the estimated Auto price"),
        ]
        for key, value in fields:
            yield f"<dt>{escape(key)}</dt><dd>{escape(value)}</dd>"
        yield "</dl><p>Dates show the first daily search in this test that found a link. A page may have existed earlier.</p>"
        if report.get("history"):
            yield "<p>Cost covers Exa searches only. Model charges are separate.</p>"
        yield "</details>"
    elif any(report[side]["items"] > report["summary"][side]["unique"] for side in sides):
        yield "<details><summary>All appearances in the original feeds</summary>"
        rows = []
        for key, label in zip(sides, heads):
            for item in report["timeline"][key]:
                rows.append(
                    f'<tr><th scope="row">{label}<br>{_date(item["date"])}</th><td>{_story(item)}</td></tr>'
                )
        yield _table("single", "All appearances", ["Feed and date", "Item"], rows)
        yield "</details>"


def _notes(report):
    for note in report.get("notes", []):
        if note.startswith("python3 -m wouldfind "):
            yield f"<p><code>{escape(note)}</code></p>"
        elif note.startswith("Matched by"):
            continue
        else:
            label, sep, msg = note.partition(": ")
            if sep:
                yield f"<p><strong>{escape(label)}</strong> · {escape(msg)}</p>"
            else:
                yield f"<p>{escape(note)}</p>"


def to_html(report):
    if "summary" not in report:
        enrich(report)
    sides = list(report["timeline"])
    pair = len(sides) == 2
    heads = ["A · Current", "B · Proposed"] if pair else ["Feed"]
    unit = "links" if "snapshot" in report else "items"
    demo = report.get("demo", False)
    groups = [first_items(items) for items in report["timeline"].values()]
    title = "Feed comparison" if pair else "Feed report"
    css = Path(__file__).with_name("report.css").read_text(encoding="utf-8")
    parts = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">""",
        f"<title>wouldfind · {title}</title><style>{css}</style></head><body><main>",
    ]
    parts.extend(_heading(report, sides, pair))
    if report["expected"]:
        parts.extend(_targets(report, sides, heads))
        parts.extend(_near_miss_details(report))
    if pair:
        parts.extend(_impact(report))
    if "snapshot" not in report:
        parts.extend(_notes(report))
    parts.extend(_scorecard(report, sides, heads))
    parts.extend(_duplicate_details(report, sides, heads))
    parts.extend(_run_details(report, sides, heads))
    if pair:
        left, right, both = matched(*groups)
        if left or right:
            parts.extend(_exclusive(left, right, demo, unit))
        if both:
            parts.extend(_shared(both, demo, unit))
    else:
        parts.extend(_single(groups[0], demo, unit))
    parts.append(
        '<footer><strong>wouldfind</strong><a href="#top">Back to top ↑</a></footer></main></body></html>'
    )
    return "\n".join(parts)
