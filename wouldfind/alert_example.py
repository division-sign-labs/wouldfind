"""Compare three alert rules on six public reports. Python 3.9 or newer."""

import csv
from datetime import date
from pathlib import Path

from .alerts import Event, Record


def load_records(path=None):
    with (Path(path) if path else Path(__file__).resolve().parent / "examples" / "alerts.csv").open(
        encoding="utf-8", newline=""
    ) as f:
        return [
            Record(r["id"], date.fromisoformat(r["date"]), r["source"], r["topic"], r["url"])
            for r in csv.DictReader(f)
        ]


def required_events():
    july = date(2026, 7, 2)
    august = date(2026, 8, 27)
    return (
        Event("Initial recall", july, july, frozenset(["r1"])),
        Event("Recall expansion", august, august, frozenset(["r2", "r3", "r4", "r5", "r6"])),
    )


def by_url(item, sent):
    return all(old.url != item.url for old in sent)


def by_topic(item, sent):
    return all(old.topic != item.topic for old in sent)


def official(item, sent):
    return item.source == "CPSC" and by_url(item, sent)


RULES = {"url": by_url, "topic": by_topic, "official": official}
