#!/usr/bin/env python3
"""Forward a bounded snapshot of modeled investigation observations to local OTLP/HTTP."""

import argparse
import json
import sys
from pathlib import Path
from time import time_ns
from urllib.error import HTTPError
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from netsim.investigation_events import PAGE_LIMIT, otlp_logs
from tools.packet_tracker_mcp import Simulator


def _publish(opener, port, payload):
    records = payload["resourceLogs"][0]["scopeLogs"][0]["logRecords"]
    if not records:
        return 0, 0, False
    request = Request(f"http://127.0.0.1:{port}/v1/logs", data=json.dumps(payload, allow_nan=False).encode(),
                      headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with opener.open(request, timeout=10) as response:
            if response.status != 200:
                raise ValueError(f"collector did not acknowledge the page (HTTP {response.status})")
            body = response.read(65_537)
    except HTTPError as error:
        with error:
            raise ValueError(f"collector did not acknowledge the page (HTTP {error.code})") from error
    if len(body) > 65_536:
        raise ValueError("collector acknowledgement is too large")
    acknowledgement = json.loads(body)
    if not isinstance(acknowledgement, dict) or not isinstance(acknowledgement.get("partialSuccess", {}), dict):
        raise ValueError("invalid collector acknowledgement")
    partial = acknowledgement.get("partialSuccess", {})
    rejected = partial.get("rejectedLogRecords", 0)
    if isinstance(rejected, str) and rejected.isdecimal() and len(rejected) <= 20:
        rejected = int(rejected)
    if type(rejected) is not int or not 0 <= rejected <= len(records):
        raise ValueError("invalid rejected record count")
    return len(records), rejected, bool(partial.get("errorMessage"))


def forward(simulator, run_id, token, collector_port, *, after=0, through=None, limit=PAGE_LIMIT, progress):
    if type(collector_port) is not int or not 1 <= collector_port <= 65535:
        raise ValueError("collector port must be from 1 to 65535")
    while True:
        page = simulator.investigation_events(run_id, token, after=after, through=through, limit=limit)
        if not page.get("ok"):
            raise ValueError(page.get("error", "simulator rejected the telemetry request"))
        cursor = page["cursor"]
        next_after, bound = cursor["next_after"], cursor["through"]
        if (page.get("run_id") != run_id or cursor["after"] != after or not after <= next_after <= bound
                or (through is not None and through != bound) or (cursor["has_more"] and next_after == after)
                or cursor["has_more"] != (next_after < bound)):
            raise ValueError("invalid simulator telemetry cursor")
        sent, rejected, warning = _publish(simulator.opener, collector_port, otlp_logs(page, observed_time_ns=time_ns()))
        progress({"run_id": run_id, "cursor": cursor, "records": sent, "rejected_records": rejected,
                  "collector_warning": warning})
        if rejected:
            raise ValueError(f"collector rejected {rejected} record(s). The acknowledged cursor is in the last progress line")
        if not cursor["has_more"]:
            return
        after, through = next_after, bound


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("invitation", type=Path, help="SOC workstation invitation JSON")
    parser.add_argument("--port", type=int, default=8765, help="local Packet Tracker HTTP port")
    parser.add_argument("--collector-port", type=int, default=4318, help="local OTLP/HTTP receiver port")
    parser.add_argument("--after", type=int, default=0, help="exclusive observation cursor")
    parser.add_argument("--through", type=int, help="upper observation bound from an earlier snapshot")
    parser.add_argument("--limit", type=int, default=PAGE_LIMIT, help="maximum observations per page")
    options = parser.parse_args()
    try:
        with options.invitation.open("rb") as file:
            raw = file.read(4097)
        if len(raw) > 4096:
            raise ValueError("investigation invitation is too large")
        invitation = json.loads(raw)
        if not isinstance(invitation, dict) or not all(
            isinstance(invitation.get(key), str) and invitation[key] for key in ("run_id", "token")
        ):
            raise ValueError("expected a SOC invitation with a run ID and token")
        simulator = Simulator(options.port, investigations=True)
        forward(simulator, invitation["run_id"], invitation["token"], options.collector_port,
                after=options.after, through=options.through, limit=options.limit,
                progress=lambda result: print(json.dumps(result), flush=True))
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f"Telemetry export failed. {error}\n")


if __name__ == "__main__":
    main()
