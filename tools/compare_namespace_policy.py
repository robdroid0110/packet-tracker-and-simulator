#!/usr/bin/env python3
"""Compare modeled policy, next-hop and link failures with isolated Linux forwarding."""

import argparse
import errno
import json
import os
import resource
import select
import shutil
import subprocess
import sys
from contextlib import ExitStack
from http.server import HTTPServer
from pathlib import Path
from time import perf_counter
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from netsim.model import HttpTransitError, NetworkLab
from tools.probe_namespace_runtime import HealthHandler


SOURCE = "192.0.2.2"
TARGET = "198.51.100.2"
STALE_NEXT_HOP = "198.51.100.99"
TARGET_HOST_ROUTE = TARGET + "/32"
PORT = 80
URL = f"http://{TARGET}/health"


def run(*args, text_input=None):
    return subprocess.run(args, input=text_input, text=True, stdout=subprocess.PIPE, check=True, timeout=4).stdout


def links():
    return {link["ifname"] for link in json.loads(run("ip", "-j", "link", "show"))}


def in_namespace(process, *args):
    return ("nsenter", "--target", str(process.pid), "--net", *args)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
    process.stdout.close()
    process.stdin.close()


def spawn_ready(stack, *args):
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    stack.callback(stop, process)
    ready, _, _ = select.select([process.stdout], [], [], 4)
    if not ready or process.stdout.readline().strip() != "ready":
        raise RuntimeError("isolated namespace process failed to start")
    return process


def connect_endpoint(process, router_link, endpoint_link, router_ip, endpoint_ip):
    run("ip", "link", "add", router_link, "type", "veth", "peer", "name", endpoint_link)
    run("ip", "link", "set", endpoint_link, "netns", str(process.pid))
    run("ip", "addr", "add", router_ip + "/24", "dev", router_link)
    run("ip", "link", "set", router_link, "up")
    run(*in_namespace(process, "ip", "addr", "add", endpoint_ip + "/24", "dev", endpoint_link))
    run(*in_namespace(process, "ip", "link", "set", endpoint_link, "up"))
    run(*in_namespace(process, "ip", "route", "add", "default", "via", router_ip))


def serve():
    if links() != {"lo", "pt-app"}:
        raise RuntimeError("application must use the isolated test link")
    with HTTPServer((TARGET, PORT), HealthHandler) as http:
        print("ready", flush=True)
        http.serve_forever()


def client():
    if links() != {"lo", "pt-client"}:
        raise RuntimeError("client must use the isolated test link")
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(URL, timeout=0.5) as response:
            print(json.dumps({"status": response.status, "body": response.read(128).decode().strip()}))
    except (URLError, TimeoutError) as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(reason, TimeoutError):
            outcome = "timeout"
        elif isinstance(reason, OSError) and reason.errno in {errno.EHOSTUNREACH, errno.ENETUNREACH}:
            outcome = "unreachable"
        else:
            raise
        print(json.dumps({"status": None, "outcome": outcome}))


def linux_availability(fetch):
    route = (TARGET_HOST_ROUTE, "via", STALE_NEXT_HOP, "dev", "pt-gateway-b")
    run("ip", "route", "add", *route)
    lookup = json.loads(run("ip", "-j", "route", "get", TARGET, "from", SOURCE, "iif", "pt-gateway-a"))[0]
    stale = json.loads(run(*fetch))
    run("ip", "route", "del", *route)
    route_restored = json.loads(run(*fetch))

    run("ip", "link", "set", "pt-gateway-b", "down")
    down = json.loads(run("ip", "-j", "link", "show", "dev", "pt-gateway-b"))[0]
    link_loss = json.loads(run(*fetch))
    run("ip", "link", "set", "pt-gateway-b", "up")
    return {"stale_next_hop": {**stale, "selected_gateway": lookup.get("gateway")},
            "route_restored": route_restored,
            "link_down": {**link_loss, "interface": down["ifname"], "admin_up": "UP" in down["flags"]},
            "link_restored": json.loads(run(*fetch))}


def linux_reply_checks(fetch):
    # Same private three-node topology; restrict only the response direction.
    run("nft", "-f", "-", text_input=f"""
        add rule ip packet_tracker forward ip saddr {TARGET} ip daddr {SOURCE} tcp sport {PORT} counter drop
    """)
    denied = json.loads(run(*fetch))
    expressions = json.loads(run("nft", "-j", "list", "chain", "ip", "packet_tracker", "forward"))
    drops = sum(expr["counter"]["packets"] for item in expressions["nftables"] if "rule" in item
                for expr in item["rule"]["expr"] if "counter" in expr)
    run("nft", "flush", "chain", "ip", "packet_tracker", "forward")
    restored = json.loads(run(*fetch))
    route = (SOURCE + "/32", "via", "192.0.2.99", "dev", "pt-gateway-a")
    run("ip", "route", "add", *route)
    lookup = json.loads(run("ip", "-j", "route", "get", SOURCE, "from", TARGET, "iif", "pt-gateway-b"))[0]
    stale = json.loads(run(*fetch))
    run("ip", "route", "del", *route)
    return {"denied": denied, "drop_counter": drops, "restored": restored,
            "stale_next_hop": {**stale, "selected_gateway": lookup.get("gateway")},
            "route_restored": json.loads(run(*fetch))}

def linux_checks(parent_net):
    if os.getpid() != 1 or os.readlink("/proc/self/ns/net") == parent_net or links() != {"lo"}:
        raise RuntimeError("comparison requires a fresh private PID and network namespace")
    resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    forwarding = Path("/proc/sys/net/ipv4/ip_forward")
    if forwarding.read_text().strip() != "1":
        forwarding.write_text("1")
    keep_alive = 'import sys; print("ready", flush=True); sys.stdin.read()'
    script = str(Path(__file__).resolve())
    with ExitStack() as stack:
        user = spawn_ready(stack, "unshare", "--net", sys.executable, "-c", keep_alive)
        app = spawn_ready(stack, "unshare", "--net", sys.executable, "-c", keep_alive)
        connect_endpoint(user, "pt-gateway-a", "pt-client", "192.0.2.1", SOURCE)
        connect_endpoint(app, "pt-gateway-b", "pt-app", "198.51.100.1", TARGET)
        spawn_ready(stack, *in_namespace(app, sys.executable, script, "--serve"))
        if links() != {"lo", "pt-gateway-a", "pt-gateway-b"}:
            raise RuntimeError("unexpected interfaces in the forwarding namespace")
        fetch = in_namespace(user, sys.executable, script, "--client")
        baseline = json.loads(run(*fetch))
        run("nft", "-f", "-", text_input=f"""
            table ip packet_tracker {{
                chain forward {{
                    type filter hook forward priority filter; policy accept;
                    ip saddr {SOURCE} ip daddr {TARGET} tcp dport {PORT} counter drop
                }}
            }}
        """)
        denied = json.loads(run(*fetch))
        expressions = json.loads(run("nft", "-j", "list", "chain", "ip", "packet_tracker", "forward"))
        drops = sum(expr["counter"]["packets"] for item in expressions["nftables"] if "rule" in item
                    for expr in item["rule"]["expr"] if "counter" in expr)
        run("nft", "flush", "chain", "ip", "packet_tracker", "forward")
        restored = json.loads(run(*fetch))
        return {"baseline": baseline, "denied": denied, "restored": restored, "drop_counter": drops,
                "availability": linux_availability(fetch),
                "reply": linux_reply_checks(fetch),
                "router_interfaces": sorted(links()), "router_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}


def modeled_checks():
    lab = NetworkLab()
    for kind, name in (("pc", "CLIENT"), ("router", "GATEWAY"), ("server", "APP")):
        lab.add_device(kind, name)
    for name, via, address, gateway in (
        ("CLIENT", "g0/0", SOURCE, "192.0.2.1"), ("APP", "g0/1", TARGET, "198.51.100.1"),
    ):
        lab.connect(name, "eth0", "GATEWAY", via)
        lab.set_ip(name, "eth0", address + "/24")
        lab.set_ip("GATEWAY", via, gateway + "/24")
        lab.set_gateway(name, gateway)
    lab.set_http_page("APP", "/health", "modeled HTTP service")

    def allowed():
        return lab.http_request("CLIENT", URL)["status"]

    def rejected():
        try:
            allowed()
        except HttpTransitError as exc:
            return exc.reason
        raise RuntimeError("modeled forwarding accepted the interrupted request")

    baseline = allowed()
    lab.add_acl_rule("GATEWAY", "APP-PATH", "deny", "tcp", SOURCE, TARGET, 10, destination_port=PORT)
    lab.set_access_group("GATEWAY", "g0/0", "APP-PATH", "in")
    denied = rejected()
    lab.add_acl_rule("GATEWAY", "APP-PATH", "permit", "tcp", SOURCE, TARGET, 10, destination_port=PORT)
    restored = allowed()

    lab.add_static_route("GATEWAY", TARGET_HOST_ROUTE, next_hop=STALE_NEXT_HOP)
    stale = rejected()
    lab.devices["GATEWAY"].routes.clear()
    route_restored = allowed()
    lab.set_interface_state("GATEWAY", "g0/1", False)
    down = rejected()
    lab.set_interface_state("GATEWAY", "g0/1", True)
    link_restored = allowed()
    lab.add_acl_rule("GATEWAY", "REPLY-PATH", "deny", "tcp", TARGET, SOURCE, 10, source_port=PORT)
    lab.add_acl_rule("GATEWAY", "REPLY-PATH", "permit", "ip", "any", "any", 20)
    lab.set_access_group("GATEWAY", "g0/0", "REPLY-PATH", "out")
    reply_denied = rejected()
    lab.add_acl_rule("GATEWAY", "REPLY-PATH", "permit", "tcp", TARGET, SOURCE, 10, source_port=PORT)
    reply_restored = allowed()
    lab.add_static_route("GATEWAY", SOURCE + "/32", next_hop="192.0.2.99")
    reply_stale = rejected()
    lab.devices["GATEWAY"].routes.clear()
    return {"baseline_status": baseline, "denied": denied, "restored_status": restored,
            "availability": {"stale_next_hop": stale, "route_restored": route_restored,
                             "link_down": down, "link_restored": link_restored},
            "reply": {"denied": reply_denied, "restored": reply_restored,
                      "stale_next_hop": reply_stale, "route_restored": allowed()}}


def compare():
    for program in ("unshare", "ip", "nsenter", "nft"):
        if not shutil.which(program):
            raise RuntimeError(f"required for the Linux policy comparison: {program}")
    modeled = modeled_checks()
    started = perf_counter()
    worker = subprocess.run(
        ["unshare", "--user", "--map-root-user", "--net", "--pid", "--fork", "--kill-child", "--mount-proc",
         sys.executable, str(Path(__file__).resolve()), "--router", os.readlink("/proc/self/ns/net")],
        stdout=subprocess.PIPE, text=True, check=True, timeout=20,
    )
    linux = json.loads(worker.stdout)
    if (linux["baseline"]["status"] != modeled["baseline_status"] or linux["denied"]["status"] is not None
            or modeled["denied"]["code"] != "acl_in_denied" or linux["restored"]["status"] != modeled["restored_status"]
            or linux["baseline"].get("body") != "isolated HTTP service"
            or linux["restored"].get("body") != "isolated HTTP service" or linux["drop_counter"] < 1):
        raise RuntimeError("the isolated Linux path and modeled policy disagreed")
    modeled_availability, observed = modeled["availability"], linux["availability"]
    if (observed["stale_next_hop"]["status"] is not None or observed["link_down"]["status"] is not None
            or observed["link_down"]["admin_up"] or modeled_availability["link_down"]["code"] != "no_route"
            or modeled_availability["stale_next_hop"]["code"] != "next_hop_missing"
            or observed["stale_next_hop"]["selected_gateway"] != modeled_availability["stale_next_hop"]["next_hop"]
            or any(observed[case].get("body") != "isolated HTTP service"
                   or observed[case]["status"] != modeled_availability[case] for case in ("route_restored", "link_restored"))):
        raise RuntimeError("the isolated Linux path and modeled availability disagreed")
    reply, observed_reply = modeled["reply"], linux["reply"]
    if (reply["denied"]["code"] != "acl_out_denied" or reply["denied"]["stage"] != "reply"
            or reply["stale_next_hop"]["code"] != "next_hop_missing" or reply["stale_next_hop"]["stage"] != "reply"
            or observed_reply["denied"]["status"] is not None or observed_reply["drop_counter"] < 1
            or observed_reply["stale_next_hop"]["status"] is not None
            or observed_reply["stale_next_hop"]["selected_gateway"] != reply["stale_next_hop"]["next_hop"]
            or any(observed_reply[case].get("body") != "isolated HTTP service"
                   or observed_reply[case]["status"] != reply[case] for case in ("restored", "route_restored"))):
        raise RuntimeError("the isolated Linux path and modeled return failure disagreed")
    return {"modeled": modeled, "linux": linux, "elapsed_ms": round((perf_counter() - started) * 1000, 2)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--router", help=argparse.SUPPRESS)
    modes.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    modes.add_argument("--client", action="store_true", help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    if arguments.router:
        print(json.dumps(linux_checks(arguments.router)))
    elif arguments.serve:
        serve()
    elif arguments.client:
        client()
    else:
        print(json.dumps(compare(), indent=2))
