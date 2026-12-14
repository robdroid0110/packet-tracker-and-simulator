"""Run a bounded HTTP or DNS exchange across a private Linux veth link."""

import base64
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import re
import select
import signal
import subprocess
import sys
import tempfile
from threading import Thread
from time import monotonic


CLIENT = "192.0.2.2"
SERVER = "192.0.2.3"
CLIENT_PORT = 49152
SERVER_PORT = 80
DNS_PORT = 53
DNS_PAYLOAD_BYTES = 1232
CLIENT_LINK = "pt-client"
SERVER_LINK = "pt-service"
PATH = "/health"
BODY = b"Packet Tracker isolated HTTP service\n"
WALL_SECONDS = 8
MEMORY_BYTES = 128 << 20
CAPTURE_BYTES = 24 << 10


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != PATH:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()
        self.wfile.write(BODY)

    def log_message(self, *_args):
        pass


def _ip(*args):
    return subprocess.check_output(["ip", *args], timeout=2)


def _links():
    return {link["ifname"] for link in json.loads(_ip("-j", "link", "show"))}


def _configure(link, address):
    if _links() != {"lo", link}:
        raise RuntimeError("the worker network has unexpected interfaces")
    _ip("addr", "add", address + "/24", "dev", link)
    _ip("link", "set", link, "up")
    if any(json.loads(_ip("-j", family, "route", "show", "default")) for family in ("-4", "-6")):
        raise RuntimeError("the worker network has a default route")


def _serve(client_namespace, dns=None):
    if os.readlink("/proc/self/ns/net") == client_namespace or _links() != {"lo"}:
        raise RuntimeError("the service requires a fresh network namespace")
    print("namespace ready", flush=True)
    if sys.stdin.readline() != "start\n":
        return
    _configure(SERVER_LINK, SERVER)
    if dns is not None:
        _serve_dns(dns)
        return
    with HTTPServer((SERVER, SERVER_PORT), HealthHandler) as http:
        http.timeout = 3
        print("HTTP ready", flush=True)
        http.handle_request()


def _serve_dns(plan):
    command = ["dnsmasq", "--no-daemon", "--conf-file=/dev/null", "--no-resolv", "--no-hosts",
               "--pid-file=", "--bind-interfaces", f"--listen-address={SERVER}", f"--port={DNS_PORT}",
               f"--edns-packet-max={DNS_PAYLOAD_BYTES}", f"--local=/{plan['hostname']}/"]
    for answer in plan["answers"]:
        flag = "host-record" if answer["type"] == "A" else "cname"
        command.append(f"--{flag}={answer['name']},{answer['value']},{answer['ttl']}")
    os.execvp(command[0], command)


@contextmanager
def _child(command, *, stop=signal.SIGTERM, **options):
    with subprocess.Popen(command, **options) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.send_signal(stop)
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=1)


def _ready(stream, marker):
    deadline = monotonic() + 2
    while monotonic() < deadline:
        readable, _, _ = select.select([stream], [], [], max(0, deadline - monotonic()))
        line = stream.readline() if readable else b""
        if marker in line:
            return line
        if not line:
            break
    raise RuntimeError(f"isolated worker did not report {marker.decode()}")


def _http():
    connection = HTTPConnection(SERVER, SERVER_PORT, timeout=2, source_address=(CLIENT, CLIENT_PORT))
    try:
        connection.request("GET", PATH)
        response = connection.getresponse()
        body = response.read(513)
        if response.status != 200 or body != BODY:
            raise RuntimeError("unexpected isolated service response")
        return {"status": response.status, "body": body.decode("ascii").strip()}
    finally:
        connection.close()


def _dns(plan):
    command = ["dig", "-r", "-4", "-b", f"{CLIENT}#{CLIENT_PORT}", f"@{SERVER}", "-p", str(DNS_PORT),
               plan["hostname"] + ".", "A", "+notcp", "+ignore", "+norecurse", "+nocookie",
               f"+bufsize={DNS_PAYLOAD_BYTES}", "+noall", "+comments", "+answer", "+time=2", "+tries=1"]
    output = subprocess.check_output(command, timeout=3, encoding="ascii")
    match = re.search(r"status: ([A-Z]+), id: (\d+)", output)
    if not match:
        raise RuntimeError("the wire DNS response has no status or transaction ID")
    rows = []
    for line in output.splitlines():
        if not line.strip() or line.startswith(";"):
            continue
        name, ttl, record_class, kind, value = line.split()
        if record_class != "IN" or kind not in ("A", "CNAME"):
            raise RuntimeError("unexpected wire DNS answer type")
        rows.append({"name": name.lower().rstrip("."), "type": kind, "value": value.lower().rstrip("."),
                     "ttl": int(ttl)})
    return {"rcode": match[1], "transaction_id": int(match[2]), "answers": rows}


def _capture(dns=None):
    packet_filter = f"udp and port {DNS_PORT}" if dns else f"tcp and port {SERVER_PORT}"
    snap_length, packets = ("1514", "2") if dns else ("512", "32")
    with tempfile.TemporaryFile() as capture:
        command = ["tcpdump", "-n", "-p", "-U", "--immediate-mode", "-i", CLIENT_LINK,
                   "-s", snap_length, "-c", packets, "-w", "-", "-Z", "root", packet_filter]
        with _child(command, stop=signal.SIGINT, stdout=capture, stderr=subprocess.PIPE, bufsize=0) as collector:
            _ready(collector.stderr, f"listening on {CLIENT_LINK}".encode())
            result = _dns(dns) if dns else _http()
            if dns and collector.wait(timeout=1):
                raise RuntimeError("the DNS capture did not collect both frames")
        capture.seek(0)
        raw = capture.read(CAPTURE_BYTES + 1)
        if not 24 < len(raw) <= CAPTURE_BYTES:
            raise RuntimeError("isolated wire capture is missing or exceeds its limit")
    return {**result, "pcap": base64.b64encode(raw).decode("ascii"), "capture_bytes": len(raw)}


def _watch_controller():
    os.read(0, 1)
    # Exiting PID 1 also tears down any service or capture child.
    os._exit(1)


def _exchange(host_namespace, dns=None):
    import resource

    network_namespace = os.readlink("/proc/self/ns/net")
    if os.getpid() != 1 or network_namespace == host_namespace or _links() != {"lo"}:
        raise RuntimeError("the worker requires fresh PID and network namespaces")
    for limit, value in ((resource.RLIMIT_AS, MEMORY_BYTES), (resource.RLIMIT_CPU, 3),
                         (resource.RLIMIT_FSIZE, CAPTURE_BYTES), (resource.RLIMIT_NOFILE, 64)):
        resource.setrlimit(limit, (value, value))
    signal.signal(signal.SIGALRM, lambda *_: os._exit(1))
    signal.alarm(WALL_SECONDS)
    Thread(target=_watch_controller, daemon=True).start()
    service_command = ["unshare", "--net", sys.executable, "-IB", __file__, "serve", network_namespace]
    if dns is not None:
        service_command.append(json.dumps(dns))
    # No host interfaces or routes are attached. The addresses belong to this temporary wire pair.
    with _child(service_command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE if dns else None, bufsize=0) as service:
        _ready(service.stdout, b"namespace ready")
        _ip("link", "add", CLIENT_LINK, "type", "veth", "peer", "name", SERVER_LINK, "netns", str(service.pid))
        _configure(CLIENT_LINK, CLIENT)
        service.stdin.write(b"start\n")
        if dns:
            startup = _ready(service.stderr, b"dnsmasq: started, version ")
            version = re.search(rb"dnsmasq: started, version ([\w.+-]+)", startup)
            if not version:
                raise RuntimeError("the DNS daemon did not report its version")
            result = _capture(dns)
            result.update(provider="dnsmasq", provider_version=version[1].decode("ascii"), hostname=dns["hostname"])
        else:
            _ready(service.stdout, b"HTTP ready")
            result = _capture()
            if service.wait(timeout=2):
                raise RuntimeError("isolated service failed")
    usage = resource.getrusage(resource.RUSAGE_SELF)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    result.update(client=CLIENT, server=SERVER, link=CLIENT_LINK,
                  client_peak_rss_kib=usage.ru_maxrss, child_peak_rss_kib=children.ru_maxrss,
                  cpu_ms=round(1000 * (usage.ru_utime + usage.ru_stime + children.ru_utime + children.ru_stime), 2))
    return result


if __name__ == "__main__":
    mode, namespace, *args = sys.argv[1:]
    plan = json.loads(args[0]) if args else None
    if mode == "serve":
        _serve(namespace, plan)
    elif mode == "exchange":
        print(json.dumps(_exchange(namespace, plan)), flush=True)
