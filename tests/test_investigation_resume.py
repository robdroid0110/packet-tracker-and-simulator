import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from netsim.investigation import AccessDenied, Investigation, Sessions, StaleRevision
from netsim.investigation_archive import ReportArchive
from netsim.investigation_package import reference_package
from netsim.model import LabError


class InvestigationResumeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "reports.sqlite3"
        self.manager = Sessions(self.path)

    def start(self, profile, challenge=None):
        started = self.manager.start(challenge) if challenge else self.manager.start(profile=profile)
        self.ident, self.tokens = started["run_id"], started["tokens"]

    def view(self, role, **options):
        return self.manager.view(self.ident, self.tokens[role], **options)

    def act(self, role, action, *, revision=None, **values):
        if revision is None:
            revision = self.view(role)["revision"]
        return self.manager.action({"action": action, "run_id": self.ident, "revision": revision, **values},
                                   self.tokens[role])

    def test_resume_keeps_live_session_evidence_schedule_undo_and_weighted_report(self):
        package = reference_package("session")
        package["hints"] = [{"id": "history", "role": "soc", "title": "Read the runtime",
                             "text": "Compare the endpoint journal and transport evidence.", "cost": 4}]
        for offset, enabled in ((73, False), (79, True)):
            package["changes"].append({"offset": offset, "change": {
                "kind": "service_state", "device": "OPS-JUMP", "service": "snmp", "enabled": enabled,
            }})
        package["rubric"]["weights"] = {"finding": 20}
        self.start("session", package)
        soc = self.view("soc")
        initial_alert = soc["alerts"][0]["id"]
        failure = next(row for row in soc["observations"] if row["job"] == "jump-soc" and not row["ok"])
        baseline = next(row for row in soc["observations"] if row["job"] == "jump-soc" and row["ok"])
        control = next(row for row in soc["observations"] if row["job"] == "jump-path" and row["time"] >= failure["time"])
        endpoint = self.manager.device_runtime(self.ident, self.tokens["soc"], "OPS-JUMP")
        closed = next(row for row in endpoint["events"] if row["kind"] == "session_closed")
        self.act("soc", "acknowledge", alert_id=initial_alert)
        self.act("soc", "reveal_hint", hint_id="history")
        repair = package["reference_repair"][0]
        self.act("networking", "set_service_state", change=repair)
        verified = self.act("soc", "verify")
        self.assertTrue(verified["verification"]["passed"])
        self.assertEqual(verified["time"], 66)
        with self.assertRaises(AccessDenied):
            self.act("soc", "save_progress")
        saved = self.act("owner", "save_progress")
        self.assertTrue(saved["progress_saved"])
        self.assertEqual(self.act("owner", "save_progress"), saved)
        evidence = self.view("soc", observation=failure["id"])
        telemetry = self.manager.events(self.ident, self.tokens["soc"])
        metrics = self.manager.metrics(self.ident, self.tokens["soc"])
        runtime = self.manager.device_runtime(self.ident, self.tokens["soc"], "OPS-JUMP")
        connection = runtime["connections"][0]
        workstation = self.view("soc")

        first = self.manager
        self.manager = Sessions(self.path)
        self.assertEqual(self.view("soc"), workstation)
        self.assertEqual(self.view("soc", observation=failure["id"]), evidence)
        self.assertEqual(self.manager.events(self.ident, self.tokens["soc"]), telemetry)
        self.assertEqual(self.manager.metrics(self.ident, self.tokens["soc"]), metrics)
        self.assertEqual(self.manager.device_runtime(self.ident, self.tokens["soc"], "OPS-JUMP"), runtime)
        self.assertFalse(self.view("networking")["hints"])
        self.assertNotIn("observations", self.view("owner"))
        with self.assertRaises(StaleRevision):
            self.act("soc", "advance", revision=saved["revision"] - 1, seconds=10)

        self.act("soc", "advance", seconds=10)
        continued = self.manager.device_runtime(self.ident, self.tokens["soc"], "OPS-JUMP")
        self.assertEqual(continued["connections"][0]["id"], connection["id"])
        self.assertEqual(continued["connections"][0]["authentication_packet"], connection["authentication_packet"])
        controls = self.view("networking")["service_controls"]
        self.assertFalse(next(item for item in controls if item["service"] == "snmp")["enabled"])
        self.act("soc", "advance", seconds=15)
        controls = self.view("networking")["service_controls"]
        self.assertTrue(next(item for item in controls if item["service"] == "snmp")["enabled"])
        self.assertEqual(first.view(self.ident, self.tokens["soc"]), self.view("soc"))
        undone = self.act("networking", "undo_service_change")
        self.assertFalse(next(item for item in undone["service_controls"] if item["service"] == "ssh")["enabled"])
        self.act("networking", "set_service_state", change=repair)
        self.assertTrue(self.act("soc", "verify")["verification"]["passed"])
        report = self.act("soc", "submit", device="OPS-JUMP", service="ssh", endpoint_event=closed["id"],
                          baseline=baseline["id"], failure=failure["id"], control=control["id"],
                          summary="The listener was restored and the restricted controls remained denied.")
        self.assertEqual((report["assessment"]["score"], report["assessment"]["maximum"]), (101, 105))
        self.assertTrue(report["report_storage"]["retained"])
        self.assertFalse(report["progress_saved"])
        self.assertIsNone(ReportArchive(self.path).read_checkpoint(self.ident, self.tokens["owner"]))
        finished = Sessions(self.path)
        self.assertEqual(finished.retained_report(self.ident, self.tokens["soc"])["archive"]["report"],
                         report["assessment"])
        with self.assertRaises(AccessDenied):
            finished.view(self.ident, self.tokens["networking"])

    def test_saved_mutation_is_rolled_back_on_storage_failure(self):
        self.start("policy")
        self.act("owner", "save_progress")
        before = self.view("soc")
        with patch.object(ReportArchive, "write_checkpoint", side_effect=LabError("test storage failure")):
            with self.assertRaisesRegex(LabError, "test storage failure"):
                self.act("soc", "advance", seconds=15)
        self.assertEqual(self.view("soc"), before)
        self.manager = Sessions(self.path)
        self.assertEqual(self.view("soc"), before)
        result = self.act("soc", "advance", seconds=15)
        self.assertEqual((result["revision"], result["time"]), (before["revision"] + 1, before["time"] + 15))

    def test_open_alert_recovers_after_restore_and_owner_can_discard(self):
        self.start("routing")
        opening = self.view("soc")
        alert = opening["alerts"][0]
        self.assertEqual(alert["status"], "open")
        self.act("owner", "save_progress")
        self.manager = Sessions(self.path)
        route = reference_package("routing")["reference_repair"][0]
        applied = self.act("networking", "set_static_route", change=route)
        record, = applied["configuration_changes"]
        self.assertEqual(record["id"], f"C{applied['revision']}")
        self.manager = Sessions(self.path)
        self.assertEqual(self.view("soc")["configuration_changes"], [record])
        continued = self.act("soc", "advance", seconds=15)
        recovered = next(row for row in continued["alerts"] if row["id"] == alert["id"])
        self.assertEqual(recovered["status"], "recovered")
        with self.assertRaises(AccessDenied):
            self.act("networking", "close")
        self.act("owner", "close")
        with self.assertRaises(AccessDenied):
            Sessions(self.path).view(self.ident, self.tokens["owner"])

    def test_interface_undo_survives_checkpoint_and_older_progress_loads(self):
        self.start("interface")
        change = reference_package("interface")["reference_repair"][0]
        self.act("networking", "set_interface_state", change=change)
        self.act("owner", "save_progress")
        revision, digests, old_snapshot = ReportArchive(self.path).read_checkpoint(self.ident, self.tokens["owner"])
        old_snapshot["progress"].pop("last_interface")
        old_snapshot["progress"].pop("configuration_changes")
        older = Investigation.from_checkpoint(self.ident, revision, digests, old_snapshot)
        self.assertFalse(older.view("networking")["can_undo_interface_change"])
        self.assertNotIn("configuration_changes", older.view("networking"))

        self.manager = Sessions(self.path)
        self.assertTrue(self.view("networking")["can_undo_interface_change"])
        result = self.act("networking", "undo_interface_change")
        self.assertFalse(result["interface_controls"][0]["operational_up"])
        self.assertFalse(self.view("soc")["interface_events"][0]["admin_up"])
