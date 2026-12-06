#!/usr/bin/env python3
"""Compare static enterprise forwarding with an isolated, local Batfish analyzer."""

import argparse
from copy import deepcopy
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter, sleep
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from netsim.batfish_snapshot import snapshot_files
from netsim import enterprise_reference as reference


SOURCE_PORT = 49152
BASE_URL = "http://127.0.0.1:9996"
FLOW_LIMIT = 16
JAVA_HEAP_MIB = 768
ENTERPRISE_FLOWS = {
    "finance-web": ("FIN-01", "FIN-APP", 80),
    "hr-finance": ("HR-01", "FIN-APP", 80),
    "finance-application-records": ("FIN-APP", "FIN-DATA", 80),
    "soc-management": ("SOC-01", reference.JUMP, 22),
    "it-management": ("IT-01", reference.JUMP, 22),
    "soc-partner": ("SOC-01", "PARTNER-PORTAL", 80),
    "external-partner": ("EXT-01", "PARTNER-PORTAL", 80),
}


def plans(lab, inventory):
    policy = deepcopy(lab)
    policy.add_acl_rule(reference.CORE, reference.SERVICES_ACL, "deny", "tcp",
                        inventory["SOC-01"]["ip"], inventory[reference.JUMP]["ip"], reference.MGMT_RULE,
                        destination_port=22)
    access_port = deepcopy(lab)
    access_port.set_interface_state("FIN-SVC-SW", "fa0/1", False)
    stale = deepcopy(lab)
    stale.add_static_route(reference.CORE, reference.PARTNER_NETWORK, next_hop="10.77.254.22")
    alternate = deepcopy(lab)
    alternate.add_static_route(reference.CORE, reference.PARTNER_NETWORK, next_hop="10.77.254.18")
    reply_acl = deepcopy(lab)
    client, portal = (inventory[name]["ip"] for name in ("SOC-01", "PARTNER-PORTAL"))
    reply_acl.add_acl_rule(reference.FIREWALL, "RETURN-TEST", "deny", "tcp", portal, client, 10, source_port=80)
    reply_acl.add_acl_rule(reference.FIREWALL, "RETURN-TEST", "permit", "ip", "any", "any", 20)
    reply_acl.set_access_group(reference.FIREWALL, "g0/0", "RETURN-TEST", "out")
    reply_stale = deepcopy(lab)
    reply_stale.add_static_route(reference.FIREWALL, reference.subnet(20), next_hop="10.77.254.22")
    reply_alternate = deepcopy(lab)
    reply_alternate.add_static_route(reference.FIREWALL, reference.subnet(20), next_hop="10.77.254.17")
    return (
        ("baseline", lab, [(name, "denied" if name == "hr-finance" else "delivered") for name in ENTERPRISE_FLOWS]),
        ("management-acl", policy, [("soc-management", "denied"), ("it-management", "delivered")]),
        ("finance-port-down", access_port, [("finance-web", "unreachable"), ("it-management", "delivered")]),
        ("stale-partner-next-hop", stale, [("soc-partner", "unreachable"), ("external-partner", "delivered")]),
        ("alternate-partner-uplink", alternate, [("soc-partner", "delivered"), ("hr-finance", "denied")]),
        ("partner-reply-acl", reply_acl, [("soc-partner", "denied"), ("external-partner", "delivered")]),
        ("partner-reply-stale-route", reply_stale, [("soc-partner", "unreachable"), ("external-partner", "delivered")]),
        ("partner-reply-alternate", reply_alternate, [("soc-partner", "delivered"), ("hr-finance", "denied")]),
    )


def _trace_report(trace):
    filters, routes = [], []
    for hop in trace.hops:
        for step in hop.steps:
            detail = step.detail
            if getattr(detail, "filter", None):
                filters.append({"node": hop.node, "name": detail.filter, "action": step.action,
                                "direction": detail.filterType})
            for route in getattr(detail, "routes", ()):
                next_hop = getattr(route.nextHop, "ip", None) or route.nextHopIp
                if route.protocol == "static" and next_hop:
                    routes.append({"node": hop.node, "prefix": route.network, "next_hop": str(next_hop)})
    return {"disposition": trace.disposition, "nodes": [hop.node for hop in trace.hops],
            "filters": filters, "static_routes": routes}


def _native(lab, source, target, inventory, port):
    diagnostic = {}
    allowed, forward, reply = lab._transit(source, inventory[target]["ip"], "tcp", source_port=SOURCE_PORT,
                                           destination_port=port, diagnostic=diagnostic)
    reason = diagnostic.get("reason") or {}
    paths = {key: [hop.lower() for hop in path if hop in lab.devices]
             for key, path in (("forward", forward), ("reply", reply))}
    outcome = "delivered" if allowed else "denied" if reason.get("code", "").startswith("acl_") else "unreachable"
    if allowed and (paths["forward"][-1] != target.lower() or paths["reply"][-1] != source.lower()):
        raise RuntimeError(f"native delivery used an unexpected endpoint for {source} → {target}")
    return {"outcome": outcome, "paths": paths, "reason": reason, "stage": diagnostic.get("stage")}


def _query(session, source, target, inventory, port):
    from pybatfish.datamodel import HeaderConstraints

    headers = HeaderConstraints(srcIps=inventory[source]["ip"], dstIps=inventory[target]["ip"], ipProtocols=["TCP"],
                                srcPorts=str(SOURCE_PORT), dstPorts=str(port))
    answer = session.q.bidirectionalTraceroute(startLocation=source.lower(), headers=headers, maxTraces=FLOW_LIMIT).answer().frame()
    rows = [{"forward": [_trace_report(trace) for trace in row["Forward_Traces"]],
             "reply": [_trace_report(trace) for trace in row["Reverse_Traces"] or []]} for _, row in answer.iterrows()]
    if not rows or any(not row["forward"] or any(len(traces) >= FLOW_LIMIT for traces in row.values()) for row in rows):
        raise RuntimeError(f"Batfish returned missing or potentially truncated traces for {source} → {target}")
    return rows


def _comparison(lab, expected, native, rows):
    """Compare both legs in every returned trace row, never infer a missing leg."""
    if native["outcome"] != expected or not rows or expected not in {"delivered", "denied", "unreachable"}:
        return "disagreed"
    if any(not row["forward"] or any(len(row[leg]) >= FLOW_LIMIT for leg in ("forward", "reply")) for row in rows):
        return "disagreed"

    def accepted(traces, leg):
        return bool(traces) and all(trace["disposition"] == "ACCEPTED"
                                    and trace["nodes"] == native["paths"][leg] for trace in traces)

    if expected == "delivered":
        return "agreed" if all(accepted(row[leg], leg) for row in rows for leg in ("forward", "reply")) else "disagreed"

    failed_leg = native["stage"]
    if failed_leg not in {"forward", "reply"}:
        return "inconclusive"  # source selection is outside this trace contract
    if failed_leg == "reply":
        if not all(accepted(row["forward"], "forward") and row["reply"] for row in rows):
            return "disagreed"
    elif any(row["reply"] for row in rows):
        return "disagreed"

    traces = [trace for row in rows for trace in row[failed_leg]]
    if not traces or any(trace["nodes"] != native["paths"][failed_leg] for trace in traces):
        return "disagreed"
    reason = native["reason"]
    if expected == "denied":
        directions = {"acl_in_denied": ("in", "INGRESS_FILTER"), "acl_out_denied": ("out", "EGRESS_FILTER")}
        if reason.get("code") not in directions:
            return "disagreed"
        direction, filter_type = directions[reason["code"]]
        binding = lab._iface(reason["device"], reason["interface"])
        acl = binding.ip_access_group_in if direction == "in" else binding.ip_access_group_out
        agrees = bool(acl) and all(trace["disposition"] == "DENIED_" + direction.upper() and any(
            step["node"] == reason["device"].lower() and step["name"] == acl and step["action"] == "DENIED"
            and step["direction"] == filter_type for step in trace["filters"]) for trace in traces)
        return "agreed" if agrees else "disagreed"

    # A missing next hop must agree on the selected gateway, not merely the
    # final router. Batfish's uncertainty is not proof of unreachability.
    if reason.get("code") == "next_hop_missing":
        for trace in traces:
            if not any(route["node"] == reason["device"].lower() and route["next_hop"] == reason["next_hop"]
                       for route in trace["static_routes"]):
                return "disagreed"
    dispositions = {trace["disposition"] for trace in traces}
    definite_failures = {"NEIGHBOR_UNREACHABLE", "NO_ROUTE", "NULL_ROUTE"}
    if not dispositions <= definite_failures | {"INSUFFICIENT_INFO"}:
        return "disagreed"
    return "inconclusive" if "INSUFFICIENT_INFO" in dispositions else "agreed"


def _next_hop_evidence(rows, leg, node, prefix, expected):
    """Require the selected route in each trace, not just their union."""
    traces = [trace for row in rows for trace in row[leg]]
    selections = [{route["next_hop"] for route in trace["static_routes"]
                   if route["node"] == node.lower() and route["prefix"] == prefix} for trace in traces]
    return {"packet_tracker": expected, "batfish": sorted(set().union(*selections)),
            "agreed": bool(selections) and all(hops == {expected} for hops in selections)}

def _rss(pid):
    status = Path(f"/proc/{pid}/status").read_text().splitlines()
    return round(int(next(line.split()[1] for line in status if line.startswith("VmHWM:"))) / 1024, 2)


def _ready(process):
    opener = build_opener(ProxyHandler({}))
    deadline = monotonic() + 12
    while monotonic() < deadline and process.poll() is None:
        try:
            with opener.open(BASE_URL + "/v2/version", timeout=1) as response:
                return json.load(response)["Batfish"]
        except URLError:
            sleep(.10)
    raise RuntimeError("the isolated Batfish coordinator did not start")


def _snapshot(session, name, lab, folder):
    for relative, content in snapshot_files(lab).items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    session.init_snapshot(str(folder), name=name)
    statuses = session.q.fileParseStatus().answer().frame()
    issues = session.q.initIssues().answer().frame()
    if len(statuses) != len(lab.devices) or set(statuses["Status"]) != {"PASSED"} or not issues.empty:
        raise RuntimeError(f"snapshot {name} needs parser review\n{statuses.to_string(index=False)}\n{issues.to_string(index=False)}")
    return {key: int(value) for key, value in statuses["File_Format"].value_counts().items()}


def _compare(process, engine, root, started, startup_ms):
    from pybatfish.client.session import Session

    print(f"Batfish {engine} · isolated loopback · 768 MiB Java heap limit", flush=True)
    lab, inventory = reference.build(partner_paths=True)
    session = Session(host="127.0.0.1", port=9996)
    session.set_network("packet-tracker-enterprise")
    report = {"batfish": engine, "pybatfish": version("pybatfish"), "devices": len(lab.devices), "links": len(lab.links),
              "java_heap_mib": JAVA_HEAP_MIB, "startup_ms": startup_ms, "snapshots": []}
    for name, candidate, checks in plans(lab, inventory):
        before = perf_counter()
        parser = _snapshot(session, name, candidate, root / name)
        snapshot = {"name": name, "parsed": parser, "checks": []}
        for check, expected in checks:
            source, target, port = ENTERPRISE_FLOWS[check]
            native = _native(candidate, source, target, inventory, port)
            batfish = _query(session, source, target, inventory, port)
            status = _comparison(candidate, expected, native, batfish)
            comparison = {"id": check, "expected": expected, "status": status,
                          "packet_tracker": native, "batfish": batfish}
            if check == "soc-partner":
                planned = candidate.route_for(reference.CORE, inventory[target]["ip"]).next_hop
                comparison["next_hop"] = _next_hop_evidence(batfish, "forward", reference.CORE,
                                                               reference.PARTNER_NETWORK, planned)
                if not comparison["next_hop"]["agreed"]:
                    comparison["status"] = "disagreed"
                # For a completed forward leg, compare the return static
                # next hop too, including an asymmetric repair.
                if native["paths"]["reply"]:
                    reply_route = candidate.route_for(reference.FIREWALL, inventory[source]["ip"])
                    # An egress ACL denial may still have selected the route.
                    comparison["reply_next_hop"] = _next_hop_evidence(
                        batfish, "reply", reference.FIREWALL, reference.subnet(20), reply_route.next_hop)
                    if not comparison["reply_next_hop"]["agreed"]:
                        comparison["status"] = "disagreed"
            snapshot["checks"].append(comparison)
        passed = sum(check["status"] == "agreed" for check in snapshot["checks"])
        snapshot["elapsed_ms"] = round((perf_counter() - before) * 1000, 2)
        report["snapshots"].append(snapshot)
        print(f"{name:<26} {sum(parser.values())} parsed · {passed}/{len(checks)} path checks agree", flush=True)
        for check in snapshot["checks"]:
            if check["status"] != "agreed":
                outcomes = {leg: sorted({trace["disposition"] for row in check["batfish"] for trace in row[leg]})
                            for leg in ("forward", "reply")}
                print(f"  {check['id']} · {check['status']} · forward {outcomes['forward']} · reply {outcomes['reply']}", flush=True)
    checked = [check for snapshot in report["snapshots"] for check in snapshot["checks"]]
    report["checks"] = len(checked)
    for status in ("agreed", "inconclusive", "disagreed"):
        report[status] = sum(check["status"] == status for check in checked)
    report["analyzer_peak_rss_mib"] = _rss(process.pid)
    report["elapsed_ms"] = round((perf_counter() - started) * 1000, 2)
    print(f"{report['agreed']}/{report['checks']} agree · {report['inconclusive']} inconclusive · {report['disagreed']} disagree", flush=True)
    return report


def _isolated(args):
    interfaces = json.loads(subprocess.check_output(["ip", "-j", "link", "show"], timeout=3))
    if (os.getpid() != 1 or os.readlink("/proc/self/ns/net") == args.private_from
            or [interface["ifname"] for interface in interfaces] != ["lo"]):
        raise RuntimeError("the analyzer requires a freshly isolated PID and network namespace")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True, timeout=3)
    with TemporaryDirectory(prefix="pt-batfish-analysis-") as temporary:
        folder = Path(temporary)
        (folder / "questions").symlink_to(args.assets / "questions", target_is_directory=True)
        (folder / "inputs").mkdir()
        command = [str(args.java), f"-Xmx{JAVA_HEAP_MIB}m", "-XX:ActiveProcessorCount=2", "-XX:+ExitOnOutOfMemoryError",
                   f"-Dlog4j.configurationFile={args.assets / 'log4j2.yaml'}", "-cp", str(args.assets / "allinone-bundle.jar"),
                   "org.batfish.allinone.Main", "-runclient", "false", "-loglevel", "warn", "-coordinatorargs",
                   "-templatedirs questions -containerslocation containers"]
        log = folder / "analyzer.log"
        with log.open("w") as output:
            started = perf_counter()
            with subprocess.Popen(command, cwd=folder, stdout=output, stderr=subprocess.STDOUT) as process:
                try:
                    engine = _ready(process)
                    startup_ms = round((perf_counter() - started) * 1000, 2)
                    report = _compare(process, engine, folder / "inputs", started, startup_ms)
                except Exception:
                    print(log.read_text(errors="replace")[-8000:], file=sys.stderr)
                    raise
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)
    if args.report:
        with args.report.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2)
            file.write("\n")
    if report["disagreed"]:
        return 1
    return 3 if report["inconclusive"] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True, help="directory with the official Batfish jar and questions")
    parser.add_argument("--java", type=Path, required=True, help="path to a compatible Java executable")
    parser.add_argument("--report", type=Path, help="write the detailed comparison to a new JSON file")
    parser.add_argument("--private-from", help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.assets = args.assets.resolve()
    args.java = args.java.resolve()
    if args.private_from:
        return _isolated(args)
    if sys.platform != "linux" or not all(shutil.which(binary) for binary in ("unshare", "ip")):
        parser.error("this comparison requires Linux user namespaces, unshare and ip")
    if not (args.assets / "allinone-bundle.jar").is_file() or not (args.assets / "questions").is_dir():
        parser.error("the assets directory needs the Batfish jar and question templates")
    if args.report and args.report.exists():
        parser.error("choose a new report file")
    isolated = ["unshare", "--user", "--map-root-user", "--net", "--pid", "--fork", "--kill-child", "--mount-proc",
                sys.executable, str(Path(__file__).resolve()), *sys.argv[1:], "--private-from", os.readlink("/proc/self/ns/net")]
    return subprocess.run(isolated, timeout=180).returncode


if __name__ == "__main__":
    raise SystemExit(main())
