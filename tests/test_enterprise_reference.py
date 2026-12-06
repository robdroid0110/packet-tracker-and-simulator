import tempfile
import unittest
from pathlib import Path

from netsim.authentication import remote_login
from netsim.device_services import apply
from netsim.device_config import action as configure
from netsim.enterprise_reference import AAA, JUMP, SIEM, build
from netsim.model import HttpTransitError, NetworkLab
from netsim.simulation import action as simulation_action


class EnterpriseReferenceTests(unittest.TestCase):
    def test_segmented_enterprise_survives_save_and_shared_uplink_failure(self):
        lab, inventory = build()
        self.assertEqual((len(inventory), len(lab.links)), (46, 46))
        self.assertEqual(sum(len(pool.leases) for pool in lab.devices['DHCP-01'].dhcp_pools.values()), 21)
        self.assertEqual(lab.devices['FIN-01'].dns_server, inventory['DNS-01']['ip'])
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'enterprise.json')
            lab.save(path)
            lab = NetworkLab()
            lab.load(path)
        for source, url, server in (
            ('HR-01', 'http://hr.enterprise.test/', 'HR-APP'),
            ('HR-01', 'http://intranet.enterprise.test/', 'INTRANET'),
            ('FIN-01', 'http://finance.enterprise.test/', 'FIN-APP'),
            ('FIN-APP', 'http://10.77.65.10/', 'FIN-DATA'),
            ('EXT-01', 'http://198.51.100.10/', 'PARTNER-PORTAL'),
        ):
            with self.subTest(source=source, url=url):
                result = lab.http_request(source, url)
                self.assertEqual((result['status'], result['server']), (200, server))
        for source, url, device, interface in (
            ('HR-01', 'http://finance.enterprise.test/', 'CORE', 'g0/0.60'),
            ('FIN-01', 'http://ledger.enterprise.test/', 'CORE', 'g0/0.65'),
            ('FIN-01', 'http://hr.enterprise.test/', 'CORE', 'g0/0.70'),
            ('EXT-01', 'http://10.77.70.16/', 'EDGE-FW', 'g0/1'),
            ('PARTNER-PORTAL', 'http://10.77.70.16/', 'EDGE-FW', 'g0/2'),
        ):
            with self.subTest(source=source, url=url), self.assertRaises(HttpTransitError) as caught:
                lab.http_request(source, url)
            self.assertEqual((caught.exception.reason['device'], caught.exception.reason['interface']),
                             (device, interface))
        lab.set_interface_state('SERVICES-SW', 'g0/1', False)
        self.assertEqual(lab.http_request('HR-01', 'http://intranet.enterprise.test/')['status'], 200)
        lab.set_interface_state('SERVICES-SW', 'g0/2', False)
        with self.assertRaises(HttpTransitError):
            lab.http_request('HR-01', 'http://10.77.70.16/')

    def test_authentication_records_are_created_only_after_the_request_reaches_the_service(self):
        lab, _ = build()
        apply(lab, {'device': AAA, 'action': 'service_user', 'service': 'radius',
                    'username': 'monitor', 'password': 'modeled-secret'})

        def request(source, password):
            return remote_login(lab, {'device': source, 'server': JUMP, 'username': 'monitor', 'password': password})

        allowed = request('SOC-01', 'modeled-secret')
        rejected = request('IT-01', 'stale-modeled-secret')
        blocked = request('HR-01', 'modeled-secret')
        self.assertEqual(allowed['outcome'], 'accepted')
        self.assertEqual(rejected['outcome'], 'credentials_rejected')
        self.assertEqual(blocked['reason']['code'], 'acl_out_denied')
        self.assertIsNone(blocked['endpoint_log'])
        self.assertEqual([row['client'] for row in lab.devices[JUMP].config['authentication_log']], ['SOC-01', 'IT-01'])
        self.assertEqual([row['client'] for row in lab.devices[AAA].config['authentication_log']], [JUMP, JUMP])
        central = lab.devices[SIEM].config['services']['syslog']['records']
        self.assertEqual([row['evidence']['packet_sequence'] for row in central],
                         [allowed['identity_log']['packet_sequence'], allowed['packet_sequence'],
                          rejected['identity_log']['packet_sequence'], rejected['packet_sequence']])
        for receipt in central:
            event = next(event for event in lab.packet_events if event['seq'] == receipt['evidence']['packet_sequence'])
            self.assertEqual(event['source'], receipt['evidence']['target'])
        self.assertNotIn('modeled-secret', repr(central))

    def test_queued_remote_login_keeps_real_capture_metadata_and_persisted_receipt(self):
        lab = NetworkLab()
        lab.add_device('pc', 'CLIENT')
        lab.add_device('server', 'SERVER')
        lab.connect('CLIENT', 'eth0', 'SERVER', 'eth0')
        lab.set_ip('CLIENT', 'eth0', '192.0.2.10/24')
        lab.set_ip('SERVER', 'eth0', '192.0.2.20/24')
        configure(lab, {'device': 'SERVER', 'action': 'service', 'service': 'ssh'})
        configure(lab, {'device': 'SERVER', 'action': 'local_user', 'username': 'worker', 'password': 'modeled-credential'})
        simulation_action(lab, {'action': 'mode', 'mode': 'simulation'})
        result = configure(lab, {'action': 'remote_login', 'device': 'CLIENT', 'server': 'SERVER',
                                 'username': 'worker', 'password': 'stale-credential'})
        self.assertNotIn('authentication_log', lab.devices['SERVER'].config)
        simulation_action(lab, {'action': 'advance', 'seconds': 1})
        observation = lab.simulation['pdus'][result['queued']]['result']['output']
        self.assertEqual(observation['outcome'], 'credentials_rejected')
        self.assertEqual(observation['endpoint_log'], lab.devices['SERVER'].config['authentication_log'][0])
        request = lab.packet_events[0]
        self.assertEqual(request['headers']['transport']['destination_port'], 22)
        self.assertEqual(request['headers']['ipv4'], {'source': '192.0.2.10', 'destination': '192.0.2.20'})
        self.assertEqual(lab.packet_events[-1]['seq'], observation['packet_sequence'])
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'lab.json')
            lab.save(path)
            other = NetworkLab()
            other.load(path)
            self.assertEqual(other.devices['SERVER'].config['authentication_log'], [observation['endpoint_log']])
