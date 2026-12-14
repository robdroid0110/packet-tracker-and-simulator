"""Opt-in exchanges between modeled paths and bounded Linux services."""

from copy import deepcopy
from ipaddress import IPv4Address
from operator import itemgetter
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic, perf_counter

from .isolated_http_worker import (BODY, CAPTURE_BYTES, CLIENT_PORT, DNS_PAYLOAD_BYTES, DNS_PORT,
                                   MEMORY_BYTES, SERVER_PORT, WALL_SECONDS)
from .model import LabError, NetworkLab
from .execution_provider import ProviderLifecycle, RuntimeBusy, RuntimeCancelled, RuntimeConflict, RuntimeUnavailable


API_PATH = "/api/linux-runtime"
WORKER = Path(__file__).with_name("isolated_http_worker.py").resolve()
HOST_TYPES = {"pc", "server"}
SERVICES = {"http": ("tcp", SERVER_PORT, "GET /health"), "dns": ("udp", DNS_PORT, "DNS A query")}


def _addresses(device):
    return list(dict.fromkeys(str(port.ipv4.ip) for port in device.interfaces.values() if port.ip))


def _dns_records(device):
    return device.config.get("services", {}).get("dns", {}).get("records", {})


def local_dns_plan(lab, server, hostname):
    name = hostname
    records = _dns_records(server)
    answers, visited = [], set()
    for _ in range(16):
        if name in visited:
            raise LabError("The modeled DNS alias chain contains a loop.")
        visited.add(name)
        record = records.get(name, {})
        kind = "A" if name in server.dns_records else record.get("type")
        if kind in ("A", "CNAME"):
            ttl = record.get("ttl", 300)
            if type(ttl) is not int or not 0 <= ttl <= 86400:
                raise LabError("The modeled DNS record has an invalid TTL.")
            value = server.dns_records[name] if name in server.dns_records else record.get("value")
            if not isinstance(value, str):
                raise LabError("The modeled DNS record has an invalid value.")
            try:
                value = str(IPv4Address(value)) if kind == "A" else lab._valid_dns_name(value)
            except ValueError as exc:
                raise LabError("The modeled DNS A record has an invalid IPv4 address.") from exc
            answers.append({"name": name, "type": kind, "value": value, "ttl": ttl})
            if kind == "CNAME":
                name = value
                continue
            # Bound the response even without DNS name compression.
            size = 29 + len(hostname) + sum(
                len(row["name"]) + 12 + (4 if row["type"] == "A" else len(row["value"]) + 2)
                for row in answers)
            if size > DNS_PAYLOAD_BYTES:
                raise LabError("Select a local DNS record with a shorter alias chain for this UDP check.")
            return {"hostname": hostname, "rcode": "NOERROR", "answers": answers}
        if any(row.get("type") == "NS" and (name == zone or name.endswith("." + zone))
               for zone, row in records.items()):
            raise LabError("Select a DNS name served directly by this modeled server.")
        if answers:
            raise LabError("Select a local alias with an existing A target.")
        return {"hostname": hostname, "rcode": "NXDOMAIN", "answers": []}
    raise LabError("The modeled DNS alias chain exceeds the lookup limit.")


def _validate_dns_plan(plan):
    def invalid():
        raise LabError("The captured local DNS plan is invalid.")

    if not isinstance(plan, dict) or plan.keys() != {"hostname", "rcode", "answers"}:
        invalid()
    name, answers = plan["hostname"], plan["answers"]
    if not isinstance(name, str) or NetworkLab._valid_dns_name(name) != name or not isinstance(answers, list):
        invalid()
    if plan["rcode"] == "NXDOMAIN" and not answers:
        return
    if plan["rcode"] != "NOERROR" or not 1 <= len(answers) <= 16:
        invalid()
    size = 29 + len(name)
    visited = set()
    for index, row in enumerate(answers):
        if (not isinstance(row, dict) or row.keys() != {"name", "type", "value", "ttl"}
                or row["name"] != name or name in visited or not isinstance(row["value"], str)
                or type(row["ttl"]) is not int or not 0 <= row["ttl"] <= 86400):
            invalid()
        visited.add(name)
        last = index == len(answers) - 1
        if row["type"] != ("A" if last else "CNAME"):
            invalid()
        value = row["value"]
        try:
            canonical = str(IPv4Address(value)) if last else NetworkLab._valid_dns_name(value)
        except ValueError:
            invalid()
        if value != canonical:
            invalid()
        size += len(name) + 12 + (4 if last else len(value) + 2)
        name = value
    if size > DNS_PAYLOAD_BYTES:
        invalid()


def _modeled_route(lab, request, service="http"):
    from .device_services import listening

    source, target, requested_address = (request[key] for key in ("source", "target", "address"))
    client, server = lab._device(source), lab._device(target)
    if client.kind not in HOST_TYPES or server.kind != "server" or source == target:
        raise LabError("select a PC or server client and a different server")
    transport, port, _ = SERVICES[service]
    hostname = lab._valid_dns_name(request["hostname"]) if service == "dns" else None
    try:
        address = str(IPv4Address(requested_address))
    except ValueError as exc:
        raise LabError("enter a modeled server IPv4 address") from exc
    owner = lab.owner_of_ip(address)
    if not owner or owner[0] != target:
        raise LabError("the selected address must belong to the modeled server")

    diagnostic = {}
    source_ip = lab._source_ip_for_destination(source, address)
    allowed, forward, reply = lab._transit(source, address, transport, source_port=CLIENT_PORT,
                                           destination_port=port, diagnostic=diagnostic)
    reason = diagnostic.get("reason")
    if allowed and (forward[-1] != target or reply[-1] != source):
        reason = {"code": "endpoint_mismatch", "device": target}
    if allowed and reason is None and not listening(server, service):
        reason = {"code": "modeled_service_disabled", "device": target}
    result = {"source": source, "source_ip": source_ip, "target": target, "address": address,
              "source_port": CLIENT_PORT, "port": port, "transport": transport, "allowed": allowed and reason is None,
              "reason": reason, "stage": diagnostic.get("stage") if not allowed else None,
              "paths": {"forward": [hop for hop in forward if hop in lab.devices],
                        "reply": [hop for hop in reply if hop in lab.devices]}}
    if hostname is not None:
        result["hostname"] = hostname
        if result["allowed"]:
            result["dns"] = local_dns_plan(lab, server, hostname)
    return result


def _run_worker(unshare, interpreter, job=None, *, dns=None):
    command = [unshare, "--user", "--map-root-user", "--net", "--pid", "--fork", "--kill-child", "--mount-proc",
               interpreter, "-IB", str(WORKER), "exchange", os.readlink("/proc/self/ns/net")]
    if dns is not None:
        command.append(json.dumps(dns))
    service = "DNS" if dns is not None else "HTTP"
    started = perf_counter()
    deadline = monotonic() + WALL_SECONDS
    # EOF causes PID 1 to exit and tears down the private namespace.
    read_end, write_end = os.pipe()
    try:
        if job is not None:
            job.check()
        with subprocess.Popen(command, stdin=read_end, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C"},
                              start_new_session=True) as process:
            try:
                while True:
                    if job is not None:
                        job.check()
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise RuntimeUnavailable(f"The isolated {service} worker timed out.")
                    try:
                        output, errors = process.communicate(timeout=min(0.1, remaining))
                        break
                    except subprocess.TimeoutExpired:
                        continue
                if job is not None:
                    job.check()
                if process.returncode:
                    if b"Operation not permitted" in errors:
                        raise RuntimeUnavailable("Linux refused the user or network namespace.")
                    raise RuntimeUnavailable(f"The isolated {service} worker could not complete the request.")
            finally:
                # Cancel via the existing controller pipe, then fall back to
                # killing the unshare supervisor (which owns the PID namespace).
                os.close(write_end)
                write_end = None
                if process.poll() is None:
                    try:
                        process.communicate(timeout=1)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate(timeout=2)
    finally:
        os.close(read_end)
        if write_end is not None:
            os.close(write_end)
    try:
        if len(output) > 48 * 1024:
            raise ValueError("worker output exceeds limit")
        result = json.loads(output)
        if dns is None and (result["status"] != 200 or result["body"] != BODY.decode("ascii").strip()):
            raise ValueError("unexpected HTTP fixture response")
        if dns is not None:
            transaction = result["transaction_id"]
            answer_order = itemgetter("name", "type")
            if (result["provider"] != "dnsmasq" or result["hostname"] != dns["hostname"]
                    or result["rcode"] != dns["rcode"]
                    or sorted(result["answers"], key=answer_order) != sorted(dns["answers"], key=answer_order)
                    or type(transaction) is not int or not 0 <= transaction <= 65535):
                raise ValueError("unexpected wire DNS response")
        raw = base64.b64decode(result["pcap"], validate=True)
        if not 24 < len(raw) <= CAPTURE_BYTES or result["capture_bytes"] != len(raw):
            raise ValueError("invalid capture length")
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeUnavailable(f"The isolated {service} worker returned invalid evidence.") from exc
    return {**result, "elapsed_ms": round((perf_counter() - started) * 1000, 2)}


class LinuxRuntime:
    def __init__(self, *, enabled=False):
        self.enabled = enabled
        self.lifecycle = ProviderLifecycle("linux-veth")

    def _unavailable(self, service="http"):
        if self.lifecycle.describe()["closed"]:
            return "The execution provider is closed."
        if not self.enabled:
            return "Enable PACKETTRACKER_LINUX_RUNTIME=1 when starting the local engine."
        if sys.platform != "linux":
            return "The isolated service worker requires Linux."
        tools = ("unshare", "ip", "tcpdump", "python3", *(("dnsmasq", "dig") if service == "dns" else ()))
        missing = [tool for tool in tools if not shutil.which(tool)]
        if missing:
            return "Missing worker tools: " + ", ".join(missing)
        if not WORKER.is_file():
            return "The isolated service worker is absent from this build."
        return None

    def describe(self, lab, device=None, service="http"):
        if service not in ("http", "dns"):
            raise LabError("Select the isolated HTTP or DNS service.")
        reason = self._unavailable(service)
        transport, port, request = SERVICES[service]
        lifecycle = self.lifecycle.describe()
        info = {"ok": True, "version": 1, "enabled": self.enabled, "available": reason is None,
                "unavailable_reason": reason, "busy": lifecycle["active"] is not None, "lifecycle": lifecycle,
                "cancel": f"POST {API_PATH}/cancel", "provider": "linux-veth",
                "probe": f"POST {API_PATH}/probe",
                "required": ["source", "target", "address", *(["service", "hostname"] if service == "dns" else [])],
                "service": service, "transport": transport, "request": request, "port": port,
                "limits": {"concurrent_workers": 1, "wall_seconds": WALL_SECONDS,
                           "memory_per_process_mib": MEMORY_BYTES >> 20, "capture_bytes": CAPTURE_BYTES}}
        if device is not None:
            target = lab._device(device)
            if target.kind != "server":
                raise LabError("the isolated service requires a modeled server")
            info.update(target=device, addresses=_addresses(target), sources=[
                name for name, host in lab.devices.items() if name != device and host.kind in HOST_TYPES and _addresses(host)
            ])
            if service == "dns":
                info["hostnames"] = sorted(target.dns_records.keys() | _dns_records(target).keys())[:100]
        return info

    def probe(self, lab, lock, request):
        if not isinstance(request, dict):
            raise LabError("Send the modeled service request as an object.")
        service = request.get("service", "http")
        required = {"source", "target", "address"}
        if service not in ("http", "dns"):
            raise LabError("Select the isolated HTTP or DNS service.")
        if service == "dns":
            required.update(("service", "hostname"))
        elif "service" in request:
            required.add("service")
        if (set(request) != required or any(not isinstance(value, str) or not 1 <= len(value) <=
                                          (254 if key == "hostname" else 128) for key, value in request.items())):
            if service == "dns":
                raise LabError("Send a source, target, modeled IPv4 address and DNS hostname.")
            raise LabError("send a source, target and modeled IPv4 address")
        unavailable = self._unavailable(service)
        if unavailable:
            raise RuntimeUnavailable(unavailable)
        with self.lifecycle.acquire() as job:
            with lock:
                snapshot = deepcopy(lab)
            job.check()
            modeled = _modeled_route(snapshot, request, service)
            del snapshot
            return self._execute(job, service, modeled)

    def replay_dns(self, modeled):
        """Execute an internally captured private observation using the shared slot."""
        unavailable = self._unavailable("dns")
        if unavailable:
            raise RuntimeUnavailable(unavailable)
        if type(modeled.get("allowed")) is not bool:
            raise LabError("The captured DNS decision is invalid.")
        if modeled["allowed"]:
            _validate_dns_plan(modeled.get("dns"))
        with self.lifecycle.acquire() as job:
            return self._execute(job, "dns", modeled)

    def _execute(self, job, service, modeled):
        real = None
        if modeled["allowed"]:
            self.lifecycle.running(job)
            try:
                options = {"dns": modeled["dns"]} if service == "dns" else {}
                real = _run_worker(shutil.which("unshare"), shutil.which("python3"), job, **options)
            except (OSError, subprocess.SubprocessError) as exc:
                raise RuntimeUnavailable(f"The isolated {service.upper()} worker failed to start or exit.") from exc
        return {"ok": True, "job_id": job.id, "service": service,
                "outcome": "completed" if real else "blocked", "modeled": modeled, "wire": real}

    def cancel(self, request):
        if not isinstance(request, dict) or set(request) != {"job_id"}:
            raise LabError("Send the active execution job ID.")
        return self.lifecycle.cancel(request["job_id"])

    def close(self, timeout=3):
        return self.lifecycle.close(timeout)
