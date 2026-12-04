import os
import re
import xml.etree.ElementTree as ET

import requests

from app.services import supabase_service

GVG_SERVICE_URL = "https://www.greenvehicleguide.gov.au/VehicleDataService/GVGDataService.svc"
GVG_SOURCE = "Australian Green Vehicle Guide (ADR)"
GVG_ACTION = (
    "http://www.greenvehicleguide.gov.au/webservices/"
    "IGVGVehicleDataService/GetAllManufacturersVehicleReportData"
)


class VehicleDataError(Exception):
    pass


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _normalise(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _record_fields(element: ET.Element) -> dict[str, str]:
    return {
        _normalise(_local_name(child.tag)): (child.text or "").strip()
        for child in element.iter()
        if child is not element and child.text and child.text.strip()
    }


def _match_efficiency(xml_text: str, make: str, model: str, year: int) -> float | None:
    root = ET.fromstring(xml_text)
    for element in root.iter():
        if _local_name(element.tag).endswith("result") and element.text and element.text.lstrip().startswith("<"):
            try:
                root = ET.fromstring(element.text.strip())
                break
            except ET.ParseError:
                continue
    make_key = _normalise(make)
    model_key = _normalise(model)
    records: list[dict[str, str]] = []
    for element in root.iter():
        fields = _record_fields(element)
        if any(key in fields for key in ("make", "manufacturer", "vehiclemake")) and any(
            key in fields for key in ("model", "vehiclemodel")
        ):
            records.append(fields)

    consumption_keys = (
        "combinedfuelconsumption",
        "combinedconsumption",
        "combinedlper100km",
        "fuelconsumptioncombined",
        "fuelconsumption",
        "consumptionlper100km",
        "combined",
    )
    for fields in records:
        record_make = _normalise(fields.get("make", fields.get("manufacturer", fields.get("vehiclemake", ""))))
        record_model = _normalise(fields.get("model", fields.get("vehiclemodel", "")))
        record_year = next(
            (
                value
                for key, value in fields.items()
                if key in ("year", "modelyear", "vehicleyear", "yearofmanufacture", "manufactureyear")
            ),
            "",
        )
        if record_make != make_key or model_key not in record_model:
            continue
        if record_year and str(year) not in record_year:
            continue

        values = [fields[key] for key in consumption_keys if fields.get(key)]
        if not values:
            values = [
                value
                for key, value in fields.items()
                if ("combined" in key and ("consum" in key or "fuel" in key))
                or ("fuel" in key and "consum" in key)
            ]
        for value in values:
            match = re.search(r"\d+(?:\.\d+)?", value.replace(",", "."))
            if match:
                consumption = float(match.group())
                if 0 < consumption <= 100:
                    return consumption
    return None


def _fetch_gvg_efficiency(make: str, model: str, year: int) -> float:
    login = os.getenv("GVG_LOGIN")
    password = os.getenv("GVG_PASSWORD")
    if not login or not password:
        raise VehicleDataError(
            "Green Vehicle Guide lookup needs GVG_LOGIN and GVG_PASSWORD. "
            "You can enter the vehicle's L/100 km manually in its profile."
        )

    envelope = ET.Element("{http://schemas.xmlsoap.org/soap/envelope/}Envelope")
    body = ET.SubElement(envelope, "{http://schemas.xmlsoap.org/soap/envelope/}Body")
    operation = ET.SubElement(
        body,
        "{http://www.greenvehicleguide.gov.au/webservices/}GetAllManufacturersVehicleReportData",
    )
    namespace = "{http://www.greenvehicleguide.gov.au/webservices/}"
    ET.SubElement(operation, f"{namespace}login").text = login
    ET.SubElement(operation, f"{namespace}password").text = password
    ET.SubElement(operation, f"{namespace}dateTimeFrom").text = ""

    try:
        response = requests.post(
            GVG_SERVICE_URL,
            data=ET.tostring(envelope, encoding="utf-8", xml_declaration=True),
            headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": GVG_ACTION},
            timeout=30,
        )
    except requests.RequestException as error:
        raise VehicleDataError(f"Could not reach the Green Vehicle Guide: {error}") from error
    if not response.ok:
        raise VehicleDataError(f"Green Vehicle Guide returned HTTP {response.status_code}.")
    try:
        efficiency = _match_efficiency(response.text, make, model, year)
    except ET.ParseError as error:
        raise VehicleDataError("Green Vehicle Guide returned data the app could not read.") from error
    if efficiency is None:
        raise VehicleDataError(f"No Green Vehicle Guide fuel-efficiency result found for {year} {make} {model}.")
    return efficiency


def lookup_efficiency(make: str, model: str, year: int) -> tuple[float, str]:
    cached = supabase_service.get_cached_efficiency(make, model, year)
    if cached:
        return float(cached["consumption_l_per_100km"]), cached["source"]
    if not supabase_service.SUPABASE_URL or not supabase_service.SUPABASE_SERVICE_ROLE_KEY:
        raise VehicleDataError("Configure SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY to cache vehicle references.")

    consumption = _fetch_gvg_efficiency(make, model, year)
    supabase_service.cache_efficiency(make, model, year, consumption, GVG_SOURCE)
    return consumption, GVG_SOURCE
