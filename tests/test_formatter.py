import json
from pathlib import Path

from src.formatter import format_message, tender_url


def test_formatter_uses_per_trip_price_and_moscow_time():
    path = Path(__file__).parent / "fixtures" / "tenders.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    tender = next(
        row["tender"] for row in data["tenders"] if row["tender"]["id"] == 64451
    )
    text = format_message("new", tender, {})
    assert "20 000 000 ₽" in text
    assert "33 333 ₽/рейс" in text
    assert "33 000–99 000 ₽/рейс" in text
    assert "Расстояние: 232–1 850 км" in text
    assert "12.12.2026 19:00 МСК" in text
    assert tender_url(tender["id"]) == "https://ati.su/tenders/64451"


def test_formatter_calculates_price_from_contract_volume():
    path = Path(__file__).parent / "fixtures" / "tenders.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    tender = next(
        row["tender"] for row in data["tenders"] if row["tender"]["id"] == 64417
    )
    text = format_message("new", tender, {})
    assert "35 000 ₽" in text
    assert "3 500 ₽/рейс" in text

