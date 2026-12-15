import json
import time

from src.store import Store


def tender(tender_id, cargo="Товар"):
    return {
        "id": tender_id,
        "cargo_type_name": cargo,
        "trips": [],
        "status": 2,
    }


def test_seed_does_not_enqueue_existing_tenders(tmp_path):
    store = Store(str(tmp_path / "test.sqlite3"))
    counts = store.observe([tender(1)], {1}, seed=True)
    assert counts["new"] == 0
    assert store.pending_messages() == []
    store.close()


def test_change_and_removal_are_enqueued_once(tmp_path):
    store = Store(str(tmp_path / "test.sqlite3"))
    store.observe([tender(1)], {1}, seed=True)

    store.observe([tender(1, "Другой товар")], {1})
    assert len(store.pending_messages()) == 1
    assert store.pending_messages()[0]["kind"] == "changed"

    store.observe([], set())
    assert len(store.pending_messages()) == 2
    assert store.pending_messages()[1]["kind"] == "removed"

    store.observe([], set())
    assert len(store.pending_messages()) == 2
    store.close()


def test_failed_message_retries_without_duplicate_queue_item(tmp_path):
    store = Store(str(tmp_path / "test.sqlite3"))
    store.observe([tender(1)], {1}, seed=True)
    store.observe([tender(1, "Другой товар")], {1})
    item = store.pending_messages()[0]
    store.mark_sending(item["id"])
    store.mark_failed(item["id"], "network", 1, 60)
    assert store.pending_messages() == []
    assert store.status()["pending"] == 1
    store.close()


def test_sending_message_is_retried_after_crash_window(tmp_path):
    store = Store(str(tmp_path / "test.sqlite3"))
    store.observe([tender(1)], {1}, seed=True)
    store.observe([tender(1, "Другой товар")], {1})
    item = store.pending_messages()[0]

    store.mark_sending(item["id"])
    assert store.pending_messages() == []

    store.connection.execute(
        "UPDATE outbox SET next_attempt=? WHERE id=?",
        (time.time() - 1, item["id"]),
    )
    store.connection.commit()

    retried = store.pending_messages()
    assert len(retried) == 1
    assert retried[0]["id"] == item["id"]
    assert retried[0]["status"] == "sending"
    store.close()

