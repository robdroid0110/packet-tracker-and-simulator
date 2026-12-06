"""Opt-in link between an authoritative modeled path and a real HTTP fixture."""

from copy import deepcopy
from ipaddress import IPv4Address
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic, perf_counter

from .isolated_http_worker import BODY, CAPTURE_BYTES, CLIENT_PORT, MEMORY_BYTES, SERVER_PORT, WALL_SECONDS
from .model import LabError
from .execution_provider import ProviderLifecycle, RuntimeBusy, RuntimeCancelled, RuntimeConflict, RuntimeUnavailable


API_PATH = "/api/linux-runtime"
WORKER = Path(__file__).with_name("isolated_http_worker.py").resolve()
HOST_TYPES = {"pc", "server"}


def _addresses(device):
    return list(dict.fromkeys(str(port.ipv4.ip) for port in device.interfaces.values() if port.ip))


def _modeled_route(lab, request):
    from .device_services import listening

    source, target, requested_address = (request[key] for key in ("source", "target", "address"))
    client, server = lab._device(source), lab._device(target)
    if client.kind not in HOST_TYPES or server.kind != "server" or source == target:
        raise LabError("select a PC or server client and a different server")
    try:
        address = str(IPv4Address(requested_address))
    except ValueError as exc:
        raise LabError("enter a modeled server IPv4 address") from exc
    owner = lab.owner_of_ip(address)
    if not owner or owner[0] != target:
        raise LabError("the selected address must belong to the modeled server")

    diagnostic = {}
    source_ip = lab._source_ip_for_destination(source, address)
    allowed, forward, reply = lab._transit(source, address, "tcp", source_port=CLIENT_PORT,
                                           destination_port=SERVER_PORT, diagnostic=diagnostic)
    reason = diagnostic.get("reason")
    if allowed and (forward[-1] != target or reply[-1] != source):
        reason = {"code": "endpoint_mismatch", "device": target}
    if allowed and reason is None and not listening(server, "http"):
        reason = {"code": "modeled_service_disabled", "device": target}
    return {"source": source, "source_ip": source_ip, "target": target, "address": address,
            "source_port": CLIENT_PORT, "port": SERVER_PORT, "allowed": allowed and reason is None,
            "reason": reason, "stage": diagnostic.get("stage") if not allowed else None,
            "paths": {"forward": [hop for hop in forward if hop in lab.devices],
                      "reply": [hop for hop in reply if hop in lab.devices]}}


def _run_worker(unshare, interpreter, job=None):
    command = [unshare, "--user", "--map-root-user", "--net", "--pid", "--fork", "--kill-child", "--mount-proc",
               interpreter, "-IB", str(WORKER), "exchange", os.readlink("/proc/self/ns/net")]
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
                        raise RuntimeUnavailable("The isolated HTTP worker timed out.")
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
                    raise RuntimeUnavailable("The isolated HTTP worker could not complete the request.")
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
        if result["status"] != 200 or result["body"] != BODY.decode("ascii").strip():
            raise ValueError("unexpected HTTP fixture response")
        raw = base64.b64decode(result["pcap"], validate=True)
        if not 24 < len(raw) <= CAPTURE_BYTES or result["capture_bytes"] != len(raw):
            raise ValueError("invalid capture length")
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeUnavailable("The isolated HTTP worker returned invalid evidence.") from exc
    return {**result, "elapsed_ms": round((perf_counter() - started) * 1000, 2)}


class LinuxRuntime:
    def __init__(self, *, enabled=False):
        self.enabled = enabled
        self.lifecycle = ProviderLifecycle("linux-veth")

    def _unavailable(self):
        if self.lifecycle.describe()["closed"]:
            return "The execution provider is closed."
        if not self.enabled:
            return "Enable PACKETTRACKER_LINUX_RUNTIME=1 when starting the local engine."
        if sys.platform != "linux":
            return "The isolated HTTP worker requires Linux."
        missing = [tool for tool in ("unshare", "ip", "tcpdump", "python3") if not shutil.which(tool)]
        if missing:
            return "Missing worker tools: " + ", ".join(missing)
        if not WORKER.is_file():
            return "The isolated HTTP worker is absent from this build."
        return None

    def describe(self, lab, device=None):
        reason = self._unavailable()
        lifecycle = self.lifecycle.describe()
        info = {"ok": True, "version": 1, "enabled": self.enabled, "available": reason is None,
                "unavailable_reason": reason, "busy": lifecycle["active"] is not None, "lifecycle": lifecycle,
                "cancel": f"POST {API_PATH}/cancel", "provider": "linux-veth",
                "probe": f"POST {API_PATH}/probe",
                "required": ["source", "target", "address"], "request": "GET /health", "port": SERVER_PORT,
                "limits": {"concurrent_workers": 1, "wall_seconds": WALL_SECONDS,
                           "memory_per_process_mib": MEMORY_BYTES >> 20, "capture_bytes": CAPTURE_BYTES}}
        if device is not None:
            target = lab._device(device)
            if target.kind != "server":
                raise LabError("the isolated health service requires a modeled server")
            info.update(target=device, addresses=_addresses(target), sources=[
                name for name, host in lab.devices.items() if name != device and host.kind in HOST_TYPES and _addresses(host)
            ])
        return info

    def probe(self, lab, lock, request):
        if (set(request) != {"source", "target", "address"}
                or any(not isinstance(value, str) or not 1 <= len(value) <= 128 for value in request.values())):
            raise LabError("send a source, target and modeled IPv4 address")
        unavailable = self._unavailable()
        if unavailable:
            raise RuntimeUnavailable(unavailable)
        with self.lifecycle.acquire() as job:
            with lock:
                snapshot = deepcopy(lab)
            job.check()
            modeled = _modeled_route(snapshot, request)
            del snapshot
            real = None
            if modeled["allowed"]:
                self.lifecycle.running(job)
                try:
                    real = _run_worker(shutil.which("unshare"), shutil.which("python3"), job)
                except (OSError, subprocess.SubprocessError) as exc:
                    raise RuntimeUnavailable("The isolated HTTP worker failed to start or exit.") from exc
            return {"ok": True, "job_id": job.id, "outcome": "completed" if real else "blocked", "modeled": modeled, "wire": real}

    def cancel(self, request):
        if not isinstance(request, dict) or set(request) != {"job_id"}:
            raise LabError("Send the active execution job ID.")
        return self.lifecycle.cancel(request["job_id"])

    def close(self, timeout=3):
        return self.lifecycle.close(timeout)
