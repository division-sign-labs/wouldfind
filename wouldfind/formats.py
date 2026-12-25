"""Read local feed exports. No files or links inside an export are fetched."""

import csv
import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from .feeds import Item, parse_day


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _published(value):
    if not value:
        raise ValueError("Cannot replay an undated entry. Supply observation dates in JSONL.")
    if len(value) == 10:
        return parse_day(value)
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        instant = parsedate_to_datetime(value)
    if instant.tzinfo:
        instant = instant.astimezone(timezone.utc)
    return instant.date()


def _xml(raw):
    if "<!DOCTYPE" in raw or "<!ENTITY" in raw:
        raise ValueError("XML declarations for DTDs or entities are unsupported")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid feed XML: {exc}") from exc
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    if root.tag == "rss":
        channel = root.find("channel")
        if channel is None:
            raise ValueError("No channel in RSS file")
    elif root.tag == "feed":
        channel = root
    else:
        raise ValueError("Expected an RSS 2.0 or Atom feed")

    def field(element, *names):
        for name in names:
            child = element.find(name)
            if child is not None:
                value = "".join(child.itertext()).strip()
                if value:
                    return value
        return ""

    for row in channel:
        if row.tag not in ("item", "entry"):
            continue
        url = next(
            (
                link.get("href") or (link.text or "").strip()
                for link in row.findall("link")
                if link.get("rel", "alternate") == "alternate"
            ),
            "",
        )
        uid = field(row, "guid", "id") or url
        day = _published(field(row, "published", "pubDate", "updated", "date"))
        yield Item(
            uid,
            day,
            field(row, "title") or uid,
            url,
            field(row, "source") or field(channel, "title"),
            field(row, "summary", "description", "content", "encoded"),
        )


def load_feed(filename):
    path = Path(filename)
    ext = path.suffix.lower()
    raw = path.read_text(encoding="utf-8-sig")
    if ext in (".rss", ".xml", ".atom") or raw.lstrip().startswith("<"):
        return list(_xml(raw)), "publication dates"
    if ext == ".csv":
        import io

        reader = csv.DictReader(io.StringIO(raw, newline=""))
        keys = set(reader.fieldnames or [])
        if not {"date", "title"} <= keys or not {"id", "url"} & keys:
            raise ValueError(f"{path}: CSV needs date, title and either id or url")
        rows = list(reader)
    elif raw.lstrip().startswith("["):
        rows = json.loads(raw)
    else:
        rows = []
        for n, line in enumerate(raw.splitlines(), 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except ValueError as exc:
                    raise ValueError(f"{path}:{n}: expected one JSON object per line") from exc
    items = []
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise TypeError(f"{path}: record {n} must be an object")
        try:
            items.append(Item.from_dict(row))
        except ValueError as exc:
            raise ValueError(f"{path}: record {n}: {exc}") from exc
    return items, "recorded dates"
