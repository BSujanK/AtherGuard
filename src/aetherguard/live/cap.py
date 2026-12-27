"""District warnings as Common Alerting Protocol 1.2 messages (spec 2026-12-23, part E).

One message per district and target day at Warning or above: Alert when it is first said, Update when the level changes, Cancel
when a later run no longer supports it. An Update or Cancel names the message it replaces, so a warning is never dropped without
a word. The messages are drafts for a warning authority. The status `Actual` is refused here: whether the public is warned is
that authority's decision, and nothing in this package sends anything.

Element order and the code values are those of the OASIS standard, CAP-v1.2 (1 July 2010), section 3.2.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

from .issue_log import IST
from .alert_evidence import PEOPLE_ATTRIBUTION, draft_text
from .district_warnings import WARNING

NAMESPACE = "urn:oasis:names:tc:emergency:cap:1.2"
ALLOWED_STATUS = ("Draft", "Test", "Exercise")
ALERT, UPDATE, CANCEL = "Alert", "Update", "Cancel"
SEVERITY = {2: "Moderate", 3: "Severe"}
FORBIDDEN = set(" ,<&")
NOTE = {"Draft": "Draft of an experimental model for review by a warning authority. Not a public warning.",
        "Test": "Test message of an experimental model. Not a public warning.",
        "Exercise": "Exercise message of an experimental model. Not a public warning."}


def checked_status(status: str) -> str:
    if status not in ALLOWED_STATUS:
        raise ValueError(f"CAP status {status!r} is not allowed: this system may only write {', '.join(ALLOWED_STATUS)}")
    return status


def _time(moment: datetime) -> str:
    return moment.astimezone(IST).isoformat(timespec="seconds")


def in_force(entries: list[dict]) -> dict[tuple[str, str], dict]:
    """{(district_id, target date): newest message} of one issuer's log, without the cancelled ones."""
    newest = {}
    for entry in entries:
        for message in entry["messages"]:
            newest[(message["district_id"], message["date"])] = message
    return {key: m for key, m in newest.items() if m["type"] != CANCEL}


def plan(warnings: dict, active: dict[tuple[str, str], dict]) -> list[dict]:
    """What has to be said now, as {type, district_id, date, level, district, previous}. A carried day says nothing new, and a
    district without a scored cell keeps the message it has."""
    out = []
    for day in warnings["days"]:
        if not day["available"] or day["carried"]:
            continue
        now = {d["district_id"]: d for d in day["districts"] if d["level"] >= WARNING}
        before = {key[0]: m for key, m in active.items() if key[1] == day["date"]}
        for district_id in sorted(now.keys() | before.keys()):
            district, previous = now.get(district_id), before.get(district_id)
            if district_id in day["unassessed"]:
                continue
            if district and previous and district["level"] == previous["level"]:
                continue
            out.append({"type": CANCEL if district is None else UPDATE if previous else ALERT, "district_id": district_id,
                        "date": day["date"], "lead": day["lead"], "level": 0 if district is None else district["level"],
                        "district": district, "previous": previous})
    return out


def _add(parent: ET.Element, name: str, text) -> ET.Element:
    element = ET.SubElement(parent, name)
    element.text = str(text)
    return element


def _named(parent: ET.Element, name: str, key: str, value) -> None:
    element = ET.SubElement(parent, name)
    _add(element, "valueName", key)
    _add(element, "value", value)


def area_of(item: dict) -> str:
    source = item["district"] or item["previous"]["area"]
    if isinstance(source, str):
        return source
    return ", ".join(str(p) for p in (f"{source['district']} district", source["state"], source["country"]) if p)


def message(item: dict, sent: datetime, sender: str, status: str, issuer: str, seq: int, attribution: str) -> dict:
    """One planned message as the record kept in the issue log plus its `xml` bytes."""
    checked_status(status)
    target = date.fromisoformat(item["date"])
    identifier = f"AG-{issuer}-{seq:06d}-{target:%Y%m%d}-{item['district_id']}"
    for name, value in (("identifier", identifier), ("sender", sender)):
        if not value or FORBIDDEN & set(value):
            raise ValueError(f"CAP {name} {value!r} may not be empty or hold a space, comma, < or &")
    area, previous = area_of(item), item["previous"]
    level = {0: "below Warning", 2: "Warning", 3: "Emergency"}[item["level"]]
    root = ET.Element("alert", xmlns=NAMESPACE)
    for name, text in (("identifier", identifier), ("sender", sender), ("sent", _time(sent)), ("status", status),
                       ("msgType", item["type"]), ("source", "AetherGuard daily run"), ("scope", "Restricted"),
                       ("restriction", "For warning authorities and the operators of this system"), ("note", NOTE[status])):
        _add(root, name, text)
    if previous:
        _add(root, "references", f"{previous['sender']},{previous['identifier']},{previous['sent']}")
    info = ET.SubElement(root, "info")
    start = datetime.combine(target, datetime.min.time(), tzinfo=IST)
    when = f"{target.day} {target:%B %Y}"
    cancelled = item["type"] == CANCEL
    for name, text in (("language", "en-IN"), ("category", "Geo"), ("event", "Rain-triggered landslide"),
                       ("responseType", "AllClear" if cancelled else "Monitor"),
                       ("urgency", "Past" if cancelled else "Expected" if item["lead"] == 0 else "Future"),
                       ("severity", "Minor" if cancelled else SEVERITY[item["level"]]),
                       ("certainty", "Unlikely" if cancelled else "Possible")):
        _add(info, name, text)
    if not cancelled:
        _add(info, "onset", _time(max(start, sent)))
    _add(info, "expires", _time(start + timedelta(days=1)))
    _add(info, "senderName", "AetherGuard (experimental landslide early warning)")
    _add(info, "headline", f"{area}: landslide level {level} for {when}")
    if cancelled:
        text = f"The newest run no longer puts this district at Warning or above for {when}. The earlier message is withdrawn."
    else:
        d = item["district"]
        text = (f"{d['emergency']} of {d['cells']} assessed 5 km cells are at Emergency and {d['warning']} at Warning for {when}. "
                "The level says that conditions are among those in which past landslides happened; most cells at this level "
                "see none.")
        if d.get("mostly_snow"):
            text += f" {d['mostly_snow']} of the cells at Warning or Emergency had mostly snow in the last 7 days; the level counts snow as rain."
        if "usual" in d:
            text += " " + draft_text(item["level"], d["usual"], d["people"])
        if item["lead"]:
            text += f" This is a forecast {item['lead']} day{'s' if item['lead'] > 1 else ''} ahead; the district rule was tested for the current day only."
    _add(info, "description", text)
    if not cancelled:
        for key in ("cells", "scored", "watch", "warning", "emergency"):
            _named(info, "parameter", f"cells_{key}" if key != "cells" else "cells", item["district"][key])
        _named(info, "parameter", "lead_days", item["lead"])
        if "people" in item["district"]:
            _named(info, "parameter", "residents", PEOPLE_ATTRIBUTION)
    _named(info, "parameter", "boundaries", attribution)
    where = ET.SubElement(info, "area")
    _add(where, "areaDesc", area)
    _named(where, "geocode", "geoBoundaries-shapeID", item["district_id"])
    ET.indent(root)
    return {"identifier": identifier, "sender": sender, "sent": _time(sent), "type": item["type"], "status": status,
            "district_id": item["district_id"], "date": item["date"], "level": item["level"], "area": area,
            "replaces": previous["identifier"] if previous else None,
            "xml": ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"}


def messages(warnings: dict, entries: list[dict], sent: datetime, sender: str, status: str, issuer: str) -> list[dict]:
    """The messages of a publication that becomes line `len(entries) + 1` of the issuer's log."""
    checked_status(status)
    return [message(item, sent, sender, status, issuer, len(entries) + 1, warnings["attribution"])
            for item in plan(warnings, in_force(entries))]
