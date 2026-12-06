import unittest

from netsim.interface_evidence import failed_attachment, interface_state
from netsim.model import NetworkLab


class InterfaceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.lab = NetworkLab()
        for kind, name in (("pc", "Client"), ("router", "Gateway"), ("switch", "Access"), ("server", "App")):
            self.lab.add_device(kind, name)
        self.lab.connect("Client", "eth0", "Gateway", "g0/0")
        self.lab.connect("Gateway", "g0/1", "Access", "g0/1")
        self.lab.connect("Access", "fa0/1", "App", "eth0")
        for device, interface, address in (
            ("Client", "eth0", "192.0.2.10/24"), ("Gateway", "g0/0", "192.0.2.1/24"),
            ("Gateway", "g0/1", "198.51.100.1/24"), ("App", "eth0", "198.51.100.10/24"),
        ):
            self.lab.set_ip(device, interface, address)
        self.lab.set_gateway("Client", "192.0.2.1")
        self.lab.set_gateway("App", "198.51.100.1")

    def test_failed_forwarding_cites_the_destination_attachment(self):
        trace = {}
        self.assertTrue(self.lab._transit("Client", "198.51.100.10", "tcp", diagnostic=trace)[0])
        self.assertIsNone(failed_attachment(self.lab, "App", "eth0"))
        self.lab.set_interface_state("Access", "fa0/1", False, record=True)
        self.lab.set_interface_state("Access", "fa0/1", False, record=True)
        log, = self.lab.devices["Access"].config["logs"]
        self.assertEqual(log["evidence"], {"kind": "interface_state", "device": "Access",
                                           "interface": "fa0/1", "admin_up": False, "operational_up": False})
        self.assertFalse(self.lab._transit("Client", "198.51.100.10", "tcp", diagnostic=trace)[0])
        reason = trace["reason"]
        self.assertEqual((reason["code"], reason["device"], reason["interface"]),
                         ("l2_unreachable", "Gateway", "g0/1"))
        self.assertTrue(interface_state(self.lab, "Gateway", "g0/1")["operational_up"])
        attachment = reason["attachment"]
        self.assertEqual(attachment["reason"], "interface shutdown")
        ends = {endpoint["device"]: endpoint for endpoint in attachment["endpoints"]}
        self.assertFalse(ends["Access"]["admin_up"])
        self.assertTrue(ends["App"]["admin_up"])
        self.assertFalse(interface_state(self.lab, "App", "eth0")["operational_up"])
        self.lab.set_interface_state("Access", "fa0/1", True)
        self.assertTrue(self.lab._transit("Client", "198.51.100.10", "tcp", diagnostic=trace)[0])
        self.assertEqual(trace["reason"], None)
        self.assertFalse(ends["Access"]["admin_up"], "captured evidence changed after recovery")
