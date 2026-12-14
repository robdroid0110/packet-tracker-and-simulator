"""Historical DNS plans, scoped wire evidence and durable report citations."""

import asyncio
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from netsim.enterprise_workload import Workload
from netsim.investigation import PATH, Sessions, StaleRevision, validate_challenge
from netsim.investigation_package import reference_package, validate
from netsim.isolated_runtime import LinuxRuntime
from netsim.model import LabError, NetworkLab
import test_isolated_runtime as runtime_tests


def observation(view, job, *, ok=True, first=False):
    rows = [row for row in view["observations"] if row["job"] == job and row["ok"] is ok]
    return rows[0 if first else -1]["id"]


class InvestigationDnsTests(unittest.TestCase):
    def test_reference_rehearsal_uses_modeled_policy_without_worker(self):
        result = validate_challenge(reference_package("dns"))
        self.assertEqual(result["reference_attempt"]["status"], "passed")
        self.assertEqual(result["reference_attempt"]["assessment"]["score"], 100)
        sessions = Sessions()
        run = sessions.start(profile="dns")
        token = run["tokens"]["networking"]
        view = sessions.view(run["run_id"], token)
        ident = observation(view, "dns-soc")
        detail = sessions.view(run["run_id"], token, ident)
        self.assertNotIn("can_verify_dns", detail)

    def test_receipt_uses_actual_return_port_and_declines_a_stale_cache(self):
        lab, manifest = validate(reference_package("dns"))
        job = next(item for item in manifest["jobs"] if item["id"] == "dns-soc")
        gate = "DNS-REPLY"
        lab.add_acl_rule("CORE", gate, "deny", "udp", "10.77.70.10", "10.77.20.100", 10,
                         source_port=53, destination_port=1025)
        lab.add_acl_rule("CORE", gate, "permit", "ip", "any", "any", 20)
        lab.set_access_group("CORE", "g0/0.70", gate, "in")
        workload = Workload(lab, [job], [])
        workload.dns_revision = 7
        row = workload.probe(job["id"])
        gate_record = workload.dns_inputs[str(row["id"])]
        self.assertEqual(gate_record["revision"], 7)
        modeled = gate_record["modeled"]
        self.assertEqual((modeled["stage"], modeled["source_port"], modeled["port"]), ("reply", 1025, 53))
        self.assertFalse(modeled["allowed"])
        self.assertEqual(row["reason"]["code"], "acl_in_denied")

        lab.set_access_group("CORE", "g0/0.70", None, "in")
        lab.devices["DNS-01"].config["services"]["dns"]["cache"] = {
            "intranet.enterprise.test": {"expires": 100, "value": "203.0.113.12"},
        }
        row = workload.probe(job["id"])
        self.assertEqual(row["response"], "203.0.113.12")
        self.assertNotIn(str(row["id"]), workload.dns_inputs)

    def test_revision_change_during_worker_does_not_publish(self):
        runtime = LinuxRuntime(enabled=True)
        sessions = Sessions(linux_runtime=runtime)
        run = sessions.start(profile="dns")
        run_id, token = run["run_id"], run["tokens"]["networking"]
        view = sessions.view(run_id, token)
        check = {"action": "verify_dns_observation", "run_id": run_id, "revision": 0,
                 "observation": observation(view, "dns-soc")}
        entered, release = Event(), Event()

        def worker(modeled):
            entered.set()
            if not release.wait(5):
                raise AssertionError("isolated DNS work held the investigation lock")
            return {"outcome": "blocked", "wire": None}

        with patch.object(runtime, "replay_dns", side_effect=worker), ThreadPoolExecutor(2) as pool:
            pending = pool.submit(sessions.action, check, token)
            try:
                self.assertTrue(entered.wait(3))
                advance = pool.submit(sessions.action, {"action": "advance", "run_id": run_id, "revision": 0, "seconds": 1}, token)
                self.assertEqual(advance.result(timeout=3)["revision"], 1)
            finally:
                release.set()
            with self.assertRaises(StaleRevision):
                pending.result(timeout=3)
        self.assertNotIn("dns_evidence", sessions.view(run_id, token))

    def test_replay_validates_retained_plan_before_starting_worker(self):
        with patch.object(LinuxRuntime, "_unavailable", return_value=None), patch("netsim.isolated_runtime._run_worker") as worker:
            runtime = LinuxRuntime(enabled=True)
            with self.assertRaises(LabError):
                runtime.replay_dns({"allowed": True, "dns": {"hostname": "example.test",
                    "rcode": "NOERROR", "answers": [{"type": "A", "name": "example.test",
                                                      "value": "203.0.113.12,203.0.113.13", "ttl": 91}]}})
            self.assertEqual(runtime.replay_dns({"allowed": False})["outcome"], "blocked")
            worker.assert_not_called()


@unittest.skipUnless(sys.platform == "linux" and os.environ.get("PTS_TEST_LINUX_RUNTIME") == "1"
                     and runtime_tests.dns_tools(), "opt-in Linux DNS worker and its host tools")
class LiveInvestigationDnsTests(unittest.TestCase):
    @contextmanager
    def engine(self, folder, *, enabled=True):
        ready = folder / "ready.json"
        env = {**os.environ, "PACKETTRACKER_LINUX_RUNTIME": "1" if enabled else "0"}
        env.pop("PACKETTRACKER_BACKUPS", None)
        args = [sys.executable, str(runtime_tests.ROOT / "desktop.py"), "--server", "--port", "0",
                "--state", str(folder / "lab.json"), "--ready-file", str(ready)]
        with subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL) as process:
            try:
                data = runtime_tests._wait_for(lambda: ready.exists() and json.loads(ready.read_text()))
                yield int(data["port"])
            finally:
                process.terminate()
                process.wait(timeout=6)
                ready.unlink(missing_ok=True)

    def request(self, port, suffix, body=None, token=None, expected=200):
        headers = {"Authorization": "Bearer " + token} if token else {}
        status, data = runtime_tests.LiveRuntimeTests.request(f"http://127.0.0.1:{port}", PATH + suffix, body, headers)
        self.assertEqual(status, expected, data)
        return data

    def test_dns_citations_survive_private_checkpoint_and_completed_report(self):
        with TemporaryDirectory(prefix="pt-cited-dns-") as folder_name:
            folder = Path(folder_name)
            state = folder / "lab.json"
            NetworkLab().save(str(state))
            original = state.read_bytes()
            with self.engine(folder) as port:
                run = self.request(port, "/action", {"action": "start", "profile": "dns"}, expected=201)
                other = self.request(port, "/action", {"action": "start", "profile": "dns"}, expected=201)
                run_id = run["run_id"]
                networking, soc, owner = (run["tokens"][role] for role in ("networking", "soc", "owner"))
                query = "?run_id=" + run_id
                view = self.request(port, query, token=networking)
                failure = observation(view, "dns-soc", ok=False, first=True)
                baseline = observation(view, "dns-soc")
                control = observation(view, "dns-it")
                missing = observation(view, "dns-missing", ok=False)
                alert = next(item for item in view["alerts"] if item["monitor"] == "dns-soc")
                check = {"run_id": run_id, "action": "verify_dns_observation", "observation": failure, "revision": 0}
                for token in (soc, owner, other["tokens"]["networking"]):
                    self.request(port, "/action", check, token, expected=403)
                self.request(port, "/action", {**check, "hostname": "different.test"}, networking, expected=400)
                view = self.request(port, "/action", {"run_id": run_id, "action": "acknowledge", "revision": 0,
                                                       "alert_id": alert["id"]}, soc)
                repair = reference_package("dns")["reference_repair"][0]
                view = self.request(port, "/action", {"run_id": run_id, "action": "set_acl_rule", "revision": view["revision"],
                                                       "change": repair}, networking)
                self.request(port, "/action", check, networking, expected=409)
                view = self.request(port, "/action", {"run_id": run_id, "action": "verify", "revision": view["revision"]}, networking)
                self.assertTrue(view["verification"]["passed"], view["verification"])
                recovered = observation(view, "dns-soc")
                self.assertNotEqual(recovered, baseline)
                saved = self.request(port, "/action", {"run_id": run_id, "action": "save_progress", "revision": view["revision"]}, owner)

            with self.engine(folder) as port:
                view = self.request(port, "/action", {**check, "revision": saved["revision"]}, networking)
                blocked = view["dns_evidence"][0]
                self.assertEqual((blocked["outcome"], blocked["wire"], blocked["binding"]["revision"]), ("blocked", None, 0))
                self.assertEqual(blocked["modeled"]["reason"]["code"], "acl_out_denied")
                self.assertEqual(blocked["modeled"]["target"], "DNS-01")

                for ident in (recovered, missing):
                    check.update(observation=ident, revision=view["revision"])
                    view = self.request(port, "/action", check, networking)
                live = self.request(port, query + f"&observation={recovered}", token=soc)["dns_evidence"]
                self.request(port, query + f"&observation={recovered}", token=other["tokens"]["soc"], expected=403)
                wire = live["wire"]
                capture = b64decode(wire["pcap"], validate=True)
                self.assertEqual(sha256(capture).hexdigest(), live["capture_sha256"])
                pcap = folder / "recorded.pcap"
                pcap.write_bytes(capture)
                output = subprocess.check_output(["tshark", "-n", "-r", str(pcap), "-T", "fields", "-e", "dns.id",
                                                  "-e", "dns.qry.name", "-e", "dns.cname", "-e", "dns.a"], text=True)
                rows = [line.split("\t") for line in output.splitlines()]
                self.assertEqual(len(rows), 2)
                self.assertEqual({int(row[0], 16) for row in rows}, {wire["transaction_id"]})
                self.assertEqual(rows[1][1:], ["portal.enterprise.test", "intranet.enterprise.test", "10.77.70.16"])
                self.assertGreater(live["binding"]["revision"], blocked["binding"]["revision"])
                self.assertNotEqual(live["binding"]["sha256"], blocked["binding"]["sha256"])
                self.assertEqual(view["dns_evidence"][-1]["wire"]["rcode"], "NXDOMAIN")

            with self.engine(folder, enabled=False) as port:
                restored = self.request(port, query + f"&observation={recovered}", token=soc)["dns_evidence"]
                self.assertEqual(restored, live)
                submission = {"run_id": run_id, "action": "submit", "revision": view["revision"], "device": "CORE",
                              "interface": "g0/0.70", "baseline": baseline, "control": control, "failure": failure,
                              "summary": "The scoped DNS path recovered and the separate management controls stayed denied.",
                              "dns_citations": [failure, recovered]}
                self.request(port, "/action", {**submission, "dns_citations": [recovered, recovered]}, soc, expected=400)
                self.request(port, "/action", {**submission, "dns_citations": [100_000]}, soc, expected=400)
                report = self.request(port, "/action", submission, soc)["assessment"]
                self.assertEqual(report["score"], 100)
                self.assertEqual(report["dns_evidence"], [blocked, live])
                self.assertNotIn("dns_evidence", report["capture"])

            with self.engine(folder, enabled=False) as port:
                archived = self.request(port, "/report" + query, token=owner)
                self.assertEqual(archived["archive"]["report"], report)
                self.request(port, "/report" + query, token=networking, expected=403)
            self.assertEqual(state.read_bytes(), original)

    def test_stdio_method_uses_runtime_opt_in_and_captured_query(self):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("optional MCP SDK not installed")

        async def exercise(port, args, check, token, available):
            parameters = StdioServerParameters(command=sys.executable, args=[
                str(runtime_tests.ROOT / "tools" / "packet_tracker_mcp.py"), "--port", str(port), "--investigations", "--write", *args])
            async with stdio_client(parameters) as (reader, writer), ClientSession(reader, writer) as client:
                await client.initialize()
                result = (await client.call_tool("packet_tracker_investigation_action", {
                    "body": check, "token": token})).model_dump(by_alias=True)
                self.assertFalse(result.get("isError"), result)
                data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
                if available:
                    self.assertEqual(data["dns_evidence"][0]["wire"]["rcode"], "NOERROR")
                    self.assertEqual(data["dns_evidence"][0]["binding"]["observation"], check["observation"])
                else:
                    self.assertFalse(data["ok"], data)
                    self.assertEqual(data["status"], 503)
                    self.assertIn("--linux-runtime", data["error"])

        with TemporaryDirectory(prefix="pt-mcp-dns-") as folder, self.engine(Path(folder)) as port:
            run = self.request(port, "/action", {"action": "start", "profile": "dns"}, expected=201)
            token = run["tokens"]["networking"]
            initial = self.request(port, "?run_id=" + run["run_id"], token=token)
            check = {"action": "verify_dns_observation", "run_id": run["run_id"], "revision": 0,
                     "observation": observation(initial, "dns-soc")}
            asyncio.run(exercise(port, [], check, token, False))
            asyncio.run(exercise(port, ["--linux-runtime"], check, token, True))
