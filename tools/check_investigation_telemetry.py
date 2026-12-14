#!/usr/bin/env python3
"""Exercise a private enterprise investigation against a local OpenTelemetry Collector."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from statistics import median
from time import monotonic, perf_counter, sleep
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.packet_tracker_mcp import INVESTIGATION_PATH, Simulator


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def start(stack, command, log, directory):
    output = stack.enter_context(log.open("w"))
    env = {key: value for key, value in os.environ.items() if key != "PACKETTRACKER_BACKUPS"}
    process = subprocess.Popen(command, cwd=directory, env=env, stdout=output, stderr=subprocess.STDOUT)
    stack.callback(stop, process)
    return process


def wait_for(process, ready):
    deadline = monotonic() + 10
    while process.poll() is None and monotonic() < deadline:
        if ready():
            return
        sleep(0.025)
    raise RuntimeError(f"process {process.pid} failed to become ready")


def accepts_connections(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.1):
            return True
    except OSError:
        return False


def rss_mib(process):
    status = Path(f"/proc/{process.pid}/status")
    if status.exists():
        peak = next(line for line in status.read_text().splitlines() if line.startswith("VmHWM:"))
        return round(int(peak.split()[1]) / 1024, 2)
    return None


def act(sim, run, role, action, **values):
    ident, token = run["run_id"], run["tokens"][role]
    current = sim.investigation_view(ident, token)
    result = sim.investigation_action({"run_id": ident, "revision": current["revision"], "action": action, **values},
                                      token=token)
    assert result["ok"], result.get("error")
    return result


def export(sim, run, port, directory, after=0):
    invitation = directory / "soc.json"
    invitation.write_text(json.dumps({"run_id": run["run_id"], "token": run["tokens"]["soc"]}))
    started = perf_counter()
    command = [sys.executable, str(ROOT / "tools/forward_investigation_events.py"), str(invitation),
               "--port", sim.base.rsplit(":", 1)[1], "--collector-port", str(port), "--after", str(after)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    assert rows and all(row["rejected_records"] == 0 and not row["collector_warning"] for row in rows), rows
    assert all(row["cursor"]["through"] == rows[0]["cursor"]["through"] for row in rows)
    assert all(a["cursor"]["next_after"] == b["cursor"]["after"] for a, b in zip(rows, rows[1:]))
    assert not rows[-1]["cursor"]["has_more"]
    return rows, round((perf_counter() - started) * 1000, 2)


def match_metrics(sim, run, page):
    path = INVESTIGATION_PATH + "/metrics?run_id=" + run["run_id"]
    req = Request(sim.base + path, headers={"Authorization": "Bearer " + run["tokens"]["soc"]})
    with sim.opener.open(req, timeout=5) as response:
        text = response.read().decode()
    counters = dict(line.rsplit(" ", 1) for line in text.splitlines() if not line.startswith("#"))
    assert int(counters["packet_tracker_sim_packet_events_total"]) == page["counters"]["packet_events"]
    assert sum(int(value) for key, value in counters.items()
               if key.startswith("packet_tracker_sim_probe_total{")) == page["counters"]["operations"]


def routing_report(sim, run, port, directory):
    ident, soc = run["run_id"], run["tokens"]["soc"]
    view = sim.investigation_view(ident, soc)
    entries = view["observations"]
    failed = next(row for row in entries if row["job"] == "partner-path" and not row["ok"])
    baseline = next(row for row in entries if row["job"] == "partner-path" and row["ok"])
    control = next(row for row in entries if row["job"] == "partner" and row["ok"] and row["time"] >= failed["time"])
    act(sim, run, "soc", "acknowledge", alert_id=view["alerts"][0]["id"])
    act(sim, run, "networking", "set_static_route", change={
        "kind": "static_route", "device": "CORE", "network": "198.51.100.0/24", "next_hop": "10.77.254.18",
    })
    assert act(sim, run, "soc", "verify")["verification"]["passed"]
    act(sim, run, "soc", "submit", device="CORE", route=failed["reason"]["route"],
        baseline=baseline["id"], failure=failed["id"], control=control["id"],
        summary="The alternate firewall uplink restored the intended route.")
    pages, wall_ms = export(sim, run, port, directory)
    match_metrics(sim, run, sim.investigation_events(ident, soc, limit=1))
    act(sim, run, "owner", "close")
    archived = sim.investigation_report(ident, soc)["archive"]["report"]
    assert archived["score"] == 100
    assert archived["evidence"]["failure"] == failed
    assert archived["capture"]["packets"][-1]["seq"] == failed["last_packet"]
    return failed, sum(row["records"] for row in pages), wall_ms


def retention_export(sim, run, port, directory):
    ident, soc = run["run_id"], run["tokens"]["soc"]
    for _ in range(12):
        act(sim, run, "soc", "advance", seconds=60)
    times = []
    for _ in range(5):
        started = perf_counter()
        first = sim.investigation_events(ident, soc)
        times.append((perf_counter() - started) * 1000)
    match_metrics(sim, run, first)
    counters = first["counters"]
    assert counters["retained"] == 512 and counters["dropped"] > 0
    pages, wall_ms = export(sim, run, port, directory)
    end = pages[-1]["cursor"]["next_after"]
    assert end == counters["operations"]
    assert pages[0]["cursor"]["gap"] == first["cursor"]["gap"]
    assert sum(row["records"] for row in pages) == counters["retained"] + 1
    act(sim, run, "soc", "advance", seconds=20)
    resumed, resume_ms = export(sim, run, port, directory, after=end)
    new_end = resumed[-1]["cursor"]["next_after"]
    assert sum(row["records"] for row in resumed) == new_end - end > 0
    return first["cursor"]["gap"], end, new_end, {
        "snapshot_records": counters["retained"], "snapshot_pages": len(pages), "snapshot_ms": wall_ms,
        "resume_records": new_end - end, "resume_ms": resume_ms, "api_page_median_ms": round(median(times), 2),
    }


def records_by_run(output, runs):
    source = output.read_text()
    for run in runs:
        assert all(token not in source for token in run["tokens"].values())
    assert "enterprise-example-secret" not in source
    records = {run["run_id"]: [] for run in runs}
    for line in source.splitlines():
        for resource in json.loads(line)["resourceLogs"]:
            attributes = {row["key"]: row["value"]["stringValue"] for row in resource["resource"]["attributes"]}
            assert attributes["service.name"] == "packet-tracker"
            for scope in resource["scopeLogs"]:
                assert scope["scope"] == {"name": "packet-tracker.investigation-events", "version": "1"}
                for record in scope["logRecords"]:
                    assert int(record["observedTimeUnixNano"]) > 0
                    records[attributes["packet_tracker.run_id"]].append(
                        (record["eventName"], {row["key"]: next(iter(row["value"].values()))
                                              for row in record["attributes"]}))
    return records


def check(collector, directory):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    output, config = directory / "events.jsonl", directory / "collector.json"
    config.write_text(json.dumps({
        "receivers": {"otlp": {"protocols": {"http": {"endpoint": f"127.0.0.1:{port}"}}}},
        "exporters": {"file": {"path": str(output)}},
        "service": {"telemetry": {"metrics": {"level": "none"}},
                    "pipelines": {"logs": {"receivers": ["otlp"], "exporters": ["file"]}}},
    }))
    ready, state = directory / "ready.json", directory / "lab.json"
    with ExitStack() as stack:
        tracker = start(stack, [sys.executable, str(ROOT / "desktop.py"), "--server", "--port", "0",
                                "--state", str(state), "--ready-file", str(ready)],
                        directory / "tracker.log", ROOT)
        otel = start(stack, [collector, f"--config={config}"], directory / "collector.log", directory)
        wait_for(tracker, ready.exists)
        wait_for(otel, lambda: accepts_connections(port))
        sim = Simulator(json.loads(ready.read_text())["port"], writable=True, investigations=True)
        sim.health()
        assert sim.configure(["add pc Existing"])["ok"]
        saved = state.read_bytes()
        routing = sim.investigation_action({"action": "start", "profile": "routing"})
        failed, count, routing_ms = routing_report(sim, routing, port, directory)
        session = sim.investigation_action({"action": "start", "profile": "session"})
        gap, end, new_end, retention = retention_export(sim, session, port, directory)
        assert state.read_bytes() == saved
        peaks = {"simulator_peak_rss_mib": rss_mib(tracker), "collector_peak_rss_mib": rss_mib(otel)}
        stop(otel)

    records = records_by_run(output, [routing, session])
    routing_rows, session_rows = records[routing["run_id"]], records[session["run_id"]]
    assert len(routing_rows) == count
    match = next(attrs for _, attrs in routing_rows if int(attrs["packet_tracker.id"]) == failed["id"])
    assert int(match["packet_tracker.last_packet"]) == failed["last_packet"]
    assert match["packet_tracker.reason.code"] == failed["reason"]["code"]
    assert match["packet_tracker.reason.route"] == failed["reason"]["route"]
    assert [row["stringValue"] for row in match["packet_tracker.path.forward"]["values"]] == failed["paths"]["forward"]
    observed = Counter(int(attrs["packet_tracker.id"]) for name, attrs in session_rows
                       if name == "packet_tracker.observation")
    assert observed == Counter(range(gap["last_id"] + 1, new_end + 1))
    gaps = [attrs for name, attrs in session_rows if name == "packet_tracker.retention_gap"]
    assert len(gaps) == 1
    assert int(gaps[0]["packet_tracker.gap.first_id"]) == gap["first_id"]
    assert int(gaps[0]["packet_tracker.gap.last_id"]) == gap["last_id"]
    return {"collector": subprocess.check_output([collector, "--version"], text=True, timeout=5).strip(),
            "routing": {"records": count, "forward_ms": routing_ms, "archive_score": 100,
                        "failed_observation": failed["id"], "last_packet": failed["last_packet"],
                        "reason": failed["reason"]["code"]},
            "retention": {**retention, "gap": gap, "through": end, "resumed_through": new_end},
            "collector_file_bytes": output.stat().st_size, **peaks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collector", help="path to an OpenTelemetry Collector Contrib executable")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="pt-otlp-check-") as folder:
        directory = Path(folder)
        try:
            print(json.dumps(check(options.collector, directory), indent=2))
        except (AssertionError, OSError, RuntimeError):
            if (directory / "collector.log").exists():
                print((directory / "collector.log").read_text(), file=sys.stderr)
            raise


if __name__ == "__main__":
    main()
