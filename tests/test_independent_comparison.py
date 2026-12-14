"""Unit regression for supported snapshot exports and two-leg analysis."""
from copy import deepcopy
import json
import unittest

from netsim import enterprise_reference as reference
from netsim.batfish_snapshot import snapshot_files
from netsim.model import LabError
from tools.compare_batfish import (ENTERPRISE_FLOWS, FLOW_LIMIT, _comparison, _native, _next_hop_evidence,
                                   _selected_next_hop, plans)
from tools.compare_namespace_policy import modeled_checks


def trace(nodes, disposition="ACCEPTED", filters=None, routes=None):
    return {"nodes": nodes, "disposition": disposition, "filters": filters or [], "static_routes": routes or []}


class IndependentComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lab, cls.inventory = reference.build(partner_paths=True)
        cls.variants = {name: (lab, checks) for name, lab, checks in plans(cls.lab, cls.inventory)}

    def case(self, name, flow="soc-partner"):
        candidate, checks = self.variants[name]
        source, target, port = ENTERPRISE_FLOWS[flow]
        expected = dict(checks)[flow]
        native = _native(candidate, source, target, self.inventory, port)
        self.assertEqual(native["outcome"], expected)
        return candidate, expected, native

    def test_all_ten_snapshots_and_25_native_checks(self):
        self.assertEqual(len(self.variants), 10)
        self.assertEqual(sum(len(checks) for _, checks in self.variants.values()), 25)
        for name, (candidate, checks) in self.variants.items():
            for flow, expected in checks:
                with self.subTest(snapshot=name, flow=flow):
                    self.case(name, flow)
            files = snapshot_files(candidate)
            self.assertEqual(sum(p.startswith(("configs/", "hosts/")) for p in files), 47)
            self.assertEqual(len(json.loads(files["batfish/layer1_topology.json"])["edges"]), 48)

    def test_native_return_selection_matches_the_observed_configuration_change(self):
        _, _, direct = self.case("partner-direct-return")
        _, _, relay = self.case("partner-relay-return")
        self.assertEqual(direct["paths"]["forward"], relay["paths"]["forward"])
        self.assertNotIn("maint-relay", direct["paths"]["reply"])
        self.assertIn("maint-relay", relay["paths"]["reply"])
        prefix = reference.subnet(20)
        self.assertEqual(_selected_next_hop(direct, "reply", reference.FIREWALL, prefix), "10.77.254.1")
        self.assertEqual(_selected_next_hop(relay, "reply", reference.FIREWALL, prefix), "10.77.254.19")

    def test_export_deterministic_read_only_and_excludes_application_credentials(self):
        before = deepcopy(self.lab.to_dict())
        files = snapshot_files(self.lab)
        self.assertEqual(files, snapshot_files(self.lab))
        self.assertEqual(before, self.lab.to_dict())
        self.assertTrue(all(p.startswith(("configs/", "hosts/", "batfish/")) for p in files))
        for content in files.values():
            self.assertNotIn("password", content.lower())
            self.assertNotIn("radius", content.lower())
        self.assertIn("ip access-list extended SHARED-SERVICES", files["configs/core.cfg"])
        self.assertIn("switchport trunk allowed vlan", files["configs/dist-sw.cfg"])

    def test_export_rejects_unsupported_protocol_and_ambiguous_node_names(self):
        candidate = deepcopy(self.lab)
        candidate.devices[reference.CORE].ospf_enabled = True
        with self.assertRaisesRegex(LabError, "unsupported forwarding"):
            snapshot_files(candidate)
        candidate = deepcopy(self.lab)
        candidate.add_device("pc", "soc-01")
        with self.assertRaisesRegex(LabError, "ambiguous"):
            snapshot_files(candidate)

    def test_delivery_needs_both_legs_of_every_row(self):
        candidate, expected, native = self.case("baseline")
        row = {leg: [trace(native["paths"][leg])] for leg in ("forward", "reply")}
        self.assertEqual(_comparison(candidate, expected, native, [row]), "agreed")
        for rows in ([], [{"forward": [], "reply": row["reply"]}],
                     [row, {"forward": row["forward"], "reply": []}],
                     [{"forward": row["forward"] * FLOW_LIMIT, "reply": row["reply"]}],
                     [{"forward": row["forward"], "reply": [trace(["wrong"])]}]):
            self.assertEqual(_comparison(candidate, expected, native, rows), "disagreed")

    def test_return_acl_checks_both_legs_and_exact_filter(self):
        candidate, expected, native = self.case("partner-reply-acl")
        self.assertEqual(native["stage"], "reply")
        fwd = trace(native["paths"]["forward"])
        step = {"node": "edge-fw", "name": "RETURN-TEST", "action": "DENIED", "direction": "EGRESS_FILTER"}
        reply = trace(native["paths"]["reply"], "DENIED_OUT", filters=[step])
        rows = [{"forward": [fwd], "reply": [reply]}]
        self.assertEqual(_comparison(candidate, expected, native, rows), "agreed")
        for altered in (
            [{"forward": [trace(fwd["nodes"], "DENIED_OUT")], "reply": [reply]}],
            [*rows, {"forward": [fwd], "reply": []}],
            [{"forward": [fwd], "reply": [dict(reply, filters=[dict(step, direction="INGRESS_FILTER")])]}],
            [{"forward": [fwd], "reply": [dict(reply, filters=[dict(step, name="OTHER")])]}],
            [{"forward": [fwd], "reply": [dict(reply, disposition="DENIED_IN")]}],
        ):
            self.assertEqual(_comparison(candidate, expected, native, altered), "disagreed")

    def test_forward_denial_cannot_have_reply(self):
        candidate, expected, native = self.case("baseline", "hr-finance")
        step = {"node": "core", "name": "FINANCE-APPLICATION", "action": "DENIED", "direction": "EGRESS_FILTER"}
        row = {"forward": [trace(native["paths"]["forward"], "DENIED_OUT", filters=[step])], "reply": []}
        self.assertEqual(_comparison(candidate, expected, native, [row]), "agreed")
        self.assertEqual(_comparison(candidate, expected, native, [dict(row, reply=[trace(["hr-01"])])]), "disagreed")

    def test_stale_next_hop_checks_selected_gateway_and_uncertainty_in_either_leg(self):
        for name, leg in (("stale-partner-next-hop", "forward"), ("partner-reply-stale-route", "reply")):
            with self.subTest(name=name):
                candidate, expected, native = self.case(name)
                self.assertEqual(native["stage"], leg)
                reason = native["reason"]
                route = {"node": reason["device"].lower(), "next_hop": reason["next_hop"]}
                failure = trace(native["paths"][leg], "INSUFFICIENT_INFO", routes=[route])
                row = {"forward": [trace(native["paths"]["forward"])], "reply": []}
                row[leg] = [failure]
                self.assertEqual(_comparison(candidate, expected, native, [row]), "inconclusive")
                row[leg] = [dict(failure, disposition="NEIGHBOR_UNREACHABLE")]
                self.assertEqual(_comparison(candidate, expected, native, [row]), "agreed")
                row[leg] = [dict(failure, static_routes=[dict(route, next_hop="192.0.2.99")])]
                self.assertEqual(_comparison(candidate, expected, native, [row]), "disagreed")
                row[leg] = [dict(failure, disposition="ACCEPTED")]
                self.assertEqual(_comparison(candidate, expected, native, [row]), "disagreed")

    def test_route_evidence_required_in_every_trace(self):
        route = {"node": "core", "prefix": reference.PARTNER_NETWORK, "next_hop": "10.77.254.2"}
        good = trace(["core"], routes=[route])
        empty = trace(["core"])
        wrong = trace(["core"], routes=[dict(route, next_hop="10.77.254.18")])
        def verify(traces):
            return _next_hop_evidence([{"forward": traces, "reply": []}], "forward", "CORE",
                                      reference.PARTNER_NETWORK, route["next_hop"])
        self.assertTrue(verify([good, good])["agreed"])
        self.assertFalse(verify([good, empty])["agreed"])
        self.assertFalse(verify([good, wrong])["agreed"])
        self.assertFalse(verify([])["agreed"])

    def test_linux_fixture_modeled_return_failures(self):
        result = modeled_checks()
        reply = result["reply"]
        self.assertEqual(reply["denied"]["stage"], "reply")
        self.assertEqual(reply["denied"]["code"], "acl_out_denied")
        self.assertEqual(reply["stale_next_hop"]["stage"], "reply")
        self.assertEqual(reply["stale_next_hop"]["code"], "next_hop_missing")
        self.assertEqual((reply["restored"], reply["route_restored"]), (200, 200))


if __name__ == "__main__":
    unittest.main()
