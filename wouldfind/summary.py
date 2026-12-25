"""Build the same first sightings, counts and dates for HTML and text."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from urllib.parse import urlsplit

TRACKING = {"fbclid", "gclid", "dclid", "msclkid", "igshid", "mc_cid", "mc_eid"}


def first_items(items):
    """Match by the ID chosen at ingestion. Snapshot IDs are exact URLs."""
    first = {}
    for item in items:
        first.setdefault(item["id"], item)
    return first


def events(report):
    return [
        row
        for row in report.get("entries", report.get("changes", []))
        if row["category"] == "required"
    ]


def outcome(row, side):
    item = row[side]
    if not item:
        return "missed"
    return "late" if item["date"] > row["deadline"] else "by deadline"


def days_between(a, b):
    delta = (date.fromisoformat(b) - date.fromisoformat(a)).days
    if not delta:
        return "Same day"
    unit = "day" if abs(delta) == 1 else "days"
    return f"{abs(delta)} {unit} {'earlier' if delta < 0 else 'later'}"


def day_list(snapshot):
    if not snapshot:
        return []
    start = date.fromisoformat(snapshot["start"])
    end = date.fromisoformat(snapshot["end"])
    return [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]


def summarize(report):
    """Keep raw search appearances separate from repeated notifications about an event."""
    days = day_list(report.get("snapshot"))
    result = {}
    for side, items in report["timeline"].items():
        first = first_items(items)
        counts = Counter(item["id"] for item in items)
        daily = Counter(item["date"] for item in first.values())
        stats = {
            "unique": len(first),
            "appearances": len(items),
            "repeated_ids": len(items) - len(first),
        }
        if days:
            stats.update(
                first_day=daily[days[0]],
                later=len(first) - daily[days[0]],
                quiet_days=sum(not daily[d] for d in days),
                new_by_day={d: daily[d] for d in days},
            )
        if report["expected"]:
            stats["by_deadline"] = (
                report["expected"] - report[side]["missed"] - report[side]["late"]
            )
        detail = report.get("searches", {}).get(side)
        if detail:
            stats.update(
                search_hits=detail["hits"],
                repeated_hits=detail["hits"] - len(detail["frequency"]),
                distinct_hits=len(detail["frequency"]),
            )
        else:
            stats["frequency"] = dict(counts)
        result[side] = stats
    return result


def matched(first, second):
    only_a = [x for key, x in first.items() if key not in second]
    only_b = [x for key, x in second.items() if key not in first]
    both = [(x, second[key]) for key, x in first.items() if key in second]
    return only_a, only_b, both


def counts(first, second):
    only_a, only_b, both = matched(first, second)
    return {
        "only_a": len(only_a),
        "only_b": len(only_b),
        "shared": len(both),
        "b_earlier": sum(a["date"] > b["date"] for a, b in both),
        "b_later": sum(a["date"] < b["date"] for a, b in both),
    }


def possible_duplicates(report):
    """An identical title at different URLs is a reason to review, never an automatic merge."""
    titles = defaultdict(dict)
    for items in report["timeline"].values():
        for item in items:
            title = " ".join(item["title"].split()).casefold()
            if title and item["url"]:
                titles[title].setdefault(item["url"], item["title"])
    return [
        {"title": next(iter(urls.values())), "urls": list(urls)}
        for urls in titles.values()
        if len(urls) > 1
    ]


def _tracking(param):
    key = param.split("=", 1)[0].casefold()
    return key.startswith("utm_") or key in TRACKING


def url_key(url):
    """A loose form of a URL for hints only. Scores always use the exact URL.

    Ignores the scheme, a leading www., default ports, the fragment, a trailing
    slash and common tracking parameters such as utm_source.
    """
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname or ""
    if not host:
        return None
    host = host.removeprefix("www.")
    query = "&".join(p for p in parts.query.split("&") if p and not _tracking(p))
    return host, None if port in (80, 443) else port, parts.path.rstrip("/"), query


def near_misses(report):
    """A result that differs from a listed URL only in form is a reason to review the
    labels, never an automatic match."""
    specs = report.get("expected_events") or []
    listed = {value for spec in specs for value in spec["ids"]}
    found = []
    for spec in specs:
        targets = {url_key(value): value for value in spec["ids"]}
        targets.pop(None, None)
        for side, items in report["timeline"].items():
            if not targets or any(item["id"] in spec["ids"] for item in items):
                continue
            seen = set()
            for item in items:
                url = item["url"]
                if not url or url in seen or item["id"] in listed:
                    continue
                target = targets.get(url_key(url))
                if target:
                    seen.add(url)
                    found.append(
                        {
                            "event": spec["name"],
                            "side": side,
                            "listed": target,
                            "found": url,
                            "date": item["date"],
                        }
                    )
    return found


def trace_events(report):
    """Separate missed retrieval from a discarded or late selection."""
    if not report.get("history") or not report.get("expected_events"):
        return []
    traces = []
    for spec in sorted(report["expected_events"], key=lambda v: v["date"]):
        acceptable = set(spec["ids"])
        trace = {"name": spec["name"], "deadline": spec.get("deadline", spec["date"])}
        for side, turns in report["history"].items():
            retrieved = next(
                (r["date"] for r in turns if acceptable.intersection(r["retrieved"])), None
            )
            selected = next(
                (r["date"] for r in turns if acceptable.intersection(r["selected"])), None
            )
            if not retrieved:
                reason = "Search never returned a listed link"
            elif not selected:
                reason = "Found in search but left out of the feed"
            elif selected <= trace["deadline"]:
                reason = "Reached the feed by the deadline"
            elif retrieved <= trace["deadline"]:
                reason = "Found by the deadline but selected late"
            else:
                reason = "First found after the deadline"
            trace[side] = {"retrieved": retrieved, "selected": selected, "reason": reason}
        traces.append(trace)
    return traces


def enrich(report):
    if "history" in report:
        report["event_trace"] = trace_events(report)
        for row, trace in zip(events(report), report["event_trace"]):
            row["trace"] = {side: trace[side] for side in report["timeline"]}
    report["summary"] = summarize(report)
    report["possible_duplicates"] = possible_duplicates(report)
    report["near_misses"] = near_misses(report)
    if "after" in report:
        first, second = (first_items(items) for items in report["timeline"].values())
        report["urls" if "snapshot" in report else "ids"] = counts(first, second)
    return report


def choices(report):
    """Display what ran, independently from which side of a comparison it occupied."""
    if "snapshot" in report:
        return report["snapshot"]["queries"]
    return [report.get("names", {}).get(k, k.capitalize()) for k in report["timeline"]]


def metrics(report):
    """Rows used by both renderers. Each value corresponds to one feed."""
    keys = list(report["timeline"])
    stats = report["summary"]
    search = report.get("searches")
    noun = "links" if "snapshot" in report else "items"
    yield (
        ("Links in the feed" if "history" in report else f"Unique {noun}"),
        [stats[k]["unique"] for k in keys],
    )
    snap = report.get("snapshot")
    if snap and snap["start"] != snap["end"]:
        yield "On the first day", [stats[k]["first_day"] for k in keys]
        yield "First seen later", [stats[k]["later"] for k in keys]
        yield "Days with no new links", [stats[k]["quiet_days"] for k in keys]
    if report["expected"]:
        yield "By deadline", [f"{stats[k]['by_deadline']} of {report['expected']}" for k in keys]
        yield "Late", [report[k]["late"] for k in keys]
        yield "Missed", [report[k]["missed"] for k in keys]
    if search:
        yield "Searches", [search[k]["calls"] for k in keys]
        yield "Search results", [stats[k]["search_hits"] for k in keys]
        yield "Repeat results", [stats[k]["repeated_hits"] for k in keys]
        if "history" in report:
            yield "Unique links retrieved", [stats[k]["distinct_hits"] for k in keys]
            yield (
                "Left out of the feed",
                [stats[k]["distinct_hits"] - stats[k]["unique"] for k in keys],
            )
    else:
        yield "Total appearances", [stats[k]["appearances"] for k in keys]
        yield "Repeat IDs", [stats[k]["repeated_ids"] for k in keys]
    if report["expected"]:
        yield "Repeat coverage", [report[k]["repeats"] - stats[k]["repeated_ids"] for k in keys]
    if report["has_labels"] and any(report[k]["irrelevant"] for k in keys):
        yield "Marked irrelevant", [report[k]["irrelevant"] for k in keys]


def difference(report):
    """Plain-language interpretation. A is the first input, even if neither is deployed."""
    u = report.get("urls", report.get("ids"))
    kind = "link" if "snapshot" in report else "item"

    def amount(n):
        return f"{n} {kind}{'' if n == 1 else 's'}"

    if not u:
        return []
    lines = []
    if u["only_a"]:
        lines.append(("Only in A", f"You would lose {amount(u['only_a'])}."))
    if u["only_b"]:
        lines.append(("Only in B", f"You would gain {amount(u['only_b'])}."))
    if u["shared"]:
        same = u["shared"] - u["b_earlier"] - u["b_later"]
        if same == u["shared"]:
            timing = f"Both feeds found each shared {kind} on the same day."
        else:
            timing = f"B found {u['b_earlier']} earlier, {u['b_later']} later and {same} on the same day."
        lines.append((f"In both ({u['shared']})", timing))
    elif u["only_a"] or u["only_b"]:
        lines.append(("No overlap", f"The feeds shared no {kind}s. There are no dates to compare."))
    else:
        lines.append(("No results", f"Neither feed returned any {kind}s."))
    return lines
