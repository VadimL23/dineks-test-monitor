#!/usr/bin/env python3
import argparse
import json
import logging
import os
import signal
import sys
import time
from pathlib import Path

import requests

from .ati import AtiClient, AtiError
from .filters import matches_filter, tender_routes
from .formatter import format_message, tender_url
from .messenger import MaxApiError, MaxMessenger
from .store import Store


def load_config(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def load_env_file(path=".env"):
    env_path = Path(path)
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def configure_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )


def city_ids_for(tender):
    return {
        city_id
        for route in tender_routes(tender)
        for city_id in (route.get("from_city_id"), route.get("to_city_id"))
        if city_id is not None
    }


class Monitor:
    def __init__(self, config, store, ati, messenger=None):
        self.config = config
        self.store = store
        self.ati = ati
        self.messenger = messenger
        self.running = True

    def stop(self, *_):
        self.running = False

    def sync(self, seed=False):
        run_id = self.store.start_run()
        try:
            tenders = self.ati.fetch_active()
            accepted = []
            rejected = 0
            for tender in tenders:
                matches, reason = matches_filter(
                    tender, self.config.get("filters", {})
                )
                if matches:
                    accepted.append(tender)
                else:
                    rejected += 1
                    logging.debug("Tender %s rejected: %s", tender["id"], reason)
            accepted_ids = {tender["id"] for tender in accepted}
            counts = self.store.observe(tenders, accepted_ids, seed=seed)
            counts["rejected"] = rejected
            self.store.finish_run(
                run_id,
                source_count=len(tenders),
                new_count=counts["new"],
                changed_count=counts["changed"],
                removed_count=counts["removed"],
                rejected_count=counts["rejected"],
            )
            logging.info(
                "source=%s new=%s changed=%s removed=%s rejected=%s",
                len(tenders),
                counts["new"],
                counts["changed"],
                counts["removed"],
                counts["rejected"],
            )
            return counts
        except (AtiError, ValueError, KeyError) as exc:
            self.store.finish_run(run_id, error=str(exc))
            logging.error("source sync failed: %s", exc)
            return None

    def resolve_cities(self, tender):
        ids = city_ids_for(tender)
        cached = self.store.get_cities(ids)
        missing = ids - set(cached)
        if missing:
            fetched = self.ati.fetch_cities(missing)
            self.store.put_cities(fetched)
            cached.update(fetched)
        return cached

    def drain_outbox(self):
        if self.messenger is None:
            return
        for item in self.store.pending_messages():
            self.store.mark_sending(item["id"])
            try:
                tender = json.loads(item["snapshot"])
                cities = self.resolve_cities(tender)
                text = format_message(
                    item["kind"],
                    tender,
                    cities,
                    item.get("changes"),
                )
                self.messenger.send(text, tender_url(tender["id"]))
                self.store.mark_sent(item["id"])
                logging.info(
                    "sent tender=%s kind=%s outbox=%s",
                    tender["id"],
                    item["kind"],
                    item["id"],
                )
            except (
                AtiError,
                MaxApiError,
                requests.RequestException,
                KeyError,
                TypeError,
                ValueError,
            ) as exc:
                attempts = item["attempts"] + 1
                delay = min(60 * (2 ** min(attempts - 1, 4)), 900)
                self.store.mark_failed(item["id"], exc, attempts, delay)
                logging.error(
                    "send failed outbox=%s attempt=%s retry_in=%ss: %s",
                    item["id"],
                    attempts,
                    delay,
                    exc,
                )

    def run(self):
        seed = self.store.is_empty()
        if seed:
            logging.info("database is empty: seeding existing tenders")
            self.sync(seed=True)
        while self.running:
            if not seed:
                self.sync(seed=False)
            seed = False
            self.drain_outbox()
            for _ in range(self.config["poll_interval_seconds"]):
                if not self.running:
                    break
                time.sleep(1)


def build_messenger(config):
    max_config = config.get("max", {})
    token = os.getenv("MAX_TOKEN")
    chat_id = os.getenv("MAX_CHAT_ID") or max_config.get("chat_id")
    if not token or not chat_id:
        logging.warning(
            "MAX_TOKEN or MAX_CHAT_ID is missing; outbox messages will stay pending"
        )
        return None
    return MaxMessenger(
        token,
        chat_id,
        max_config.get("api_base_url", "https://platform-api2.max.ru"),
        os.getenv("MAX_CA_BUNDLE"),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description="ATI tender monitor")
    parser.add_argument(
        "command", choices=("run", "once", "reconcile", "status")
    )
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--seed", action="store_true")
    args = parser.parse_args(argv)

    configure_logging()
    load_env_file()
    config = load_config(args.config)
    store = Store(os.getenv("DATABASE_PATH", config["database"]))
    ati = AtiClient(
        timeout=config.get("source_timeout_seconds", 30),
        page_size=config.get("source_page_size", 200),
        request_interval=config.get("source_request_interval_seconds", 60),
    )
    messenger = build_messenger(config)
    monitor = Monitor(config, store, ati, messenger)

    signal.signal(signal.SIGTERM, monitor.stop)
    signal.signal(signal.SIGINT, monitor.stop)

    try:
        if args.command == "run":
            monitor.run()
        elif args.command == "once":
            monitor.sync(seed=args.seed)
            monitor.drain_outbox()
        elif args.command == "reconcile":
            result = monitor.sync(seed=False)
            if result is None:
                return 1
        else:
            status = store.status()
            last = status.pop("last_run")
            print(json.dumps(status, ensure_ascii=False, indent=2))
            if last:
                print("last_run:", json.dumps(dict(last), ensure_ascii=False))
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())

