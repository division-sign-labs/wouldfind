"""Build and compare feeds in observation order. Labels never enter the rules."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date


def parse_day(value):
    try:
        result = date.fromisoformat(value)
        if result.isoformat() == value:
            return result
    except (TypeError, ValueError):
        pass
    raise ValueError(f"Expected a date in YYYY-MM-DD format, got {value!r}")


def text_list(value, key):
    if not isinstance(value, list) or not all(isinstance(s, str) and s.strip() for s in value):
        raise ValueError(f"{key} must be a list of nonempty strings")
    return value


@dataclass(frozen=True)
class Item:
    """One appearance of a story. Use the date it appeared in the feed."""

    id: str
    day: date
    title: str
    url: str = ""
    source: str = ""
    text: str = ""

    def __post_init__(self):
        if type(self.day) is not date:
            raise ValueError("Item.day must be a date")
        for key in ("id", "title", "source", "url", "text"):
            value = getattr(self, key)
            if not isinstance(value, str) or (key in ("id", "title") and not value.strip()):
                raise ValueError(f"Invalid item {key}")

    @classmethod
    def from_dict(cls, row):
        return cls(
            row.get("id") or row.get("url"),
            parse_day(row.get("date")),
            row.get("title"),
            row.get("url", ""),
            row.get("source", ""),
            row.get("text", ""),
        )

    def as_dict(self):
        row = asdict(self)
        row["date"] = row.pop("day").isoformat()
        return row


def apply_rule(items: Iterable[Item], rule: dict):
    """Filter a shared history. The first eligible item wins each slot."""
    if not isinstance(rule, dict):
        raise TypeError("A rule must be a JSON object")
    extra = set(rule) - {"name", "include", "exclude", "sources", "unique_by", "limit_per_day"}
    if extra:
        raise ValueError("Unknown rule field: " + ", ".join(sorted(extra)))

    def terms(key):
        return [s.strip().casefold() for s in text_list(rule.get(key, []), key)]

    include, exclude, sources = terms("include"), terms("exclude"), set(terms("sources"))
    unique_by = rule.get("unique_by", "none")
    if unique_by not in ("none", "id", "url", "title"):
        raise ValueError("unique_by must be none, id, url or title")
    limit = rule.get("limit_per_day")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("limit_per_day must be a positive integer")

    output, seen, daily = [], set(), Counter()
    for item in sorted(items, key=lambda i: i.day):
        if sources and item.source.strip().casefold() not in sources:
            continue
        haystack = (item.title + "\n" + item.text).casefold()
        if include and not any(word in haystack for word in include):
            continue
        if any(word in haystack for word in exclude):
            continue
        if limit and daily[item.day] >= limit:
            continue
        if unique_by != "none":
            key = getattr(item, unique_by)
            if not key:
                raise ValueError(f"Missing {unique_by} for {item.id}")
            if key in seen:
                continue
            seen.add(key)
        daily[item.day] += 1
        output.append(item)
    return output


def label_index(labels):
    if not isinstance(labels, dict) or set(labels) - {"events", "irrelevant"}:
        raise ValueError("Labels must be an object with events and optional irrelevant IDs")
    events = labels.get("events", [])
    if not isinstance(events, list):
        raise TypeError("events must be an array")
    excluded = set(text_list(labels.get("irrelevant", []), "irrelevant"))
    links, expected = {}, {}
    for i, spec in enumerate(events):
        if not isinstance(spec, dict) or set(spec) - {"name", "date", "deadline", "ids"}:
            raise ValueError(f"Invalid event at position {i + 1}")
        name = spec.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Each event needs a name")
        start = parse_day(spec.get("date"))
        deadline = parse_day(spec.get("deadline", spec.get("date")))
        if deadline < start:
            raise ValueError("Deadline precedes event: " + name)
        expected[i] = (name, start, deadline)
        for value in text_list(spec.get("ids"), "ids"):
            if value in links or value in excluded:
                raise ValueError("Conflicting labels for " + value)
            links[value] = i
    return links, expected, excluded


def compare_feeds(before: Iterable[Item], after=None, labels=None):
    """Compare first sightings. Without labels, identity is exact item ID."""
    links, expected, excluded = label_index({} if labels is None else labels)
    inputs = {"feed": before} if after is None else {"before": before, "after": after}
    sides = [sorted(side, key=lambda item: item.day) for side in inputs.values()]
    first = [{} for _ in sides]
    counts = []
    for i, side in enumerate(sides):
        kinds = Counter()
        for item in side:
            # Integers denote labeled events. Unmatched IDs are strings.
            key = links.get(item.id, item.id)
            if key in expected and item.day < expected[key][1]:
                raise ValueError(f"{item.id} appeared before the labeled event date")
            first[i].setdefault(key, item)
            if item.id in excluded:
                kinds["irrelevant"] += 1
            elif item.id not in links:
                kinds["unreviewed"] += 1
        counts.append(
            {
                "items": len(side),
                "repeats": len(side) - len(first[i]),
                "irrelevant": kinds["irrelevant"],
                "unreviewed": kinds["unreviewed"],
                "missed": sum(k not in first[i] for k in expected),
                "late": sum(
                    k in first[i] and first[i][k].day > spec[2] for k, spec in expected.items()
                ),
            }
        )

    report = {
        **dict(zip(inputs, counts)),
        "expected": len(expected),
        "has_labels": labels is not None,
        "timeline": {key: [item.as_dict() for item in side] for key, side in zip(inputs, sides)},
    }
    rows = []
    keys = dict.fromkeys(expected)
    for index in first:
        keys.update(dict.fromkeys(index))
    for key in keys:
        a = first[0].get(key)
        b = first[1].get(key) if after is not None else None
        if key in expected:
            name, start, due = expected[key]
            category = "required"
        else:
            name, start, due = (a or b).title, (a or b).day, None
            category = "irrelevant" if key in excluded else "unreviewed"
        row = {
            "name": name,
            "category": category,
            "date": start.isoformat(),
            "deadline": due.isoformat() if due else None,
        }
        rows.append(row)
        if after is None:
            row["feed"] = a.as_dict() if a else None
            continue
        delta = (b.day - a.day).days if a and b else None
        if not a and not b:
            change = "missed by both"
        elif not b:
            change = "dropped"
        elif not a:
            change = "added"
        elif delta:
            change = "earlier" if delta < 0 else "later"
        elif a != b:
            change = "changed"
        else:
            change = "same"
        row.update(
            change=change,
            before=a.as_dict() if a else None,
            after=b.as_dict() if b else None,
            days=delta,
        )
    report["entries" if after is None else "changes"] = sorted(rows, key=lambda r: r["date"])
    return report
