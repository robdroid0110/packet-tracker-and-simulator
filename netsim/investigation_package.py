"""Validation and reference content for versioned native SOC challenges."""

import json
import re
from copy import deepcopy
from ipaddress import IPv4Address, IPv4Network

from . import enterprise_reference as reference, investigation_assessment, network_intent
from .acl_ports import normalize
from .device_services import PORTS, apply
from .enterprise_workload import apply_change, host_ip, static_route
from .model import LabError
from .runtime import REMOTE_PROTOCOLS
from .simulation import label
from .workspace_tools import read_lab


FORMAT = "packet-tracker.investigation"
VERSION = 1
ROLES = ("soc", "networking")
MAX_PACKAGE_BYTES = 2_000_000
MAX_TIME = 86_400
MAX_START = 90
MAX_JOBS = 48
MAX_CHANGES = 12
MAX_EDITABLE = 16
MAX_RECOVERY_CHECKS = 12
DIFFICULTIES = ("beginner", "intermediate", "advanced")
MAX_OBJECTIVES = 8
MAX_HINTS = 12
MAX_HINT_COST = 100
REFERENCE_PROFILES = {"policy": "Reference investigation", "session": "Session investigation",
                      "routing": "Routing investigation", "interface": "Interface investigation",
                      "dns": "DNS investigation"}
JOB_FIELDS = {
    "login": ({"username", "password"}, set()),
    "session": ({"username", "password"}, {"protocol", "timeout"}),
    "http": (set(), {"hostname", "path"}),
    "dns": ({"hostname"}, set()),
    "snmp": ({"community"}, set()),
    "transport": ({"service"}, set()),
}
CHANGE_FIELDS = {
    "acl_rule": ({"acl", "action", "protocol", "source", "destination", "sequence"},
                 {"source_port", "destination_port"}),
    "interface_state": ({"interface", "up"}, set()),
    "service_state": ({"service", "enabled"}, set()),
    "static_route": ({"network", "next_hop"}, set()),
}


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not required <= value.keys() or value.keys() - required - set(optional):
        raise LabError("missing or unexpected investigation fields")


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise LabError(f"expected an integer from {low} to {high}")
    return value


def boolean(value):
    if type(value) is not bool:
        raise LabError("expected a boolean")


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", value):
        raise LabError("expected an investigation identifier")
    return value


def service_name(value):
    name = label(value, 32)
    if name not in PORTS:
        raise LabError("unknown modeled service")
    return name


def route_prefix(value):
    return str(IPv4Network(label(value, 32), strict=False))


def finding_spec(lab, body):
    """Normalize the affected component in both author rubrics and participant findings."""
    components = {"interface", "service", "route"} & body.keys()
    if len(components) != 1:
        raise LabError("identify exactly one affected interface, service or route")
    device = lab._device(label(body["device"], 64))
    if "service" in body:
        return {"device": device.name, "service": service_name(body["service"])}
    if "route" in body:
        if device.kind != "router":
            raise LabError("a static route finding requires a router")
        return {"device": device.name, "route": route_prefix(body["route"])}
    interface = label(body["interface"], 64)
    lab._iface(device.name, interface)
    return {"device": device.name, "interface": interface}


def editable_change(manifest, change):
    if change["kind"] == "acl_rule":
        return {"device": change["device"], "name": change["acl"]} in manifest["editable_acls"]
    if change["kind"] == "service_state":
        return {"device": change["device"], "service": change["service"]} in manifest.get("editable_services", [])
    if change["kind"] == "static_route":
        return {"device": change["device"], "network": change["network"]} in manifest.get("editable_routes", [])
    if change["kind"] == "interface_state":
        return {"device": change["device"], "interface": change["interface"]} in manifest.get("editable_interfaces", [])
    return False


def change_spec(lab, value):
    if not isinstance(value, dict) or not isinstance(value.get("kind"), str) or value["kind"] not in CHANGE_FIELDS:
        raise LabError("unknown modeled change")
    kind = value["kind"]
    required, optional = CHANGE_FIELDS[kind]
    fields(value, {"kind", "device"} | required, optional)
    device = lab._device(label(value["device"], 64))
    if kind == "acl_rule":
        if device.kind != "router" or label(value["acl"], 64) not in device.acls:
            raise LabError("modeled change requires an existing router ACL")
        if value["action"] not in ("permit", "deny") or value["protocol"] not in ("ip", "icmp", "tcp", "udp"):
            raise LabError("invalid ACL action or protocol")
        for field in ("source", "destination"):
            network = label(value[field], 32)
            if network != "any":
                IPv4Network(network, strict=False)
        integer(value["sequence"], 1, 65535)
        for field in ("source_port", "destination_port"):
            if value.get(field) is not None:
                if value["protocol"] not in ("tcp", "udp"):
                    raise LabError("ACL ports require TCP or UDP")
                normalize(value[field])
    elif kind == "interface_state":
        lab._iface(device.name, label(value["interface"], 64))
        boolean(value["up"])
    elif kind == "service_state":
        service_name(value["service"])
        boolean(value["enabled"])
    elif kind == "static_route":
        network = route_prefix(value["network"])
        return {**value, "network": network, "next_hop": str(IPv4Address(label(value["next_hop"], 15)))}
    return value


def _job_spec(lab, job):
    if not isinstance(job, dict) or not isinstance(job.get("kind"), str) or job["kind"] not in JOB_FIELDS:
        raise LabError("unknown workload probe")
    kind = job["kind"]
    required, optional = JOB_FIELDS[kind]
    fields(job, {"id", "kind", "label", "source", "target", "offset"} | required,
           {"interval", "alert_after", "manual"} | optional)
    identifier(job["id"])
    label(job["label"], 100)
    for key in ("source", "target"):
        device = lab._device(label(job[key], 64))
        host_ip(lab, device.name)
    integer(job["offset"], 0, MAX_TIME)
    if "interval" in job:
        integer(job["interval"], 10, 3600)
    if "alert_after" in job:
        integer(job["alert_after"], 1, 5)
        if "interval" not in job:
            raise LabError("alert thresholds require a recurring probe")
    if "manual" in job:
        boolean(job["manual"])
    for name, limit in (("username", 64), ("password", 128), ("community", 128)):
        if name in job:
            label(job[name], limit)
    if "hostname" in job:
        lab._valid_dns_name(job["hostname"])
    if "path" in job:
        lab._validate_http_path(job["path"])
    if kind == "transport":
        service_name(job["service"])
    if kind == "session":
        if job.get("protocol", "ssh") not in REMOTE_PROTOCOLS:
            raise LabError("session probe requires SSH or Telnet")
        if "timeout" in job:
            integer(job["timeout"], 5, 3600)


def _network(raw):
    # A package imports the design, not a previous run's data or pending jobs.
    if not isinstance(raw, dict) or not isinstance(raw.get("devices"), dict) or not isinstance(raw.get("links"), list):
        raise LabError("challenge requires a native network snapshot")
    if not 3 <= len(raw["devices"]) <= 75 or len(raw["links"]) > 200:
        raise LabError("challenge supports 3–75 devices and up to 200 links")
    design = {k: deepcopy(raw[k]) for k in ("devices", "links", "notes") if k in raw}
    for name, device in design["devices"].items():
        label(name, 64)
        if not isinstance(device, dict) or not isinstance(device.get("config", {}), dict):
            raise LabError("invalid challenge device")
        for field in ("arp_table", "mac_table", "nat_sessions", "runtime"):
            device.pop(field, None)
        for field in ("logs", "http_access_log", "dns_query_log", "authentication_log", "terminal_sessions", "management_sessions"):
            device.get("config", {}).pop(field, None)
        services = device.get("config", {}).get("services", {})
        for service, state in services.items():
            if isinstance(state, dict):
                if service == "syslog":
                    state.pop("records", None)
                if service == "dns":
                    state.pop("cache", None)
    return read_lab(design)


def _hint_specs(raw):
    if "difficulty" in raw and raw["difficulty"] not in DIFFICULTIES:
        raise LabError("unknown investigation difficulty")
    objectives = raw.get("objectives", [])
    if not isinstance(objectives, list) or len(objectives) > MAX_OBJECTIVES:
        raise LabError(f"enter up to {MAX_OBJECTIVES} participant objectives")
    for objective in objectives:
        label(objective, 180)
    hints = raw.get("hints", [])
    if not isinstance(hints, list) or len(hints) > MAX_HINTS:
        raise LabError(f"enter up to {MAX_HINTS} workstation hints")
    seen = set()
    normalized = []
    for hint in hints:
        fields(hint, {"id", "role", "title", "text"}, {"after", "cost"})
        ident = identifier(hint["id"])
        if ident in seen or hint["role"] not in ROLES:
            raise LabError("use unique hint IDs and a supported workstation role")
        seen.add(ident)
        label(hint["title"], 100)
        text = hint["text"]
        if not isinstance(text, str) or not text.strip() or len(text) > 600 or any(ord(c) < 32 and c != "\n" for c in text):
            raise LabError("enter hint text of up to 600 printable characters")
        after = integer(hint.get("after", 0), 0, MAX_TIME - raw["start_at"])
        cost = integer(hint.get("cost", 0), 0, MAX_HINT_COST)
        normalized.append({**hint, "after": after, "cost": cost})
    return normalized


def validate(raw):
    """Return an independent clean lab and a validated, private scenario manifest."""
    fields(raw, {"format", "version", "title", "brief", "network", "workstations", "editable_acls",
                 "jobs", "changes", "start_at", "rubric"},
           {"zones", "editable_services", "editable_routes", "editable_interfaces", "reference_repair",
            "difficulty", "objectives", "hints"})
    if raw["format"] != FORMAT or type(raw["version"]) is not int or raw["version"] != VERSION:
        raise LabError("unsupported investigation package format or version")
    label(raw["title"], 100)
    if not isinstance(raw["brief"], str) or not raw["brief"].strip() or len(raw["brief"]) > 2400:
        raise LabError("enter a participant brief of up to 2400 characters")
    integer(raw["start_at"], 0, MAX_START)
    hints = _hint_specs(raw)
    lab = _network(raw["network"])
    fields(raw["workstations"], set(ROLES))
    for workstation in raw["workstations"].values():
        if lab._device(label(workstation, 64)).kind != "pc":
            raise LabError("investigation workstation requires a PC")
    if len(set(raw["workstations"].values())) != len(ROLES):
        raise LabError("choose separate SOC and networking workstations")
    zones = raw.get("zones", {})
    if not isinstance(zones, dict) or zones.keys() - lab.devices.keys():
        raise LabError("zones must refer to modeled devices")
    for zone in zones.values():
        label(zone, 64)

    acls = raw["editable_acls"]
    if not isinstance(acls, list) or len(acls) > MAX_EDITABLE:
        raise LabError("choose up to 16 editable router ACLs")
    for acl in acls:
        fields(acl, {"device", "name"})
        device = lab._device(label(acl["device"], 64))
        if device.kind != "router" or label(acl["name"], 64) not in device.acls:
            raise LabError("editable ACL does not exist on a router")

    editable = raw.get("editable_services", [])
    if not isinstance(editable, list) or len(editable) > MAX_EDITABLE:
        raise LabError("choose up to 16 editable services")
    service_targets = set()
    for item in editable:
        fields(item, {"device", "service"})
        device = lab._device(label(item["device"], 64))
        service = service_name(item["service"])
        if service not in device.config.get("services", {}) or device.config.get("app_packages", {}).get(service) is False:
            raise LabError("editable service must already be configured and available on the device")
        service_targets.add((device.name, service))
    if len(service_targets) != len(editable):
        raise LabError("duplicate editable service")

    routes = raw.get("editable_routes", [])
    if not isinstance(routes, list) or len(routes) > MAX_EDITABLE:
        raise LabError("choose up to 16 editable static routes")
    route_targets = set()
    normalized_routes = []
    for item in routes:
        fields(item, {"device", "network"})
        name, network = label(item["device"], 64), route_prefix(item["network"])
        static_route(lab, name, network)
        if (name, network) in route_targets:
            raise LabError("duplicate editable static route")
        route_targets.add((name, network))
        normalized_routes.append({"device": name, "network": network})

    interfaces = raw.get("editable_interfaces", [])
    if not isinstance(interfaces, list) or len(interfaces) > MAX_EDITABLE:
        raise LabError("choose up to 16 editable interfaces")
    interface_targets = set()
    for item in interfaces:
        fields(item, {"device", "interface"})
        name, port = label(item["device"], 64), label(item["interface"], 64)
        lab._iface(name, port)
        if (name, port) in interface_targets:
            raise LabError("duplicate editable interface")
        interface_targets.add((name, port))

    jobs = raw["jobs"]
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= MAX_JOBS:
        raise LabError("enter 1–48 modeled workload probes")
    for job in jobs:
        _job_spec(lab, job)
    by_id = {job["id"]: job for job in jobs}
    if len(by_id) != len(jobs):
        raise LabError("duplicate workload probe ID")
    if any(job.get("manual") and job["source"] not in raw["workstations"].values() for job in jobs):
        raise LabError("manual probes must originate at an authorized workstation")

    changes = raw["changes"]
    if not isinstance(changes, list) or len(changes) > MAX_CHANGES:
        raise LabError("enter at most 12 modeled configuration changes")
    trial = deepcopy(lab)
    for item in changes:
        fields(item, {"offset", "change"})
        integer(item["offset"], 1, MAX_TIME)
    normalized_changes = []
    for item in sorted(changes, key=lambda row: row["offset"]):
        change = change_spec(trial, item["change"])
        apply_change(trial, change)
        normalized_changes.append({"offset": item["offset"], "change": change})
    repair = raw.get("reference_repair", [])
    if not isinstance(repair, list) or len(repair) > MAX_CHANGES:
        raise LabError("enter at most 12 reference repair changes")
    normalized_repair = []
    scope = {**raw, "editable_routes": normalized_routes}
    for item in repair:
        change = change_spec(trial, item)
        if not editable_change(scope, change):
            raise LabError("reference repair must use a participant-editable ACL, service, route or interface")
        apply_change(trial, change)
        normalized_repair.append(change)

    rubric = raw["rubric"]
    fields(rubric, {"affected", "control", "device", "recovery_checks"},
           {"interface", "service", "route", "intents", "weights"})
    affected, control = identifier(rubric["affected"]), identifier(rubric["control"])
    if affected == control or affected not in by_id or control not in by_id or not by_id[affected].get("alert_after"):
        raise LabError("rubric requires an alerted probe and an independent control")
    finding = finding_spec(lab, rubric)
    recovery = rubric["recovery_checks"]
    if not isinstance(recovery, dict) or not 1 <= len(recovery) <= MAX_RECOVERY_CHECKS or recovery.get(affected) != "success":
        raise LabError("recovery must include a success check for the affected service")
    for job_id, expect in recovery.items():
        if job_id not in by_id or expect not in ("success", "policy_denied"):
            raise LabError("unknown recovery probe or outcome")
    if not any(expect == "policy_denied" for expect in recovery.values()):
        raise LabError("include a denied control in the recovery policy")
    network_intent.validate(rubric.get("intents", []), by_id, lab.devices)
    weights = investigation_assessment.weights(rubric.get("weights", {}))

    manifest = deepcopy({key: value for key, value in raw.items() if key != "network"})
    manifest["editable_routes"] = normalized_routes
    manifest["changes"] = deepcopy(normalized_changes)
    if "reference_repair" in raw:
        manifest["reference_repair"] = deepcopy(normalized_repair)
    if "hints" in raw:
        manifest["hints"] = hints
    if "weights" in rubric:
        manifest["rubric"]["weights"] = weights
    manifest["rubric"].update(finding)
    return lab, manifest


def export_package(raw):
    lab, manifest = validate(raw)
    snapshot = lab.to_dict()
    challenge = {**manifest, "network": {key: snapshot[key] for key in ("devices", "links", "notes")}}
    request = json.dumps({"action": "validate", "challenge": challenge}, allow_nan=False)
    if len(request) > MAX_PACKAGE_BYTES:
        raise LabError("the normalized challenge exceeds the package size limit")
    return {"ok": True, "challenge": challenge}


def reference_package(profile="policy"):
    if not isinstance(profile, str) or profile not in REFERENCE_PROFILES:
        raise LabError("unknown reference investigation profile")
    lab, inventory = reference.build(partner_paths=profile == "routing")
    apply(lab, {"device": reference.AAA, "action": "service_user", "service": "radius",
                "username": "ops-health", "password": "modeled-health-account"})
    jobs = []

    def job(ident, kind, name, source, target, offset, **options):
        jobs.append({"id": ident, "kind": kind, "label": name, "source": source,
                     "target": target, "offset": offset, **options})

    for index, (device, data) in enumerate(inventory.items()):
        zone = data["zone"]
        if data["kind"] != "pc" or zone == "External":
            continue
        website = {"Finance": "FIN-APP", "HR": "HR-APP"}.get(zone, "INTRANET")
        job(f"employee-{device}", "http", f"{zone} application activity", device, website, index * 3 % 60,
            interval=75, hostname=inventory[website]["dns_name"])
    auth = {"username": "ops-health", "password": "modeled-health-account"}
    job("jump-soc", "login", "SOC management sign-in", "SOC-01", reference.JUMP, 1,
        interval=12, alert_after=2, manual=True, **auth)
    job("jump-it", "login", "IT management sign-in", "IT-01", reference.JUMP, 4, interval=12, **auth)
    job("jump-net", "login", "Networking management sign-in", "NET-01", reference.JUMP, 7,
        interval=20, manual=True, **auth)
    job("expired-client", "login", "Scheduled legacy client sign-in", "NET-01", reference.JUMP, 32,
        username="ops-health", password="modeled-stale-account-secret")
    job("http-soc", "http", "SOC intranet control", "SOC-01", "INTRANET", 3, interval=16, manual=True,
        hostname="intranet.enterprise.test")
    job("monitor-jump", "snmp", "Jump host SNMP health", reference.MONITOR, reference.JUMP, 6, interval=12,
        community="enterprise-monitor")
    job("partner", "http", "Partner portal traffic", "EXT-01", "PARTNER-PORTAL", 8, interval=20)
    for index, source in enumerate(("HR-01", "FIN-01", "EXT-01"), 1):
        job(f"restricted-{index}", "transport", "Management policy control", source, reference.JUMP,
            8 + index, interval=30, service="ssh")

    change = {"kind": "acl_rule", "device": reference.CORE, "acl": reference.SERVICES_ACL,
              "action": "deny", "protocol": "tcp", "source": inventory["SOC-01"]["ip"],
              "destination": inventory[reference.JUMP]["ip"], "sequence": reference.MGMT_RULE, "destination_port": 22}
    package = {
        "format": FORMAT, "version": VERSION, "title": "Enterprise SOC investigation",
        "brief": ("SOC staff report an interruption to approved management access. Investigate using the SOC "
                  "workstation and coordinate with Networking. Compare failed checks with independent healthy "
                  "activity, identify the device and interface involved, restore approved access while keeping "
                  "Finance, HR and External accounts outside the management boundary, then submit your evidence."),
        "network": lab.to_dict(), "workstations": {"soc": "SOC-01", "networking": "NET-01"},
        "zones": {name: info["zone"] for name, info in inventory.items()},
        "editable_acls": [{"device": name, "name": acl} for name in (reference.CORE, reference.FIREWALL)
                          for acl in lab.devices[name].acls],
        "jobs": jobs, "start_at": 51, "changes": [{"offset": 30, "change": change}],
        "reference_repair": [{**change, "action": "permit"}],
        "rubric": {"affected": "jump-soc", "control": "jump-it", "device": reference.CORE, "interface": "g0/0.70",
                   "recovery_checks": {"jump-soc": "success", "jump-it": "success", "http-soc": "success",
                                       "partner": "success", **{f"restricted-{i}": "policy_denied" for i in range(1, 4)}}},
    }
    if profile == "session":
        session_job = next(row for row in jobs if row["id"] == "jump-soc")
        session_job.update(kind="session", label="SOC management session")
        job("jump-path", "transport", "SOC management forwarding control", "SOC-01", reference.JUMP, 3,
            interval=12, service="ssh")
        change = {"kind": "service_state", "device": reference.JUMP, "service": "ssh", "enabled": False}
        package.update(
            title="Enterprise session investigation",
            brief=("SOC monitoring reports that an approved management session was interrupted. Compare the "
                   "session history, transport evidence and endpoint activity. Coordinate with Networking to "
                   "restore access while preserving segmentation, then submit the evidence."),
            editable_acls=[],
            editable_services=[{"device": name, "service": service} for name, service in (
                (reference.JUMP, "ssh"), (reference.JUMP, "snmp"), (reference.DNS, "dns"), ("INTRANET", "http")
            )],
            changes=[{"offset": 30, "change": change}], reference_repair=[{**change, "enabled": True}],
        )
        package["rubric"].pop("interface")
        package["rubric"].update(control="jump-path", device=reference.JUMP, service="ssh")
        package["rubric"]["recovery_checks"].update({"monitor-jump": "success", "jump-path": "success"})
    elif profile == "routing":
        job("partner-path", "transport", "SOC partner portal path", "SOC-01", "PARTNER-PORTAL", 2,
            service="http", interval=12, alert_after=2, manual=True)
        job("partner-soc", "http", "SOC partner portal request", "SOC-01", "PARTNER-PORTAL", 9, interval=20)
        job("partner-hr", "transport", "HR partner access control", "HR-01", "PARTNER-PORTAL", 16,
            service="http", interval=30)
        change = {"kind": "static_route", "device": reference.CORE,
                  "network": reference.PARTNER_NETWORK, "next_hop": "10.77.254.20"}
        package.update(
            title="Enterprise routing investigation",
            brief=("Internal monitoring reports that the approved partner portal workflow has stopped. "
                   "Compare its packet path with healthy activity, inspect the relevant configuration and coordinate "
                   "a repair with Networking. Confirm the restored forward and return paths and management boundaries."),
            editable_acls=[],
            editable_routes=[{"device": name, "network": network} for name, network in (
                (reference.CORE, reference.PARTNER_NETWORK), (reference.CORE, "0.0.0.0/0"),
                (reference.FIREWALL, reference.subnet(20)),
            )],
            changes=[{"offset": 30, "change": change}], reference_repair=[{**change, "next_hop": "10.77.254.2"}],
        )
        rubric = package["rubric"]
        rubric.pop("interface")
        rubric.update(affected="partner-path", control="partner", device=reference.CORE, route=reference.PARTNER_NETWORK)
        rubric["recovery_checks"].update({"partner-path": "success", "partner-soc": "success", "partner-hr": "policy_denied"})
        rubric["intents"] = [
            {"id": "partner-forward", "kind": "path", "label": "Partner request uses approved routers",
             "job": "partner-path", "direction": "forward", "through": [reference.CORE, reference.FIREWALL],
             "avoids": [reference.MAINTENANCE_RELAY]},
            {"id": "partner-reply", "kind": "path", "label": "Partner reply returns through the firewall",
             "job": "partner-path", "direction": "reply", "through": [reference.FIREWALL, reference.CORE]},
            {"id": "partner-listener", "kind": "listener", "label": "Partner HTTP listener is active",
             "device": "PARTNER-PORTAL", "service": "http", "listening": True},
        ]
    elif profile == "interface":
        job("finance-path", "transport", "Finance application path", "FIN-01", "FIN-APP", 2,
            interval=12, alert_after=2, service="http")
        job("finance-web", "http", "Finance application request", "FIN-01", "FIN-APP", 8,
            interval=20, hostname=inventory["FIN-APP"]["dns_name"])
        job("finance-data", "transport", "Finance application to records", "FIN-APP", "FIN-DATA", 10,
            interval=24, service="http")
        device = "FIN-SVC-SW"
        ports = ("fa0/1", "fa0/2", "g0/1")
        change = {"kind": "interface_state", "device": device, "interface": ports[0], "up": False}
        package.update(
            title="Enterprise interface investigation",
            brief=("Finance's application checks are failing. Compare the affected flow with healthy activity, "
                   "then use the packet capture and interface events to coordinate recovery with Networking. "
                   "Keep the management access restrictions and validate the application and records paths."),
            editable_acls=[],
            editable_interfaces=[{"device": device, "interface": port} for port in ports],
            changes=[{"offset": 30, "change": change}], reference_repair=[{**change, "up": True}],
        )
        rubric = package["rubric"]
        rubric.update(affected="finance-path", control="partner", device=device, interface=ports[0])
        rubric["recovery_checks"].update(dict.fromkeys(("finance-path", "finance-web", "finance-data"), "success"))
        rubric["intents"] = [
            {"id": f"finance-link-{index}", "kind": "interface", "label": f"Finance services {port} is operational",
             "device": device, "interface": port, "admin_up": True, "operational_up": True}
            for index, port in enumerate(ports, 1)
        ]
    elif profile == "dns":
        hostname = "portal.enterprise.test"
        apply(lab, {"device": reference.DNS, "action": "dns_record", "type": "CNAME", "name": hostname,
                    "value": inventory["INTRANET"]["dns_name"], "ttl": 91})
        job("dns-soc", "dns", "SOC portal lookup", "SOC-01", "INTRANET", 2,
            hostname=hostname, interval=12, alert_after=2, manual=True)
        job("dns-it", "dns", "IT portal lookup control", "IT-01", "INTRANET", 5,
            hostname=hostname, interval=12)
        job("dns-missing", "dns", "Retired hostname check", "IT-01", "INTRANET", 11,
            hostname="retired.enterprise.test")
        change = {"kind": "acl_rule", "device": reference.CORE, "acl": reference.SERVICES_ACL,
                  "action": "deny", "protocol": "udp", "source": inventory["SOC-01"]["ip"],
                  "destination": inventory[reference.DNS]["ip"], "sequence": 5, "destination_port": 53}
        package.update(title="Enterprise DNS investigation", network=lab.to_dict(),
                       brief=("The SOC workstation has lost access to the employee portal by name. Compare its DNS "
                              "observations with the IT control, coordinate a scoped repair, then verify DNS recovery "
                              "and the existing management restrictions."),
                       editable_acls=[{"device": reference.CORE, "name": reference.SERVICES_ACL}],
                       changes=[{"offset": 30, "change": change}], reference_repair=[{**change, "action": "permit"}])
        package["rubric"].update(affected="dns-soc", control="dns-it")
        package["rubric"]["recovery_checks"].update({"dns-soc": "success", "dns-it": "success"})
    return package
