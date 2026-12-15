import re


PASSENGER_CARGO_ID = 106
PASSENGER_CAR_TYPES = 32 | 16384
PASSENGER_RE = re.compile(
    r"пассажир|автобус|школьн|детей|студент|экскурс|такси|"
    r"вахтов|трансфер|людей|делегаци|сотрудник",
    re.IGNORECASE,
)


def tender_routes(tender):
    return [
        route
        for trip in tender.get("trips") or []
        for route in trip.get("routes") or []
    ]


def tender_car_types(tender):
    result = set()
    for trip in tender.get("trips") or []:
        for truck in trip.get("trucks") or []:
            try:
                result.add(int(truck.get("car_types") or 0))
            except (TypeError, ValueError):
                continue
    return result


def tender_capacity(tender):
    values = []
    for trip in tender.get("trips") or []:
        for truck in trip.get("trucks") or []:
            try:
                values.append(float(truck.get("loading_capacity") or 0))
            except (TypeError, ValueError):
                continue
    return max(values) if values else 0


def matches_filter(tender, config):
    if not tender_routes(tender):
        return False, "нет маршрутов"

    if config.get("reject_passengers", True):
        text = "{} {}".format(
            tender.get("tender_subject") or "",
            tender.get("cargo_type_name") or "",
        )
        car_types = tender_car_types(tender)
        if tender.get("cargo_type_id") == PASSENGER_CARGO_ID:
            return False, "тип груза: люди"
        if car_types and all(
            mask & PASSENGER_CAR_TYPES == mask for mask in car_types
        ):
            return False, "только автобус/микроавтобус"
        if PASSENGER_RE.search(text):
            return False, "пассажирские слова в названии"

    countries = config.get("countries") or []
    if countries:
        route_countries = {
            country
            for route in tender_routes(tender)
            for country in (route.get("from_country_id"), route.get("to_country_id"))
            if country is not None
        }
        if not route_countries.intersection(countries):
            return False, "нет точки в выбранных странах"

    regions = config.get("regions") or []
    if regions:
        route_regions = {
            region
            for route in tender_routes(tender)
            for region in (route.get("from_region_id"), route.get("to_region_id"))
            if region is not None
        }
        if not route_regions.intersection(regions):
            return False, "нет точки в выбранных регионах"

    capacity = tender_capacity(tender)
    minimum = float(config.get("min_loading_capacity_t") or 0)
    maximum = config.get("max_loading_capacity_t")
    if capacity < minimum:
        return False, "грузоподъемность ниже минимума"
    if maximum is not None and capacity > float(maximum):
        return False, "грузоподъемность выше максимума"

    allowed = config.get("allowed_car_types")
    if allowed is not None:
        allowed_mask = sum(int(item) for item in allowed)
        car_types = tender_car_types(tender)
        if not car_types or any(mask & ~allowed_mask for mask in car_types):
            return False, "кузов не входит в настройку"

    return True, None

