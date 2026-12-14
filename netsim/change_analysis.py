"""Forwarding inputs bound to an applied investigation change."""

from hashlib import sha256
from ipaddress import IPv4Address
import json
import re

from .batfish_snapshot import snapshot_files
from .model import LabError


VERSION = 1
MAX_FLOWS = 4
MAX_INPUT = 192_000
MAX_INPUTS = 580_000
MAX_RESULT = 100_000
SIDES = ("before", "after")
FILE_NAME = re.compile(r"(?:configs/[a-z][a-z0-9_-]{0,62}\.cfg|hosts/[a-z][a-z0-9_-]{0,62}\.json|"
                       r"batfish/(?:layer1_topology|runtime_data)\.json)")


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return sha256(encode(data)).hexdigest()


def _tcp_transits(sample):
    records = {}
    for record in sample["transits"]:
        flow = record["flow"]
        if (flow["protocol"] != "tcp" or not record.get("source_ip") or record["omitted_hops"]
                or not all(isinstance(flow[key], int) and 1 <= flow[key] <= 65535
                           for key in ("source_port", "destination_port"))):
            continue
        paths = {side: [hop["device"].lower() for hop in record[side]] for side in ("forward", "reply")}
        stage = "reply" if paths["reply"] else "forward"
        if not paths[stage]:
            continue
        terminal = record[stage][-1]
        code = terminal.get("failure")
        if code is None and (stage != "reply" or not terminal.get("delivered")):
            continue
        outcome = "unreachable" if code else "delivered"
        reason = {"code": code, "device": terminal["device"]} if code else {}
        route = terminal.get("route", {})
        if code == "next_hop_missing":
            reason["next_hop"] = route["next_hop"]
        if code in ("acl_in_denied", "acl_out_denied"):
            denial = terminal["filters"][-1]
            outcome = "denied"
            reason.update(acl=denial["acl"], interface=denial["interface"])
        records.setdefault(tuple(flow.items()), {
            "source_ip": record["source_ip"], "paths": paths, "stage": stage,
            "outcome": outcome, "reason": reason, "decisions": record,
        })
    return records


def prepare(run_id, change, labs, samples, preferred):
    """Capture the two static snapshots and representative observed TCP traffic."""
    files = {side: snapshot_files(lab) for side, lab in zip(SIDES, labs)}
    before, after = samples
    flows = []
    for job in dict.fromkeys((*preferred, *before)):
        if job not in before or job not in after:
            continue
        left, right = _tcp_transits(before[job]), _tcp_transits(after[job])
        match = next((flow for flow in left if flow in right), None)
        if match is not None:
            flows.append({"job": job, "label": before[job]["label"], **dict(match),
                          "native": {"before": left[match], "after": right[match]}})
        if len(flows) == MAX_FLOWS:
            break
    if not flows:
        raise LabError("the recorded probes have no comparable IPv4 TCP transit")
    packet = {"version": VERSION, "run_id": run_id, "change_id": change["id"],
              "change_revision": change["revision"], "snapshots": files, "flows": flows}
    if len(encode(packet)) > MAX_INPUT:
        raise LabError("the forwarding inputs for this change exceed the analysis limit")
    return packet


def binding(packet):
    return {"version": VERSION, "run_id": packet["run_id"], "change_id": packet["change_id"],
            "change_revision": packet["change_revision"], "input_sha256": digest(packet),
            "snapshot_sha256": {side: digest(files) for side, files in packet["snapshots"].items()}}


def read_packet(path):
    with path.open("rb") as handle:
        raw = handle.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise LabError("the forwarding inputs exceed the analysis limit")
    packet = json.loads(raw)
    if (packet["version"] != VERSION or set(packet["snapshots"]) != set(SIDES)
            or not 1 <= len(packet["flows"]) <= MAX_FLOWS):
        raise LabError("invalid configuration analysis input")
    for files in packet["snapshots"].values():
        if not files or any(not FILE_NAME.fullmatch(name) or not isinstance(value, str) for name, value in files.items()):
            raise LabError("invalid forwarding snapshot filenames or content")
    for flow in packet["flows"]:
        for side in SIDES:
            IPv4Address(flow["native"][side]["source_ip"])
        IPv4Address(flow["address"])
    return packet
