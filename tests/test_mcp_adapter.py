import asyncio, json, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from urllib.request import urlopen
from tools.packet_tracker_mcp import Simulator, validate_command

ROOT=Path(__file__).resolve().parents[1]

class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        root=Path(cls.tmp.name);ready=root/"ready.json"
        cls.proc=subprocess.Popen([sys.executable,str(ROOT/"desktop.py"),"--server","--port","0","--state",str(root/"lab.json"),"--ready-file",str(ready)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if ready.exists():break
                if cls.proc.poll() is not None:raise RuntimeError("test simulator exited")
                time.sleep(.05)
            cls.port=json.loads(ready.read_text())["port"]
        except Exception:
            cls.tearDownClass();raise

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate();cls.proc.wait(timeout=10);cls.tmp.cleanup()

    def test_local_build_and_policy(self):
        sim=Simulator(self.port,True)
        self.assertEqual(sim.health()["service"],"packet-tracker")
        self.assertIn("adapter",sim.capabilities())
        cmds=["add router R1","add switch SW1","add pc Staff","add pc Exam","add pc Student",
              "connect R1 g0/0 SW1 g0/1","connect Staff eth0 SW1 fa0/1","connect Exam eth0 SW1 fa0/2","connect Student eth0 SW1 fa0/3",
              "vlan SW1 10","vlan SW1 20","vlan SW1 30","switchport SW1 fa0/1 access 10","switchport SW1 fa0/2 access 20","switchport SW1 fa0/3 access 30","switchport SW1 g0/1 trunk 10,20,30",
              "subif R1 g0/0 10 10.10.0.1/24","subif R1 g0/0 20 10.20.0.1/24","subif R1 g0/0 30 10.30.0.1/24",
              "ip Staff eth0 10.10.0.10/24","gateway Staff 10.10.0.1","ip Exam eth0 10.20.0.10/24","gateway Exam 10.20.0.1","ip Student eth0 10.30.0.10/24","gateway Student 10.30.0.1",
              "acl R1 STUDENT deny ip any 10.20.0.0/24","acl R1 STUDENT permit ip any any","access-group R1 g0/0.30 STUDENT in"]
        result=sim.configure(cmds);self.assertTrue(result["ok"],result)
        self.assertTrue(sim.ping("Staff","10.20.0.10")["result"]["reachable"])
        denied=sim.ping("Student","10.20.0.10")["result"];self.assertFalse(denied["reachable"])
        self.assertEqual(denied["reason"]["code"],"acl_in_denied")
        self.assertNotIn("config",sim.topology()["devices"]["Staff"])
        self.assertEqual(len(sim.topology()["devices"]),5)

    def test_validation_and_permission(self):
        for command in ("reset","save /tmp/x","ios R1 show run","add pc X nan 2","add pc X 1 2 extra","add pc X\nreset",""):
            with self.subTest(command=command),self.assertRaises(ValueError):validate_command(command)
        sim=Simulator(self.port)
        with self.assertRaises(ValueError):sim.configure(["add pc Never"])
        with self.assertRaises(ValueError):sim.ping("Staff","10.20.0.10")
        with self.assertRaises(ValueError):Simulator(self.port,True).configure(["add pc Never","reset"])
        self.assertNotIn("Never",sim.topology()["devices"])
        with self.assertRaises(ValueError):Simulator(0)

    def test_stdio_sdk_discovery(self):
        try:import mcp
        except ImportError:self.skipTest("optional MCP SDK not installed")
        path=ROOT/"tools"/"packet_tracker_mcp.py"
        for write in (False,True):
            args=[sys.executable,str(path),"--port",str(self.port)]+(["--write"] if write else [])
            messages=[{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"test","version":"1"}}},
                      {"jsonrpc":"2.0","method":"notifications/initialized"},
                      {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}},
                      {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"packet_tracker_health","arguments":{}}}]
            # Keep stdin open until replies are received. Reader thread avoids blocking forever.
            import queue, threading
            proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1)
            q=queue.Queue()
            threading.Thread(target=lambda:[q.put(line) for line in proc.stdout],daemon=True).start()
            try:
                replies={}
                calls=messages[:]
                if write:
                    calls.extend([
                        {"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"packet_tracker_configure","arguments":{"commands":["add pc MCP-Wire"]}}},
                        {"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"packet_tracker_ping","arguments":{"source":"MCP-Wire","destination_ip":"192.0.2.1"}}},
                        {"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"packet_tracker_configure","arguments":{"commands":["reset"]}}},
                    ])
                for msg in calls:
                    proc.stdin.write(json.dumps(msg)+"\n");proc.stdin.flush()
                    if "id" not in msg:continue
                    while msg["id"] not in replies:
                        reply=json.loads(q.get(timeout=15));replies[reply.get("id")]=reply
                    self.assertIn("result",replies[msg["id"]],replies[msg["id"]])
                names={t["name"] for t in replies[2]["result"]["tools"]}
                self.assertEqual(len(names),5 if write else 3)
                self.assertEqual("packet_tracker_configure" in names,write)
                self.assertFalse(replies[3]["result"].get("isError",False))
                if write:
                    for mid in (4,5):
                        self.assertFalse(replies[mid]["result"].get("isError",False),replies[mid])
                    self.assertTrue(replies[6]["result"].get("isError",False))
                    self.assertIn("MCP-Wire",Simulator(self.port).topology()["devices"])

            finally:
                proc.stdin.close();proc.terminate();proc.wait(timeout=10);proc.stdout.close()

    def test_stdio_investigation_authorization_and_recovery(self):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest('optional MCP SDK not installed')

        async def exercise():
            parameters = StdioServerParameters(
                command=sys.executable, args=[str(ROOT / 'tools' / 'packet_tracker_mcp.py'), '--port',
                                              str(self.port), '--investigations', '--write']
            )
            async with stdio_client(parameters) as (reader, writer), ClientSession(reader, writer) as client:
                await client.initialize()
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                view = 'packet_tracker_investigation_view'
                action = 'packet_tracker_investigation_action'
                self.assertIn('device', tools[view].model_dump(by_alias=True)['inputSchema']['properties'])
                self.assertIn('packet_tracker_investigation_report', tools)

                async def call(name, **kwargs):
                    reply = (await client.call_tool(name, kwargs)).model_dump(by_alias=True)
                    self.assertFalse(reply.get('isError', False))
                    return reply.get('structuredContent') or json.loads(reply['content'][0]['text'])

                run = await call(action, body={'action': 'start', 'profile': 'session'})
                ident, tokens, revision = run['run_id'], run['tokens'], run['revision']
                telemetry = 'packet_tracker_investigation_events'
                self.assertIn(telemetry, tools)
                first = await call(telemetry, run_id=ident, token=tokens['soc'], limit=1)
                cursor = first['cursor']
                second = await call(telemetry, run_id=ident, token=tokens['soc'], limit=1,
                                    after=cursor['next_after'], through=cursor['through'])
                self.assertEqual([row['id'] for row in first['events'] + second['events']], [1, 2])
                self.assertEqual(second['revision'], revision)
                denied = await call(telemetry, run_id=ident, token=tokens['networking'])
                self.assertEqual(denied['status'], 403)
                absent = await call('packet_tracker_investigation_report', run_id=ident, token=tokens['soc'])
                self.assertEqual(absent['status'], 403)
                endpoint = await call(view, run_id=ident, token=tokens['soc'], device='OPS-JUMP')
                self.assertTrue(any(row['reason'] == 'service_stopped' for row in endpoint['events']))
                request = {'run_id': ident, 'revision': revision, 'action': 'set_service_state',
                           'change': {'kind': 'service_state', 'device': 'OPS-JUMP', 'service': 'ssh', 'enabled': True}}
                denied = await call(action, body=request, token=tokens['soc'])
                self.assertEqual(denied['status'], 403)
                changed = await call(action, body=request, token=tokens['networking'])
                checked = await call(action, body={'run_id': ident, 'revision': changed['revision'], 'action': 'verify'},
                                     token=tokens['soc'])
                self.assertTrue(checked['verification']['passed'])
                closed = await call(action, body={'run_id': ident, 'revision': checked['revision'], 'action': 'close'},
                                    token=tokens['owner'])
                self.assertEqual(closed['closed'], ident)

                schema = await call('packet_tracker_investigation_schema')
                self.assertIn('path', schema['intents']['kinds'])
                self.assertIn('interface', schema['intents']['kinds'])
                self.assertIn('routing', schema['profiles'])
                self.assertIn('export', schema['creator'])
                self.assertIn('save_progress', schema['participant_actions']['owner'])
                authored = (await call(action, body={'action': 'example', 'profile': 'routing'}))['challenge']
                authored['title'] = 'Authorized alternate route'
                authored['reference_repair'][0]['next_hop'] = '10.77.254.18'
                authored['difficulty'] = 'intermediate'
                authored['objectives'] = ['Restore and verify the authorized path.']
                authored['hints'] = [{'id': 'paths', 'role': 'soc', 'title': 'Compare paths',
                                      'text': 'Compare forward and reply observations.', 'cost': 2}]
                authored['rubric']['weights'] = {'finding': 20}
                verified = await call(action, body={'action': 'validate', 'challenge': authored})
                self.assertTrue(verified['reference_repair_passed'])
                self.assertEqual(verified['reference_attempt']['assessment']['score'], 105)
                exported = (await call(action, body={'action': 'export', 'challenge': authored}))['challenge']
                self.assertEqual(exported['rubric']['weights']['finding'], 20)
                opened = await call(action, body={'action': 'start', 'challenge': exported})
                ident, tokens, revision = opened['run_id'], opened['tokens'], opened['revision']
                saved = await call(action, body={'run_id': ident, 'revision': revision, 'action': 'save_progress'},
                                   token=tokens['owner'])
                self.assertTrue(saved['progress_saved'])
                revision = saved['revision']
                soc = await call(view, run_id=ident, token=tokens['soc'])
                self.assertTrue(soc['progress_saved'])
                self.assertEqual(soc['difficulty'], authored['difficulty'])
                self.assertNotIn('text', soc['hints'][0])
                hint = {'run_id': ident, 'revision': revision, 'action': 'reveal_hint', 'hint_id': 'paths'}
                self.assertEqual((await call(action, body=hint, token=tokens['networking']))['status'], 403)
                revealed = await call(action, body=hint, token=tokens['soc'])
                self.assertEqual(revealed['hints'][0]['text'], authored['hints'][0]['text'])
                failed = next(row for row in revealed['observations'] if row['job'] == 'partner-path' and not row['ok'])
                baseline = next(row for row in revealed['observations'] if row['job'] == 'partner-path' and row['ok'])
                control = next(row for row in revealed['observations'] if row['job'] == 'partner' and row['time'] >= failed['time'])
                ack = await call(action, body={'run_id': ident, 'revision': revealed['revision'], 'action': 'acknowledge',
                                               'alert_id': revealed['alerts'][0]['id']}, token=tokens['soc'])
                change = authored['reference_repair'][0]
                request = {'run_id': ident, 'revision': ack['revision'], 'change': change}
                preview = await call(action, body={**request, 'action': 'preview_static_route'}, token=tokens['networking'])
                self.assertTrue(all(row['proposed']['met'] for row in preview['intents']))
                changed = await call(action, body={**request, 'action': 'set_static_route'}, token=tokens['networking'])
                checked = await call(action, body={'run_id': ident, 'revision': changed['revision'], 'action': 'verify'},
                                     token=tokens['soc'])
                self.assertTrue(checked['verification']['passed'])
                assessed = await call(action, body={
                    'run_id': ident, 'revision': checked['revision'], 'action': 'submit',
                    'device': 'CORE', 'route': '198.51.100.0/24', 'baseline': baseline['id'],
                    'failure': failed['id'], 'control': control['id'], 'summary': 'Restored the approved firewall uplink.',
                }, token=tokens['soc'])
                self.assertEqual(assessed['assessment']['score'], 103)
                self.assertEqual(assessed['assessment']['maximum'], 105)
                self.assertEqual(assessed['assessment']['hint_penalty'], 2)
                epilogue = await call(action, body={'run_id': ident, 'revision': assessed['revision'], 'action': 'close'},
                                      token=tokens['owner'])
                self.assertEqual(epilogue['closed'], ident)

                self.assertIn('preview_interface_state', schema['participant_actions']['networking'])
                opened = await call(action, body={'action': 'start', 'profile': 'interface'})
                ident, tokens = opened['run_id'], opened['tokens']
                network = await call(view, run_id=ident, token=tokens['networking'])
                affected = network['interface_controls'][0]
                self.assertFalse(affected['admin_up'])
                change = {'kind': 'interface_state', 'device': affected['device'], 'interface': affected['interface'], 'up': True}
                request = {'run_id': ident, 'revision': network['revision'], 'action': 'preview_interface_state', 'change': change}
                self.assertEqual((await call(action, body=request, token=tokens['soc']))['status'], 403)
                preview = await call(action, body=request, token=tokens['networking'])
                self.assertTrue(all(row['proposed']['met'] for row in preview['intents']))
                applied = await call(action, body={**request, 'action': 'set_interface_state'}, token=tokens['networking'])
                self.assertTrue(applied['interface_controls'][0]['operational_up'])
                closed = await call(action, body={'run_id': ident, 'revision': applied['revision'], 'action': 'close'},
                                    token=tokens['owner'])
                self.assertEqual(closed['closed'], ident)

        asyncio.run(asyncio.wait_for(exercise(), timeout=30))
