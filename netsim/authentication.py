"""Modeled remote authentication with correlated endpoint and syslog evidence."""

import math

from .device_services import _service_headers, emit_log, endpoint, service, transit
from .model import LabError


LOG_LIMIT = 64
REMOTE_PROTOCOLS = ("ssh", "telnet")
AAA_PROTOCOLS = ("radius", "tacacs")
ENDPOINT_OUTCOMES = ("accepted", "credentials_rejected", "client_rejected", "identity_unavailable")


def _record(lab, server, client, protocol, username, outcome, *, headers=None):
    lab._packet_event(protocol.upper(), server.name, client, f"Authentication response: {outcome}",
                      outcome == "accepted", headers=headers)
    row = {"sim_time": lab.simulation["master_time"], "target": server.name,
           "client": client, "protocol": protocol, "username": username, "outcome": outcome,
           "packet_sequence": lab.packet_counter}
    rows = server.config.setdefault("authentication_log", [])
    rows.append(row)
    del rows[:-LOG_LIMIT]
    if server.config.get("syslog_host"):
        emit_log(lab, server.name, f"{protocol.upper()} authentication {outcome} for {username} from {client}",
                 evidence={"kind": "authentication", **row})
    return row.copy()


def _reach(lab, source, name, protocol, *, source_port=1025):
    """Distinguish a reached application from a failed transport or listener."""
    diagnostic = {}
    try:
        target, ip = transit(lab, source, name, protocol, diagnostic=diagnostic, source_port=source_port)
    except LabError:
        if "reason" not in diagnostic:
            raise
        reason = diagnostic.get("reason") or {"code": "transport_unreachable"}
        return None, None, {**reason, "stage": diagnostic["stage"]}
    return target, ip, None


def _identity(lab, client, name, protocol, shared_secret, username, password):
    try:
        server, ip, reason = _reach(lab, client, name, protocol)
    except (LabError, ValueError):
        return "identity_unavailable", None, {"code": "destination_unassigned", "stage": "target"}
    if reason is not None:
        return "identity_unavailable", None, reason
    config = service(server, protocol)
    source_ip = lab._source_ip_for_destination(client, ip)
    registered = config.get("clients", {}).get(source_ip)
    if not registered or registered.get("secret") != shared_secret:
        outcome = "client_rejected"
    else:
        outcome = _check_credentials(config.get("users", {}), username, password)
    return outcome, _record(lab, server, client, protocol, username, outcome), None


def _check_credentials(users, username, password):
    user = users.get(username)
    return "accepted" if user and user.get("password") == password else "credentials_rejected"


def remote_login(lab, body, *, source_port=1025):
    """Attempt one configured simulated login. No shell or live socket is opened."""
    source, target = body.get("device"), body.get("server")
    protocol = body.get("protocol", "ssh")
    username, password = body.get("username"), body.get("password")
    if not isinstance(source, str) or not isinstance(target, str) or protocol not in REMOTE_PROTOCOLS:
        raise LabError("remote login requires modeled endpoints and SSH or Telnet")
    if not _text(username, 64) or not _text(password, 128):
        raise LabError("remote login requires a valid username and password")
    lab._device(source)
    destination, _ = endpoint(lab, target)
    server, address, reason = _reach(lab, source, target, protocol, source_port=source_port)
    if reason is not None:
        return {"ok": False, "source": source, "target": destination.name, "protocol": protocol,
                "outcome": "not_authenticated", "reason": reason,
                "packet_sequence": lab.packet_counter, "endpoint_log": None, "identity_log": None}

    config = server.config
    identity_log = None
    if config.get("aaa_server"):
        identity_protocol = config.get("aaa_protocol", "radius")
        if identity_protocol not in AAA_PROTOCOLS:
            raise LabError("remote login requires RADIUS or TACACS for central authentication")
        outcome, identity_log, reason = _identity(lab, server.name, config["aaa_server"], identity_protocol,
                                                  config.get("aaa_secret"), username, password)
    else:
        outcome = _check_credentials(config.get("users", {}), username, password)
    row = _record(lab, server, source, protocol, username, outcome,
                  headers=_service_headers(lab, source, address, protocol, True, source_port))
    return {"ok": outcome == "accepted", "source": source, "target": server.name, "protocol": protocol,
            "outcome": outcome, "reason": reason, "packet_sequence": row["packet_sequence"],
            "endpoint_log": row, "identity_log": identity_log}


def _text(value, limit):
    return isinstance(value, str) and 1 <= len(value) <= limit and value.isprintable()


def validate_log(rows):
    if not isinstance(rows, list) or len(rows) > LOG_LIMIT:
        raise LabError("invalid authentication log")
    fields = {"sim_time", "target", "client", "protocol", "username", "outcome", "packet_sequence"}
    for row in rows:
        if (not isinstance(row, dict) or set(row) != fields
                or type(row["sim_time"]) not in (int, float) or not 0 <= row["sim_time"] <= 1e12
                or not math.isfinite(row["sim_time"])
                or row["protocol"] not in REMOTE_PROTOCOLS + AAA_PROTOCOLS or row["outcome"] not in ENDPOINT_OUTCOMES
                or not _text(row["client"], 128) or not _text(row["target"], 128) or not _text(row["username"], 64)
                or type(row["packet_sequence"]) is not int or row["packet_sequence"] < 1):
            raise LabError("invalid authentication log entry")
