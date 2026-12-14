import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from netsim.investigation import PATH, Investigation, Sessions, validate_challenge
from netsim.investigation_archive import ReportArchive, report_path
from netsim.investigation_events import FORMAT
from netsim.investigation_package import reference_package, validate
from netsim.model import LabError
from tools.packet_tracker_mcp import Simulator

import test_physical_special_notes_http as isolated


class InvestigationTests(unittest.TestCase):
    def test_custom_package_uses_the_configured_probe_and_change(self):
        challenge = reference_package()
        challenge['title'] = 'Alternate approved workstation interruption'
        change = challenge['changes'][0]['change']
        change.update(source='10.77.30.100', sequence=20)
        challenge['reference_repair'] = [{**change, 'action': 'permit'}]
        challenge['rubric'].update(affected='jump-it', control='jump-soc')
        challenge['start_at'] = 54
        for job in challenge['jobs']:
            if job['id'] == 'jump-it':
                job['alert_after'] = 2
        before = deepcopy(challenge)
        result = validate_challenge(challenge)
        self.assertTrue(result['initial_alert_observed'])
        self.assertTrue(result['diagnostic_contrast_observed'])
        self.assertTrue(result['reference_repair_passed'])
        self.assertEqual(result['reference_attempt']['assessment']['score'], 100)
        self.assertEqual(challenge, before)
        challenge['changes'] = []
        self.assertFalse(validate_challenge(challenge)['initial_alert_observed'])

    def test_custom_session_jobs_keep_their_own_authenticated_connection(self):
        challenge = reference_package('session')
        affected = next(job for job in challenge['jobs'] if job['id'] == 'jump-soc')
        challenge['jobs'].append({**affected, 'id': 'separate-client-check', 'label': 'Client with stale credentials',
                                  'password': 'stale-test-credential', 'manual': False, 'offset': 14})
        stale = challenge['jobs'][-1]
        stale.pop('alert_after')
        stale.pop('interval')
        lab, manifest = validate(challenge)
        run = Investigation(lab, manifest)
        rows = run.view('soc')['observations']
        accepted = [row for row in rows if row['job'] == 'jump-soc' and row['ok']]
        self.assertEqual([row['outcome'] for row in accepted], ['established', 'keepalive', 'keepalive'])
        self.assertEqual(len({row['session_id'] for row in accepted}), 1)
        rejected = next(row for row in rows if row['job'] == 'separate-client-check')
        self.assertEqual(rejected['outcome'], 'credentials_rejected')
        self.assertIsNotNone(rejected['authentication_packet'])
        self.assertNotIn('stale-test-credential', repr(rows))
        result = validate_challenge(challenge)
        self.assertTrue(result['initial_alert_observed'])
        self.assertTrue(result['diagnostic_contrast_observed'])
        self.assertTrue(result['reference_repair_passed'])
        challenge['reference_repair'][0].update(device='AUTH-01', service='radius')
        with self.assertRaisesRegex(LabError, 'participant-editable'):
            validate(challenge)

    def test_author_route_variant_is_validated_against_paths_and_listeners(self):
        challenge = reference_package('routing')
        challenge['title'] = 'Alternate firewall uplink exercise'
        challenge['editable_routes'][0]['network'] = '198.51.100.10/24'
        challenge['reference_repair'][0]['next_hop'] = '10.77.254.18'
        challenge['rubric']['intents'][0]['id'] = 'approved-partner-path'
        before = deepcopy(challenge)
        accepted = validate_challenge(challenge)
        self.assertTrue(accepted['initial_alert_observed'])
        self.assertTrue(accepted['diagnostic_contrast_observed'])
        self.assertTrue(accepted['reference_repair_passed'])
        self.assertEqual(challenge, before)
        challenge['reference_repair'][0]['next_hop'] = '10.77.254.19'
        rejected = validate_challenge(challenge)
        self.assertFalse(rejected['reference_repair_passed'])
        for sample in rejected['reference_intent_checks']:
            result = next(row for row in sample['intents'] if row['assertion']['id'] == 'approved-partner-path')
            self.assertTrue(result['evidence']['reachable'])
            self.assertFalse(result['met'])
        wrong_listener = next(row for row in challenge['rubric']['intents'] if row['kind'] == 'listener')
        wrong_listener['service'] = 'ssh'
        actual = validate_challenge(challenge)['reference_intent_checks'][0]['intents'][-1]
        self.assertFalse(actual['evidence']['listening'])
        self.assertFalse(actual['met'])

    def test_scheduled_route_change_invalidates_old_undo(self):
        challenge = reference_package('routing')
        repair = challenge['reference_repair'][0]
        challenge['changes'].append({'offset': 59, 'change': {**repair, 'next_hop': '10.77.254.19'}})
        manager = Sessions()
        invitation = manager.start(challenge)
        ident, token = invitation['run_id'], invitation['tokens']['networking']
        changed = manager.action({'run_id': ident, 'revision': 0, 'action': 'set_static_route', 'change': repair}, token)
        current = manager.action({'run_id': ident, 'revision': changed['revision'], 'action': 'advance', 'seconds': 15}, token)
        with self.assertRaisesRegex(LabError, 'static route changed again'):
            manager.action({'run_id': ident, 'revision': current['revision'], 'action': 'undo_route_change'}, token)
        self.assertEqual(manager.view(ident, token), current)

    def test_scheduled_interface_change_invalidates_old_undo(self):
        challenge = reference_package('interface')
        change = challenge['reference_repair'][0]
        challenge['changes'].append({'offset': 59, 'change': {**change, 'up': False}})
        manager = Sessions()
        start = manager.start(challenge)
        ident, token = start['run_id'], start['tokens']['networking']
        edited = manager.action({'run_id': ident, 'revision': 0, 'action': 'set_interface_state', 'change': change}, token)
        current = manager.action({'run_id': ident, 'revision': edited['revision'], 'action': 'advance', 'seconds': 15}, token)
        with self.assertRaisesRegex(LabError, 'interface changed again'):
            manager.action({'run_id': ident, 'revision': current['revision'], 'action': 'undo_interface_change'}, token)
        self.assertEqual(manager.view(ident, token), current)

    def test_reference_rehearsal_catches_no_op_repair_and_missing_initial_evidence(self):
        challenge = reference_package('routing')
        challenge['changes'] = []
        invalid = validate_challenge(challenge)
        self.assertFalse(invalid['reference_repair_passed'])
        self.assertEqual(invalid['reference_attempt']['status'], 'failed')
        self.assertIn('already has', invalid['reference_attempt']['reason'])
        challenge['reference_repair'][0]['next_hop'] = '10.77.254.18'
        restored = validate_challenge(challenge)
        self.assertTrue(restored['reference_repair_passed'])
        self.assertFalse(restored['diagnostic_contrast_observed'])
        self.assertEqual(restored['reference_attempt']['status'], 'unverified')

    def test_rehearsal_observes_real_carrier_loss_during_recovery(self):
        challenge = reference_package('routing')
        challenge['rubric']['intents'].append({
            'id': 'redundant-uplink', 'kind': 'interface', 'label': 'Redundant firewall uplink',
            'device': 'EDGE-FW', 'interface': 'g0/3', 'admin_up': True, 'operational_up': True,
        })
        challenge['changes'].append({'offset': 60, 'change': {
            'kind': 'interface_state', 'device': 'DIST-SW', 'interface': 'fa0/9', 'up': False,
        }})
        result = validate_challenge(challenge)
        first, second = [sample['intents'][-1] for sample in result['reference_intent_checks']]
        self.assertTrue(first['met'])
        self.assertFalse(second['met'])
        self.assertTrue(second['evidence']['admin_up'])
        self.assertFalse(second['evidence']['operational_up'])
        self.assertFalse(result['reference_repair_passed'])
        self.assertEqual(result['reference_attempt']['status'], 'failed')

    def test_rejects_invalid_guidance_before_start(self):
        challenge = reference_package()
        hint = {'id': 'path', 'role': 'soc', 'title': 'Compare observations', 'text': 'Open the retained capture.'}
        for edits in ({'difficulty': 'unknown'}, {'objectives': ['']}, {'hints': [hint, hint]},
                      {'hints': [{**hint, 'after': True}]}, {'hints': [{**hint, 'cost': -1}]},
                      {'hints': [{**hint, 'role': 'owner'}]}, {'hints': [{**hint, 'text': 'Invalid\x00text'}]}):
            with self.subTest(edits=edits), self.assertRaises(LabError):
                validate({**challenge, **edits})

    def test_archive_failure_keeps_the_completed_assessment_available(self):
        with tempfile.TemporaryDirectory() as unwritable_archive:
            sessions = Sessions(Path(unwritable_archive))
            run = sessions.start(profile='session')
            ident, tokens = run['run_id'], run['tokens']
            soc = sessions.view(ident, tokens['soc'])
            endpoint = sessions.device_runtime(ident, tokens['soc'], 'OPS-JUMP')
            closed = next(row for row in endpoint['events'] if row['kind'] == 'session_closed')
            good = next(row for row in soc['observations'] if row.get('session_id') == closed['session_id'])
            failure = next(row for row in soc['observations'] if row['job'] == good['job'] and not row['ok'])
            control = next(row for row in soc['observations'] if row['job'] == 'jump-path' and row['time'] >= failure['time'])

            def act(state, role, action, **values):
                return sessions.action({'run_id': ident, 'revision': state['revision'], 'action': action, **values}, tokens[role])

            soc = act(soc, 'soc', 'acknowledge', alert_id=soc['alerts'][0]['id'])
            net = act(soc, 'networking', 'set_service_state',
                      change={'kind': 'service_state', 'device': 'OPS-JUMP', 'service': 'ssh', 'enabled': True})
            soc = act(net, 'soc', 'verify')
            soc = act(soc, 'soc', 'submit', device='OPS-JUMP', service='ssh', endpoint_event=closed['id'],
                      baseline=good['id'], failure=failure['id'], control=control['id'], summary='The session stopped.')
            self.assertEqual(soc['assessment']['score'], 100)
            self.assertFalse(soc['report_storage']['retained'])
            self.assertIn('could not retain', soc['report_storage']['error'])
            self.assertEqual(sessions.view(ident, tokens['soc'])['assessment'], soc['assessment'])

class InvestigationHTTPTests(unittest.TestCase):
    setUpClass = classmethod(isolated.PhysicalSpecialNotesHTTPTests.setUpClass.__func__)
    tearDownClass = classmethod(isolated.PhysicalSpecialNotesHTTPTests.tearDownClass.__func__)
    setUp = isolated.PhysicalSpecialNotesHTTPTests.setUp

    def request(self, path, body=None, token=None, **extras):
        headers = {'Content-Type': 'application/json', **extras}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        request = Request(f'http://127.0.0.1:{self.port}' + path,
                          data=json.dumps(body).encode() if body is not None else None, headers=headers)
        try:
            with urlopen(request, timeout=15) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_telemetry_pages_are_scoped_and_keep_a_fixed_upper_bound(self):
        _, run = self.request(PATH + '/action', {'action': 'start', 'profile': 'routing'})
        tokens = run['tokens']
        path = f"{PATH}/events?run_id={run['run_id']}"
        for role, token in (('anonymous', None), ('unrecognized', 'invalid'),
                            ('networking', tokens['networking']), ('owner', tokens['owner'])):
            with self.subTest(role=role):
                self.assertEqual(self.request(path, token=token)[0], 403)
        for query in ('&limit=0', '&limit=129', '&after=999999', '&through=999999', '&after=0&after=1'):
            with self.subTest(query=query):
                self.assertEqual(self.request(path + query, token=tokens['soc'])[0], 400)
        self.assertEqual(self.request(path, token=tokens['soc'], Host='example.test')[0], 403)
        status, first = self.request(path + '&limit=1', token=tokens['soc'])
        self.assertEqual(status, 200)
        self.assertEqual(first['format'], FORMAT)
        cursor = first['cursor']
        self.assertTrue(cursor['has_more'])
        status, updated = self.request(PATH + '/action', {
            'action': 'advance', 'run_id': run['run_id'], 'revision': first['revision'], 'seconds': 60,
        }, token=tokens['soc'])
        self.assertEqual(status, 200, updated)
        status, second = self.request(path + f"&after={cursor['next_after']}&through={cursor['through']}",
                                      token=tokens['soc'])
        self.assertEqual(status, 200)
        self.assertGreater(second['revision'], first['revision'])
        self.assertGreater(second['counters']['operations'], cursor['through'])
        self.assertEqual([event['id'] for event in second['events']],
                         list(range(cursor['next_after'] + 1, cursor['through'] + 1)))
        self.assertEqual(second['cursor']['through'], cursor['through'])
        self.assertFalse(second['cursor']['has_more'])

    def test_interface_outage_evidence_scope_and_recovery(self):
        self.request('/api/command', {'command': 'add pc Existing'})
        saved_bytes = self.app.STATE.read_bytes()
        client = Simulator(self.port, writable=True, investigations=True)
        package = client.investigation_action({'action': 'example', 'profile': 'interface'})['challenge']
        package['changes'][0]['offset'] = 31
        exported = client.investigation_action({'action': 'export', 'challenge': package})['challenge']
        report = client.investigation_action({'action': 'validate', 'challenge': exported})
        self.assertEqual(report['reference_attempt']['assessment']['score'], 100)
        start = client.investigation_action({'action': 'start', 'challenge': exported})
        ident, tokens = start['run_id'], start['tokens']

        def view(role, **options):
            result = client.investigation_view(ident, tokens[role], **options)
            self.assertTrue(result['ok'], result)
            return result

        def act(role, action, *, status=200, revision=None, **fields):
            if revision is None:
                revision = view(role)['revision']
            result = client.investigation_action({
                'action': action, 'run_id': ident, 'revision': revision, **fields,
            }, tokens[role])
            self.assertEqual(result.get('status', 200), status, result)
            return result

        initial = view('soc')
        networking = view('networking')
        self.assertNotIn('interface_controls', initial)
        self.assertEqual(initial['interface_events'], [{
            'time': 31.0, 'device': 'FIN-SVC-SW', 'interface': 'fa0/1', 'admin_up': False, 'operational_up': False,
        }])
        self.assertFalse(networking['interface_controls'][0]['operational_up'])
        self.assertTrue(networking['interface_controls'][1]['operational_up'])
        baseline = next(row for row in initial['observations'] if row['job'] == 'finance-path' and row['ok'])
        failure = next(row for row in initial['observations'] if row['job'] == 'finance-path' and not row['ok'])
        control = next(row for row in initial['observations'] if row['job'] == 'partner' and row['time'] >= failure['time'])
        capture = view('soc', observation=failure['id'])
        link = capture['packets'][-1]['headers']['diagnostic']['attachment']
        self.assertEqual(link, failure['reason']['attachment'])
        self.assertEqual(link['reason'], 'interface shutdown')
        self.assertNotIn('FIN-APP', failure['paths']['forward'])
        self.assertIn(failure['id'], {row['id'] for row in view('soc', query='FIN-SVC-SW fa0/1')['observations']})
        projected = client.investigation_events(ident, tokens['soc'], after=failure['id'] - 1, limit=1)['events'][0]
        self.assertEqual(projected['reason']['attachment'], link)

        repair = package['reference_repair'][0]
        act('soc', 'set_interface_state', status=403, change=repair)
        act('networking', 'set_interface_state', status=403, change={**repair, 'interface': 'fa0/3'})
        preview = act('networking', 'preview_interface_state', change=repair)
        check = next(row for row in preview['preview'] if row['label'] == 'Finance application path')
        self.assertFalse(check['current']['met'])
        self.assertTrue(check['proposed']['met'])
        self.assertEqual(view('soc'), initial)
        act('soc', 'acknowledge', alert_id=initial['alerts'][0]['id'])
        act('networking', 'set_interface_state', status=409, revision=networking['revision'], change=repair)
        applied = act('networking', 'set_interface_state', change=repair)
        self.assertTrue(applied['interface_controls'][0]['operational_up'])
        undone = act('networking', 'undo_interface_change')
        self.assertFalse(undone['interface_controls'][0]['admin_up'])
        act('networking', 'set_interface_state', change=repair)
        checked = act('soc', 'verify')['verification']
        self.assertTrue(checked['passed'])
        for sample in checked['samples']:
            denied = [row for row in sample['checks'] if row['expected'] == 'policy_denied']
            self.assertTrue(denied and all(row['observation']['reason']['code'].startswith('acl_') for row in denied))
        report = act('soc', 'submit', device='FIN-SVC-SW', interface='fa0/1', baseline=baseline['id'],
                     failure=failure['id'], control=control['id'], summary='Restored the Finance application access link.')
        self.assertEqual(report['assessment']['score'], 100)
        self.assertEqual(report['assessment']['capture']['packets'][-1]['headers']['diagnostic']['attachment'], link)
        act('owner', 'close')
        self.assertEqual(self.app.STATE.read_bytes(), saved_bytes)

    def test_participant_investigation_uses_actual_evidence_and_preserves_active_autosave(self):
        self.request('/api/command', {'command': 'add pc Existing'})
        saved = self.app.STATE.read_bytes()
        before = self.app.LAB.to_dict()
        status, example = self.request(PATH + '/action', {'action': 'example'})
        self.assertEqual(status, 200)
        status, run = self.request(PATH + '/action', {'action': 'start', 'challenge': example['challenge']})
        self.assertEqual(status, 201, run)
        query = PATH + '?run_id=' + run['run_id']
        self.assertEqual(self.request(query)[0], 403)
        self.assertEqual(self.request(query, token=run['tokens']['soc'], Host='example.test')[0], 403)

        def view(role, observation=None):
            suffix = '&observation=' + str(observation) if observation is not None else ''
            code, data = self.request(query + suffix, token=run['tokens'][role])
            self.assertEqual(code, 200, data)
            return data

        def mutate(role, current, action, status=200, **fields):
            payload = {'run_id': run['run_id'], 'revision': current['revision'], 'action': action, **fields}
            code, data = self.request(PATH + '/action', payload, run['tokens'][role])
            self.assertEqual(code, status, data)
            return data

        soc, net = view('soc'), view('networking')
        self.assertEqual((soc['workstation'], net['workstation']), ('SOC-01', 'NET-01'))
        self.assertEqual((len(soc['devices']), len(soc['links'])), (46, 46))
        self.assertNotIn('policy', soc)
        self.assertNotIn('syslog', net)
        for hidden_value in ('reference_repair', 'modeled-stale-account-secret', 'enterprise-example-secret', 'rubric'):
            self.assertNotIn(hidden_value, repr(soc) + repr(net))
        self.assertEqual(len(soc['alerts']), 1)
        monitor = soc['alerts'][0]['monitor']
        evidence = soc['observations']
        failure = next(row for row in evidence if row['job'] == monitor and not row['ok'])
        good = next(row for row in reversed(evidence) if row['job'] == monitor and row['ok'])
        control = next(row for row in evidence if row['target'] == failure['target'] and row['source'] == 'IT-01'
                       and row['time'] >= failure['time'] and row['outcome'] == 'accepted')
        denial = failure['reason']
        capture = view('soc', failure['id'])
        self.assertTrue(any(not packet['ok'] for packet in capture['packets']))
        self.assertEqual(capture['packets'][-1]['headers']['transport']['destination_port'], 22)
        self.assertIsNone(failure['authentication_packet'])
        self.assertTrue(any(row.get('evidence', {}).get('outcome') == 'credentials_rejected' for row in soc['syslog']))
        self.assertTrue(any(row.get('evidence', {}).get('packet_sequence') == control['identity_packet'] for row in soc['syslog']))
        self.assertTrue(any(row['kind'] == 'http' and row['entry']['status'] == 200 for row in soc['service_logs']))
        metrics = Request(f'http://127.0.0.1:{self.port}{PATH}/metrics?run_id={run["run_id"]}',
                          headers={'Authorization': 'Bearer ' + run['tokens']['soc']})
        with urlopen(metrics, timeout=5) as response:
            self.assertIn('version=0.0.4', response.headers['Content-Type'])
            self.assertIn(b'packet_tracker_sim_monitor_up{probe="jump-soc"} 0\n', response.read())
        search = f'{PATH}/observations?run_id={run["run_id"]}&query=acl_out_denied&before={soc["alerts"][0]["observation"]}'
        code, matches = self.request(search, token=run['tokens']['soc'])
        self.assertEqual(code, 200)
        self.assertIn(failure['id'], [row['id'] for row in matches['observations']])
        acl = next(item for item in net['policy'] if item['device'] == denial['device']
                   and any(binding['interface'] == denial['interface'] for binding in item['bindings']))
        rule = next(rule for rule in acl['rules'] if rule['src'] == '10.77.20.100/32')
        repair = {'kind': 'acl_rule', 'device': acl['device'], 'acl': acl['acl'], 'sequence': rule['sequence'],
                  'action': 'permit', 'protocol': rule['protocol'], 'source': rule['src'],
                  'destination': rule['dst'], 'destination_port': rule['destination_port']}
        mutate('soc', soc, 'set_acl_rule', status=403, change=repair)
        mutate('networking', net, 'probe', status=403, job=monitor)
        self.assertEqual(view('soc')['revision'], soc['revision'])
        soc = mutate('soc', soc, 'acknowledge', alert_id=soc['alerts'][0]['id'])
        mutate('networking', net, 'set_acl_rule', status=409, change=repair)
        current_net = view('networking')
        preview = mutate('networking', current_net, 'preview_acl_rule', change=repair)
        self.assertTrue(any(not row['current']['ok'] and row['proposed']['ok'] for row in preview['preview']))
        self.assertEqual(view('networking'), current_net)

        # A permissive workaround restores the affected login but breaks the protected boundary.
        net = mutate('networking', view('networking'), 'set_acl_rule', change={**repair, 'source': 'any'})
        net = mutate('networking', net, 'verify')
        self.assertFalse(net['verification']['passed'])
        self.assertTrue(any(not check['met'] and check['expected'] == 'policy_denied'
                            for check in net['verification']['samples'][0]['checks']))
        net = mutate('networking', net, 'undo_acl_change')
        self.assertIsNone(net['verification'])
        self.assertFalse(net['can_undo_acl_change'])
        net = mutate('networking', net, 'set_acl_rule', change=repair)
        soc = mutate('soc', view('soc'), 'verify')
        self.assertTrue(soc['verification']['passed'])
        samples = soc['verification']['samples']
        self.assertEqual(samples[1]['time'] - samples[0]['time'], 15)
        self.assertEqual(soc['alerts'][0]['status'], 'recovered')
        result = mutate('soc', soc, 'submit', device=denial['device'], interface=denial['interface'],
                        baseline=good['id'], failure=failure['id'], control=control['id'],
                        summary='Correlated transport, authentication and application evidence and checked recovery.')
        self.assertEqual(result['assessment']['score'], 100)
        self.assertEqual(result['assessment']['capture']['observation']['id'], failure['id'])
        self.assertEqual(self.app.STATE.read_bytes(), saved)
        self.assertEqual(self.app.LAB.to_dict(), before)
        self.assertEqual(mutate('owner', result, 'close')['closed'], run['run_id'])
        self.assertEqual(self.request(query, token=run['tokens']['soc'])[0], 403)

    def test_mcp_adapter_opt_in_and_structured_role_failure(self):
        self.assertRaises(ValueError, Simulator(self.port).investigation_schema)
        read = Simulator(self.port, investigations=True)
        owner = Simulator(self.port, writable=True, investigations=True)
        self.assertEqual(read.investigation_schema()['format'], 'packet-tracker.investigation')
        self.assertRaises(ValueError, read.investigation_action, {'action': 'start'})
        run = owner.investigation_action({'action': 'start'})
        soc = read.investigation_view(run['run_id'], run['tokens']['soc'])
        close = {'action': 'close', 'run_id': run['run_id'], 'revision': soc['revision']}
        denied = owner.investigation_action(close, run['tokens']['soc'])
        self.assertEqual(denied['status'], 403)
        self.assertTrue(owner.investigation_action(close, run['tokens']['owner'])['ok'])

    def test_session_investigation_correlates_runtime_and_scores_scoped_recovery(self):
        self.request('/api/command', {'command': 'add pc Existing'})
        saved = self.app.STATE.read_bytes()
        status, example = self.request(PATH + '/action', {'action': 'example', 'profile': 'session'})
        self.assertEqual(status, 200, example)
        status, invalid = self.request(PATH + '/action', {'action': 'start', 'profile': 'session',
                                                          'challenge': example['challenge']})
        self.assertEqual(status, 400, invalid)
        reader = Simulator(self.port, investigations=True)
        writer = Simulator(self.port, writable=True, investigations=True)
        run = writer.investigation_action({'action': 'start', 'profile': 'session'})
        ident, tokens = run['run_id'], run['tokens']
        path = f'{PATH}/runtime?run_id={ident}&device=OPS-JUMP'
        self.assertEqual(self.request(path)[0], 403)
        self.assertEqual(self.request(path, token=tokens['owner'])[0], 403)
        self.assertEqual(self.request(path + '&device=SOC-01', token=tokens['soc'])[0], 400)
        self.assertEqual(self.request('/api/device-runtime?device=OPS-JUMP')[0], 400)

        def view(role, **options):
            result = reader.investigation_view(ident, tokens[role], **options)
            self.assertTrue(result['ok'], result)
            return result

        def mutate(role, name, expected=200, revision=None, **values):
            revision = view(role)['revision'] if revision is None else revision
            payload = {'run_id': ident, 'action': name, 'revision': revision, **values}
            result = writer.investigation_action(payload, tokens[role])
            self.assertEqual(result.get('status', 200), expected, result)
            return result

        soc, net = view('soc'), view('networking')
        self.assertNotIn('service_controls', soc)
        self.assertEqual(len(net['service_controls']), 4)
        self.assertIn({'device': 'OPS-JUMP', 'service': 'ssh', 'enabled': False, 'listening': False},
                      net['service_controls'])
        endpoint = view('soc', device='OPS-JUMP')
        self.assertEqual(view('networking', device='OPS-JUMP'), endpoint)
        self.assertNotIn('accounts', endpoint)
        self.assertNotIn('modeled-health-account', repr(endpoint) + repr(soc) + repr(net))
        self.assertEqual(endpoint['connections'], [])
        self.assertNotIn(22, [row['port'] for row in endpoint['listeners']])
        self.assertFalse(any(proc['service'] == 'ssh' and proc['running'] for proc in endpoint['processes']))
        closed = next(row for row in endpoint['events'] if row['kind'] == 'session_closed')
        self.assertEqual(closed['reason'], 'service_stopped')
        observations = soc['observations']
        good = next(row for row in observations if row.get('session_id') == closed['session_id'])
        self.assertEqual(good['authentication_packet'], closed['authentication_packet'])
        baseline = view('soc', observation=good['id'])
        self.assertTrue(any(row['seq'] == closed['authentication_packet'] for row in baseline['packets']))
        failure = next(row for row in observations if row['job'] == good['job'] and not row['ok'])
        self.assertEqual((failure['reason']['code'], failure['reason']['stage']), ('modeled_service_disabled', 'service'))
        self.assertIsNone(failure['authentication_packet'])
        capture = view('soc', observation=failure['id'])
        self.assertEqual(capture['packets'][-1]['headers']['diagnostic']['service'], 'ssh')
        control = next(row for row in observations if row['kind'] == 'transport' and row['ok']
                       and row['source'] == good['source'] and row['time'] >= failure['time'])
        self.assertEqual(view('soc', observation=control['id'])['packets'][0]['headers']['transport']['destination_port'], 22)
        with self.assertRaises(ValueError):
            reader.investigation_view(ident, tokens['soc'], device='OPS-JUMP', query='ssh')

        repair = {'kind': 'service_state', 'device': 'OPS-JUMP', 'service': 'ssh', 'enabled': True}
        mutate('soc', 'set_service_state', 403, change=repair)
        mutate('networking', 'set_service_state', 403, change={**repair, 'device': 'AUTH-01', 'service': 'radius'})
        mutate('networking', 'set_service_state', 409, revision=net['revision'] + 1, change=repair)
        preview = mutate('networking', 'preview_service_state', change=repair)
        self.assertTrue(any(not row['current']['ok'] and row['proposed']['ok'] for row in preview['preview']))
        self.assertEqual(view('networking'), net)
        self.assertEqual(view('soc', device='OPS-JUMP'), endpoint)

        mutate('soc', 'acknowledge', alert_id=soc['alerts'][0]['id'])
        mutate('networking', 'set_service_state', change=repair)
        mutate('soc', 'probe', job=good['job'])
        live = view('soc', device='OPS-JUMP')['connections'][0]
        self.assertNotEqual(live['id'], closed['session_id'])
        self.assertIn(live, view('soc', device=good['source'])['connections'])
        mutate('networking', 'undo_service_change')
        self.assertEqual(view('soc', device='OPS-JUMP')['connections'], [])
        mutate('networking', 'set_service_state', change=repair)
        mutate('networking', 'set_service_state', change={**repair, 'service': 'snmp', 'enabled': False})
        failed_recovery = mutate('soc', 'verify')['verification']
        self.assertFalse(failed_recovery['passed'])
        self.assertTrue(any(check['label'] == 'Jump host SNMP health' and not check['met']
                            for check in failed_recovery['samples'][0]['checks']))
        mutate('networking', 'undo_service_change')
        verification = mutate('soc', 'verify')['verification']
        self.assertTrue(verification['passed'])
        for sample in verification['samples']:
            self.assertEqual(sum(check['expected'] == 'policy_denied' for check in sample['checks']), 3)
        finding = {'device': 'OPS-JUMP', 'service': 'ssh', 'baseline': good['id'], 'failure': failure['id'],
                   'control': control['id'], 'summary': 'The listener stopped while transport remained permitted.'}
        mutate('soc', 'submit', 400, endpoint_event=1000, **finding)
        report = mutate('soc', 'submit', endpoint_event=closed['id'], **finding)['assessment']
        self.assertEqual(report['score'], 100)
        self.assertEqual(report['endpoint_evidence']['event'], closed)
        self.assertEqual(self.app.STATE.read_bytes(), saved)
        mutate('owner', 'close')
        retained = reader.investigation_report(ident, tokens['soc'])
        self.assertEqual(retained['archive']['report'], report)
        self.assertEqual(reader.investigation_report(ident, tokens['owner']), retained)
        self.assertEqual(reader.investigation_report(ident, tokens['networking'])['status'], 403)
        self.assertEqual(self.request(f'{PATH}/report?run_id={ident}')[0], 403)
        self.assertEqual(self.request(f'{PATH}?run_id={ident}', token=tokens['soc'])[0], 403)
        self.assertEqual(ReportArchive(report_path(self.app.STATE)).read(ident, tokens['soc']), retained)

    def test_routing_investigation_requires_intent_and_accepts_alternate_repair(self):
        self.request('/api/command', {'command': 'add pc Existing'})
        saved = self.app.STATE.read_bytes()
        creator = Simulator(self.port, writable=True, investigations=True)
        self.assertIn('preview_static_route', creator.investigation_schema()['participant_actions']['networking'])
        challenge = creator.investigation_action({'action': 'example', 'profile': 'routing'})['challenge']
        challenge.update(difficulty='advanced', objectives=['Verify the approved portal recovery.'], hints=[
            {'id': 'review-path', 'role': 'soc', 'title': 'Compare routed evidence',
             'text': 'Compare a failed and healthy forward path.\nOpen the captures by ID.', 'after': 15, 'cost': 5},
            {'id': 'review-carrier', 'role': 'networking', 'title': 'Inspect interfaces',
             'text': 'Check administrative state and line protocol.'},
        ])
        challenge['rubric']['weights'] = {'finding': 25}
        challenge['rubric']['intents'].append({
            'id': 'uplink', 'kind': 'interface', 'label': 'Alternate firewall uplink available',
            'device': 'EDGE-FW', 'interface': 'g0/3', 'operational_up': True,
        })
        packaged = creator.investigation_action({'action': 'export', 'challenge': challenge})['challenge']
        self.assertEqual(packaged['objectives'], challenge['objectives'])
        self.assertEqual(packaged['hints'][1]['after'], 0)
        self.assertEqual(packaged['rubric']['weights']['finding'], 25)
        rehearsal = creator.investigation_action({'action': 'validate', 'challenge': packaged})['reference_attempt']
        self.assertEqual(rehearsal['status'], 'passed')
        self.assertEqual(rehearsal['assessment']['score'], 110)
        run = creator.investigation_action({'action': 'start', 'challenge': packaged})
        ident, tokens = run['run_id'], run['tokens']

        def view(role, **options):
            result = creator.investigation_view(ident, tokens[role], **options)
            self.assertTrue(result['ok'], result)
            return result

        def act(role, action, expected=200, revision=None, **values):
            revision = view(role)['revision'] if revision is None else revision
            result = creator.investigation_action({'run_id': ident, 'revision': revision, 'action': action, **values}, tokens[role])
            self.assertEqual(result.get('status', 200), expected, result)
            return result

        soc = view('soc')
        net = view('networking')
        self.assertEqual((len(soc['devices']), len(soc['links'])), (47, 48))
        self.assertIn('recovery_intents', soc)
        self.assertNotIn('static_routes', soc)
        self.assertNotIn('reference_repair', soc)
        self.assertEqual(soc['difficulty'], 'advanced')
        self.assertEqual(soc['objectives'], challenge['objectives'])
        self.assertEqual([row['id'] for row in soc['hints']], ['review-path'])
        self.assertEqual([row['id'] for row in net['hints']], ['review-carrier'])
        self.assertNotIn('text', net['hints'][0])
        self.assertNotIn('text', soc['hints'][0])
        act('soc', 'reveal_hint', 400, hint_id='review-path')
        act('networking', 'reveal_hint', 403, hint_id='review-path')
        self.assertEqual(view('soc'), soc)
        failed = next(row for row in soc['observations'] if row['job'] == 'partner-path' and not row['ok'])
        baseline = next(row for row in soc['observations'] if row['job'] == failed['job'] and row['ok'])
        control = next(row for row in soc['observations'] if row['job'] == 'partner' and row['time'] >= failed['time'])
        self.assertEqual(failed['paths'], {'forward': ['SOC-01', 'CORE'], 'reply': []})
        self.assertEqual(failed['reason']['route'], '198.51.100.0/24')
        capture = view('soc', observation=failed['id'])
        self.assertEqual(capture['packets'][-1]['headers']['diagnostic']['route'], failed['reason']['route'])
        exported = creator.investigation_events(ident, tokens['soc'], after=failed['id'] - 1, through=failed['id'])
        self.assertEqual(exported['events'][0]['last_packet'], capture['packets'][-1]['seq'])
        self.assertEqual(exported['events'][0]['reason'], failed['reason'])
        self.assertEqual(exported['events'][0]['paths'], failed['paths'])
        self.assertIn(failed['id'], [row['id'] for row in view('soc', query='10.77.254.20')['observations']])

        indirect = {**challenge['reference_repair'][0], 'next_hop': '10.77.254.19'}
        act('soc', 'preview_static_route', 403, change=indirect)
        act('networking', 'set_static_route', 403, change={**indirect, 'device': 'MAINT-RELAY'})
        act('networking', 'set_static_route', 400, change={**indirect, 'next_hop': 'invalid'})
        preview = act('networking', 'preview_static_route', change=indirect)
        self.assertTrue(all(item['proposed']['met'] for item in preview['preview']))
        row = next(item for item in preview['intents'] if item['assertion'].get('direction') == 'forward')
        self.assertTrue(row['proposed']['evidence']['reachable'])
        self.assertIn('MAINT-RELAY', row['proposed']['evidence']['path'])
        self.assertFalse(row['proposed']['met'])
        self.assertNotIn('observation', row['proposed']['evidence'])
        self.assertEqual(view('networking'), net)
        self.assertEqual(view('soc'), soc)

        act('soc', 'advance', seconds=15)
        act('soc', 'reveal_hint', 409, revision=soc['revision'], hint_id='review-path')
        revealed = act('soc', 'reveal_hint', hint_id='review-path')
        self.assertEqual(revealed['hints'][0]['text'], challenge['hints'][0]['text'])
        self.assertEqual(act('soc', 'reveal_hint', hint_id='review-path'), revealed)
        self.assertNotIn(json.dumps(challenge['hints'][0]['text']), json.dumps(view('networking')))
        act('soc', 'acknowledge', alert_id=soc['alerts'][0]['id'])
        act('networking', 'set_static_route', 409, revision=net['revision'], change=indirect)
        act('networking', 'set_static_route', change=indirect)
        rejected = act('soc', 'verify')['verification']
        self.assertFalse(rejected['passed'])
        self.assertTrue(all(check['met'] for sample in rejected['samples'] for check in sample['checks']))
        report = {'device': 'CORE', 'route': failed['reason']['route'], 'baseline': baseline['id'],
                  'failure': failed['id'], 'control': control['id'],
                  'summary': 'Restored the approved firewall path and verified the listener and policy controls.'}
        act('soc', 'submit', 400, **report)
        rolled_back = act('networking', 'undo_route_change')
        self.assertIsNone(rolled_back['verification'])
        self.assertEqual(rolled_back['static_routes'], net['static_routes'])
        alternate = {**indirect, 'next_hop': '10.77.254.18'}
        act('networking', 'set_static_route', change=alternate)
        approved = act('soc', 'verify')['verification']
        self.assertTrue(approved['passed'])
        for sample in approved['samples']:
            checks = {row['assertion']['id']: row for row in sample['intents']}
            forward, reverse = checks['partner-forward']['evidence'], checks['partner-reply']['evidence']
            self.assertEqual(forward['observation'], reverse['observation'])
            self.assertEqual(view('soc', observation=forward['observation'])['observation']['paths']['forward'], forward['path'])
            self.assertEqual(forward['path'], list(reversed(reverse['path'])))
            self.assertTrue(checks['partner-listener']['evidence']['listening'])
            self.assertTrue(checks['uplink']['evidence']['operational_up'])

        done = act('soc', 'submit', **report)
        self.assertEqual(done['assessment']['score'], 105)
        self.assertEqual(done['assessment']['maximum'], 110)
        self.assertEqual(done['assessment']['hint_penalty'], 5)
        self.assertEqual(done['assessment']['hints_used'][0]['id'], 'review-path')
        act('owner', 'close')
        archived = creator.investigation_report(ident, tokens['soc'])
        self.assertEqual(archived['archive']['report']['verification'], approved)
        self.assertEqual(self.app.STATE.read_bytes(), saved)
