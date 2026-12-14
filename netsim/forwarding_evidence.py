"""Bounded IPv4 forwarding decisions for an explicitly observed operation."""

from contextlib import contextmanager
from contextvars import ContextVar


MAX_TRANSITS = 4
MAX_HOPS = 32
_capture = ContextVar("packet_tracker_forwarding_evidence", default=None)


@contextmanager
def capture(lab):
    evidence = {"transits": [], "omitted": 0}
    token = _capture.set((lab, evidence))
    try:
        yield evidence
    finally:
        _capture.reset(token)


def transit(lab, source, address, protocol, source_port, destination_port):
    context = _capture.get()
    if context is None or context[0] is not lab:
        return None
    evidence = context[1]
    transits = evidence["transits"]
    if len(transits) >= MAX_TRANSITS:
        evidence["omitted"] += 1
        return None
    record = {
        "flow": {"source": source, "address": address, "protocol": protocol,
                 "source_port": source_port, "destination_port": destination_port},
        "forward": [], "reply": [], "omitted_hops": 0,
    }
    transits.append(record)
    return record


def hop(record, direction, device, ingress, destination):
    leg = record[direction]
    if len(leg) >= MAX_HOPS:
        record["omitted_hops"] += 1
        return None
    step = {"device": device, "ingress": ingress, "destination": destination, "filters": []}
    leg.append(step)
    return step
