#!/usr/bin/env python3
"""Measure connected enterprise fixtures on Linux without using the live lab."""

import argparse
import json
import platform
import resource
import statistics
import subprocess
import sys
from pathlib import Path
from time import perf_counter, process_time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from netsim.enterprise_reference import build
from netsim.enterprise_workload import Workload
from netsim.investigation_package import reference_package
from netsim.model import NetworkLab


def timed(function):
    wall, cpu = perf_counter(), process_time()
    result = function()
    return result, {"ms": round((perf_counter() - wall) * 1000, 2), "cpu_ms": round((process_time() - cpu) * 1000, 2)}


def fixture(count):
    lab, _ = build()
    lab.add_subinterface("CORE", "g0/0", 80, "10.78.0.1/21")
    lab.set_switchport_trunk("DIST-SW", "g0/1", [10, 20, 30, 40, 50, 60, 65, 70, 80])
    frontier = [("DIST-SW", "fa0/9")]
    switch_id = 0
    host_id = 2
    last = "HR-01"
    while len(lab.devices) < count:
        parent, port = frontier.pop(0)
        name = f"S{switch_id}"
        x, y = 100 + switch_id % 10 * 680, 1200 + switch_id // 10 * 290
        lab.add_device("switch", name, x, y)
        lab.connect(parent, port, name, "g0/1")
        lab.set_switchport_trunk(parent, port, [80])
        lab.set_switchport_trunk(name, "g0/1", [80])
        frontier.extend((name, f"fa0/{n}") for n in (11, 12))
        switch_id += 1
        for i in range(1, min(10, count - len(lab.devices)) + 1):
            last = f"Annex-{host_id}"
            lab.add_device("pc", last, x - 120 + (i - 1) % 5 * 60, y + 80 + (i - 1) // 5 * 80)
            lab.connect(name, f"fa0/{i}", last, "eth0")
            lab.set_switchport_access(name, f"fa0/{i}", 80)
            lab.set_ip(last, "eth0", f"10.78.{host_id // 256}.{host_id % 256}/21")
            lab.set_gateway(last, "10.78.0.1")
            lab.devices[last].dns_server = "10.77.70.10"
            host_id += 1
    return lab, last


def worker(count, output):
    (lab, client), construct = timed(lambda: fixture(count))
    path = output / f"lab-{count}.json"
    _, save = timed(lambda: lab.save(str(path)))
    del lab
    trial = NetworkLab()
    _, load = timed(lambda: trial.load(str(path)))
    medians = []
    for _ in range(3):
        flow, timing = timed(lambda: trial.http_request(client, "http://intranet.enterprise.test/"))
        assert flow["status"] == 200, flow
        medians.append(timing)
    package = reference_package()
    recurring = [job for job in package["jobs"] if job["kind"] != "login"]
    workload = Workload(trial, recurring, [])
    before = trial.packet_counter
    _, active = timed(lambda: workload.advance(30))
    packets = trial.packet_counter - before
    report = {"devices": count, "links": len(trial.links), "file_bytes": path.stat().st_size,
              "construct": construct, "save": save, "load": load, "http": medians,
              "http_median_ms": statistics.median(x["ms"] for x in medians),
              "workload": {**active, "sim_seconds": 30, "operations": workload.next_id - 1, "packet_events": packets},
              "process_peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)}
    print(json.dumps(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="directory for disposable fixtures and timings")
    parser.add_argument("--counts", nargs="+", type=int, default=[50, 100, 200, 500, 1000])
    parser.add_argument("--worker", type=int)
    args = parser.parse_args()
    if args.worker is not None:
        worker(args.worker, args.output)
        return
    if any(not 50 <= count <= 1000 for count in args.counts):
        parser.error("device counts must be 50–1000")
    args.output.mkdir(parents=True, exist_ok=True)
    report = {"platform": platform.platform(), "python": platform.python_version(), "runs": []}
    for count in args.counts:
        result = subprocess.run([sys.executable, __file__, str(args.output), "--worker", str(count)],
                                stdout=subprocess.PIPE, text=True, timeout=180)
        result.check_returncode()
        row = json.loads(result.stdout)
        report["runs"].append(row)
        print(json.dumps(row), flush=True)
        (args.output / "enterprise-bench.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
