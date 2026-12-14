import unittest
from types import SimpleNamespace

from netsim.model import LabError
from netsim.network_intent import check, validate


class NetworkIntentTests(unittest.TestCase):
    def setUp(self):
        self.path = {"id": "portal-path", "kind": "path", "label": "Approved portal path", "job": "probe",
                     "direction": "forward", "through": ["CORE", "EDGE"], "avoids": ["RELAY"]}
        self.jobs = {"probe": {"kind": "transport"}, "http": {"kind": "http"}}
        self.devices = {"CLIENT", "CORE", "EDGE", "RELAY", "PORTAL"}

    def test_path_uses_order_direction_and_delivery(self):
        validate([self.path], self.jobs, self.devices)
        observation = {"id": 10, "ok": True, "paths": {
            "forward": ["CLIENT", "CORE", "EDGE", "PORTAL"],
            "reply": ["PORTAL", "EDGE", "CORE", "CLIENT"],
        }}
        self.assertTrue(check(self.path, observation)["met"])
        self.assertFalse(check(dict(self.path, direction="reply"), observation)["met"])
        self.assertFalse(check(self.path, dict(observation, ok=False))["met"])
        observation["paths"]["forward"].insert(2, "RELAY")
        result = check(self.path, observation)
        self.assertFalse(result["met"])
        self.assertEqual(result["evidence"]["observation"], 10)
        self.assertIn("RELAY", result["evidence"]["path"])

    def test_rejects_unsupported_or_conflicting_specifications(self):
        for edits in ({"job": "http"}, {"direction": "either"}, {"through": ["UNKNOWN"]},
                      {"avoids": ["CORE"]}, {"through": ["CORE", "CORE"]}, {"through": [], "avoids": []}):
            with self.subTest(edits=edits), self.assertRaises(LabError):
                validate([dict(self.path, **edits)], self.jobs, self.devices)
        with self.assertRaisesRegex(LabError, "duplicate"):
            validate([self.path, self.path], self.jobs, self.devices)

    def test_listener_evidence_is_a_strict_boolean_check(self):
        listener = {"id": "portal-listener", "kind": "listener", "label": "Portal listens",
                    "device": "PORTAL", "service": "http", "listening": True}
        validate([listener], self.jobs, self.devices)
        self.assertTrue(check(listener, {"listening": True})["met"])
        self.assertFalse(check(listener, {"listening": False})["met"])
        for edits in ({"listening": 1}, {"service": "unknown"}, {"device": "unknown"}):
            with self.subTest(edits=edits), self.assertRaises(LabError):
                validate([dict(listener, **edits)], self.jobs, self.devices)

    def test_interface_expectations_distinguish_admin_state_from_carrier(self):
        requirement = {"id": "uplink", "kind": "interface", "label": "Approved uplink is operational",
                       "device": "CORE", "interface": "g0/0", "admin_up": True, "operational_up": True}
        devices = {"CORE": SimpleNamespace(interfaces={"g0/0": object()})}
        validate([requirement], self.jobs, devices)
        carrier_down = {"admin_up": True, "operational_up": False}
        self.assertFalse(check(requirement, carrier_down)["met"])
        self.assertTrue(check(dict(requirement, operational_up=False), carrier_down)["met"])
        self.assertTrue(check(requirement, {**carrier_down, "operational_up": True})["met"])
        for edits in ({"interface": "missing"}, {"device": "missing"}, {"admin_up": False}, {"operational_up": 1}):
            with self.subTest(edits=edits), self.assertRaises(LabError):
                validate([dict(requirement, **edits)], self.jobs, devices)
