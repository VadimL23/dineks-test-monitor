import json
from pathlib import Path

from src.filters import matches_filter


FIXTURE = Path(__file__).parent / "fixtures" / "tenders.json"
DEFAULT_FILTER = {"countries": [1], "reject_passengers": True}


def load_tender(path, tender_id):
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("tenders", data) if isinstance(data, dict) else data
    for row in rows:
        tender = row.get("tender", row)
        if tender["id"] == tender_id:
            return tender
    raise AssertionError("fixture tender {} not found".format(tender_id))


def test_russian_cargo_tender_is_accepted():
    tender = load_tender(FIXTURE, 64489)
    assert matches_filter(tender, DEFAULT_FILTER) == (True, None)


def test_foreign_only_tender_is_rejected():
    tender = load_tender(FIXTURE, 64467)
    assert matches_filter(tender, DEFAULT_FILTER)[0] is False


def test_passenger_cargo_type_is_rejected():
    tender = load_tender(FIXTURE, 57949)
    assert matches_filter(tender, DEFAULT_FILTER) == (
        False,
        "тип груза: люди",
    )


def test_bus_only_tender_is_rejected():
    tender = load_tender(FIXTURE, 61474)
    assert matches_filter(tender, DEFAULT_FILTER) == (
        False,
        "только автобус/микроавтобус",
    )


def test_region_and_capacity_configuration():
    tender = load_tender(FIXTURE, 64489)
    config = {
        "countries": [1],
        "regions": [999],
        "min_loading_capacity_t": 0,
    }
    assert matches_filter(tender, config)[1] == "нет точки в выбранных регионах"

    config["regions"] = []
    config["min_loading_capacity_t"] = 100
    assert matches_filter(tender, config)[1] == "грузоподъемность ниже минимума"

