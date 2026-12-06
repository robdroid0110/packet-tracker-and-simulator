"""Versioned observation pages and a projection into OpenTelemetry logs."""

from itertools import islice

from .model import LabError


FORMAT = "packet-tracker.investigation-events"
VERSION = 1
PAGE_LIMIT = 128
REQUIRED_FIELDS = (
    "id", "time", "observed_at", "job", "kind", "source", "target",
    "scheduled", "ok", "first_packet", "last_packet",
)
OPTIONAL_FIELDS = (
    "outcome", "authentication_packet", "identity_packet", "session_id", "runtime_device", "destination_ip",
)
REASON_FIELDS = ("code", "stage", "device", "interface", "service", "route", "next_hop")


def _project(row):
    event = {key: row[key] for key in REQUIRED_FIELDS}
    event.update({key: row[key] for key in OPTIONAL_FIELDS if key in row})
    if row.get("reason"):
        reason = row["reason"]
        event["reason"] = {key: reason[key] for key in REASON_FIELDS if key in reason}
        if "attachment" in reason:
            link = reason["attachment"]
            event["reason"]["attachment"] = {"reason": link["reason"], "endpoints": [
                {key: endpoint[key] for key in ("device", "interface", "admin_up", "powered")}
                for endpoint in link["endpoints"]
            ]}
    if row.get("paths"):
        event["paths"] = {direction: list(row["paths"][direction]) for direction in ("forward", "reply")}
    if row["kind"] == "http" and type(row.get("response")) is int:
        event["http_status"] = row["response"]
    return event


def page(run_id, revision, workload, *, after=0, limit=PAGE_LIMIT, through=None):
    """Read a bounded chronological slice of an append-only observation sequence."""
    journal = workload.observations
    latest = workload.next_id - 1
    if type(after) is not int or not 0 <= after <= latest:
        raise LabError("after must be a cursor in this investigation")
    if type(limit) is not int or not 1 <= limit <= PAGE_LIMIT:
        raise LabError(f"event page limit must be from 1 to {PAGE_LIMIT}")
    if through is None:
        through = latest
    elif type(through) is not int or not after <= through <= latest:
        raise LabError("through must be between the cursor and the latest observation")

    oldest = journal[0]["id"] if journal else latest + 1
    missing_through = min(through, oldest - 1)
    gap = {"first_id": after + 1, "last_id": missing_through} if missing_through > after else None
    resume = max(after, missing_through)
    events = []
    if resume < through:
        start = resume + 1 - oldest
        stop = min(start + limit, through + 1 - oldest)
        events = [_project(row) for row in islice(journal, start, stop)]
    resume = events[-1]["id"] if events else resume
    return {
        "ok": True, "format": FORMAT, "version": VERSION, "run_id": run_id, "revision": revision,
        "cursor": {"after": after, "next_after": resume, "through": through, "has_more": resume < through, "gap": gap},
        "counters": {"operations": latest, "packet_events": workload.lab.packet_counter,
                     "retained": len(journal), "dropped": latest - len(journal),
                     "oldest_available": oldest if journal else None},
        "events": events,
    }


def _otlp_value(value):
    if type(value) is bool:
        return {"boolValue": value}
    if type(value) is int:
        return {"intValue": str(value)}
    if type(value) is float:
        return {"doubleValue": value}
    if isinstance(value, list):
        return {"arrayValue": {"values": [{"stringValue": item} for item in value]}}
    return {"stringValue": value}


def _attributes(values):
    return [{"key": f"packet_tracker.{key}", "value": _otlp_value(value)}
            for key, value in values.items() if value is not None]


def otlp_logs(events_page, *, observed_time_ns):
    """Encode projected observations using the OTLP HTTP JSON log representation."""
    if events_page.get("format") != FORMAT or events_page.get("version") != VERSION:
        raise ValueError("unsupported investigation event page")

    def record(name, body, values, *, gap=False):
        return {
            "observedTimeUnixNano": str(observed_time_ns),
            "eventName": f"packet_tracker.{name}",
            "severityNumber": 13 if gap else 9,
            "severityText": "WARN" if gap else "INFO",
            "body": {"stringValue": body},
            "attributes": _attributes(values),
        }

    records = []
    gap = events_page["cursor"]["gap"]
    if gap:
        records.append(record("retention_gap", "Investigation observations expired", {
            "gap.first_id": gap["first_id"], "gap.last_id": gap["last_id"],
            "gap.count": gap["last_id"] - gap["first_id"] + 1,
        }, gap=True))
    for event in events_page["events"]:
        values = {key: event[key] for key in (*REQUIRED_FIELDS, *OPTIONAL_FIELDS, "http_status") if key in event}
        reason = event.get("reason", {})
        values.update({f"reason.{key}": reason[key] for key in REASON_FIELDS if key in reason})
        if "attachment" in reason:
            link = reason["attachment"]
            values["reason.attachment.state"] = link["reason"]
            values["reason.attachment.endpoints"] = [
                f"{item['device']}:{item['interface']}" for item in link["endpoints"]
            ]
            values["reason.attachment.admin_down"] = [
                f"{item['device']}:{item['interface']}" for item in link["endpoints"] if not item["admin_up"]
            ]
        paths = event.get("paths", {})
        values.update({f"path.{key}": paths[key] for key in ("forward", "reply") if key in paths})
        records.append(record("observation", f"Modeled {event['kind']} observation", values))
    return {
        "resourceLogs": [{
            "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "packet-tracker"}},
                                        *_attributes({"run_id": events_page["run_id"]})]},
            "scopeLogs": [{"scope": {"name": FORMAT, "version": str(VERSION)}, "logRecords": records}],
        }],
    }
