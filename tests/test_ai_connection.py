import base64, hashlib, json, os, re, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import patch

from netsim.agent_connection import Connection,choose_port,mapping_ready,local_config
from tools.packet_tracker_mcp import Simulator

ROOT=Path(__file__).resolve().parents[1]
BASE="https://packet-test.example.ts.net:8443"
RESOURCE=BASE+"/mcp"
CALLBACK="https://client.example.test/oauth/callback"

class RemoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.root=Path(cls.temp.name);ready=cls.root/"ready.json"
        cls.proc=subprocess.Popen([sys.executable,str(ROOT/"desktop.py"),"--server","--port","0",
            "--state",str(cls.root/"lab.json"),"--ready-file",str(ready)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(150):
                if ready.exists():break
                if cls.proc.poll() is not None:raise RuntimeError("private simulator exited")
                time.sleep(.05)
            cls.port=json.loads(ready.read_text())["port"]
        except Exception:
            cls.tearDownClass();raise

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate();cls.proc.wait(timeout=10);cls.temp.cleanup()

    def test_management_api_local_origin_and_port(self):
        base=f"http://127.0.0.1:{self.port}"
        def post(body,origin=None,host=None):
            headers={"Content-Type":"application/json"}
            if origin is not None:headers["Origin"]=origin
            if host is not None:headers["Host"]=host
            req=Request(base+"/api/ai-connection/action",data=json.dumps(body).encode(),headers=headers)
            try:
                with urlopen(req,timeout=10) as r:return r.status,json.load(r)
            except HTTPError as e:
                with e:return e.code,json.load(e)
        body={"action":"local_config","write":True}
        self.assertEqual(post(body)[0],403)
        self.assertEqual(post(body,"http://evil.example")[0],403)
        self.assertEqual(post(body,"http://evil.example","evil.example")[0],403)
        status,data=post(body,base);self.assertEqual(status,200,data)
        self.assertEqual(data["simulator_port"],self.port)
        self.assertIn("--write",data["config"]["mcpServers"]["packet-tracker"]["args"])
        self.assertEqual(post({"action":"start_remote","write":True,"confirm_public":False},base)[0],400)
        self.assertEqual(post({"action":"pair"},base)[0],400)
        with self.assertRaises(HTTPError) as e:urlopen(Request(base+"/api/ai-connection",headers={"Host":"evil.example"}))
        self.assertEqual(e.exception.code,403);e.exception.close()
        with urlopen(base+"/api/ai-connection",timeout=15) as r:data=json.load(r)
        self.assertEqual(data["remote"]["state"],"off");self.assertEqual(data["local_port"],self.port)

    def test_oauth_and_mcp(self):
        try:
            from tools.packet_tracker_oauth import make_app
            from starlette.testclient import TestClient
            from importlib.metadata import version
            if version("mcp").split(".")[0]!="2":self.skipTest("MCP SDK 2.x required")
        except ImportError:self.skipTest("optional remote MCP dependencies not installed")
        for writable in (False,True):
            with self.subTest(writable=writable):
                app,provider=make_app(Simulator(self.port,writable),BASE)
                with TestClient(app,base_url=BASE,follow_redirects=False) as http:
                    headers={"Accept":"application/json, text/event-stream"}
                    def rpc(method,params,token=None):
                        h=dict(headers)
                        if token:h["Authorization"]="Bearer "+token
                        return http.post("/mcp",headers=h,json={"jsonrpc":"2.0","id":1,"method":method,"params":params})
                    params={"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"test","version":"1"}}
                    r=rpc("initialize",params);self.assertEqual(r.status_code,401,r.text)
                    self.assertIn("resource_metadata",r.headers["www-authenticate"])
                    self.assertEqual(http.get("/api/state").status_code,404)
                    self.assertEqual(http.get("/.well-known/oauth-authorization-server",headers={"Host":"evil.example"}).status_code,403)
                    meta=http.get("/.well-known/oauth-authorization-server").json()
                    self.assertIn("offline_access",meta["scopes_supported"])
                    self.assertIn("S256",meta["code_challenge_methods_supported"])
                    reg=http.post("/register",json={"redirect_uris":[CALLBACK],"token_endpoint_auth_method":"none","grant_types":["authorization_code","refresh_token"],"response_types":["code"],"scope":"packet-tracker offline_access"})
                    self.assertIn(reg.status_code,(200,201),reg.text);client=reg.json()["client_id"]
                    verifier="test-verifier-"+("x"*50)
                    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
                    q={"client_id":client,"response_type":"code","redirect_uri":CALLBACK,"scope":"packet-tracker offline_access","state":"state123","resource":RESOURCE,"code_challenge":challenge,"code_challenge_method":"S256"}
                    a=http.get("/authorize",params=q);self.assertEqual(a.status_code,302,a.text)
                    pair=urlparse(a.headers["location"]);rid=parse_qs(pair.query)["request"][0]
                    self.assertEqual(http.get(pair.path+"?"+pair.query).status_code,200)
                    secret=provider.new_pairing_code()
                    h={"Origin":BASE}
                    form={"request":rid,"code":secret}
                    self.assertEqual(http.post("/pair",data=form,headers={"Origin":"https://evil.example"}).status_code,403)
                    self.assertEqual(http.post("/pair",data={**form,"code":"x"*43},headers=h).status_code,403)
                    r=http.post("/pair",data=form,headers=h);self.assertEqual(r.status_code,303,r.text)
                    fields=parse_qs(urlparse(r.headers["location"]).query);self.assertEqual(fields["state"],["state123"])
                    self.assertEqual(http.post("/pair",data=form,headers=h).status_code,403)
                    data={"grant_type":"authorization_code","client_id":client,"code":fields["code"][0],"redirect_uri":CALLBACK,"code_verifier":verifier,"resource":RESOURCE}
                    self.assertEqual(http.post("/token",data={**data,"code_verifier":"z"*43}).status_code,400)
                    r=http.post("/token",data=data);self.assertEqual(r.status_code,200,r.text)
                    token=r.json()["access_token"];refresh=r.json()["refresh_token"]
                    self.assertEqual(http.post("/token",data=data).status_code,400)
                    self.assertEqual(rpc("initialize",params,token).status_code,200)
                    r=rpc("tools/list",{},token);self.assertEqual(r.status_code,200,r.text)
                    names={t["name"] for t in r.json()["result"]["tools"]}
                    self.assertEqual(len(names),5 if writable else 3)
                    self.assertEqual("packet_tracker_configure" in names,writable)
                    tools=r.json()["result"]["tools"]
                    self.assertTrue(next(t for t in tools if t["name"]=="packet_tracker_topology")["annotations"]["readOnlyHint"])
                    r=rpc("tools/call",{"name":"packet_tracker_health","arguments":{}},token)
                    self.assertFalse(r.json()["result"].get("isError",False),r.text)
                    r=rpc("tools/call",{"name":"packet_tracker_configure","arguments":{"commands":["add pc Remote-Test"]}},token)
                    self.assertEqual(bool(r.json()["result"].get("isError",False)),not writable,r.text)
                    if writable:self.assertIn("Remote-Test",Simulator(self.port).topology()["devices"])
                    refresh_data={"grant_type":"refresh_token","client_id":client,"refresh_token":refresh}
                    r=http.post("/token",data=refresh_data);self.assertEqual(r.status_code,200,r.text)
                    new=r.json()["access_token"];self.assertNotEqual(new,token)
                    self.assertEqual(rpc("tools/list",{},token).status_code,401)
                    self.assertEqual(http.post("/token",data=refresh_data).status_code,400)
                    self.assertEqual(rpc("tools/list",{},new).status_code,200)
                    provider.close()
                    self.assertEqual(rpc("tools/list",{},new).status_code,401)

    def test_funnel_diagnostics(self):
        from tools.packet_tracker_funnel_guard import classify
        self.assertEqual(classify("Access denied: serve config denied; sudo tailscale set --operator=user"),"permission")
        self.assertEqual(classify("Funnel not available; enable funnel"),"approval")
        self.assertEqual(classify("HTTPS certificate unavailable"),"https")
        self.assertEqual(classify("port already in use"),"conflict")

    def test_dedicated_funnel_ports(self):
        data={"TCP":{"443":{},"8443":{}},"Web":{}}
        self.assertEqual(choose_port(data),10000)
        data["Foreground"]={"one":{"TCP":{"10000":{}}}}
        with self.assertRaises(ValueError):choose_port(data)
        name="packet-test.example.ts.net:8443"
        cfg={"Foreground":{"id":{"Web":{name:{"Handlers":{"/":{"Proxy":"http://127.0.0.1:12345"}}}},"AllowFunnel":{name:True}}}}
        self.assertTrue(mapping_ready(cfg,"packet-test.example.ts.net",8443,12345))
        self.assertFalse(mapping_ready(cfg,"packet-test.example.ts.net",8443,12346))

    @unittest.skipIf(os.name=="nt","fake Unix CLI fixture")
    def test_funnel_guard_and_sidecar(self):
        try:
            from importlib.metadata import version
            if version("mcp").split(".")[0]!="2":self.skipTest("MCP SDK 2.x required")
            import uvicorn
        except ImportError:self.skipTest("optional remote dependencies")
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);fake=root/"tailscale";marker=root/"route.json"
            fake.write_text("#!"+sys.executable+"\n"+'''import sys,json,signal,time,os
from pathlib import Path
p=Path(os.environ["PT_FAKE_FUNNEL"])
args=sys.argv[1:]
if args==["status","--json"]:
 print(json.dumps({"BackendState":"Running","Self":{"DNSName":"packet-test.example.ts.net."}}))
elif args==["serve","status","--json"]:
 d={"TCP":{"443":{}}}
 if p.exists():d["Foreground"]={"owned":json.loads(p.read_text())}
 print(json.dumps(d))
elif len(args)==3 and args[0]=="funnel" and args[1]=="--https=8443" and args[2].startswith("http://127.0.0.1:"):
 host="packet-test.example.ts.net:8443"
 def stop(*args):
  p.unlink(missing_ok=True)
  sys.exit(0)
 signal.signal(signal.SIGTERM,stop)
 p.write_text(json.dumps({"TCP":{"8443":{}},"Web":{host:{"Handlers":{"/":{"Proxy":args[2]}}}},"AllowFunnel":{host:True}}))
 while True:time.sleep(.1)
else:sys.exit(9)
''')
            fake.chmod(0o700)
            with patch.dict(os.environ,{"PT_FAKE_FUNNEL":str(marker)}),patch("netsim.agent_connection.shutil.which",return_value=str(fake)):
                c=Connection(self.port)
                try:
                    self.assertEqual(c.start(False)["state"],"starting")
                    for _ in range(50):
                        status=c.status()
                        if status["remote"]["state"]=="ready":break
                        time.sleep(.1)
                    self.assertEqual(status["remote"]["state"],"ready",status)
                    self.assertEqual(status["remote"]["url"],RESOURCE)
                    self.assertNotEqual(c.local_port,self.port)
                    self.assertEqual(len(c.pair()["code"]),43)
                    req=Request(f"http://127.0.0.1:{c.local_port}/mcp",data=b'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}',headers={"Host":"packet-test.example.ts.net:8443","Content-Type":"application/json","Accept":"application/json, text/event-stream"})
                    with self.assertRaises(HTTPError) as exc:urlopen(req,timeout=5)
                    self.assertEqual(exc.exception.code,401);exc.exception.close()
                    guard=c.guard
                    self.assertEqual(c.stop()["state"],"off")
                    self.assertIsNotNone(guard.poll())
                    self.assertFalse(marker.exists())
                finally:c.stop()
