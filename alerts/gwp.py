"""Reads GWP's public outage lists."""

import hashlib
import json
import os
import re
import time
from urllib.parse import urlencode

import requests

from alerts.notice import fingerprint

CITIES = {1: "თბილისი", 2: "რუსთავი"}

GWP_HOST = "www.gwp.ge"
GLOBALPING_API = "https://api.globalping.io/v1/measurements"
FETCH_ATTEMPTS = 3
MEASUREMENT_TIMEOUT = 40


class FetchError(Exception):
    pass


def globalping_get(path: str, params: dict) -> tuple[str, bool]:
    """GET a GWP path from inside Georgia. Returns (body, truncated).

    GWP drops connections from abroad, so the request is made by Globalping's
    Georgian probes. Measurements are public: never put a street in `params`.
    """
    headers = {"User-Agent": "gwp-alerts"}
    token = os.getenv("GLOBALPING_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    created = requests.post(
        GLOBALPING_API,
        headers=headers,
        timeout=20,
        json={
            "type": "http",
            "target": GWP_HOST,
            "locations": [{"country": "GE", "limit": 3}],
            "measurementOptions": {
                "protocol": "HTTPS",
                "request": {"method": "GET", "path": path, "query": urlencode(params)},
            },
        },
    )
    if not created.ok:
        raise FetchError(f"Globalping {created.status_code}: {created.text[:300]}")

    url = f"{GLOBALPING_API}/{created.json()['id']}"
    deadline = time.monotonic() + MEASUREMENT_TIMEOUT
    failures = []
    while time.monotonic() < deadline:
        time.sleep(1)
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()
        measurement = response.json()
        failures = []
        for probe_result in measurement["results"]:
            result = probe_result["result"]
            if result["status"] == "finished" and result.get("statusCode") in (200, 204):
                return result.get("rawBody") or "", bool(result.get("truncated"))
            if result["status"] != "in-progress":
                failures.append(f"{result['status']} {result.get('statusCode')}")
        if measurement["status"] != "in-progress":
            break
    raise FetchError(f"no Georgian probe got an answer: {failures}")


def fetch_list(endpoint: str, params: dict) -> tuple[list, bool]:
    for attempt in range(1, FETCH_ATTEMPTS + 1):
        try:
            body, truncated = globalping_get(f"/api/Disconnect/{endpoint}", params)
            return parse_rows(body, truncated), truncated
        except (FetchError, requests.RequestException, ValueError, KeyError) as e:
            print(f"[WARN] {endpoint} attempt {attempt}/{FETCH_ATTEMPTS}: {e}")
            if attempt < FETCH_ATTEMPTS:
                time.sleep(5 * attempt)
    raise FetchError(f"{endpoint} failed after {FETCH_ATTEMPTS} attempts")


def parse_rows(body: str, truncated: bool) -> list:
    if not body.strip():
        return []
    if not truncated:
        rows = json.loads(body)
        if not isinstance(rows, list):
            raise ValueError("expected a JSON list")
        return rows

    # Globalping cuts bodies at 10,000 characters; keep the rows that arrived whole.
    decoder = json.JSONDecoder()
    rows, pos = [], body.index("[") + 1
    while True:
        pos = re.compile(r"[\s,]*").match(body, pos).end()
        try:
            row, pos = decoder.raw_decode(body, pos)
        except ValueError:
            return rows
        rows.append(row)


def fetch_outages(city_id: int) -> tuple[list, list]:
    """Returns (outages, problems). Problems mean some outages may be missing."""
    outages, problems = [], []
    for suffix in ("", "Plan"):
        try:
            rows, truncated = fetch_list(f"ByCity{suffix}", {"cityId": city_id})
            outages += rows
            if not truncated:
                continue
            districts, _ = fetch_list(f"DistrictsByCity{suffix}", {"id": city_id})
        except FetchError as e:
            problems.append(str(e))
            continue
        for district in districts:
            try:
                rows, truncated = fetch_list(
                    f"ByDistrict{suffix}", {"cityId": city_id, "district": district}
                )
                outages += rows
                if truncated:
                    problems.append(f"list for {district} was cut off")
            except FetchError as e:
                problems.append(str(e))
    return outages, problems


def outage_text(outage: dict) -> str:
    return f"{outage.get('address') or ''}\n{outage.get('emailText') or ''}"


def outage_code(outage: dict) -> str:
    return (outage.get("code") or "").strip()


def outage_key(outage: dict) -> str:
    """Same outage gives the same key; a changed time gives a new one."""
    identity = outage_code(outage) or " ".join(outage_text(outage).split())
    return hashlib.sha256(f"{identity}||{fingerprint(outage)}".encode()).hexdigest()[:24]
