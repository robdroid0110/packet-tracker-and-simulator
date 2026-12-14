import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, RLock
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from netsim.device_services import apply
from netsim.isolated_runtime import LinuxRuntime, RuntimeBusy, RuntimeUnavailable
from netsim.model import LabError, NetworkLab


PAYLOAD = {"source": "Client", "target": "App", "address": "198.51.100.2"}
DNS_NAME = "portal.enterprise.test"
DNS_ALIAS = "alias.enterprise.test"
DNS_PAYLOAD = {**PAYLOAD, "service": "dns", "hostname": DNS_ALIAS}
ROOT = Path(__file__).resolve().parents[1]


def build_lab():
    lab = NetworkLab()
    for kind, name in (("pc", "Client"), ("router", "Gateway"), ("server", "App")):
        lab.add_device(kind, name)
    for host, port, network in (("Client", "g0/0", "192.0.2"), ("App", "g0/1", "198.51.100")):
        lab.connect(host, "eth0", "Gateway", port)
        lab.set_ip(host, "eth0", network + ".2/24")
        lab.set_ip("Gateway", port, network + ".1/24")
        lab.set_gateway(host, network + ".1")
    return lab


def configure_dns(lab):
    lab.dns_service("App", True)
    apply(lab, {"action": "dns_record", "device": "App", "name": DNS_NAME, "type": "A",
                "value": "203.0.113.42", "ttl": 137})
    apply(lab, {"action": "dns_record", "device": "App", "name": DNS_ALIAS, "type": "CNAME",
                "value": DNS_NAME, "ttl": 91})
    return lab


def dns_tools():
    return shutil.which("dnsmasq") and shutil.which("dig")


class RuntimeBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.lab = build_lab()
        self.lock = RLock()
        self.runtime = LinuxRuntime(enabled=True)

    @patch.object(LinuxRuntime, "_unavailable", return_value=None)
    @patch("netsim.isolated_runtime._run_worker", return_value={"status": 200})
    def test_forwarding_listener_and_config_snapshot(self, worker, _available):
        def probe():
            before = self.lab.to_dict()
            result = self.runtime.probe(self.lab, self.lock, PAYLOAD)
            self.assertEqual(self.lab.to_dict(), before)
            return result

        result = probe()
        self.assertEqual(result["modeled"]["paths"], {"forward": ["Client", "Gateway", "App"],
                                                      "reply": ["App", "Gateway", "Client"]})
        self.assertEqual(result["wire"]["status"], 200)
        self.lab.add_acl_rule("Gateway", "WEB", "deny", "tcp", "any", PAYLOAD["address"], 10, destination_port=80)
        self.lab.set_access_group("Gateway", "g0/0", "WEB", "in")
        denied = probe()
        self.assertEqual(denied["modeled"]["reason"]["code"], "acl_in_denied")
        self.assertIsNone(denied["wire"])
        self.lab.set_access_group("Gateway", "g0/0", None, "in")
        self.lab.http_service("App", False)
        self.assertEqual(probe()["modeled"]["reason"]["code"], "modeled_service_disabled")
        self.lab.set_interface_state("Gateway", "g0/1", False)
        self.assertFalse(probe()["modeled"]["allowed"])
        worker.assert_called_once()

    @patch.object(LinuxRuntime, "_unavailable", return_value=None)
    @patch("netsim.isolated_runtime._run_worker", return_value={"rcode": "NOERROR"})
    def test_dns_uses_authorized_udp_paths_and_local_records(self, worker, _available):
        configure_dns(self.lab)
        before = self.lab.to_dict()
        offered = self.runtime.describe(self.lab, "App", "dns")
        self.assertEqual((offered["transport"], offered["port"]), ("udp", 53))
        self.assertEqual(offered["hostnames"], [DNS_ALIAS, DNS_NAME])
        answer = self.runtime.probe(self.lab, self.lock, {**DNS_PAYLOAD, "hostname": DNS_ALIAS.upper() + "."})
        self.assertEqual(answer["modeled"]["dns"], worker.call_args.kwargs["dns"])
        self.assertEqual(answer["modeled"]["dns"]["hostname"], DNS_ALIAS)
        self.assertEqual([row["ttl"] for row in answer["modeled"]["dns"]["answers"]], [91, 137])
        self.assertEqual(self.lab.to_dict(), before)

        self.lab.add_acl_rule("Gateway", "DNS", "deny", "udp", PAYLOAD["address"], "192.0.2.2", 10, source_port=53)
        self.lab.add_acl_rule("Gateway", "DNS", "permit", "ip", "any", "any", 20)
        self.lab.set_access_group("Gateway", "g0/1", "DNS", "in")
        denied = self.runtime.probe(self.lab, self.lock, DNS_PAYLOAD)
        self.assertEqual(denied["modeled"]["stage"], "reply")
        self.assertEqual(denied["modeled"]["reason"]["code"], "acl_in_denied")
        self.assertIsNone(denied["wire"])
        worker.assert_called_once()
        self.lab.set_access_group("Gateway", "g0/1", None, "in")

        apply(self.lab, {"action": "dns_record", "device": "App", "type": "NS",
                         "name": "delegated.enterprise.test", "value": "203.0.113.4"})
        apply(self.lab, {"action": "dns_record", "device": "App", "type": "CNAME",
                         "name": "loop.enterprise.test", "value": "loop.enterprise.test"})
        for name in ("foo,203.0.113.4", "a.delegated.enterprise.test", "loop.enterprise.test"):
            with self.subTest(name=name), self.assertRaises(LabError):
                self.runtime.probe(self.lab, self.lock, {**DNS_PAYLOAD, "hostname": name})
        self.lab.dns_service("App", False)
        blocked = self.runtime.probe(self.lab, self.lock, DNS_PAYLOAD)
        self.assertEqual(blocked["modeled"]["reason"]["code"], "modeled_service_disabled")
        self.assertIsNone(blocked["wire"])
        worker.assert_called_once()

    @patch("netsim.isolated_runtime._run_worker")
    def test_requires_explicit_opt_in_and_valid_target(self, worker):
        disabled = LinuxRuntime()
        self.assertFalse(disabled.describe(self.lab)["available"])
        with self.assertRaises(RuntimeUnavailable):
            disabled.probe(self.lab, self.lock, PAYLOAD)
        with patch.object(self.runtime, "_unavailable", return_value=None):
            for request in ({**PAYLOAD, "path": "http://example.invalid"}, {**PAYLOAD, "address": "192.0.2.2"},
                            {**PAYLOAD, "address": "127.0.0.1"}, {**PAYLOAD, "source": "App"}):
                with self.subTest(request=request), self.assertRaises(LabError):
                    self.runtime.probe(self.lab, self.lock, request)
        worker.assert_not_called()

    @patch.object(LinuxRuntime, "_unavailable", return_value=None)
    def test_worker_slot_released_after_failure(self, _available):
        launched, finish = Event(), Event()

        def fail(*_args):
            launched.set()
            if not finish.wait(5):
                raise TimeoutError("test worker timed out")
            raise RuntimeUnavailable("fixture failed")

        with patch("netsim.isolated_runtime._run_worker", side_effect=fail), ThreadPoolExecutor(max_workers=1) as pool:
            run = pool.submit(self.runtime.probe, self.lab, self.lock, PAYLOAD)
            try:
                self.assertTrue(launched.wait(3))
                self.assertTrue(self.runtime.describe(self.lab)["busy"])
                with self.assertRaises(RuntimeBusy):
                    self.runtime.probe(self.lab, self.lock, PAYLOAD)
            finally:
                finish.set()
            with self.assertRaisesRegex(RuntimeUnavailable, "fixture failed"):
                run.result(timeout=5)
        self.assertFalse(self.runtime.describe(self.lab)["busy"])


def _wait_for(predicate, timeout=5):
    end = monotonic() + timeout
    while monotonic() < end:
        result = predicate()
        if result:
            return result
        sleep(.025)
    raise AssertionError("timed out waiting for isolated runtime evidence")


def _descendants(pid):
    # HTTP workers are spawned by request threads, not the main thread.
    ids = set()
    for children in Path(f"/proc/{pid}/task").glob("*/children"):
        try:
            ids.update(int(child) for child in children.read_text().split())
        except FileNotFoundError:
            continue
    return list(ids) + [nested for child in ids for nested in _descendants(child)]


def _running(pid):
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        return state not in ("Z", "X")
    except FileNotFoundError:
        return False


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("PTS_TEST_LINUX_RUNTIME") == "1",
                     "enable the optional real Linux runtime checks with PTS_TEST_LINUX_RUNTIME=1")
class LiveRuntimeTests(unittest.TestCase):
    @contextmanager
    def engine(self, folder, lab=None):
        ready, state = folder / "ready.json", folder / "lab.json"
        lab = build_lab() if lab is None else lab
        lab.save(str(state))
        env = {key: value for key, value in os.environ.items() if key != "PACKETTRACKER_BACKUPS"}
        env["PACKETTRACKER_LINUX_RUNTIME"] = "1"
        args = [sys.executable, str(ROOT / "desktop.py"), "--server", "--port", "0", "--state", str(state),
                "--ready-file", str(ready)]
        with subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL) as process:
            try:
                def get_url():
                    if process.poll() is not None:
                        raise AssertionError("simulator exited")
                    return f"http://127.0.0.1:{json.loads(ready.read_text())['port']}" if ready.exists() else None

                yield _wait_for(get_url), state
            finally:
                process.terminate()
                process.wait(timeout=5)

    @staticmethod
    def request(url, path, body=None, headers=None):
        fields = {"Content-Type": "application/json", **(headers or {})}
        req = Request(url + path, None if body is None else json.dumps(body).encode(), fields)
        try:
            with urlopen(req, timeout=12) as response:
                return response.status, json.load(response)
        except HTTPError as response:
            with response:
                return response.code, json.load(response)

    def test_http_endpoint_pass_through_and_model_denial(self):
        probe = "/api/linux-runtime/probe"
        with TemporaryDirectory(prefix="pt-runtime-test-") as temporary:
            folder = Path(temporary)
            with self.engine(folder) as (url, state):
                status, info = self.request(url, "/api/linux-runtime?device=App")
                self.assertEqual(status, 200)
                self.assertTrue(info["available"], info)
                self.assertEqual(info["sources"], ["Client"])
                self.assertEqual(self.request(url, probe, PAYLOAD, {"Host": "test.invalid"})[0], 403)
                self.assertEqual(self.request(url, probe, PAYLOAD, {"Origin": "http://test.invalid"})[0], 403)
                self.assertEqual(self.request(url, probe, {**PAYLOAD, "path": "/other"})[0], 400)

                before = state.read_bytes()
                links_before = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
                status, result = self.request(url, probe, PAYLOAD)
                self.assertEqual(status, 200, result)
                wire = result["wire"]
                capture = folder / "health.pcap"
                capture.write_bytes(base64.b64decode(wire["pcap"], validate=True))
                self.assertEqual(capture.stat().st_size, wire["capture_bytes"])
                decoded = subprocess.check_output(["tshark", "-n", "-r", str(capture), "-Y", "http", "-T", "fields",
                                                   "-e", "eth.src", "-e", "ip.src", "-e", "ip.dst", "-e", "http.request.uri",
                                                   "-e", "http.response.code"], text=True, timeout=6)
                rows = [line.split("\t") for line in decoded.strip("\n").splitlines()]
                self.assertTrue(any(mac and src == wire["client"] and dst == wire["server"] and uri == "/health"
                                    for mac, src, dst, uri, _ in rows))
                self.assertTrue(any(mac and src == wire["server"] and dst == wire["client"] and code == "200"
                                    for mac, src, dst, _, code in rows))
                links_after = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
                self.assertEqual([link["ifname"] for link in links_after], [link["ifname"] for link in links_before])
                self.assertEqual(state.read_bytes(), before)

                _, changed = self.request(url, "/api/batch", {"commands": [
                    "acl Gateway WEB deny tcp any any", "access-group Gateway g0/0 WEB in"]})
                self.assertTrue(changed["ok"], changed)
                _, denial = self.request(url, probe, PAYLOAD)
                self.assertEqual(denial["modeled"]["reason"]["code"], "acl_in_denied")
                self.assertIsNone(denial["wire"])

    @unittest.skipUnless(dns_tools(), "optional dnsmasq and dig are required for real DNS checks")
    def test_dns_api_and_real_ethernet_answers(self):
        with TemporaryDirectory(prefix="pt-namespace-dns-") as temporary:
            folder = Path(temporary)
            lab = configure_dns(build_lab())
            links_before = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
            with self.engine(folder, lab=lab) as (url, state):
                status, capabilities = self.request(url, "/api/capabilities")
                self.assertEqual(status, 200)
                actions = capabilities["device_types"]["server"]["actions"]
                self.assertIn("runtime.isolated_http", actions)
                self.assertIn("runtime.isolated_dns", actions)
                status, descriptor = self.request(url, "/api/linux-runtime?device=App&service=dns")
                self.assertEqual(status, 200)
                self.assertTrue(descriptor["available"])
                self.assertEqual(descriptor["hostnames"], [DNS_ALIAS, DNS_NAME])
                self.assertEqual(self.request(url, "/api/linux-runtime?service=invalid")[0], 400)
                before = state.read_bytes()
                for name, rcode, wire_rcode in ((DNS_ALIAS, "NOERROR", "0"),
                                                ("missing.enterprise.test", "NXDOMAIN", "3")):
                    with self.subTest(name=name):
                        status, result = self.request(url, "/api/linux-runtime/probe", {**DNS_PAYLOAD, "hostname": name})
                        self.assertEqual(status, 200, result)
                        wire = result["wire"]
                        self.assertEqual(wire["provider"], "dnsmasq")
                        self.assertEqual(wire["rcode"], rcode)
                        self.assertEqual(wire["answers"], result["modeled"]["dns"]["answers"])
                        capture = folder / "dns.pcap"
                        capture.write_bytes(base64.b64decode(wire["pcap"], validate=True))
                        fields = ("dns.id", "dns.flags.response", "dns.flags.rcode", "dns.qry.name", "dns.a", "dns.cname",
                                  "dns.resp.ttl", "ip.src", "ip.dst", "udp.srcport", "udp.dstport")
                        decoded = subprocess.check_output(
                            ["tshark", "-n", "-r", str(capture), "-Y", "dns", "-T", "fields",
                             *(option for field in fields for option in ("-e", field))], text=True, timeout=6)
                        request, reply = [dict(zip(fields, line.split("\t"))) for line in decoded.splitlines()]
                        self.assertIn(request["dns.flags.response"].lower(), {"0", "false"})
                        self.assertIn(reply["dns.flags.response"].lower(), {"1", "true"})
                        self.assertEqual(int(request["dns.id"], 16), wire["transaction_id"])
                        self.assertEqual(request["dns.id"], reply["dns.id"])
                        self.assertEqual((request["dns.qry.name"], reply["dns.qry.name"]), (name, name))
                        self.assertEqual((request["ip.src"], request["ip.dst"]), (wire["client"], wire["server"]))
                        self.assertEqual((reply["ip.src"], reply["ip.dst"]), (wire["server"], wire["client"]))
                        self.assertEqual((reply["udp.srcport"], reply["udp.dstport"]), ("53", "49152"))
                        self.assertEqual(reply["dns.flags.rcode"], wire_rcode)
                        if name == DNS_ALIAS:
                            self.assertEqual(reply["dns.a"], "203.0.113.42")
                            self.assertEqual(reply["dns.cname"], DNS_NAME)
                            self.assertTrue({"91", "137"} <= set(reply["dns.resp.ttl"].split(",")))
                        else:
                            self.assertFalse(reply["dns.a"] or reply["dns.cname"])
                self.assertEqual(state.read_bytes(), before)
            links_after = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
            self.assertEqual([link["ifname"] for link in links_after], [link["ifname"] for link in links_before])

    def test_controller_exit_stops_live_namespace(self):
        self.assertIsNotNone(shutil.which("tcpdump"))
        cases = {"http": None}
        if dns_tools():
            cases["dns"] = {"hostname": DNS_NAME, "rcode": "NOERROR",
                            "answers": [{"type": "A", "name": DNS_NAME, "value": "203.0.113.42", "ttl": 137}]}
        runner = ("import json, shutil, sys; from netsim.isolated_runtime import _run_worker; "
                  "_run_worker(shutil.which('unshare'), shutil.which('python3'), dns=json.loads(sys.argv[1]))")
        for service, plan in cases.items():
            with self.subTest(service=service), TemporaryDirectory(prefix="pt-runtime-cleanup-") as temporary:
                folder = Path(temporary)
                marker, stub = folder / "capture-started", folder / "tcpdump"
                stub.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nfrom time import sleep\n"
                                f"Path({str(marker)!r}).touch()\nsleep(20)\n")
                stub.chmod(0o700)
                env = {**os.environ, "PATH": str(folder) + os.pathsep + os.environ["PATH"]}
                with subprocess.Popen([sys.executable, "-c", runner, json.dumps(plan)], cwd=ROOT, env=env) as process:
                    try:
                        _wait_for(marker.exists)
                        descendants = _descendants(process.pid)
                        self.assertGreaterEqual(len(descendants), 4)
                        if plan:
                            names = [Path(f"/proc/{pid}/comm").read_text().strip() for pid in descendants if _running(pid)]
                            self.assertIn("dnsmasq", names)
                    finally:
                        process.kill()
                        process.wait(timeout=3)
                    _wait_for(lambda: not any(_running(pid) for pid in descendants), timeout=3)

    def test_cancel_active_worker_and_reuse_slot(self):
        for service in ("http", "dns") if dns_tools() else ("http",):
            with self.subTest(service=service):
                self.exercise_runtime_cancel(service)

    def exercise_runtime_cancel(self, service):
        dns = service == "dns"
        initial, retry = (DNS_PAYLOAD, PAYLOAD) if dns else (PAYLOAD, PAYLOAD)
        with TemporaryDirectory(prefix="pt-runtime-cancel-") as temporary:
            folder = Path(temporary)
            marker, stub = folder / "capture-started", folder / "tcpdump"
            stub.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nfrom time import sleep\n"
                            f"Path({str(marker)!r}).touch()\nsleep(20)\n")
            stub.chmod(0o700)
            with patch.dict(os.environ, {"PATH": str(folder) + os.pathsep + os.environ["PATH"]}):
                fixture = configure_dns(build_lab()) if dns else None
                with self.engine(folder, fixture) as (url, state), ThreadPoolExecutor(max_workers=1) as pool:
                    before = state.read_bytes()
                    probe = "/api/linux-runtime/probe"
                    cancel = "/api/linux-runtime/cancel"
                    request = pool.submit(self.request, url, probe, initial)
                    try:
                        _wait_for(marker.exists)
                        pid = json.loads((folder / "ready.json").read_text())["pid"]
                        descendants = _descendants(pid)
                        self.assertGreaterEqual(len(descendants), 4)
                        _, info = self.request(url, "/api/linux-runtime")
                        active = info["lifecycle"]["active"]
                        self.assertEqual(active["phase"], "running")
                        self.assertTrue(info["busy"])
                        job = active["id"]
                        self.assertEqual(self.request(url, cancel, {"job_id": job}, {"Host": "test.invalid"})[0], 403)
                        self.assertEqual(self.request(url, cancel, {"job_id": job}, {"Origin": "http://test.invalid"})[0], 403)
                        self.assertEqual(self.request(url, cancel, {"job_id": "0"*32})[0], 409)
                        self.assertEqual(self.request(url, cancel, {"job_id": job, "extra": True})[0], 400)
                        self.assertEqual(self.request(url, probe, retry)[0], 409)
                        self.assertEqual(self.request(url, cancel, {"job_id": job})[0], 200)
                        status, result = request.result(timeout=5)
                        self.assertEqual(status, 409, result)
                        self.assertIn("cancelled", result["error"])
                        _wait_for(lambda: not any(_running(pid) for pid in descendants), timeout=3)
                        _, info = self.request(url, "/api/linux-runtime")
                        self.assertFalse(info["busy"])
                        self.assertIsNone(info["lifecycle"]["active"])
                        self.assertEqual(info["lifecycle"]["last"]["outcome"], "cancelled")
                        self.assertEqual(info["lifecycle"]["last"]["id"], job)
                        self.assertEqual(self.request(url, cancel, {"job_id": job})[0], 409)
                        stub.unlink()
                        status, result = self.request(url, probe, retry)
                        self.assertEqual(status, 200, result)
                        self.assertNotEqual(result["job_id"], job)
                        self.assertEqual(result["wire"]["status"], 200)
                        self.assertEqual(state.read_bytes(), before)
                    finally:
                        if not request.done():
                            _, info = self.request(url, "/api/linux-runtime")
                            if info["lifecycle"]["active"]:
                                self.request(url, cancel, {"job_id": info["lifecycle"]["active"]["id"]})

    def test_agent_opt_in_and_real_probe(self):
        if not (ROOT / "tools" / "packet_tracker_mcp.py").is_file():
            self.skipTest("the optional local MCP adapter is absent")
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("optional MCP SDK not installed")

        async def exercise(port):
            for writable in (False, True):
                args = [str(ROOT / "tools" / "packet_tracker_mcp.py"), "--port", str(port), "--linux-runtime"]
                if writable:
                    args.append("--write")
                parameters = StdioServerParameters(command=sys.executable, args=args)
                async with stdio_client(parameters) as (reader, writer), ClientSession(reader, writer) as client:
                    await client.initialize()
                    names = {tool.name for tool in (await client.list_tools()).tools}
                    self.assertIn("packet_tracker_linux_runtime", names)
                    self.assertEqual("packet_tracker_isolated_http" in names, writable)
                    self.assertEqual("packet_tracker_isolated_dns" in names, writable)
                    self.assertEqual("packet_tracker_cancel_execution" in names, writable)
                    if writable:
                        reply = (await client.call_tool("packet_tracker_isolated_http", PAYLOAD)).model_dump(by_alias=True)
                        self.assertFalse(reply.get("isError"), reply)
                        proof = reply.get("structuredContent") or json.loads(reply["content"][0]["text"])
                        self.assertTrue(proof.get("ok"), proof)
                        self.assertEqual(proof["wire"]["status"], 200)
                        if dns_tools():
                            reply = (await client.call_tool("packet_tracker_isolated_dns", {
                                key: value for key, value in DNS_PAYLOAD.items() if key != "service"
                            })).model_dump(by_alias=True)
                            self.assertFalse(reply.get("isError"), reply)
                            dns = reply.get("structuredContent") or json.loads(reply["content"][0]["text"])
                            self.assertTrue(dns.get("ok"), dns)
                            self.assertEqual(dns["wire"]["provider"], "dnsmasq")
                            self.assertEqual(dns["wire"]["answers"][-1]["value"], "203.0.113.42")
                        result = (await client.call_tool("packet_tracker_cancel_execution", {"job_id": proof["job_id"]})).model_dump(by_alias=True)
                        payload = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                        self.assertEqual(payload["status"], 409)
                        self.assertFalse(payload["ok"])

        with TemporaryDirectory(prefix="pt-runtime-agent-") as folder, self.engine(Path(folder), configure_dns(build_lab())) as (url, _):
            asyncio.run(exercise(int(url.rsplit(":", 1)[1])))
