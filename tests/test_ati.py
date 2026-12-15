from src.ati import AtiClient, parse_cities


def test_parse_cities_uses_city_id_from_live_response():
    data = {
        "cities": [
            {"city_id": 13, "name": "Барнаул"},
            {"city_id": 116, "name": "Красноярск"},
        ]
    }
    assert parse_cities(data) == {13: "Барнаул", 116: "Красноярск"}


def test_source_request_interval_is_enforced(monkeypatch):
    client = AtiClient(request_interval=60)
    client._last_request = 100.0
    waits = []
    monkeypatch.setattr("src.ati.time.monotonic", lambda: 130.0)
    monkeypatch.setattr("src.ati.time.sleep", waits.append)

    client._wait()

    assert waits == [30.0]


def test_fetch_active_collects_all_pages(monkeypatch):
    responses = iter(
        [
            {"count": 3, "tenders": [{"tender": {"id": 3}}, {"tender": {"id": 2}}]},
            {"count": 3, "tenders": [{"tender": {"id": 1}}]},
        ]
    )
    client = AtiClient(page_size=2, request_interval=60)
    monkeypatch.setattr(client, "_wait", lambda: None)
    monkeypatch.setattr(
        client,
        "_post",
        lambda url, body: next(responses),
    )

    assert [tender["id"] for tender in client.fetch_active()] == [3, 2, 1]
