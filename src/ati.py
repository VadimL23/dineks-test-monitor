import json
import re
import time
from datetime import datetime, timezone, timedelta

import requests


SEARCH_URL = "https://ati.su/gw/tenders/public/v1/tenders/search"
CITIES_URL = "https://ati.su/gw/gis-dict/public/v1/geo/cities/by-ids"
HEADERS = {
    "accept": "application/json",
    "content-type": "application/json",
    "x-client-name": "tenders-search-ssr",
    "user-agent": "tender-monitor/1.0",
}
MOSCOW = timezone(timedelta(hours=3))


class AtiError(RuntimeError):
    pass


def parse_datetime(value):
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    match = re.match(r"(.*?T\d\d:\d\d:\d\d)(?:\.(\d+))?(.*)$", text)
    if not match:
        return datetime.fromisoformat(text)
    fraction = (match.group(2) or "")[:6].ljust(6, "0")
    parsed = datetime.fromisoformat(
        "{}.{}{}".format(match.group(1), fraction, match.group(3))
    )
    return parsed.astimezone(MOSCOW)


def format_datetime(value):
    parsed = parse_datetime(value)
    return parsed.strftime("%d.%m.%Y %H:%M МСК") if parsed else "не указано"


def parse_cities(data):
    rows = data.get("cities") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise AtiError("ATI cities response has no cities list")
    result = {}
    for row in rows:
        city_id = row.get("city_id", row.get("id"))
        if city_id is not None:
            result[int(city_id)] = row.get("name") or str(city_id)
    return result


class AtiClient:
    def __init__(self, timeout=30, page_size=200, request_interval=60):
        self.timeout = timeout
        self.page_size = page_size
        self.request_interval = request_interval
        self._last_request = 0.0

    def _wait(self):
        delay = self.request_interval - (time.monotonic() - self._last_request)
        if self._last_request and delay > 0:
            time.sleep(delay)

    def _post(self, url, body):
        self._wait()
        self._last_request = time.monotonic()
        try:
            response = requests.post(
                url, headers=HEADERS, json=body, timeout=self.timeout
            )
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise AtiError("ATI request failed: {}".format(exc)) from exc
        if not isinstance(data, dict):
            raise AtiError("ATI returned an unexpected response")
        return data

    def fetch_active(self):
        tenders = []
        skip = 0
        count = None
        while True:
            payload = {
                "tender_statuses": ["1", "2"],
                "take": self.page_size,
                "skip": skip,
                "order_by": 0,
            }
            data = self._post(SEARCH_URL, payload)
            count = int(data.get("count", 0))
            page = data.get("tenders") or []
            tenders.extend(item["tender"] for item in page)
            skip += len(page)
            if not page or skip >= count:
                break
        return tenders

    def fetch_cities(self, city_ids):
        ids = sorted(set(city_ids))
        if not ids:
            return {}
        data = self._post(CITIES_URL, {"ids": ids})
        return parse_cities(data)

