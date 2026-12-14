#!/usr/bin/env python3
"""Measure connected enterprise fixtures on Linux without using the live lab."""

import argparse
import json
import platform
import resource
import statistics
import subprocess
import sys
from collections import Counter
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


def active_worker(count, output, percent, rounds):
    trial = NetworkLab()
    _, load = timed(lambda: trial.load(str(output / f"lab-{count}.json")))
    clients = sorted((name for name in trial.devices if name.startswith("Annex-")),
                     key=lambda name: int(name.removeprefix("Annex-")))
    selected = clients[::4] if percent == 25 else clients
    if not selected:
        raise RuntimeError("the connected fixture needs annex clients")
    jobs = [
        {"id": source, "source": source, "target": "INTRANET", "hostname": "intranet.enterprise.test",
         "kind": "http" if index % 4 == 0 else "dns", "offset": 1 + index * 60 // len(selected), "interval": 60}
        for index, source in enumerate(selected)
    ]
    workload = Workload(trial, jobs, [])
    samples = []
    for _ in range(rounds):
        first_id, first_packet = workload.next_id, trial.packet_counter
        _, duration = timed(lambda: workload.advance(60))
        samples.append({**duration, "operations": workload.next_id - first_id,
                        "packet_events": trial.packet_counter - first_packet})
    expected = len(selected) * rounds
    outcomes = Counter()
    for (_, outcome), total in workload.probe_counts.items():
        outcomes[outcome] += total
    if outcomes != {"success": expected}:
        failed = [name for name, row in workload.latest.items() if not row["ok"]]
        raise RuntimeError(f"workload returned {dict(outcomes)} instead of {expected} successes, failed clients {failed[:8]}")
    print(json.dumps({"devices": count, "links": len(trial.links), "eligible_clients": len(clients),
                      "active_clients": len(selected), "client_percent": percent, "load": load,
                      "jobs": dict(Counter(job["kind"] for job in jobs)), "round_seconds": 60,
                      "samples": samples, "successful_operations": outcomes["success"],
                      "observations_retained": len(workload.observations),
                      "packet_events_retained": len(trial.simulation["events"]),
                      "process_peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="directory for disposable fixtures and timings")
    parser.add_argument("--counts", nargs="+", type=int, default=[50, 100, 200, 500, 1000])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--active", action="store_true", help="also measure recurring DNS and HTTP from 25%% and 100%% of annex clients")
    mode.add_argument("--active-only", action="store_true", help="run the active workloads on fixtures already in the output directory")
    parser.add_argument("--rounds", type=int, default=2, help="60-second rounds per active trial")
    parser.add_argument("--worker", type=int)
    parser.add_argument("--active-percent", type=int, choices=[25, 100], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    if args.worker is not None:
        if args.active_percent:
            active_worker(args.worker, args.output, args.active_percent, args.rounds)
        else:
            worker(args.worker, args.output)
        return
    if any(not 50 <= count <= 1000 for count in args.counts):
        parser.error("device counts must be 50–1000")
    args.output.mkdir(parents=True, exist_ok=True)
    report = {"platform": platform.platform(), "python": platform.python_version(), "runs": []}
    active = {**report, "runs": []}

    def measure(count, *options):
        result = subprocess.run([sys.executable, __file__, str(args.output), "--worker", str(count), *options],
                                stdout=subprocess.PIPE, text=True, timeout=300 * args.rounds, check=True)
        row = json.loads(result.stdout)
        print(json.dumps(row), flush=True)
        return row

    for count in args.counts:
        if not args.active_only:
            report["runs"].append(measure(count))
            (args.output / "enterprise-bench.json").write_text(json.dumps(report, indent=2) + "\n")
        if args.active or args.active_only:
            for percent in (25, 100):
                active["runs"].append(measure(count, "--active-percent", str(percent), "--rounds", str(args.rounds)))
                (args.output / "enterprise-active.json").write_text(json.dumps(active, indent=2) + "\n")


if __name__ == "__main__":
    main()
