"""Check that configuration comparisons use the executed IPv4 decisions."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from netsim import configuration_impact, enterprise_reference as reference, forwarding_evidence


class ConfigurationImpactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline, cls.inventory = reference.build(partner_paths=True)

    def measure(self, lab, repeats=1):
        target = self.inventory["PARTNER-PORTAL"]["ip"]
        with forwarding_evidence.capture(lab) as sample:
            for _ in range(repeats):
                reason = {}
                ok, _, _ = lab._transit("SOC-01", target, "tcp", destination_port=80, diagnostic=reason)
        return {**sample, "label": "Partner HTTP", "result": {"ok": ok, "reason": reason["reason"]}}

    def test_only_reply_uses_egress_acl_and_http_source_port(self):
        baseline = deepcopy(self.baseline)
        restricted = deepcopy(baseline)
        client, portal = (self.inventory[name]["ip"] for name in ("SOC-01", "PARTNER-PORTAL"))
        restricted.add_acl_rule(reference.FIREWALL, "RETURN-TEST", "deny", "tcp", portal, client, 10,
                                source_port=80)
        restricted.add_acl_rule(reference.FIREWALL, "RETURN-TEST", "permit", "ip", "any", "any", 20)
        restricted.set_access_group(reference.FIREWALL, "g0/0", "RETURN-TEST", "out")
        current, candidate = self.measure(baseline), self.measure(restricted)
        self.assertTrue(current["result"]["ok"])
        self.assertFalse(candidate["result"]["ok"])
        self.assertEqual(candidate["transits"][0]["forward"], current["transits"][0]["forward"])
        target = {"kind": "acl_rule", "device": reference.FIREWALL, "acl": "RETURN-TEST", "sequence": 10}
        impact = configuration_impact.compare(target, None, {"action": "deny"},
                                              {"web": current}, {"web": candidate})
        probe, = impact["probes"]
        decision, = probe["decisions"]
        self.assertEqual(decision["direction"], "reply")
        step, = decision["proposed"]
        self.assertEqual(step["failure"], "acl_out_denied")
        self.assertEqual([entry["direction"] for entry in step["filters"]], ["in", "out"])
        rule = step["filters"][-1]
        self.assertEqual({key: rule[key] for key in ("acl", "direction", "interface", "source_port", "action")},
                         {"acl": "RETURN-TEST", "direction": "out", "interface": "g0/0", "source_port": 80,
                          "action": "deny"})
        self.assertEqual(rule["rule"]["sequence"], 10)

        with patch.object(configuration_impact, "DETAIL_BYTES", 0):
            limited = configuration_impact.compare(target, None, {"action": "deny"},
                                                   {"web": current}, {"web": candidate})["probes"][0]
        self.assertEqual((limited["comparison"], limited["omitted_details"]), ("changed", 1))
        self.assertEqual(limited["decisions"], [])

    def test_exhausted_capture_can_only_be_inconclusive_for_matching_prefixes(self):
        captured = self.measure(deepcopy(self.baseline), repeats=forwarding_evidence.MAX_TRANSITS + 1)
        self.assertEqual(captured["omitted"], 1)
        result = configuration_impact.compare({}, None, None, {"web": captured}, {"web": captured})["probes"][0]
        self.assertTrue(result["capture_limited"])
        self.assertEqual(result["comparison"], "inconclusive")

    def test_nested_capture_tracks_the_specific_lab_and_restores_scope(self):
        left, right = deepcopy(self.baseline), deepcopy(self.baseline)
        target = self.inventory["PARTNER-PORTAL"]["ip"]
        with forwarding_evidence.capture(left) as outer:
            right._transit("SOC-01", target, "tcp", destination_port=80)
            with self.assertRaisesRegex(ValueError, "abort probe"):
                with forwarding_evidence.capture(right) as inner:
                    right._transit("SOC-01", target, "tcp", destination_port=80)
                    raise ValueError("abort probe")
            left._transit("SOC-01", target, "tcp", destination_port=80)
        self.assertEqual((len(outer["transits"]), len(inner["transits"])), (1, 1))
