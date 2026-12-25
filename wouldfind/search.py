"""Optional Exa search capture. Calls are made only with explicit --go."""

import http.client
import json
import os
import re
import shlex
from datetime import date, datetime, timezone
from pathlib import Path


def exa_key():
    """Use the shell first, then a single variable from .env in the current directory."""
    key = os.environ.get("EXA_API_KEY", "").strip()
    dotenv = Path(".env")
    if not key and dotenv.is_file():
        for line in dotenv.read_text(encoding="utf-8-sig").splitlines():
            match = re.fullmatch(r"\s*(?:export\s+)?EXA_API_KEY\s*=\s*(.*)", line)
            if not match:
                continue
            try:
                fields = shlex.split(match[1], comments=True)
            except ValueError:
                raise ValueError("Check the quotes around EXA_API_KEY in .env") from None
            if len(fields) > 1:
                raise ValueError("Put only the key after EXA_API_KEY= in .env")
            key = fields[0] if fields else ""
    if not key or not key.isascii() or any(not 33 <= ord(c) <= 126 for c in key):
        raise ValueError("Set EXA_API_KEY in .env in the current directory or in your shell")
    return key


def request(query, as_of=None):
    if not query.strip():
        raise ValueError("A search query cannot be blank")
    contents = {"highlights": True}
    if as_of is not None:
        cutoff = date.fromisoformat(as_of)
        if cutoff > datetime.now(timezone.utc).date():
            raise ValueError("Use a cutoff in the past or today")
        contents["snapshotAsOf"] = cutoff.isoformat()
    return {"query": query.strip(), "type": "auto", "numResults": 8, "contents": contents}


def call_exa(payload, key):
    # A connection to a fixed host avoids forwarding the API key on redirects.
    conn = http.client.HTTPSConnection("api.exa.ai", timeout=45)
    try:
        conn.request(
            "POST",
            "/search",
            body=json.dumps(payload).encode(),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status == 401:
            raise ValueError("Exa rejected the key. Check EXA_API_KEY in your shell or .env.")
        if response.status == 403 and "snapshotAsOf" in payload.get("contents", {}):
            raise ValueError(
                "Exa denied Snapshot access (403). Check the key and plan. "
                "Snapshot needs Developer, Growth or Enterprise."
            )
        if response.status != 200:
            raise ValueError(
                f"Exa replied with HTTP {response.status}. No fallback or automatic retry."
            )
        return json.loads(response.read())
    except http.client.HTTPException as error:
        raise ValueError(
            "The search connection failed. Check the output folder before retrying."
        ) from error
    finally:
        conn.close()


def capture_pair(queries, as_of, out, *, go=False, send=call_exa):
    payloads = [request(q, as_of) for q in queries]
    if len(payloads) != 2 or payloads[0] == payloads[1]:
        raise ValueError("Use two different search queries.")
    if not go:
        print("Preview only. Two Exa Auto searches, up to 8 results each.")
        print("Estimated base cost: $0.014 at $7 per 1,000 searches. No requests sent.")
        for payload in payloads:
            print(json.dumps(payload, ensure_ascii=False))
        print("To run, set EXA_API_KEY in .env or your shell and add --go --out NEW_FOLDER.")
        return None

    if not out:
        raise ValueError("Supply --out NEW_FOLDER for a new capture")
    key = exa_key()
    path = Path(out)
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    files = []
    for name, payload in zip(("a", "b"), payloads):
        data = send(payload, key)
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("results"), list)
            or data.get("error")
        ):
            raise ValueError("No valid results array in response")
        if data.get("warnings") or data.get("notices"):
            raise ValueError(
                f"Exa flagged search {name}. Stopping to avoid an uncontrolled comparison."
            )
        pack = {
            "request": payload,
            "data": data,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
        filename = path / (name + ".json")
        with filename.open("x", encoding="utf-8") as f:
            json.dump(pack, f, ensure_ascii=False)
        print(f"Saved {filename}")
        files.append(filename)
    return files
