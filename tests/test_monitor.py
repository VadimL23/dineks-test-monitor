from src.ati import AtiError
from src.monitor import Monitor
from src.store import Store


def tender(tender_id, cargo="Товар"):
    return {
        "id": tender_id,
        "cargo_type_name": cargo,
        "trips": [
            {
                "trucks": [{"loading_capacity": 20, "car_types": "128"}],
                "routes": [
                    {
                        "from_city_id": 1,
                        "to_city_id": 2,
                        "from_country_id": 1,
                        "to_country_id": 1,
                        "distance": 100,
                        "number_of_trucks": 1,
                    }
                ],
            }
        ],
        "status": 2,
    }


class Ati:
    def __init__(self, tenders):
        self.tenders = tenders

    def fetch_active(self):
        return self.tenders

    def fetch_cities(self, city_ids):
        return {city_id: "Город {}".format(city_id) for city_id in city_ids}


class Messenger:
    def __init__(self):
        self.messages = []

    def send(self, text, url):
        self.messages.append((text, url))


def test_first_sync_seeds_without_notification(tmp_path):
    store = Store(str(tmp_path / "test.sqlite3"))
    monitor = Monitor({"filters": {"countries": [1]}}, store, Ati([tender(1)]))

    monitor.sync(seed=True)

    assert store.status()["tenders"] == 1
    assert store.pending_messages() == []
    store.close()


def test_new_tender_is_sent_once_and_marked_sent(tmp_path):
    store = Store(str(tmp_path / "test.sqlite3"))
    store.observe([tender(1)], {1}, seed=True)
    messenger = Messenger()
    monitor = Monitor(
        {"filters": {"countries": [1]}},
        store,
        Ati([tender(1), tender(2)]),
        messenger,
    )

    monitor.sync()
    monitor.drain_outbox()
    monitor.drain_outbox()

    assert len(messenger.messages) == 1
    assert "Новый тендер #2" in messenger.messages[0][0]
    assert store.status()["sent"] == 1
    assert store.status()["pending"] == 0
    store.close()


def test_source_failure_keeps_previous_state(tmp_path):
    store = Store(str(tmp_path / "test.sqlite3"))
    store.observe([tender(1)], {1}, seed=True)

    class FailedAti:
        def fetch_active(self):
            raise AtiError("source unavailable")

    monitor = Monitor({"filters": {"countries": [1]}}, store, FailedAti())
    result = monitor.sync()

    assert result is None
    assert store.status()["tenders"] == 1
    assert store.status()["active"] == 1
    store.close()
