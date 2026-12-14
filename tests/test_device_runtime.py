"""Exercise network-gated services and authenticated device runtime state."""
import unittest

from netsim.device_config import action
from netsim.ios import IOSSession
from netsim.model import LabError, NetworkLab
from netsim.runtime import EVENT_LIMIT, SESSION_LIMIT, view as runtime_view
from netsim.simulation import advance, apply as simulation_action, step
from netsim.workspace_tools import read_lab


class DeviceRuntimeTests(unittest.TestCase):
    def test_http_service_and_acl_evidence(self):
        lab = NetworkLab()
        for kind, name in [('pc', 'Client'), ('router', 'Router'), ('server', 'Web')]:
            lab.add_device(kind, name)
        lab.connect('Client', 'eth0', 'Router', 'g0/0')
        lab.connect('Web', 'eth0', 'Router', 'g0/1')
        for name, interface, ip in [
            ('Client', 'eth0', '192.0.2.2/24'), ('Router', 'g0/0', '192.0.2.1/24'),
            ('Web', 'eth0', '198.51.100.2/24'), ('Router', 'g0/1', '198.51.100.1/24'),
        ]:
            lab.set_ip(name, interface, ip)
        lab.devices['Client'].default_gateway = '192.0.2.1'
        lab.devices['Web'].default_gateway = '198.51.100.1'
        lab.set_http_page('Web', '/lesson', 'Packet Tracker runtime')

        def host(device, command):
            return action(lab, {'device':device, 'action':'host_command', 'command':command})

        def request():
            return host('Client', 'curl http://198.51.100.2/lesson')

        self.assertEqual(request()['html'], 'Packet Tracker runtime')
        host('Web', 'http-service stop')
        self.assertFalse(request()['ok'])
        host('Web', 'http-service start')
        lab.http_service('Web', False)
        self.assertFalse(host('Web', 'http-service status')['running'])
        lab.http_service('Web', True)
        self.assertTrue(host('Web', 'http-service status')['running'])
        ios = IOSSession(lab, 'Router')
        for command in [
            'enable', 'configure terminal', 'ip access-list extended WEB',
            '10 deny tcp any any eq www', '20 permit ip any any', 'exit',
            'interface g0/0', 'ip access-group WEB in', 'end',
        ]:
            result = ios.execute(command)
            self.assertFalse(result.startswith('%'), result)
        sequence = lab.packet_counter
        denied = request()
        self.assertFalse(denied['ok'])
        self.assertEqual(denied['resolved_ip'], '198.51.100.2')
        self.assertEqual(denied['reason'], {'code': 'acl_in_denied', 'stage': 'forward',
                                             'device': 'Router', 'interface': 'g0/0'})
        drops = [event for event in lab.packet_events
                 if event['seq'] > sequence and not event['ok']]
        self.assertEqual([(e['source'], e['destination'], e['detail']) for e in drops],
                         [('Router', 'Router', 'HTTP connection dropped: ACL-in-deny(g0/0)')])
        entries = host('Web', 'http-service log')['entries']
        self.assertEqual([(e['client'], e['path'], e['status']) for e in entries],
                         [('Client', '/lesson', 200)])

    def test_queued_http_preserves_pending_evidence_across_save(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from netsim.samples import load
        from netsim.simulation import advance, apply, step

        lab = NetworkLab()
        load(lab, 'skill-http-acl')
        apply(lab, {'action':'mode', 'mode':'simulation'})
        command = {'device':'Client', 'action':'host_command',
                   'command':'curl http://198.51.100.2/lesson'}
        queued = [action(lab, command)['queued'] for _ in range(2)]
        self.assertFalse(lab.devices['Web'].config.get('http_access_log'))
        self.assertIsNotNone(step(lab))
        self.assertTrue(lab.simulation['pending'])
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / 'runtime.json')
            lab.save(path)
            restored = NetworkLab()
            restored.load(path)
        lab = restored
        self.assertFalse(lab.devices['Web'].config.get('http_access_log'))
        advance(lab)
        for ident in queued:
            self.assertEqual(lab.simulation['pdus'][ident]['result']['output']['status'], 200)
        entries = lab.devices['Web'].config['http_access_log']
        self.assertEqual(len(entries), 2)
        events_by_sequence = {event['seq']: event for event in lab.packet_events}
        observed_jobs = set()
        for entry in entries:
            response = events_by_sequence[entry['packet_sequence']]
            observed_jobs.add(response['pdu'])
            self.assertEqual(response['detail'], 'Response 200')
            self.assertEqual(response['headers']['ipv4']['source'], '198.51.100.2')
            self.assertEqual(response['headers']['ipv4']['destination'], '192.0.2.2')
            self.assertEqual(response['headers']['transport']['source_port'], 80)
        self.assertEqual(observed_jobs, set(queued))

    def test_published_file_is_read_live_from_the_server(self):
        from netsim.samples import load

        lab = NetworkLab()
        load(lab, 'skill-http-acl')

        def console(device, command):
            return action(lab, {'device': device, 'action': 'host_command',
                                'command': command})

        self.assertEqual(console('Web', 'cat lesson.html'), 'Packet Tracker runtime lesson')
        console('Web', 'write lesson.html "Updated server file"')
        self.assertEqual(console('Client', 'curl 198.51.100.2/lesson')['html'],
                         'Updated server file')
        console('Web', 'delete lesson.html')
        self.assertEqual(console('Client', 'curl 198.51.100.2/lesson')['status'], 404)
        self.assertEqual([entry['status'] for entry in console('Web', 'http-service log')['entries']],
                         [200, 404])


    def test_invalid_url_keeps_console_result_and_generates_no_traffic(self):
        lab = NetworkLab()
        lab.add_device('pc', 'Client')
        result = action(lab, {'device': 'Client', 'action': 'host_command',
                              'command': "curl 'http://[broken/'"})
        self.assertEqual(result, {'ok': False, 'error': 'Invalid URL'})
        self.assertEqual(lab.packet_events, [])

    def test_queued_http_headers_use_dispatch_time_dns_answer(self):
        from netsim.samples import load
        from netsim.simulation import advance, apply

        lab = NetworkLab()
        load(lab, 'skill-http-acl')
        lab.set_dns_client('Client', '198.51.100.2')
        lab.dns_service('Web', True)
        apply(lab, {'action': 'mode', 'mode': 'simulation'})
        job = action(lab, {'device': 'Client', 'action': 'host_command',
                           'command': 'curl http://lesson.example/lesson'})['queued']
        lab.dns_record('Web', 'lesson.example', '198.51.100.2')
        advance(lab)
        event = next(e for e in lab.packet_events
                     if e['pdu'] == job and e['detail'] == 'Response 200')
        self.assertEqual(event['headers']['ipv4']['source'], '198.51.100.2')
        self.assertEqual(event['headers']['ipv4']['destination'], '192.0.2.2')
        self.assertEqual(event['headers']['transport']['source_port'], 80)

    def test_root_page_alias_can_replace_a_published_file(self):
        from netsim.samples import load

        lab = NetworkLab()
        load(lab, 'skill-http-acl')
        lab.publish_http_file('Web', '/', 'lesson.html')
        self.assertEqual(lab.http_request('Client', '198.51.100.2/index.html')['html'],
                         'Packet Tracker runtime lesson')
        lab.set_http_page('Web', '/index.html', 'Replacement homepage')
        self.assertEqual(lab.http_request('Client', '198.51.100.2/')['html'],
                         'Replacement homepage')
        action(lab, {'device': 'Web', 'action': 'http_page_delete', 'path': '/index.html'})
        self.assertEqual(lab.http_request('Client', '198.51.100.2/')['status'], 404)

    def test_access_log_retains_latest_64_requests_across_save(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from netsim.samples import load

        lab = NetworkLab()
        load(lab, 'skill-http-acl')
        for index in range(70):
            response = lab.http_request('Client', f'198.51.100.2/missing-{index}')
            self.assertEqual(response['status'], 404)
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / 'runtime.json')
            lab.save(path)
            restored = NetworkLab()
            restored.load(path)
        entries = restored.devices['Web'].config['http_access_log']
        self.assertEqual([entry['path'] for entry in entries],
                         [f'/missing-{index}' for index in range(6, 70)])
        self.assertTrue(all(entry['status'] == 404 for entry in entries))
        from netsim.device_config import validate_saved
        from netsim.model import LabError
        with self.assertRaisesRegex(LabError, 'invalid HTTP access log entry'):
            validate_saved({'http_access_log': [dict(entries[0], packet_sequence=True)]})

    def test_dns_console_records_only_queries_that_reach_the_enabled_resolver(self):
        from netsim.samples import load

        lab = NetworkLab()
        load(lab, 'skill-http-acl')
        lab.set_dns_client('Client', '198.51.100.2')
        lab.dns_record('Web', 'lesson.example', '198.51.100.2')

        def console(device, command):
            return action(lab, {'device': device, 'action': 'host_command',
                                'command': command})

        console('Web', 'dns-service start')
        self.assertEqual(console('Client', 'nslookup lesson.example'), '198.51.100.2')
        self.assertEqual(console('Client', 'nslookup lesson.example'), '198.51.100.2')
        self.assertFalse(console('Client', 'nslookup missing.example')['ok'])
        console('Web', 'dns-service stop')
        self.assertFalse(console('Client', 'nslookup lesson.example')['ok'])
        self.assertFalse(console('Web', 'dns-service status')['running'])
        entries = console('Web', 'dns-service log')['entries']
        self.assertEqual([(row['name'], row['outcome']) for row in entries],
                         [('lesson.example', 'answer'), ('lesson.example', 'cached'),
                          ('missing.example', 'nxdomain')])

    def test_dns_legacy_toggle_and_record_edits_share_console_state(self):
        from netsim.samples import load
        lab = NetworkLab()
        load(lab, 'skill-http-acl')
        lab.set_dns_client('Client', '198.51.100.2')
        def console(device, command):
            return action(lab, {'device':device,'action':'host_command','command':command})
        console('Web','dns-service start')
        lab.dns_record('Web','lesson.example','198.51.100.2')
        self.assertEqual(console('Client','nslookup lesson.example'),'198.51.100.2')
        lab.dns_service('Web',False)
        self.assertFalse(console('Web','dns-service status')['running'])
        self.assertFalse(console('Client','nslookup lesson.example')['ok'])
        lab.dns_service('Web',True)
        self.assertTrue(console('Web','dns-service status')['running'])
        lab.dns_record('Web','lesson.example','198.51.100.3')
        self.assertEqual(console('Client','nslookup lesson.example'),'198.51.100.3')
        lab.dns_delete('Web','lesson.example')
        self.assertFalse(console('Client','nslookup lesson.example')['ok'])
        console('Web','dns-service stop')
        self.assertFalse(lab.devices['Web'].dns_enabled)

    def test_queued_dns_log_survives_save_and_reopen(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from netsim.samples import load
        from netsim.simulation import advance,apply,step
        lab=NetworkLab()
        load(lab,'skill-http-acl')
        lab.set_dns_client('Client','198.51.100.2')
        lab.dns_service('Web',True)
        lab.dns_record('Web','lesson.example','198.51.100.2')
        apply(lab,{'action':'mode','mode':'simulation'})
        jobs=[action(lab,{'device':'Client','action':'host_command',
                         'command':'nslookup '+name})['queued']
              for name in ('lesson.example','missing.example')]
        self.assertFalse(lab.devices['Web'].config.get('dns_query_log'))
        self.assertIsNotNone(step(lab))
        self.assertTrue(lab.simulation['pending'])
        with TemporaryDirectory() as directory:
            path=str(Path(directory)/'dns.json')
            lab.save(path)
            restored=NetworkLab();restored.load(path);lab=restored
            self.assertFalse(lab.devices['Web'].config.get('dns_query_log'))
            advance(lab)
            lab.save(path)
            restored=NetworkLab();restored.load(path);lab=restored
        results=[lab.simulation['pdus'][job]['result'] for job in jobs]
        self.assertEqual(sum(result['ok'] for result in results),1)
        entries=lab.devices['Web'].config['dns_query_log']
        self.assertEqual({(entry['name'],entry['outcome']) for entry in entries},
                         {('lesson.example','answer'),('missing.example','nxdomain')})
        events={event['seq']:event for event in lab.packet_events}
        self.assertEqual({events[entry['packet_sequence']]['pdu'] for entry in entries},set(jobs))
        self.assertTrue(all(events[entry['packet_sequence']]['protocol']=='DNS' for entry in entries))
        for job in jobs:
            self.assertEqual(lab.simulation['pdus'][job]['protocol'],'DNS')
            for event in events.values():
                if event.get('pdu')!=job:continue
                header=event['headers']
                self.assertEqual(header['transport']['protocol'],'udp')
                self.assertEqual({header['transport']['source_port'],header['transport']['destination_port']},{53,1025})
                self.assertEqual({header['ipv4']['source'],header['ipv4']['destination']},{'192.0.2.2','198.51.100.2'})


class SessionRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.lab = NetworkLab()
        self.lab.add_device('pc', 'Client')
        self.lab.add_device('server', 'Server')
        self.lab.add_device('pc', 'Other')
        self.lab.connect('Client', 'eth0', 'Server', 'eth0')
        self.lab.set_ip('Client', 'eth0', '192.0.2.10/24')
        self.lab.set_ip('Server', 'eth0', '192.0.2.20/24')
        action(self.lab, {'device': 'Server', 'action': 'service', 'service': 'ssh'})
        action(self.lab, {'device': 'Server', 'action': 'local_user',
                          'username': 'student', 'password': 'training-password'})
        self.login = {'action': 'runtime_session_open', 'device': 'Client', 'server': 'Server',
                      'username': 'student', 'password': 'training-password', 'timeout': 5}

    def test_session_views_agree_with_authentication_and_service_state(self):
        rejected = action(self.lab, {**self.login, 'password': 'bad-password'})
        self.assertEqual(rejected['outcome'], 'credentials_rejected')
        self.assertEqual(runtime_view(self.lab, 'Server')['connections'], [])
        session = action(self.lab, self.login)['session']
        self.assertEqual(runtime_view(self.lab, 'Client')['connections'], [session])
        server = runtime_view(self.lab, 'Server')
        self.assertEqual(server['connections'], [session])
        self.assertIn(22, [row['port'] for row in server['listeners']])
        self.assertTrue(any(row['service'] == 'ssh' and row['running'] for row in server['processes']))
        self.assertNotIn(self.login['password'], repr(server))
        console = action(self.lab, {'device': 'Server', 'action': 'host_command', 'command': 'runtime'})
        self.assertEqual(console, server)
        captured = next(row for row in self.lab.packet_events if row['seq'] == session['authentication_packet'])
        self.assertEqual(captured['headers']['transport']['source_port'], 22)
        self.assertEqual(captured['headers']['transport']['destination_port'], session['source_port'])

        probe = {'action': 'runtime_session_probe', 'server': 'Server', 'session_id': session['id']}
        with self.assertRaises(LabError):
            action(self.lab, {**probe, 'device': 'Other'})
        advance(self.lab, 3)
        updated = action(self.lab, {**probe, 'device': 'Client'})['session']
        self.assertGreater(updated['expires_at'], session['expires_at'])
        self.assertEqual(updated['source_port'], session['source_port'])
        action(self.lab, {'device': 'Server', 'action': 'runtime_package', 'package': 'ssh', 'operation': 'stop'})
        server = runtime_view(self.lab, 'Server')
        self.assertFalse(server['connections'])
        self.assertNotIn(22, [row['port'] for row in server['listeners']])
        self.assertEqual(server['events'][-1]['reason'], 'service_stopped')
        blocked = action(self.lab, self.login)
        self.assertEqual(blocked['reason']['code'], 'modeled_service_disabled')
        self.assertIsNone(blocked['authentication_packet'])

    def test_pending_session_and_keepalive_survive_reload_and_expire(self):
        simulation_action(self.lab, {'action': 'mode', 'mode': 'simulation'})
        before = self.lab.to_dict()
        for bad in ({'protocol': []}, {'timeout': 1}, {'password': ''}, {'unexpected': 1}):
            with self.subTest(bad=bad), self.assertRaises(LabError):
                action(self.lab, {**self.login, **bad})
            self.assertEqual(self.lab.to_dict(), before)
        queued = action(self.lab, self.login)['queued']
        step(self.lab)
        self.assertTrue(self.lab.simulation['pending'])
        self.assertEqual(runtime_view(self.lab, 'Server')['connections'], [])
        self.lab = read_lab(self.lab.to_dict())
        self.assertTrue(self.lab.simulation['pending'])
        advance(self.lab, 1)
        session = self.lab.simulation['pdus'][queued]['result']['output']['session']
        self.assertEqual(runtime_view(self.lab, 'Server')['connections'], [session])
        probe = action(self.lab, {'action': 'runtime_session_probe', 'device': 'Client',
                                  'server': 'Server', 'session_id': session['id']})['queued']
        advance(self.lab, 1)
        self.assertTrue(self.lab.simulation['pdus'][probe]['result']['ok'])
        self.lab = read_lab(self.lab.to_dict())
        advance(self.lab, 6)
        evidence = runtime_view(self.lab, 'Server')
        self.assertEqual(evidence['connections'], [])
        self.assertEqual(evidence['events'][-1]['reason'], 'idle_timeout')
        self.assertEqual(evidence['events'][-1]['session_id'], session['id'])

    def test_runtime_capacity_and_power_state(self):
        from netsim.runtime import open_session

        for _ in range(SESSION_LIMIT):
            self.assertTrue(open_session(self.lab, self.login)['ok'])
        before = self.lab.packet_counter
        with self.assertRaisesRegex(LabError, 'session limit'):
            open_session(self.lab, self.login)
        self.assertEqual(self.lab.packet_counter, before)
        connections = runtime_view(self.lab, 'Server')['connections']
        self.assertEqual(len({row['source_port'] for row in connections}), SESSION_LIMIT)
        self.lab = read_lab(self.lab.to_dict())
        self.lab.set_power('Client', False)
        evidence = runtime_view(self.lab, 'Server')
        self.assertEqual(evidence['connections'], [])
        self.assertEqual({row['reason'] for row in evidence['events'][-SESSION_LIMIT:]}, {'endpoint_power_off'})
        for index in range(EVENT_LIMIT * 2):
            action(self.lab, {'device': 'Server', 'action': 'service', 'service': 'ssh',
                              'enabled': bool(index % 2)})
        evidence = runtime_view(read_lab(self.lab.to_dict()), 'Server')
        self.assertEqual(len(evidence['events']), EVENT_LIMIT)
        self.assertGreater(evidence['events'][0]['id'], 1)
