#!/usr/bin/env python3
"""Run one policy-gated HTTP service in a disposable Linux network namespace."""

import argparse
import json
import resource
import select
import shutil
import signal
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from time import perf_counter
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from netsim.model import NetworkLab


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        data = b"isolated HTTP service\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def worker(capture):
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    resource.setrlimit(resource.RLIMIT_FSIZE, (2 << 20, 2 << 20))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if [link["ifname"] for link in links] != ["lo"]:
        raise RuntimeError("worker must start in an isolated loopback-only namespace")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True, timeout=3)
    with HTTPServer(("127.0.0.1", 0), HealthHandler) as http:
        port = http.server_address[1]
        with subprocess.Popen(["tcpdump", "-n", "-p", "-U", "--immediate-mode", "-i", "lo", "-w", str(capture),
                               "-Z", "root", "tcp", "port", str(port)], stderr=subprocess.PIPE, bufsize=0) as tcpdump:
            try:
                deadline = perf_counter() + 4
                while perf_counter() < deadline:
                    ready, _, _ = select.select([tcpdump.stderr], [], [], max(0, deadline - perf_counter()))
                    line = tcpdump.stderr.readline() if ready else b""
                    if b"listening on lo" in line:
                        break
                    if not line:
                        raise RuntimeError("capture did not start on the isolated loopback")
                else:
                    raise RuntimeError("capture startup timed out")
                thread = Thread(target=http.handle_request, daemon=True)
                thread.start()
                opener = build_opener(ProxyHandler({}))
                with opener.open(f"http://127.0.0.1:{port}/health", timeout=3) as response:
                    status, body = response.status, response.read(512).decode()
                thread.join(timeout=3)
            finally:
                if tcpdump.poll() is None:
                    tcpdump.send_signal(signal.SIGINT)
                    try:
                        tcpdump.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        tcpdump.kill()
                        tcpdump.wait(timeout=3)
    print(json.dumps({"status": status, "body": body.strip(), "port": port, "links": ["lo"],
                      "cpu_seconds": resource.getrusage(resource.RUSAGE_SELF).ru_utime,
                      "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))


def model_check(lab):
    details = {}
    allowed, _, _ = lab._transit("CLIENT", "198.51.100.2", "tcp", destination_port=80, diagnostic=details)
    return allowed, details.get("reason")


def probe():
    for binary in ("unshare", "ip", "tcpdump", "tshark"):
        if not shutil.which(binary):
            raise SystemExit(f"required for this Linux probe: {binary}")
    lab = NetworkLab()
    for kind, name in (("pc", "CLIENT"), ("router", "R1"), ("server", "APP")):
        lab.add_device(kind, name)
    lab.connect("CLIENT", "eth0", "R1", "g0/0")
    lab.connect("APP", "eth0", "R1", "g0/1")
    lab.set_ip("CLIENT", "eth0", "192.0.2.2/24")
    lab.set_ip("R1", "g0/0", "192.0.2.1/24")
    lab.set_ip("R1", "g0/1", "198.51.100.1/24")
    lab.set_ip("APP", "eth0", "198.51.100.2/24")
    lab.set_gateway("CLIENT", "192.0.2.1")
    lab.set_gateway("APP", "198.51.100.1")
    lab.add_acl_rule("R1", "APPLICATION", "deny", "tcp", "192.0.2.2", "198.51.100.2", 10, destination_port=80)
    lab.set_access_group("R1", "g0/0", "APPLICATION", "in")
    allowed, rejected = model_check(lab)
    if allowed or not rejected or rejected["code"] != "acl_in_denied":
        raise RuntimeError("expected the model to block the isolated service before starting a worker")

    lab.add_acl_rule("R1", "APPLICATION", "permit", "tcp", "192.0.2.2", "198.51.100.2", 10, destination_port=80)
    if not model_check(lab)[0]:
        raise RuntimeError("approved simulated path did not pass")
    with tempfile.TemporaryDirectory(prefix="pt-namespace-runtime-") as folder:
        capture = Path(folder) / "loopback.pcap"
        started = perf_counter()
        result = subprocess.run(["unshare", "--user", "--map-root-user", "--net", "--pid", "--fork",
                                 "--kill-child", sys.executable, __file__, "--worker", str(capture)],
                                text=True, stdout=subprocess.PIPE, check=True, timeout=15)
        wall = perf_counter() - started
        service = json.loads(result.stdout)
        if service["status"] != 200 or service["body"] != "isolated HTTP service":
            raise RuntimeError("unexpected worker HTTP result")
        decoded = subprocess.check_output(["tshark", "-n", "-r", str(capture), "-d", f"tcp.port=={service['port']},http",
                                           "-T", "fields", "-e", "http.request.uri", "-e", "http.response.code"],
                                          text=True, timeout=8)
        if "/health" not in decoded or "200" not in decoded:
            raise RuntimeError("capture did not contain the wire request and response")
        return {"denied_path": rejected, "workers_started": 1, "http": service,
                "elapsed_ms": round(wall * 1000, 2), "pcap_bytes": capture.stat().st_size,
                "decoded_http": [line.strip() for line in decoded.splitlines() if line.strip()]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    if arguments.worker:
        worker(arguments.worker)
    else:
        print(json.dumps(probe(), indent=2))
