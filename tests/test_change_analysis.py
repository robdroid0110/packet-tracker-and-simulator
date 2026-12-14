"""Verify the exact model state and flows used as independent analyzer input."""

from copy import deepcopy
from pathlib import Path
from select import select
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from netsim import change_analysis, enterprise_reference as reference, forwarding_evidence
from netsim.model import LabError


class ChangeAnalysisInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before, cls.inventory = reference.build(partner_paths=True)
        cls.before.add_static_route("CORE", reference.PARTNER_NETWORK, next_hop="10.77.254.18")
        cls.before.add_static_route("MAINT-RELAY", reference.subnet(20), next_hop="10.77.254.17")
        cls.after = deepcopy(cls.before)
        cls.after.add_static_route("EDGE-FW", reference.subnet(20), next_hop="10.77.254.19")

    def sample(self, lab):
        entries = {}
        for job, source in (("internal", "SOC-01"), ("control", "EXT-01")):
            with forwarding_evidence.capture(lab) as evidence:
                lab._transit(source, self.inventory["PARTNER-PORTAL"]["ip"], "tcp", destination_port=80)
            entries[job] = {**evidence, "label": job}
        return entries

    def prepare(self, before, after):
        return change_analysis.prepare("training", {"id": "C7", "revision": 7}, (before, after),
                                       (self.sample(before), self.sample(after)), ("internal", "control"))

    def test_request_uses_observed_directions_and_exact_snapshot_pair(self):
        packet = self.prepare(deepcopy(self.before), deepcopy(self.after))
        before, after = packet["snapshots"]["before"], packet["snapshots"]["after"]
        edge = "configs/edge-fw.cfg"
        self.assertIn("ip route 10.77.20.0 255.255.255.0 10.77.254.1\n", before[edge])
        self.assertIn("ip route 10.77.20.0 255.255.255.0 10.77.254.19\n", after[edge])
        self.assertEqual(list(key for key in before if before[key] != after[key]), [edge])
        affected, control = packet["flows"]
        self.assertEqual((affected["job"], control["job"]), ("internal", "control"))
        self.assertEqual(affected["native"]["before"]["source_ip"], self.inventory["SOC-01"]["ip"])
        self.assertEqual(affected["native"]["before"]["paths"]["forward"], affected["native"]["after"]["paths"]["forward"])
        self.assertIn("maint-relay", affected["native"]["after"]["paths"]["reply"])
        self.assertEqual(control["native"]["before"]["paths"], control["native"]["after"]["paths"])
        self.assertNotIn(b"password", change_analysis.encode(packet).lower())
        binding = change_analysis.binding(packet)
        changed_scope = change_analysis.binding({**packet, "change_revision": 8})
        self.assertEqual(binding["snapshot_sha256"], changed_scope["snapshot_sha256"])
        self.assertNotEqual(binding["input_sha256"], changed_scope["input_sha256"])

        with TemporaryDirectory() as folder:
            path = Path(folder) / "inputs.json"
            path.write_bytes(change_analysis.encode(packet))
            self.assertEqual(change_analysis.binding(change_analysis.read_packet(path)), binding)
            packet["snapshots"]["after"]["../foreign.cfg"] = "unsupported input"
            path.write_bytes(change_analysis.encode(packet))
            with self.assertRaisesRegex(LabError, "filenames"):
                change_analysis.read_packet(path)

    def test_ineligible_configuration_is_not_silently_approximated(self):
        altered = deepcopy(self.after)
        altered.devices["EDGE-FW"].ospf_enabled = True
        with self.assertRaisesRegex(LabError, "unsupported forwarding"):
            self.prepare(deepcopy(self.before), altered)

    @unittest.skipUnless(sys.platform == "linux", "Linux analyzer supervisor")
    def test_parent_pipe_closure_exits_even_when_graceful_stop_is_ignored(self):
        script = """
import signal
import time
from tools.compare_batfish import _watch_parent
_watch_parent()
signal.signal(signal.SIGTERM, signal.SIG_IGN)
print("ready", flush=True)
time.sleep(30)
"""
        root = Path(__file__).resolve().parents[1]
        with subprocess.Popen([sys.executable, "-B", "-c", script], cwd=root, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as worker:
            try:
                ready, _, _ = select([worker.stdout], [], [], 5)
                self.assertTrue(ready)
                self.assertEqual(worker.stdout.readline(), b"ready\n")
                worker.stdin.close()
                self.assertEqual(worker.wait(timeout=5), 143)
            finally:
                if worker.poll() is None:
                    worker.kill()
                    worker.wait(timeout=3)
