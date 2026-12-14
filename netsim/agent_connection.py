"""Local-only connection management for the experimental MCP integration."""
from __future__ import annotations
import atexit
import importlib.util
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from .http_access import local_access

ROOT=Path(__file__).resolve().parents[1]
PUBLIC_PORTS=(8443,10000)
HOSTNAME=re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net")

def local_config(port,write=False,investigations=False):
    if getattr(sys,"frozen",False):
        raise ValueError("This preview requires the source checkout and Python MCP SDK")
    adapter=ROOT/"tools"/"packet_tracker_mcp.py"
    if not adapter.is_file():raise ValueError("MCP adapter not installed")
    args=[str(adapter),"--port",str(port)]+(["--write"] if write else [])
    if investigations:args.append("--investigations")
    command=[sys.executable,*args]
    quote=subprocess.list2cmdline if os.name=="nt" else shlex.join
    return {"config":{"mcpServers":{"packet-tracker":{"command":sys.executable,"args":args}}},
        "codex":quote(["codex","mcp","add","packet-tracker","--",*command]),
        "claude":quote(["claude","mcp","add","--transport","stdio","packet-tracker","--",*command]),
        "sdk_available":importlib.util.find_spec("mcp") is not None,
        "simulator_port":port}

def ts_json(exe,*args):
    try:
        cp=subprocess.run([exe,*args],capture_output=True,text=True,timeout=4,check=True)
        data=json.loads(cp.stdout)
        if not isinstance(data,dict):raise ValueError()
        return data
    except (OSError,subprocess.SubprocessError,ValueError) as exc:
        raise ValueError("Tailscale status unavailable; start Tailscale and sign in") from exc

def configs(data):
    yield data
    for config in (data.get("Foreground") or {}).values():
        if isinstance(config,dict):yield from configs(config)

def choose_port(data):
    used=set()
    for c in configs(data):
        used.update(str(k) for k in (c.get("TCP") or {}))
        for section in ("Web","AllowFunnel"):
            used.update(str(k).rsplit(":",1)[-1] for k in (c.get(section) or {}))
    for port in PUBLIC_PORTS:
        if str(port) not in used:return port
    raise ValueError("Dedicated Funnel ports 8443 and 10000 are occupied; existing routes will not be changed")

def mapping_ready(data,host,public_port,local_port):
    key=f"{host}:{public_port}"
    target=f"http://127.0.0.1:{local_port}"
    for c in configs(data):
        if (c.get("AllowFunnel") or {}).get(key) is not True:continue
        handler=((c.get("Web") or {}).get(key,{}).get("Handlers") or {}).get("/",{})
        if handler.get("Proxy","").rstrip("/") == target:return True
    return False

class Connection:
    def __init__(self,port):
        self.port=port;self.lock=threading.RLock()
        self.provider=self.server=self.thread=self.guard=None
        self.host=None;self.public_port=None;self.local_port=None;self.write=False
        self.started=0;self.message=""
        atexit.register(self.stop)

    def prerequisites(self):
        exe=shutil.which("tailscale")
        result={"installed":bool(exe),"signed_in":False,"sdk_available":False}
        try:
            from importlib.metadata import version
            result["sdk_available"]=version("mcp").split(".")[0]=="2" and importlib.util.find_spec("uvicorn") is not None
        except Exception:pass
        if exe:
            try:
                status=ts_json(exe,"status","--json")
                host=(status.get("Self") or {}).get("DNSName","").rstrip(".").lower()
                result["signed_in"]=status.get("BackendState")=="Running" and HOSTNAME.fullmatch(host) is not None
            except ValueError:pass
        return result

    def status(self):
        with self.lock:
            active=self.guard is not None and self.guard.poll() is None and self.thread is not None and self.thread.is_alive()
            if self.provider is not None and not active:
                # Let the guard watcher report the actual failure if it exited.
                if self.guard is not None and self.guard.poll() is not None:
                    return {"local_port":self.port,"local":local_config(self.port),"tailscale":self.prerequisites(),
                            "remote":{"state":"starting","url":None,"write":self.write,"pairing":"session-only","experimental":True,"message":"Funnel exit diagnostic pending"}}
                self.stop()
            ready=False
            if active:
                exe=shutil.which("tailscale")
                try:ready=bool(exe and mapping_ready(ts_json(exe,"serve","status","--json"),self.host,self.public_port,self.local_port))
                except ValueError:pass
            if active and not ready and time.monotonic()-self.started>30:
                self.stop();self.message="Funnel did not become ready; check Tailscale approval and permissions";active=False
            return {"local_port":self.port,"local":local_config(self.port),"tailscale":self.prerequisites(),
                    "remote":{"state":"ready" if ready else "starting" if active else "off",
                              "url":f"https://{self.host}:{self.public_port}/mcp" if ready else None,
                              "write":self.write if active else False,
                              "pairing":"session-only","experimental":True,"message":self.message}}

    def start(self,write):
        with self.lock:
            self.message=""
            if self.provider is not None:raise ValueError("Stop the existing remote session before changing permissions")
            if getattr(sys,"frozen",False):raise ValueError("Remote preview requires a source checkout")
            exe=shutil.which("tailscale")
            if not exe:raise ValueError("Install Tailscale first")
            state=ts_json(exe,"status","--json")
            host=(state.get("Self") or {}).get("DNSName","").rstrip(".").lower()
            if state.get("BackendState")!="Running" or not HOSTNAME.fullmatch(host):raise ValueError("Sign in to Tailscale and enable MagicDNS first")
            public_port=choose_port(ts_json(exe,"serve","status","--json"))
            try:
                from tools.packet_tracker_oauth import make_app
                from tools.packet_tracker_mcp import Simulator
                import uvicorn
                from importlib.metadata import version
                if version("mcp").split(".")[0]!="2":raise ImportError()
            except ImportError as exc:raise ValueError("Remote preview requires MCP SDK 2.x and uvicorn") from exc
            # Health-check the selected local lab before starting anything public.
            sim=Simulator(self.port,write);sim.health()
            sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
            try:
                sock.bind(("127.0.0.1",0));sock.listen(64)
                self.local_port=sock.getsockname()[1];self.host=host;self.public_port=public_port;self.write=write
                app,self.provider=make_app(sim,f"https://{host}:{public_port}")
                self.server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=self.local_port,
                    log_level="warning",access_log=False,proxy_headers=False,timeout_keep_alive=5,timeout_graceful_shutdown=3))
                self.thread=threading.Thread(target=self.server.run,kwargs={"sockets":[sock]},daemon=True)
                self.thread.start()
                for _ in range(100):
                    if self.server.started:break
                    if not self.thread.is_alive():raise ValueError("MCP sidecar failed to start")
                    time.sleep(.05)
                else:raise ValueError("MCP sidecar startup timed out")
                # The child guard closes the foreground Funnel when the parent
                # disappears. Never reset or persist the existing Tailscale routes.
                self.guard=subprocess.Popen([sys.executable,str(ROOT/"tools"/"packet_tracker_funnel_guard.py"),exe,str(public_port),str(self.local_port)],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                self.started=time.monotonic()
                threading.Thread(target=self.watch,args=(self.guard,),daemon=True).start()
            except Exception as exc:
                self.stop();sock.close()
                if isinstance(exc,ValueError):raise
                raise ValueError("Remote MCP startup failed; check installed dependencies") from exc
            return {"state":"starting","write":write}

    def watch(self,guard):
        guard.wait()
        try:
            data=json.loads(guard.stdout.read(1024) or b"{}")
            diagnostic=data.get("diagnostic","unknown")
        except (OSError,ValueError):diagnostic="unknown"
        finally:
            if guard.stdout:guard.stdout.close()
        messages={
            "permission":"Tailscale requires local operator or administrator permission. On Linux, the owner can run sudo tailscale set --operator=YOUR_USERNAME once; never run Packet Tracker as root.",
            "approval":"Funnel must be enabled in the Tailscale account policy. Use the Funnel setup link and retry.",
            "https":"Enable MagicDNS and HTTPS certificates in Tailscale, then retry.",
            "conflict":"The selected Funnel port is occupied; existing routes were not reset.",
            "login":"Tailscale is not running or signed in.",
        }
        with self.lock:
            if self.guard is guard:
                self.stop();self.message=messages.get(diagnostic,"Funnel exited; check Tailscale approval or permissions")

    def pair(self):
        with self.lock:
            if self.provider is None or self.guard is None or self.guard.poll() is not None or not self.thread or not self.thread.is_alive():
                raise ValueError("Start the remote connection first")
            exe=shutil.which("tailscale")
            if not exe or not mapping_ready(ts_json(exe,"serve","status","--json"),self.host,self.public_port,self.local_port):
                raise ValueError("Wait for the dedicated Funnel route to be ready")
            return {"code":self.provider.new_pairing_code(),"expires_in":300}

    def stop(self):
        with self.lock:
            guard=self.guard;self.guard=None
            if self.provider:self.provider.close()
            if guard:
                try:
                    if guard.stdin:guard.stdin.close()
                    guard.wait(timeout=7)
                except (OSError,subprocess.TimeoutExpired):
                    # Closing the pipe remains the primary cleanup mechanism.
                    if guard.poll() is None:guard.terminate()
            if self.server:self.server.should_exit=True
            if self.thread and self.thread is not threading.current_thread():self.thread.join(timeout=5)
            self.provider=self.server=self.thread=None
            self.host=self.public_port=self.local_port=None;self.write=False
            return {"state":"off"}

    def action(self,body):
        op=body.get("action")
        if op=="local_config" and set(body) in ({"action","write"},{"action","write","investigations"}):
            investigations=body.get("investigations",False)
            if type(body["write"]) is bool and type(investigations) is bool:
                return local_config(self.port,body["write"],investigations)
        if op=="start_remote" and set(body)=={"action","write","confirm_public"} and body["confirm_public"] is True and type(body["write"]) is bool:
            return self.start(body["write"])
        if op=="pair" and set(body)=={"action"}:return self.pair()
        if op=="stop_remote" and set(body)=={"action"}:
            self.message="";return self.stop()
        raise ValueError("Invalid AI connection action")

_LOCK=threading.Lock()
def connection(httpd):
    with _LOCK:
        if not hasattr(httpd,"_pt_agent_connection"):
            httpd._pt_agent_connection=Connection(httpd.server_address[1])
        return httpd._pt_agent_connection
