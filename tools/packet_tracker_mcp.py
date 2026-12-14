#!/usr/bin/env python3
"""Local stdio MCP adapter for a running Packet Tracker simulator."""
from __future__ import annotations

import argparse
import json
import math
import shlex
import sys
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

MAX_RESPONSE = 32 * 1024 * 1024
MAX_BATCH = 500
INVESTIGATION_PATH = "/api/cyber-range/investigation"
RUNTIME_PATH = "/api/device-runtime"
LINUX_RUNTIME_PATH = "/api/linux-runtime"
COMMAND_SYNTAX = [
    "add KIND NAME [X Y]", "connect A PORT_A B PORT_B [CABLE]",
    "auto-connect A B", "ip DEVICE PORT IPv4/CIDR", "gateway DEVICE IPv4",
    "subif ROUTER PORT VLAN IPv4/CIDR", "vlan SWITCH VLAN",
    "switchport SWITCH PORT access VLAN", "switchport SWITCH PORT trunk VLAN1,VLAN2",
    "native-vlan SWITCH PORT VLAN", "route ROUTER CIDR via NEXT_HOP",
    "route ROUTER CIDR dev PORT", "acl ROUTER ACL permit|deny PROTOCOL SOURCE DESTINATION [SEQ]",
    "access-group ROUTER PORT ACL in|out",
]

# Only these simulator command families are exposed. No arbitrary CLI, shell,
# import/export, reset, delete, host filesystem, or nested IOS commands.
ARITIES = {
    "add": {3, 5}, "connect": {5, 6}, "auto-connect": {3},
    "ip": {4}, "gateway": {3}, "subif": {5}, "vlan": {3},
    "switchport": {5}, "native-vlan": {4}, "route": {5},
    "acl": {7, 8}, "access-group": {5},
}

def validate_command(command: str) -> str:
    if not isinstance(command, str) or not 1 <= len(command) <= 512 or not all(c.isprintable() for c in command):
        raise ValueError("command must be 1-512 printable characters")
    try:
        args = shlex.split(command)
    except ValueError as exc:
        raise ValueError("invalid command syntax") from exc
    if not args or args[0] not in ARITIES or len(args) not in ARITIES[args[0]]:
        raise ValueError("command is outside the supported MCP configuration subset")
    if any(not a or len(a)>128 for a in args):
        raise ValueError("invalid command argument")
    if args[0]=="add":
        if args[1] not in {"pc","server","switch","router"}:
            raise ValueError("unsupported device kind")
        if len(args)==5 and any(not math.isfinite(float(x)) or abs(float(x))>100000 for x in args[3:]):
            raise ValueError("invalid device coordinates")
    return shlex.join(args)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "redirect refused", headers, fp)

class Simulator:
    def __init__(self, port: int, writable: bool = False, investigations: bool = False, *, linux_runtime: bool = False):
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        self.base = f"http://127.0.0.1:{port}"
        self.writable = writable
        self.investigations = investigations
        self.linux_runtime = linux_runtime
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def _request(self, path, body=None, *, token=None, timeout=20):
        data = None if body is None else json.dumps(body, allow_nan=False).encode()
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if token is not None:
            if not isinstance(token, str) or not 1 <= len(token) <= 128 or not token.isascii() or not token.isprintable():
                raise ValueError("invalid investigation token")
            headers["Authorization"] = f"Bearer {token}"
        req = Request(self.base+path, data=data, headers=headers)
        try:
            with self.opener.open(req, timeout=timeout) as res:
                raw=res.read(MAX_RESPONSE+1)
        except HTTPError as exc:
            if path.startswith((INVESTIGATION_PATH, RUNTIME_PATH, LINUX_RUNTIME_PATH)) and exc.code in (400, 403, 409, 413, 503):
                with exc:
                    try:
                        payload = json.loads(exc.read(16_384))
                    except (ValueError, UnicodeError):
                        payload = {}
                return {"ok": False, "status": exc.code, "error": payload.get("error", "simulator request failed")}
            exc.close()
            raise ValueError(f"Packet Tracker request failed ({type(exc).__name__}); check the local app and port") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ValueError(f"Packet Tracker request failed ({type(exc).__name__}); check the local app and port") from exc
        if len(raw)>MAX_RESPONSE:
            raise ValueError("simulator response exceeds adapter limit")
        return json.loads(raw)

    def health(self):
        h=self._request("/api/health")
        if not isinstance(h,dict) or h.get("service")!="packet-tracker" or h.get("ok") is not True:
            raise ValueError("selected port is not a Packet Tracker simulator")
        return h

    def capabilities(self):
        self.health()
        return {"simulator":self._request("/api/capabilities"),
                "adapter":{"write_enabled":self.writable,"commands":COMMAND_SYNTAX,"max_batch":MAX_BATCH}}

    def topology(self):
        self.health();state=self._request("/api/state")
        device_fields={"name","kind","model","x","y","powered","default_gateway","vlans","routes","acls"}
        iface_fields={"name","admin_up","ip","ipv6","mode","access_vlan","allowed_vlans","native_vlan","parent","encapsulation_vlan","ip_access_group_in","ip_access_group_out"}
        devices={}
        for name,device in state["devices"].items():
            devices[name]={k:v for k,v in device.items() if k in device_fields}
            devices[name]["interfaces"]={n:{k:v for k,v in i.items() if k in iface_fields} for n,i in device["interfaces"].items()}
        return {"devices":devices,"links":state["links"],"simulation_mode":state.get("simulation",{}).get("mode")}

    def configure(self, commands):
        if not self.writable:
            raise ValueError("configuration requires explicit --write opt-in")
        if not isinstance(commands,list) or not 1<=len(commands)<=MAX_BATCH:
            raise ValueError("batch must contain 1-500 commands")
        validated=[validate_command(c) for c in commands]
        self.health()
        result=self._request("/api/batch",{"commands":validated,"stop_on_error":True})
        # Batch is not atomic: report failures and partial execution explicitly.
        return {k:result[k] for k in ("ok","requested","executed","results")}

    def ping(self, source, destination_ip):
        if not self.writable:
            raise ValueError("modeled connectivity checks update simulator telemetry; --write required")
        self.health()
        return self._request("/api/v1/connectivity/ping",{"source":source,"destination_ip":destination_ip})

    def investigation_schema(self):
        self._investigation_access()
        return self._request(INVESTIGATION_PATH + "/schema")

    def investigation_view(self, run_id, token, observation=None, query=None, before=None, device=None):
        self._investigation_access()
        params = {"run_id": run_id}
        if observation is not None:
            params["observation"] = observation
        search = query is not None or before is not None
        if device is not None:
            if search or observation is not None:
                raise ValueError("choose one of a device, packet capture or observation search")
            params["device"] = device
            return self._request(INVESTIGATION_PATH + "/runtime?" + urlencode(params), token=token)
        if search:
            if observation is not None:
                raise ValueError("choose either a capture or observation search")
            if query is not None:
                params["query"] = query
            if before is not None:
                params["before"] = before
        route = INVESTIGATION_PATH + ("/observations" if search else "")
        return self._request(route + "?" + urlencode(params), token=token)

    def investigation_action(self, body, token=None):
        self._investigation_access(write=True)
        action = body.get("action") if isinstance(body, dict) else None
        if action == "verify_dns_observation" and not self.linux_runtime:
            return {"ok": False, "status": 503, "error": "isolated DNS verification requires --linux-runtime"}
        timeout = 85 if action == "analyze_configuration" else 20
        return self._request(INVESTIGATION_PATH + "/action", body, token=token, timeout=timeout)

    def investigation_report(self, run_id, token):
        self._investigation_access()
        return self._request(INVESTIGATION_PATH + "/report?" + urlencode({"run_id": run_id}), token=token)

    def investigation_events(self, run_id, token, *, after=0, through=None, limit=None):
        self._investigation_access()
        params = {"run_id": run_id, "after": after}
        if through is not None:
            params["through"] = through
        if limit is not None:
            params["limit"] = limit
        return self._request(INVESTIGATION_PATH + "/events?" + urlencode(params), token=token)

    def runtime_view(self, device):
        self._investigation_access()
        return self._request(RUNTIME_PATH + "?" + urlencode({"device": device}))

    def runtime_package(self, device, package, operation):
        self._investigation_access(write=True)
        return self._request(RUNTIME_PATH + "/action", {"action": "runtime_package", "device": device,
                                                       "package": package, "operation": operation})

    def linux_runtime_info(self, device=None, service="http"):
        if not self.linux_runtime:
            raise ValueError("the isolated runtime requires --linux-runtime")
        query = {} if device is None else {"device": device}
        if service != "http":
            query["service"] = service
        return self._request(LINUX_RUNTIME_PATH + ("?" + urlencode(query) if query else ""))

    def linux_runtime_probe(self, source, target, address):
        if not self.linux_runtime or not self.writable:
            raise ValueError("an isolated HTTP check requires --linux-runtime and --write")
        return self._request(LINUX_RUNTIME_PATH + "/probe", {"source": source, "target": target, "address": address})

    def linux_runtime_dns(self, source, target, address, hostname):
        if not self.linux_runtime or not self.writable:
            raise ValueError("an isolated DNS check requires --linux-runtime and --write")
        return self._request(LINUX_RUNTIME_PATH + "/probe", {"service": "dns", "source": source, "target": target,
                                                           "address": address, "hostname": hostname})

    def linux_runtime_cancel(self, job_id):
        if not self.linux_runtime or not self.writable:
            raise ValueError("cancellation requires --linux-runtime and --write")
        return self._request(LINUX_RUNTIME_PATH + "/cancel", {"job_id": job_id})

    def _investigation_access(self, write=False):
        if not self.investigations or write and not self.writable:
            raise ValueError("investigations require --investigations, and mutations require --write")

def create_server(sim, **options):
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError:
        from mcp.server.fastmcp import FastMCP as MCPServer
    from mcp.types import ToolAnnotations
    read=ToolAnnotations(readOnlyHint=True,destructiveHint=False,idempotentHint=True,openWorldHint=False)
    write=ToolAnnotations(readOnlyHint=False,destructiveHint=True,idempotentHint=False,openWorldHint=False)
    mcp=MCPServer("packet-tracker",instructions="Local simulated networks only. Discover capabilities and topology first. Configure only with user authorization. Verify intended allowed and denied connectivity; queued checks are not completed checks. Never treat a diagram as proof of policy. Batches may partially execute.",**options)
    @mcp.tool(annotations=read)
    def packet_tracker_health() -> dict:
        """Identify the running local simulator and API version."""
        return sim.health()
    @mcp.tool(annotations=read)
    def packet_tracker_capabilities() -> dict:
        """Discover simulator features and the narrower supported MCP command subset."""
        return sim.capabilities()
    @mcp.tool(annotations=read)
    def packet_tracker_topology() -> dict:
        """Read simulated devices, interfaces, routes, VLANs, ACLs and links. Omits service credentials and raw config."""
        return sim.topology()
    if sim.writable:
        @mcp.tool(annotations=write)
        def packet_tracker_configure(commands: list[str]) -> dict:
            """Apply up to 500 supported simulator configuration commands to the active lab. Stops on first error; not atomic. Requires user authorization."""
            return sim.configure(commands)
        @mcp.tool(annotations=write)
        def packet_tracker_ping(source: str, destination_ip: str) -> dict:
            """Verify modeled reachability; may queue in simulation mode and updates local telemetry."""
            return sim.ping(source,destination_ip)
    if sim.linux_runtime:
        @mcp.tool(annotations=read)
        def packet_tracker_linux_runtime(device: str | None = None, service: str = "http") -> dict:
            """Discover the opt-in local Linux HTTP or DNS fixture, limits and eligible modeled endpoints."""
            return sim.linux_runtime_info(device, service)

        if sim.writable:
            @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
            def packet_tracker_isolated_http(source: str, target: str, address: str) -> dict:
                """Check a modeled path and run one bounded HTTP health request over a temporary private Linux link."""
                return sim.linux_runtime_probe(source, target, address)
            @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
            def packet_tracker_isolated_dns(source: str, target: str, address: str, hostname: str) -> dict:
                """Check a modeled UDP path, then query a captured local DNS record with real dnsmasq on a private link."""
                return sim.linux_runtime_dns(source, target, address, hostname)
            @mcp.tool(annotations=write)
            def packet_tracker_cancel_execution(job_id: str) -> dict:
                """Cancel the current local isolated execution job by its exact ID."""
                return sim.linux_runtime_cancel(job_id)
    if sim.investigations:
        @mcp.tool(annotations=read)
        def packet_tracker_device_runtime(device: str) -> dict:
            """Inspect a simulated device's installed applications, listener and session state, and bounded activity."""
            return sim.runtime_view(device)

        @mcp.tool(annotations=read)
        def packet_tracker_investigation_schema() -> dict:
            """Discover the versioned simulated SOC challenge format and role-scoped actions."""
            return sim.investigation_schema()

        @mcp.tool(annotations=read)
        def packet_tracker_investigation_view(run_id: str, token: str, observation: int | None = None,
                                              query: str | None = None, before: int | None = None,
                                              device: str | None = None) -> dict:
            """Reopen a saved workstation with its original invitation or read runtime, capture and observation evidence."""
            return sim.investigation_view(run_id, token, observation, query, before, device)

        @mcp.tool(annotations=read)
        def packet_tracker_investigation_report(run_id: str, token: str) -> dict:
            """Reopen a retained investigation report with the original SOC or owner invitation."""
            return sim.investigation_report(run_id, token)

        @mcp.tool(annotations=read)
        def packet_tracker_investigation_events(run_id: str, token: str, after: int = 0,
                                                through: int | None = None, limit: int | None = None) -> dict:
            """Read a chronological telemetry page as SOC. Resume at next_after and retain through for a fixed snapshot."""
            return sim.investigation_events(run_id, token, after=after, through=through, limit=limit)

        if sim.writable:
            @mcp.tool(annotations=write)
            def packet_tracker_runtime_package(device: str, package: str, operation: str) -> dict:
                """Install, start, stop or remove a native modeled service from the simulator's application catalog."""
                return sim.runtime_package(device, package, operation)

            @mcp.tool(annotations=write)
            def packet_tracker_investigation_action(body: dict, token: str | None = None) -> dict:
                """Draft, validate or start a fictional defensive challenge, or perform an authorized workstation action.

                For package authoring use example, validate, export and start. Request hints with reveal_hint
                and a hint_id. Use save_progress with an owner invitation to keep an unfinished investigation.
                With --linux-runtime, Networking can verify_dns_observation using its observed ID.
                Workstation mutations use the invitation token and current revision.
                All operations are limited to a private modeled network.
                """
                return sim.investigation_action(body, token)
    return mcp

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--write",action="store_true",help="explicitly enable simulator configuration and modeled probes")
    parser.add_argument("--investigations", action="store_true", help="expose the local modeled investigation tools")
    parser.add_argument("--linux-runtime", action="store_true", help="expose the opt-in local Linux service checks")
    parser.add_argument("--config",action="store_true",help="print stdio MCP client configuration and exit")
    a=parser.parse_args()
    sim=Simulator(a.port,a.write,a.investigations,linux_runtime=a.linux_runtime)
    if a.config:
        args=[str(Path(__file__).resolve()),"--port",str(a.port)]
        if a.write:args.append("--write")
        if a.investigations:args.append("--investigations")
        if a.linux_runtime:args.append("--linux-runtime")
        print(json.dumps({"mcpServers":{"packet-tracker":{"command":sys.executable,"args":args}}},indent=2))
        return
    create_server(sim).run(transport="stdio")

if __name__=="__main__":
    main()
