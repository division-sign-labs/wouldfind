"""Replay alert filters over saved records. No network or notification code."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Record:
    id: str
    day: date
    source: str
    topic: str
    url: str


@dataclass(frozen=True)
class Event:
    name: str
    first_day: date
    deadline: date
    records: frozenset[str]

    def __post_init__(self):
        object.__setattr__(self, "records", frozenset(self.records))


@dataclass(frozen=True)
class Result:
    sent: tuple[Record, ...]
    on_time: tuple[Event, ...]
    late: tuple[Event, ...]
    missed: tuple[Event, ...]
    repeats: tuple[Record, ...]
    review: tuple[Record, ...]

    @property
    def passed(self):
        return not self.missed and not self.late


Rule = Callable[[Record, tuple[Record, ...]], bool]


def replay(rule: Rule, records: Iterable[Record], events: Iterable[Event]) -> Result:
    """Give the rule one record and its own prior alerts, then score the run."""
    rows = sorted(records, key=lambda r: r.day)  # Keep file order for ties.
    expected = tuple(events)
    if not expected:
        raise ValueError("Provide at least one expected event")
    if len({r.id for r in rows}) != len(rows):
        raise ValueError("Record IDs must be unique")

    sent = []
    for row in rows:
        if rule(row, tuple(sent)):
            sent.append(row)

    labels = {}
    for event in expected:
        if event.deadline < event.first_day:
            raise ValueError("Deadline precedes event: " + event.name)
        for key in event.records:
            if key in labels:
                raise ValueError("Ambiguous event for record: " + key)
            labels[key] = event
    for row in rows:
        if row.id in labels and row.day < labels[row.id].first_day:
            raise ValueError("Record precedes its event: " + row.id)

    on_time, late, missed, repeats, review = [], [], [], [], []
    first = {}
    for row in sent:
        event = labels.get(row.id)
        if event is None:
            review.append(row)
        elif event in first:
            repeats.append(row)
        else:
            first[event] = row.day

    for event in expected:
        if event not in first:
            missed.append(event)
        elif first[event] > event.deadline:
            late.append(event)
        else:
            on_time.append(event)

    return Result(
        tuple(sent),
        tuple(on_time),
        tuple(late),
        tuple(missed),
        tuple(repeats),
        tuple(review),
    )


def from_searches(history, topic):
    """Convert (observation date, search capture) pairs to alert records.

    The caller supplies actual observation dates and a stable topic. The same
    URL on different days stays separate so updated pages remain observable.
    """
    from urllib.parse import urlsplit

    from .compare import results

    seen = set()
    records = []
    for day, saved in history:
        for page in results(saved)["results"]:
            key = day.isoformat() + " " + page["url"]
            if key in seen:
                continue
            seen.add(key)
            publisher = urlsplit(page["url"]).hostname or ""
            records.append(Record(key, day, publisher, topic, page["url"]))
    return sorted(records, key=lambda row: row.day)
