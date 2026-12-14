"""Bounded historical DNS inputs and worker evidence for private investigations."""

from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
import json

from .isolated_http_worker import CAPTURE_BYTES
from .isolated_runtime import HOST_TYPES, local_dns_plan
from .model import LabError


VERSION = 1
INPUT_LIMIT = 16
EVIDENCE_LIMIT = 8


def failure(trace):
    if not trace:
        return None
    last = trace[-1]
    network = last["network"]
    if network.get("reason") is not None:
        return {**network["reason"], "stage": network["stage"]}
    if last.get("outcome") == "nxdomain":
        return {"code": "dns_nxdomain", "device": last["server"], "service": "dns"}
    return None


def capture(lab, observation, trace, revision):
    """Copy the actual native decision and just the applicable DNS records."""
    if not trace:
        return None
    first = trace[0]
    source = observation["source"]
    address = first["address"]
    owner = lab.owner_of_ip(address)
    if owner is None or source == owner[0]:
        return None
    server = lab.devices[owner[0]]
    network = first["network"]
    paths = network.get("paths")
    if (server.kind != "server" or lab.devices[source].kind not in HOST_TYPES or not paths
            or any(len(path) > 32 for path in paths.values())):
        return None
    hostname = first["hostname"]
    reason = network.get("reason")
    modeled = {"source": source, "target": server.name, "address": address, "hostname": hostname,
               "transport": "udp", "port": 53, "source_port": network["source_port"], "paths": paths,
               "allowed": reason is None, "reason": reason, "stage": network.get("stage") if reason else None}
    if reason is not None:
        if len(trace) != 1 or observation["ok"] or not observation.get("reason"):
            return None
    else:
        if (not paths["forward"] or not paths["reply"] or paths["forward"][-1] != server.name
                or paths["reply"][-1] != source
                or any(row.get("server") != server.name or row["address"] != address
                       or row["network"].get("paths") != paths or row["network"].get("reason") is not None
                       for row in trace)):
            return None
        try:
            plan = local_dns_plan(lab, server, hostname)
        except LabError:
            return None
        if plan["rcode"] == "NXDOMAIN":
            if len(trace) != 1 or first.get("outcome") != "nxdomain":
                return None
        elif ([row["hostname"] for row in trace] != [answer["name"] for answer in plan["answers"]]
              or [row.get("outcome") for row in trace[:-1]] != ["alias"] * (len(trace) - 1)
              or trace[-1].get("outcome") not in ("answer", "cached")
              or observation.get("response") != plan["answers"][-1]["value"]):
            return None
        modeled["dns"] = plan
    return {"version": VERSION, "revision": revision, "observation": observation["id"],
            "time": observation["time"], "packet_range": [observation["first_packet"], observation["last_packet"]],
            "modeled": deepcopy(modeled)}


def inputs_from_checkpoint(inputs, observations):
    if not isinstance(inputs, dict) or len(inputs) > INPUT_LIMIT:
        raise LabError("invalid saved DNS observation inputs")
    by_id = {str(row["id"]): row for row in observations}
    for key, item in inputs.items():
        row = by_id.get(key)
        if (row is None or row["kind"] != "dns" or not isinstance(item, dict)
                or item.keys() != {"version", "observation", "time", "revision", "packet_range", "modeled"}
                or item["version"] != VERSION or item["observation"] != row["id"]
                or item["time"] != row["time"] or item["packet_range"] != [row["first_packet"], row["last_packet"]]
                or type(item["revision"]) is not int or item["revision"] < 0
                or not isinstance(item["modeled"], dict) or item["modeled"].get("source") != row["source"]):
            raise LabError("invalid saved DNS observation input")
    return inputs


def _binding(run_id, captured):
    encoded = json.dumps({"run_id": run_id, "input": captured}, sort_keys=True, separators=(",", ":")).encode()
    return {**{field: captured[field] for field in ("revision", "observation", "time", "packet_range")},
            "run_id": run_id, "sha256": sha256(encoded).hexdigest()}


def record(run_id, captured, result):
    wire = result["wire"]
    return {"version": VERSION, "binding": _binding(run_id, captured), "modeled": captured["modeled"],
            "outcome": result["outcome"], "wire": wire,
            "capture_sha256": sha256(b64decode(wire["pcap"], validate=True)).hexdigest() if wire else None}


def evidence_from_checkpoint(evidence, run_id, revision):
    if not isinstance(evidence, list) or len(evidence) > EVIDENCE_LIMIT:
        raise LabError("invalid saved isolated DNS evidence")
    seen = set()
    for item in evidence:
        try:
            binding = item["binding"]
            observation = binding["observation"]
            if (item["version"] != VERSION or binding["run_id"] != run_id or type(observation) is not int
                    or observation < 1 or observation in seen or not 0 <= binding["revision"] < revision):
                raise ValueError
            seen.add(observation)
            captured = {field: binding[field] for field in ("revision", "observation", "time", "packet_range")}
            captured.update(version=VERSION, modeled=item["modeled"])
            if binding != _binding(run_id, captured):
                raise ValueError
            wire = item["wire"]
            if item["outcome"] == "completed":
                raw = b64decode(wire["pcap"], validate=True)
                if (not 24 < len(raw) <= CAPTURE_BYTES or len(raw) != wire["capture_bytes"]
                        or sha256(raw).hexdigest() != item["capture_sha256"]):
                    raise ValueError
            elif item["outcome"] != "blocked" or wire is not None or item["capture_sha256"] is not None:
                raise ValueError
        except (ValueError, TypeError, KeyError) as error:
            raise LabError("invalid saved isolated DNS evidence") from error
    return evidence


def summary(item):
    wire = item["wire"]
    return deepcopy({**item, "wire": {key: value for key, value in wire.items() if key != "pcap"} if wire else None})


def citations(records, ids):
    if (not isinstance(ids, list) or len(ids) > EVIDENCE_LIMIT
            or any(type(ident) is not int or ident <= 0 for ident in ids) or len(ids) != len(set(ids))):
        raise LabError("choose distinct retained DNS observation IDs")
    by_id = {record["binding"]["observation"]: record for record in records}
    if any(ident not in by_id for ident in ids):
        raise LabError("cited isolated DNS evidence is missing or no longer retained")
    return [by_id[ident] for ident in ids]
