import unittest
from collections import deque
from types import SimpleNamespace

from netsim.investigation_events import FORMAT, PAGE_LIMIT, otlp_logs, page
from netsim.model import LabError


class InvestigationEventTests(unittest.TestCase):
    def setUp(self):
        self.workload = SimpleNamespace(observations=deque(maxlen=4), next_id=1,
                                        lab=SimpleNamespace(packet_counter=0))

    def append(self, count=1, **extra):
        for _ in range(count):
            ident = self.workload.next_id
            packet = self.workload.lab.packet_counter + 1
            self.workload.observations.append({
                "id": ident, "time": ident, "observed_at": ident + 0.01,
                "job": "portal", "kind": "http", "source": "PC", "target": "Web",
                "scheduled": True, "ok": True, "first_packet": packet, "last_packet": packet + 1,
                **extra,
            })
            self.workload.next_id += 1
            self.workload.lab.packet_counter += 2

    def read(self, **arguments):
        return page("id", 7, self.workload, **arguments)

    def test_snapshot_resume_reports_new_gaps_after_eviction(self):
        self.append(6)
        first = self.read(limit=1)
        self.assertEqual(first["format"], FORMAT)
        self.assertEqual(first["version"], 1)
        self.assertEqual([event["id"] for event in first["events"]], [3])
        self.assertEqual(first["cursor"], {"after": 0, "next_after": 3, "through": 6, "has_more": True,
                                          "gap": {"first_id": 1, "last_id": 2}})
        self.append(3)
        last = self.read(after=first["cursor"]["next_after"], through=first["cursor"]["through"])
        self.assertEqual([event["id"] for event in last["events"]], [6])
        self.assertEqual(last["cursor"]["gap"], {"first_id": 4, "last_id": 5})
        self.assertFalse(last["cursor"]["has_more"])
        self.assertEqual(last["counters"], {"operations": 9, "retained": 4, "dropped": 5,
                                           "packet_events": 18, "oldest_available": 6})
        next_snapshot = self.read(after=last["cursor"]["next_after"])
        self.assertEqual([event["id"] for event in next_snapshot["events"]], [7, 8, 9])
        self.assertIsNone(next_snapshot["cursor"]["gap"])

    def test_empty_snapshot_and_full_eviction_have_distinct_cursors(self):
        empty = self.read()
        self.assertEqual(empty["events"], [])
        self.assertEqual(empty["cursor"], {"after": 0, "next_after": 0, "through": 0, "has_more": False, "gap": None})
        self.append(8)
        missed = self.read(after=1, through=4)
        self.assertEqual(missed["events"], [])
        self.assertEqual(missed["cursor"], {"after": 1, "next_after": 4, "through": 4, "has_more": False,
                                           "gap": {"first_id": 2, "last_id": 4}})
        caught_up = self.read(after=4, through=4)
        self.assertIsNone(caught_up["cursor"]["gap"])
        self.assertEqual(caught_up["cursor"]["next_after"], 4)

    def test_exports_only_projected_evidence_and_uses_otlp_field_types(self):
        self.append(5)
        self.append(response=200, authentication_packet=10, password="private-secret", details={"rubric": "hidden"},
                    paths={"forward": ["PC", "FW", "Web"], "reply": ["Web", "FW", "PC"]},
                    reason={"code": "acl_out_denied", "interface": "g0/0", "password": "private-secret"})
        snapshot = self.read()
        event = snapshot["events"][-1]
        self.assertEqual(event["http_status"], 200)
        self.assertEqual(event["reason"], {"code": "acl_out_denied", "interface": "g0/0"})
        self.assertNotIn("private-secret", repr(snapshot))
        self.assertNotIn("rubric", repr(snapshot))
        payload = otlp_logs(snapshot, observed_time_ns=1_234_567_890)
        resource = payload["resourceLogs"][0]
        records = resource["scopeLogs"][0]["logRecords"]
        self.assertEqual(records[0]["eventName"], "packet_tracker.retention_gap")
        self.assertEqual(records[0]["severityNumber"], 13)
        self.assertEqual(records[-1]["eventName"], "packet_tracker.observation")
        self.assertEqual(records[-1]["observedTimeUnixNano"], "1234567890")
        self.assertNotIn("timeUnixNano", records[-1])
        values = {item["key"]: item["value"] for item in records[-1]["attributes"]}
        self.assertEqual(values["packet_tracker.id"], {"intValue": "6"})
        self.assertEqual(values["packet_tracker.scheduled"], {"boolValue": True})
        self.assertEqual(values["packet_tracker.path.forward"]["arrayValue"]["values"][1], {"stringValue": "FW"})
        self.assertEqual(values["packet_tracker.observed_at"], {"doubleValue": 6.01})
        event["paths"]["forward"].append("edited")
        self.assertEqual(self.workload.observations[-1]["paths"]["forward"], ["PC", "FW", "Web"])

    def test_attachment_evidence_crosses_the_telemetry_boundary(self):
        self.append(ok=False, reason={
            "code": "l2_unreachable",
            "attachment": {"reason": "interface shutdown", "endpoints": [
                {"device": "SW", "interface": "fa0/1", "admin_up": False, "powered": True, "secret": "private"},
                {"device": "Web", "interface": "eth0", "admin_up": True, "powered": True},
            ]},
        })
        snapshot = self.read()
        self.assertNotIn("private", repr(snapshot))
        payload = otlp_logs(snapshot, observed_time_ns=1)
        record = payload["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]
        fields = {item["key"]: item["value"] for item in record["attributes"]}
        self.assertEqual(fields["packet_tracker.reason.attachment.admin_down"],
                         {"arrayValue": {"values": [{"stringValue": "SW:fa0/1"}]}})

    def test_rejects_invalid_queries_and_event_versions(self):
        self.append(2)
        for arguments in ({"after": -1}, {"after": 3}, {"after": True}, {"through": 3},
                          {"after": 2, "through": 1}, {"limit": PAGE_LIMIT + 1}, {"limit": 0}):
            with self.subTest(arguments=arguments), self.assertRaises(LabError):
                self.read(**arguments)
        with self.assertRaisesRegex(ValueError, "unsupported"):
            otlp_logs(dict(self.read(), version=2), observed_time_ns=5)
