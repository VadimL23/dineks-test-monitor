import json

from .ati import format_datetime
from .filters import tender_routes


CAR_TYPE_NAMES = {
    1: "тентованный",
    2: "контейнер",
    4: "рефрижератор",
    8: "изотермический",
    16: "фургон",
    32: "микроавтобус",
    128: "бортовой",
    256: "манипулятор",
    4096: "самосвал",
    16384: "автобус",
    8589934592: "автоцистерна",
}
VOLUME_UNITS = {1: "перевозок", 2: "тонн", 3: "куб. м."}
INTENSITY_PERIODS = {1: "в день", 2: "в неделю", 3: "в месяц"}
PHASE_NAMES = {
    0: "приём предложений",
    1: "перевозки",
    2: "итоги",
    3: "дополнительный этап",
}


def money(value):
    return "{:,.0f}".format(float(value)).replace(",", " ")


def _route_label(route, cities):
    origin = cities.get(route.get("from_city_id"), "ID {}".format(route.get("from_city_id")))
    destination = cities.get(
        route.get("to_city_id"), "ID {}".format(route.get("to_city_id"))
    )
    return "{} → {}".format(origin, destination)


def _routes_text(tender, cities):
    routes = tender_routes(tender)
    if not routes:
        return "маршрут не указан"
    labels = [_route_label(route, cities) for route in routes]
    if len(labels) <= 4:
        return "; ".join(labels)
    unique = []
    for label in labels:
        if label not in unique:
            unique.append(label)
    return "{}; ещё {} маршрутов".format(
        "; ".join(unique[:3]), len(labels) - len(unique[:3])
    )


def _distance_text(tender):
    distances = [
        float(route["distance"])
        for route in tender_routes(tender)
        if route.get("distance") is not None and float(route["distance"]) > 0
    ]
    if not distances:
        return "не указано"
    if len(set(distances)) == 1:
        return "{} км".format(money(distances[0]))
    return "{}–{} км".format(money(min(distances)), money(max(distances)))


def _truck_text(tender):
    capacities = []
    names = set()
    for trip in tender.get("trips") or []:
        for truck in trip.get("trucks") or []:
            try:
                capacity = float(truck.get("loading_capacity") or 0)
            except (TypeError, ValueError):
                capacity = 0
            if capacity:
                capacities.append(capacity)
            mask = int(truck.get("car_types") or 0)
            if mask in CAR_TYPE_NAMES:
                names.add(CAR_TYPE_NAMES[mask])
            elif mask:
                names.add("кузов {}".format(mask))
    if capacities:
        capacity_text = "{} т".format(money(max(capacities)))
    else:
        capacity_text = "грузоподъемность не указана"
    return "{}, {}".format(capacity_text, ", ".join(sorted(names)) or "кузов не указан")


def _frequency_text(tender):
    minimum = tender.get("intensity_min")
    maximum = tender.get("intensity_max")
    period = INTENSITY_PERIODS.get(tender.get("intensity_period_id"))
    if minimum is None and maximum is None:
        return "интенсивность не указана"
    if maximum is None or maximum == minimum:
        amount = str(minimum)
    else:
        amount = "{}–{}".format(minimum, maximum)
    return "{} {}{}".format(
        amount, period or "за период", " (по данным тендера)"
    )


def _phase_text(tender):
    phases = []
    for phase in tender.get("phases") or []:
        name = PHASE_NAMES.get(phase.get("phase_type"), "этап")
        phases.append(
            "{}: {} — {}".format(
                name,
                format_datetime(phase.get("start_date")),
                format_datetime(phase.get("end_date")),
            )
        )
    return "; ".join(phases) if phases else "сроки не указаны"


def _price_text(tender):
    with_vat = tender.get("cashless_with_vat")
    without_vat = tender.get("cashless_without_vat")
    total = (
        without_vat
        or with_vat
        or tender.get("cash")
        or tender.get("contract_value")
    )
    contract_text = None
    volume = tender.get("contract_volume")
    unit = VOLUME_UNITS.get(tender.get("contract_volume_unit_id"))
    if total is not None:
        if without_vat is not None and with_vat is not None:
            contract_text = "Стоимость контракта: {} ₽ без НДС ({} ₽ с НДС)".format(
                money(without_vat), money(with_vat)
            )
        else:
            contract_text = "Стоимость контракта: {} ₽".format(money(total))
        if volume and tender.get("contract_volume_unit_id") == 1:
            contract_text += "; оценка {} ₽/рейс".format(
                money(float(total) / float(volume))
            )
        elif volume is not None:
            contract_text += " ({} {})".format(money(volume), unit or "ед.")

    bets = [
        float(route["starting_bet_for_truck"])
        for route in tender_routes(tender)
        if route.get("starting_bet_for_truck") is not None
    ]
    if bets:
        if len(set(bets)) == 1:
            bet = "{} ₽/рейс".format(money(bets[0]))
        else:
            bet = "{}–{} ₽/рейс".format(money(min(bets)), money(max(bets)))
        distances = [
            float(route["distance"])
            for route in tender_routes(tender)
            if route.get("distance")
        ]
        if distances and len(set(bets)) == 1:
            per_km = bets[0] / min(distances)
            bet_text = "Начальная ставка: {} (от {} ₽/км)".format(
                bet, money(per_km)
            )
        else:
            bet_text = "Начальная ставка: {}".format(bet)
        return "; ".join(part for part in (contract_text, bet_text) if part)
    return contract_text or "Цена для перевозчика: не указана"


def format_message(kind, tender, cities, changes=None):
    tender_id = tender["id"]
    if kind == "removed":
        return "Тендер #{} снят с активного списка ATI.".format(tender_id)

    header = "Новый тендер" if kind == "new" else "Изменён тендер"
    lines = [
        "{} #{}".format(header, tender_id),
        "Груз: {}".format(tender.get("cargo_type_name") or "не указан"),
        "Маршруты: {}".format(_routes_text(tender, cities)),
        "Расстояние: {}".format(_distance_text(tender)),
        "Транспорт: {}".format(_truck_text(tender)),
        "Количество машин: {}".format(
            sum(
                int(route.get("number_of_trucks") or 0)
                for route in tender_routes(tender)
            )
            or "не указано"
        ),
        "Интенсивность: {}".format(_frequency_text(tender)),
        "{}".format(_price_text(tender)),
        "Сроки: {}".format(_phase_text(tender)),
    ]
    if kind == "changed":
        fields = json.loads(changes or "[]")
        labels = {
            "status": "статус",
            "deletion_date": "дата снятия",
            "close_date": "дата закрытия",
            "cargo_type_name": "груз",
            "contract_volume": "объём контракта",
            "intensity_min": "интенсивность",
            "intensity_max": "интенсивность",
            "phases": "сроки",
            "trips": "маршруты/транспорт",
            "cashless_with_vat": "стоимость",
            "cashless_without_vat": "стоимость",
            "cash": "стоимость",
            "contract_value": "стоимость",
        }
        changed = ", ".join(labels.get(field, field) for field in fields) or "данные"
        lines.insert(1, "Изменилось: {}".format(changed))
    return "\n".join(lines)


def tender_url(tender_id):
    return "https://ati.su/tenders/{}".format(tender_id)

