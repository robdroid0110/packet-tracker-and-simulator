"""Native applications, authenticated connections and endpoint evidence."""

import math
import re
from copy import deepcopy
from ipaddress import IPv4Address
from uuid import uuid4

from . import device_services as services
from .model import LabError
from .simulation import integer


PACKAGES = {
    "http": "Web server",
    "https": "Secure web server",
    "dns": "DNS server",
    "ssh": "SSH server",
    "syslog": "Syslog collector",
    "snmp": "SNMP agent",
    "radius": "RADIUS server",
}
PACKAGE_OPERATIONS = ("install", "start", "stop", "remove")
SESSION_LIMIT = 32
EVENT_LIMIT = 96
SESSION_TIMEOUT = 120
SESSION_ID = re.compile(r"session_[0-9a-f]{32}")
REMOTE_PROTOCOLS = ("ssh", "telnet")
RUNTIME_ACTIONS = {
    "runtime_package": ["package", "operation"],
    "runtime_session_open": ["server", "protocol", "username", "password", "timeout"],
    "runtime_session_probe": ["server", "session_id"],
    "runtime_session_close": ["server", "session_id"],
}


def _data(device):
    if device.runtime is None:
        device.runtime = {"version": 1, "sessions": {}, "events": [], "next_event": 1}
    return device.runtime


def _sessions(device):
    return device.runtime["sessions"] if device.runtime else {}


def _event(lab, device, kind, service, *, reason=None, session=None, when=None):
    runtime = _data(device)
    event = {"id": runtime["next_event"], "time": lab.simulation["master_time"] if when is None else when,
             "kind": kind, "service": service, "reason": reason}
    if session is not None:
        event.update(session_id=session["id"], source=session["source"], username=session["username"],
                     authentication_packet=session["authentication_packet"])
    runtime["next_event"] += 1
    runtime["events"].append(event)
    del runtime["events"][:-EVENT_LIMIT]


def _end(lab, device, session, reason, when=None):
    if device.runtime["sessions"].pop(session["id"], None) is not None:
        _event(lab, device, "session_closed", session["protocol"], reason=reason, session=session, when=when)


def schedule_expiry(lab):
    lab._next_session_expiry = min((session["expires_at"] for device in lab.devices.values()
                                    for session in _sessions(device).values()), default=None)


def expire(lab):
    due = lab._next_session_expiry
    if due is None or lab.simulation["master_time"] < due:
        return
    now = lab.simulation["master_time"]
    next_due = None
    for device in lab.devices.values():
        for session in sorted(_sessions(device).values(), key=lambda item: item["expires_at"]):
            deadline = session["expires_at"]
            if deadline <= now:
                _end(lab, device, session, "idle_timeout", when=deadline)
            elif next_due is None or deadline < next_due:
                next_due = deadline
    lab._next_session_expiry = next_due


def rename_endpoint(lab, old, new):
    if lab._next_session_expiry is not None:
        for target in lab.devices.values():
            for session in _sessions(target).values():
                if session["source"] == old:
                    session["source"] = new


def close_endpoint(lab, name, reason):
    if lab._next_session_expiry is not None:
        expire(lab)
        for target in lab.devices.values():
            for session in list(_sessions(target).values()):
                if name is None or target.name == name or session["source"] == name:
                    _end(lab, target, session, reason)
        schedule_expiry(lab)


def reconcile_listeners(lab, device):
    for session in list(_sessions(device).values()):
        if not services.listening(device, session["protocol"]):
            _end(lab, device, session, "service_stopped")


def service_changed(lab, device, service, before, enabled):
    overrides = device.config.get("app_packages", {})
    if enabled and overrides.get(service) is False:
        overrides[service] = True
        _event(lab, device, "package_installed", service)
    if before == enabled:
        return
    expire(lab)
    _event(lab, device, "service_enabled" if enabled else "service_disabled", service)
    if not enabled:
        for session in list(_sessions(device).values()):
            if session["protocol"] == service:
                _end(lab, device, session, "service_stopped")


def package_supported(device, package):
    if package in ("http", "https"):
        return services.web_endpoint(device)
    if package in ("dns", "radius", "syslog"):
        return device.kind == "server"
    return device.kind in ("pc", "server", "router", "switch") and not device.config.get("passive")


def installed(device, package):
    overrides = device.config.get("app_packages", {})
    if package in overrides:
        return overrides[package]
    return (package in device.config.get("services", {})
            or package == "http" and services.web_endpoint(device)
            or package == "dns" and device.dns_enabled)


def _package(lab, device, body):
    package, operation = body.get("package"), body.get("operation")
    if not isinstance(package, str) or package not in PACKAGES or not package_supported(device, package):
        raise LabError("application is unavailable for this device")
    if operation not in PACKAGE_OPERATIONS:
        raise LabError("unknown application operation")
    present = installed(device, package)
    if operation == "install":
        if not present:
            device.config.setdefault("app_packages", {})[package] = True
            _event(lab, device, "package_installed", package)
    elif operation == "remove":
        if present:
            services.apply(lab, {"device": device.name, "action": "service", "service": package, "enabled": False})
            device.config.setdefault("app_packages", {})[package] = False
            _event(lab, device, "package_removed", package)
    else:
        if not present:
            raise LabError("install the application first")
        services.apply(lab, {"device": device.name, "action": "service", "service": package,
                             "enabled": operation == "start"})
    return {"ok": True, "device": device.name, "package": package, "installed": installed(device, package),
            "running": services.listening(device, package)}


def _touch(lab, session):
    now = lab.simulation["master_time"]
    session["last_activity"] = now
    session["expires_at"] = now + session["timeout"]
    due = lab._next_session_expiry
    if due is None or session["expires_at"] < due:
        lab._next_session_expiry = session["expires_at"]


def open_parameters(body):
    source, target = body.get("device"), body.get("server")
    if not _text(source, 128) or not _text(target, 128):
        raise LabError("session requires a modeled client and server")
    protocol = body.get("protocol", "ssh")
    if protocol not in REMOTE_PROTOCOLS:
        raise LabError("session protocol must be SSH or Telnet")
    if not _text(body.get("username"), 64) or not _text(body.get("password"), 128):
        raise LabError("session requires a valid username and password")
    return source, target, protocol, integer(body.get("timeout", SESSION_TIMEOUT), 5, 3600)


def open_session(lab, body):
    from .authentication import remote_login

    source, target, protocol, timeout = open_parameters(body)
    lab._device(source)
    destination, address = services.endpoint(lab, target)
    expire(lab)
    occupied = {session["source_port"] for device in lab.devices.values()
                for session in _sessions(device).values() if session["source"] == source}
    if len(occupied) >= SESSION_LIMIT:
        raise LabError("client session limit reached")
    port = next(port for port in range(49152, 49152 + SESSION_LIMIT) if port not in occupied)
    # Check the configured destination's capacity before producing authentication evidence.
    if len(_sessions(destination)) >= SESSION_LIMIT:
        raise LabError("server session limit reached")
    login = remote_login(lab, body, source_port=port)
    if not login["ok"]:
        return {"ok": False, "outcome": login["outcome"], "reason": login["reason"], "session": None,
                "authentication_packet": (login["endpoint_log"] or {}).get("packet_sequence")}
    device = lab._device(login["target"])
    receipt = login["endpoint_log"]
    if len(_sessions(device)) >= SESSION_LIMIT:
        return {"ok": False, "outcome": "server_session_limit", "session": None,
                "authentication_packet": receipt["packet_sequence"]}
    session = {"id": "session_" + uuid4().hex, "source": source, "protocol": protocol,
               "username": receipt["username"], "source_ip": lab._source_ip_for_destination(source, address),
               "destination_ip": address, "source_port": port, "destination_port": services.PORTS[protocol][1],
               "opened_at": receipt["sim_time"], "timeout": timeout, "authentication_packet": receipt["packet_sequence"]}
    _touch(lab, session)
    _data(device)["sessions"][session["id"]] = session
    _event(lab, device, "session_opened", protocol, session=session)
    return {"ok": True, "outcome": "established", "session": {**session, "target": device.name}}


def session_for(lab, actor, body):
    server, ident = body.get("server"), body.get("session_id")
    if not isinstance(server, str) or not isinstance(ident, str) or not SESSION_ID.fullmatch(ident):
        raise LabError("supply the session ID and its modeled server name")
    device = lab._device(server)
    expire(lab)
    session = _sessions(device).get(ident)
    if session is None or actor not in (device.name, session["source"]):
        raise LabError("session is unavailable to this device")
    if body["action"] == "runtime_session_probe" and actor != session["source"]:
        raise LabError("the session client must send the keepalive")
    return device, session


def _session_action(lab, actor, body):
    device, session = session_for(lab, actor.name, body)
    if body["action"] == "runtime_session_close":
        _end(lab, device, session, "closed_by_server" if actor.name == device.name else "closed_by_client")
        return {"ok": True, "session_id": session["id"], "outcome": "closed"}
    return probe_session(lab, device, session)


def find_session(device, ident):
    return _sessions(device).get(ident)


def probe_session(lab, device, session):
    """Exchange one modeled keepalive using the authenticated socket's endpoints."""
    ident, source, address, protocol = (session[key] for key in ("id", "source", "destination_ip", "protocol"))
    details = {}
    try:
        # The socket must still use its original addresses and destination device.
        origin = lab._source_ip_for_destination(source, address)
        if origin != session["source_ip"]:
            details = {"stage": "source", "reason": {"code": "session_address_changed", "device": source}}
            raise LabError("session source address changed")
        target, _ = services.transit(lab, source, address, protocol, diagnostic=details,
                                     source_port=session["source_port"])
        if target.name != device.name:
            details = {"stage": "target", "reason": {"code": "session_address_changed", "device": device.name}}
            raise LabError("session destination changed")
    except (LabError, ValueError):
        _end(lab, device, session, "transport_lost")
        reason = details.get("reason") or {"code": "transport_unreachable", "device": device.name}
        return {"ok": False, "outcome": "closed", "session_id": ident,
                "reason": {**reason, "stage": details.get("stage", "target")}}
    if ident not in _sessions(device):
        return {"ok": False, "outcome": "closed", "session_id": ident,
                "reason": {"code": "idle_timeout", "stage": "session", "device": device.name}}
    _touch(lab, session)
    return {"ok": True, "outcome": "established", "session": {**session, "target": device.name}}


def validate_action_fields(body):
    operation = body.get("action")
    if not isinstance(operation, str) or operation not in RUNTIME_ACTIONS or body.keys() - {"device", "action", *RUNTIME_ACTIONS[operation]}:
        raise LabError("unexpected runtime action fields")
    return operation


def action(lab, body):
    operation = validate_action_fields(body)
    device = lab._device(body.get("device"))
    if operation == "runtime_package":
        return _package(lab, device, body)
    if operation == "runtime_session_open":
        return open_session(lab, body)
    return _session_action(lab, device, body)


def _activities(lab, name, processes, connections):
    from .simulation import MAX_EVENTS

    window = 10
    cutoff = lab.simulation["master_time"] - window
    rows = lab.simulation["events"]
    tx = rx = local = 0
    for event in reversed(rows):
        if event.get("master_time", 0) < cutoff:
            break
        sent, received = event.get("source") == name, event.get("destination") == name
        local += sent and received
        tx += sent and not received
        rx += received and not sent
    memory = 16 + 4 * sum(process["running"] for process in processes) + len(connections)
    return {"window_seconds": window, "tx_events": tx, "rx_events": rx, "local_events": local,
            "trace_window_truncated": len(rows) >= MAX_EVENTS and rows[0].get("master_time", 0) > cutoff,
            "modeled_cpu_percent": min(100, round((tx + rx + local) * 0.2 / window, 2)),
            "modeled_memory_mib": memory if lab.devices[name].powered else 0}


def view(lab, name, *, accounts=True):
    device = lab._device(name)
    now = lab.simulation["master_time"]
    processes = []
    listeners = []
    applications = []
    addresses = [str(interface.ipv4.ip) for interface in device.interfaces.values() if interface.ip]
    for service, (transport, port) in services.PORTS.items():
        running = services.listening(device, service)
        present = installed(device, service)
        if service in PACKAGES and package_supported(device, service):
            applications.append({"id": service, "label": PACKAGES[service], "installed": present, "running": running})
        if running or present:
            processes.append({"id": "service:" + service, "service": service, "running": running})
        if running and port:
            listeners.append({"service": service, "transport": transport, "port": port, "addresses": addresses})
    connections = []
    for target in lab.devices.values():
        for session in _sessions(target).values():
            if session["expires_at"] > now and name in (target.name, session["source"]):
                connections.append({**session, "target": target.name})
    workers = [{"id": session["id"], "service": session["protocol"], "running": True}
               for session in connections if session["target"] == name]
    result = {"ok": True, "device": name, "powered": device.powered, "time": now, "applications": applications,
              "processes": processes + workers, "listeners": listeners, "connections": connections,
              "events": deepcopy(device.runtime["events"]) if device.runtime else [],
              "activity": _activities(lab, name, processes, connections)}
    if accounts:
        result["accounts"] = [{"username": username, "privilege": settings.get("privilege", 1)}
                              for username, settings in device.config.get("users", {}).items()]
    return result


def schema():
    return {"version": 1, "read": "GET /api/device-runtime?device=NAME", "action": "POST /api/device-runtime/action",
            "actions": RUNTIME_ACTIONS, "packages": PACKAGES, "package_operations": PACKAGE_OPERATIONS,
            "session_limit_per_endpoint": SESSION_LIMIT, "endpoint_event_limit": EVENT_LIMIT}


def _time(value):
    return type(value) in (int, float) and 0 <= value <= 1e12 and math.isfinite(value)


def _text(value, limit):
    return isinstance(value, str) and 1 <= len(value) <= limit and value.isprintable()


def _identifier(value):
    return isinstance(value, str) and bool(SESSION_ID.fullmatch(value))


def validate_saved(raw):
    if raw is None:
        return None
    if (not isinstance(raw, dict) or set(raw) != {"version", "sessions", "events", "next_event"}
            or type(raw["version"]) is not int or raw["version"] != 1
            or not isinstance(raw["sessions"], dict) or len(raw["sessions"]) > SESSION_LIMIT
            or not isinstance(raw["events"], list) or len(raw["events"]) > EVENT_LIMIT
            or type(raw["next_event"]) is not int or not 1 <= raw["next_event"] <= 10**12):
        raise LabError("invalid saved device runtime")
    fields = {"id", "source", "protocol", "username", "source_ip", "destination_ip", "source_port", "destination_port",
              "opened_at", "last_activity", "expires_at", "timeout", "authentication_packet"}
    for ident, session in raw["sessions"].items():
        if (not _identifier(ident) or not isinstance(session, dict) or set(session) != fields
                or session["id"] != ident or not _text(session["source"], 128) or not _text(session["username"], 64)
                or session["protocol"] not in REMOTE_PROTOCOLS
                or type(session["source_port"]) is not int or not 49152 <= session["source_port"] < 49152 + SESSION_LIMIT
                or session["destination_port"] != services.PORTS[session["protocol"]][1]
                or not all(_time(session[key]) for key in ("opened_at", "last_activity", "expires_at"))
                or not session["opened_at"] <= session["last_activity"] < session["expires_at"]
                or type(session["timeout"]) is not int or not 5 <= session["timeout"] <= 3600
                or session["expires_at"] != session["last_activity"] + session["timeout"]
                or type(session["authentication_packet"]) is not int or session["authentication_packet"] < 1):
            raise LabError("invalid saved runtime session")
        for key in ("source_ip", "destination_ip"):
            if not isinstance(session[key], str):
                raise LabError("invalid saved runtime socket address")
            IPv4Address(session[key])
    previous = 0
    common = {"id", "time", "kind", "service", "reason"}
    for event in raw["events"]:
        if (not isinstance(event, dict) or not common <= event.keys()
                or type(event["id"]) is not int or not previous < event["id"] < raw["next_event"]
                or not _time(event["time"]) or not isinstance(event["service"], str)):
            raise LabError("invalid saved runtime event")
        previous = event["id"]
        if event["kind"] in ("session_opened", "session_closed"):
            if (set(event) != common | {"session_id", "source", "username", "authentication_packet"}
                    or not _identifier(event["session_id"]) or not _text(event["source"], 128)
                    or not _text(event["username"], 64) or type(event["authentication_packet"]) is not int
                    or event["authentication_packet"] < 1 or event["service"] not in REMOTE_PROTOCOLS
                    or (event["kind"] == "session_closed" and not _text(event["reason"], 64))):
                raise LabError("invalid saved runtime session event")
        elif (set(event) != common or event["reason"] is not None
              or event["kind"] not in ("service_enabled", "service_disabled", "package_installed", "package_removed")):
            raise LabError("invalid saved runtime event")
    return deepcopy(raw)


def validate_connections(lab):
    identities, sockets = set(), set()
    for target in lab.devices.values():
        for ident, session in _sessions(target).items():
            socket = session["source"], session["source_port"]
            if socket[0] not in lab.devices or ident in identities or socket in sockets:
                raise LabError("saved runtime session has an invalid peer or socket")
            identities.add(ident)
            sockets.add(socket)
