#!/usr/bin/env python3
"""Measure modeled HTTP workload overhead on fresh, isolated labs."""
import argparse
import json
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from netsim.device_config import action
from netsim.model import NetworkLab
from netsim.samples import load
from netsim.simulation import advance, apply

URL = "http://198.51.100.2/lesson"
COMMAND = {"action": "host_command", "device": "Client", "command": "curl " + URL}


def trial(devices, mode, requests):
    lab = NetworkLab()
    load(lab, "skill-http-acl")
    for index in range(devices - 3):
        lab.add_device("pc", f"Idle{index}")
    if mode == "queued":
        apply(lab, {"action": "mode", "mode": "simulation"})
    start = perf_counter()
    for _ in range(requests):
        if mode == "direct":
            result = lab.http_request("Client", URL)
        else:
            result = action(lab, COMMAND)
            if mode == "queued":
                advance(lab)
                result = lab.simulation["pdus"][result["queued"]]["result"]["output"]
        if result.get("status") != 200:
            raise RuntimeError("The benchmark requires a successful HTTP response")
    elapsed = perf_counter() - start
    log = lab.devices["Web"].config["http_access_log"]
    if len(log) != min(requests, 64):
        raise RuntimeError("Unexpected server log count")
    return elapsed * 1000 / requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--devices", type=int, nargs="+", default=[3, 60])
    parser.add_argument("--requests", type=int, default=20)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if min(args.devices) < 3 or not 1 <= args.requests <= 500 or args.trials < 1:
        parser.error("Use at least 3 devices, 1 to 500 requests, and at least 1 trial")
    results = []
    for devices in args.devices:
        for mode in ("direct", "console", "queued"):
            samples = [trial(devices, mode, args.requests) for _ in range(args.trials)]
            results.append({"devices": devices, "mode": mode,
                            "median_ms_per_request": median(samples), "samples_ms": samples})
    print(json.dumps({
        "platform": platform.platform(), "python": platform.python_version(),
        "requests_per_trial": args.requests,
        "fixture": "Routed client/server sample with optional disconnected idle devices",
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
