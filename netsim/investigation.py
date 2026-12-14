"""Role-scoped enterprise investigation sessions and deterministic assessment."""

from copy import deepcopy
from secrets import token_urlsafe
from threading import RLock

from . import (change_analysis, configuration_impact, device_services, forwarding_evidence, interface_evidence,
               investigation_assessment, investigation_dns, investigation_events, network_intent, runtime)
from .batfish_runner import BatfishRunner, DEADLINE_SECONDS
from .enterprise_workload import MAX_OBSERVATIONS, POLICY_DENIAL, Workload, apply_change, static_route
from .execution_provider import RuntimeBusy, RuntimeCancelled, RuntimeUnavailable
from .investigation_archive import CHECKPOINT_LIMIT, INVITATION_ROLES, REPORT_LIMIT, ReportArchive, invitation_digest, invitation_role
from .investigation_package import (CHANGE_FIELDS, DIFFICULTIES, FORMAT, JOB_FIELDS, MAX_CHANGES, MAX_EDITABLE,
                                    MAX_HINT_COST, MAX_HINTS, MAX_JOBS, MAX_OBJECTIVES, MAX_RECOVERY_CHECKS, MAX_START, MAX_TIME,
                                    REFERENCE_PROFILES, ROLES, VERSION,
                                    change_spec, editable_change, fields, finding_spec, integer, reference_package, validate)
from .model import LabError, NetworkLab
from .simulation import label


PATH = "/api/cyber-range/investigation"
MAX_SESSIONS = 4
RECOVERY_INTERVAL = 15
CHECKPOINT_FORMAT = "packet-tracker.investigation-checkpoint"
CHECKPOINT_VERSION = 1
RESUME_FILE_FORMAT = "packet-tracker.investigation-invitations"
PROGRESS_FIELDS = ("acknowledged", "revealed_hints", "verification", "last_edit", "last_rule", "last_service", "last_route")
OPTIONAL_PROGRESS_FIELDS = ("last_interface", "configuration_changes", "analysis_inputs", "dns_evidence")
CHANGE_TARGET_FIELDS = {
    "acl_rule": ("acl", "sequence"),
    "service_state": ("service",),
    "static_route": ("network",),
    "interface_state": ("interface",),
}


class AccessDenied(LabError):
    """A caller lacks the capability for this investigation operation."""


class StaleRevision(LabError):
    """Refresh the shared revision before applying another action."""


def schema():
    return {
        "ok": True, "version": VERSION, "format": FORMAT, "network": "modeled", "sessions": MAX_SESSIONS,
        "schema": f"GET {PATH}/schema", "read": f"GET {PATH}?run_id=ID",
        "packet_capture": f"GET {PATH}?run_id=ID&observation=NUMBER",
        "device_runtime": f"GET {PATH}/runtime?run_id=ID&device=NAME (workstation token)",
        "retained_report": f"GET {PATH}/report?run_id=ID (original SOC or owner token)",
        "retained_reports_limit": REPORT_LIMIT,
        "saved_progress": {"format": CHECKPOINT_FORMAT, "version": CHECKPOINT_VERSION, "limit": CHECKPOINT_LIMIT,
                           "owner_action": "save_progress", "resume": f"GET {PATH}?run_id=ID with the original invitation",
                           "invitation_file": {"format": RESUME_FILE_FORMAT, "version": 1,
                                               "fields": ["format", "version", "run_id", "tokens"]}},
        "observations": f"GET {PATH}/observations?run_id=ID&before=NUMBER&query=TEXT",
        "events": {"read": f"GET {PATH}/events?run_id=ID&after=NUMBER&through=NUMBER&limit=NUMBER",
                   "format": investigation_events.FORMAT, "version": investigation_events.VERSION,
                   "max_page_size": investigation_events.PAGE_LIMIT, "role": "soc"},
        "metrics": f"GET {PATH}/metrics?run_id=ID (SOC token, Prometheus text exposition)",
        "write": f"POST {PATH}/action", "creator": ["example", "start", "validate", "export"],
        "profiles": REFERENCE_PROFILES.copy(), "workload_kinds": list(JOB_FIELDS),
        "change_kinds": {kind: {"required": sorted(required), "optional": sorted(optional)}
                         for kind, (required, optional) in CHANGE_FIELDS.items()},
        "intents": network_intent.schema(),
        "configuration_impact": {"version": configuration_impact.VERSION, "basis": "modeled_preview",
                                 "history_limit": configuration_impact.HISTORY_LIMIT,
                                 "decision_bytes": configuration_impact.DETAIL_BYTES,
                                 "transits_per_probe": forwarding_evidence.MAX_TRANSITS,
                                 "hops_per_direction": forwarding_evidence.MAX_HOPS,
                                 "citation_field": "change_citations"},
        "independent_analysis": {"provider": "batfish", "version": change_analysis.VERSION,
                                 "role": "networking", "max_flows": change_analysis.MAX_FLOWS,
                                 "timeout_seconds": DEADLINE_SECONDS,
                                 "scope": "captured static IPv4 TCP forwarding inputs on an opted-in Linux engine"},
        "isolated_dns_evidence": {"version": investigation_dns.VERSION, "run_role": "networking",
                                  "read_roles": list(ROLES), "input_limit": investigation_dns.INPUT_LIMIT,
                                  "citation_limit": investigation_dns.EVIDENCE_LIMIT, "citation_field": "dns_citations",
                                  "scope": "retained direct IPv4 DNS observations on an opted-in Linux engine"},
        "authoring": {
            "difficulties": DIFFICULTIES, "max_objectives": MAX_OBJECTIVES, "max_hints": MAX_HINTS,
            "max_jobs": MAX_JOBS, "max_changes": MAX_CHANGES, "max_editable": MAX_EDITABLE,
            "max_start": MAX_START, "max_recovery_checks": MAX_RECOVERY_CHECKS,
            "job_fields": {kind: {"required": sorted(required), "optional": sorted(optional)}
                           for kind, (required, optional) in JOB_FIELDS.items()},
            "services": list(device_services.PORTS),
            "hint_fields": {"required": ["id", "role", "title", "text"], "optional": ["after", "cost"]},
            "max_hint_cost": MAX_HINT_COST, "max_time": MAX_TIME, "max_weight": investigation_assessment.MAX_WEIGHT,
            "criteria": [{"id": key, "title": title, "default": points}
                         for key, (title, points) in investigation_assessment.CRITERIA.items()],
        },
        "access": "Authorization: Bearer TOKEN returned for each workstation at start",
        "participant_actions": {"soc": ["advance", "probe", "acknowledge", "reveal_hint", "verify", "submit"],
                                "networking": ["advance", "probe", "preview_acl_rule", "set_acl_rule", "undo_acl_change",
                                               "preview_service_state", "set_service_state", "undo_service_change",
                                               "preview_static_route", "set_static_route", "undo_route_change",
                                               "preview_interface_state", "set_interface_state", "undo_interface_change",
                                               "analyze_configuration", "verify_dns_observation", "reveal_hint", "verify"],
                                "owner": ["save_progress", "close"]},
        "action_fields": {
            "example": ["profile (optional)"], "validate": ["challenge"], "export": ["challenge"],
            "start": ["challenge or profile (optional, defaults to the policy profile)"],
            "advance": ["seconds"], "probe": ["job"], "acknowledge": ["alert_id"],
            "reveal_hint": ["hint_id"],
            "preview_acl_rule": ["change"], "set_acl_rule": ["change"], "undo_acl_change": [], "verify": [], "close": [],
            "save_progress": [],
            "preview_service_state": ["change"], "set_service_state": ["change"], "undo_service_change": [],
            "preview_static_route": ["change"], "set_static_route": ["change"], "undo_route_change": [],
            "preview_interface_state": ["change"], "set_interface_state": ["change"], "undo_interface_change": [],
            "analyze_configuration": ["change_id"],
            "verify_dns_observation": ["observation"],
            "submit": ["device", "interface, service or route", "endpoint_event (for service)", "baseline", "failure",
                       "control", "summary", "change_citations (optional list)", "dns_citations (optional list of observation IDs)"],
        },
        "concurrency": "Participant mutations require run_id and the last revision returned by the API.",
        "package_keys": ["format", "version", "title", "brief", "network", "workstations", "editable_acls",
                         "zones (optional)", "editable_services (optional)", "editable_routes (optional)",
                         "editable_interfaces (optional)",
                         "jobs", "changes", "start_at", "rubric", "difficulty (optional)", "objectives (optional)",
                         "hints (optional)",
                         "reference_repair (optional)"],
    }


def _auth_feed(lab):
    """Project actual saved service receipts without serializing device credentials."""
    service_logs = []
    for name, device in lab.devices.items():
        config = device.config
        for key, kind in (("http_access_log", "http"), ("dns_query_log", "dns"),
                          ("authentication_log", "authentication")):
            for entry in config.get(key, [])[-12:]:
                service_logs.append({"device": name, "kind": kind, "entry": deepcopy(entry)})
    service_logs.sort(key=lambda entry: entry["entry"]["packet_sequence"], reverse=True)
    syslog = []
    interfaces = []
    for name, device in lab.devices.items():
        records = device.config.get("services", {}).get("syslog", {}).get("records", [])
        syslog.extend({"collector": name, **deepcopy(row)} for row in records[-48:])
        for record in reversed(device.config.get("logs", [])[-64:]):
            evidence = record.get("evidence", {})
            if evidence.get("kind") == "interface_state":
                interfaces.append({"time": record["time"], "device": name, **{
                    key: evidence[key] for key in ("interface", "admin_up", "operational_up")
                }})
    syslog.sort(key=lambda entry: entry["time"], reverse=True)
    interfaces.sort(key=lambda entry: entry["time"], reverse=True)
    return {"service_logs": service_logs[:80], "syslog": syslog[:64], "interface_events": interfaces[:64]}


def _supports_finding(finding, reason):
    attachment = reason.get("attachment", {})
    if "interface" in finding and attachment.get("reason") == "interface shutdown":
        return any(endpoint["admin_up"] is False and all(endpoint.get(key) == value for key, value in finding.items())
                   for endpoint in attachment["endpoints"])
    return all(reason.get(key) == value for key, value in finding.items())


def _supports_service_finding(event, service, baseline, failure):
    if (event is None or event["service"] != service
            or not baseline["observed_at"] <= event["time"] <= failure["observed_at"]):
        return False
    return event["kind"] == "service_disabled" or (
        event["kind"] == "session_closed" and event["reason"] == "service_stopped"
        and event["session_id"] == baseline.get("session_id")
    )


def _configuration_target(change):
    return {key: change[key] for key in ("kind", "device", *CHANGE_TARGET_FIELDS[change["kind"]])}


def _configuration_setting(lab, target):
    name, kind = target["device"], target["kind"]
    device = lab.devices[name]
    if kind == "acl_rule":
        return next((vars(rule).copy() for rule in device.acls[target["acl"]]
                     if rule.sequence == target["sequence"]), None)
    if kind == "service_state":
        service = target["service"]
        return {"enabled": device_services.enabled(device, service),
                "listening": device_services.listening(device, service)}
    if kind == "static_route":
        return vars(static_route(lab, name, target["network"])).copy()
    return interface_evidence.interface_state(lab, name, target["interface"])


class Investigation:
    def __init__(self, lab, manifest, *, analysis_enabled=False, dns_enabled=False):
        self.id = token_urlsafe(12)
        self.invitation_digests = {}
        self.revision = 0
        self.progress_saved = False
        self.manifest = manifest
        self.workload = Workload(lab, manifest["jobs"], manifest["changes"])
        self.acknowledged = None
        self.revealed_hints = {}
        self.assessment = None
        self.report_storage = None
        self.verification = None
        self.last_edit = None
        self.last_rule = None
        self.last_service = None
        self.last_route = None
        self.last_interface = None
        self.configuration_changes = []
        self.analysis_enabled = analysis_enabled
        self.analysis_inputs = {}
        self.dns_evidence = []
        self.workload.dns_revision = 0 if dns_enabled else None
        self.workload.advance(manifest["start_at"])

    def _devices(self):
        zones = self.manifest.get("zones", {})
        return {name: {"kind": device.kind, "zone": zones.get(name), "x": device.x, "y": device.y,
                       "interfaces": {port: interface.ip for port, interface in device.interfaces.items() if interface.ip}}
                for name, device in self.workload.lab.devices.items()}

    def _policy(self):
        devices = self.workload.lab.devices
        return [{"device": name, "acl": acl, "rules": [vars(rule).copy() for rule in devices[name].acls[acl]],
                 "bindings": [{"interface": port.name, "direction": direction}
                              for port in devices[name].interfaces.values()
                              for direction, bound in (("in", port.ip_access_group_in), ("out", port.ip_access_group_out))
                              if bound == acl]}
                for name, acl in ((item["device"], item["name"]) for item in self.manifest["editable_acls"])]

    def _services(self):
        lab = self.workload.lab
        services = []
        for item in self.manifest.get("editable_services", []):
            device, name = lab.devices[item["device"]], item["service"]
            services.append({**item, "enabled": device_services.enabled(device, name),
                             "listening": device_services.listening(device, name)})
        return services

    def _routes(self):
        lab = self.workload.lab
        return [{**item, **vars(static_route(lab, item["device"], item["network"]))}
                for item in self.manifest.get("editable_routes", [])]

    def _interfaces(self):
        lab = self.workload.lab
        result = []
        for item in self.manifest.get("editable_interfaces", []):
            name, port = item["device"], item["interface"]
            row = interface_evidence.interface_state(lab, name, port)
            peer = lab.peer(name, port)
            row["peer"] = {"device": peer[0], "interface": peer[1]} if peer is not None else None
            result.append(row)
        return result

    def checkpoint(self):
        return {"format": CHECKPOINT_FORMAT, "version": CHECKPOINT_VERSION, "run_id": self.id,
                "revision": self.revision, "manifest": self.manifest, "network": self.workload.lab.to_dict(),
                "workload": self.workload.checkpoint(), "progress": {
                    key: getattr(self, key) for key in (*PROGRESS_FIELDS, *OPTIONAL_PROGRESS_FIELDS)
                }}

    @classmethod
    def from_checkpoint(cls, run_id, revision, digests, snapshot, *, analysis_enabled=False, dns_enabled=False):
        fields(snapshot, {"format", "version", "run_id", "revision", "manifest", "network", "workload", "progress"})
        if (snapshot["format"] != CHECKPOINT_FORMAT or type(snapshot["version"]) is not int
                or snapshot["version"] != CHECKPOINT_VERSION):
            raise LabError("unsupported investigation checkpoint format or version")
        if snapshot["run_id"] != run_id or integer(snapshot["revision"], 1, 1_000_000_000) != revision:
            raise LabError("saved investigation identity or revision does not match")
        manifest = snapshot["manifest"]
        if (not isinstance(manifest, dict) or manifest.get("format") != FORMAT or manifest.get("version") != VERSION):
            raise LabError("unsupported saved challenge manifest")
        progress = snapshot["progress"]
        fields(progress, set(PROGRESS_FIELDS), OPTIONAL_PROGRESS_FIELDS)
        lab = NetworkLab()
        lab.load_dict(snapshot["network"])
        workload = Workload.from_checkpoint(lab, manifest["jobs"], manifest["changes"], snapshot["workload"])
        integer(workload.clock, manifest["start_at"], MAX_TIME)
        opened = progress["revealed_hints"]
        if not isinstance(opened, dict) or opened.keys() - {hint["id"] for hint in manifest.get("hints", [])}:
            raise LabError("invalid saved hint usage")
        for clock in opened.values():
            integer(clock, manifest["start_at"], workload.clock)
        run = cls.__new__(cls)
        run.id, run.revision = run_id, revision
        run.invitation_digests = digests
        run.manifest, run.workload = manifest, workload
        run.progress_saved = True
        run.assessment = run.report_storage = None
        for key in PROGRESS_FIELDS:
            setattr(run, key, progress[key])
        run.last_interface = progress.get("last_interface")
        run.configuration_changes = configuration_impact.read_history(progress.get("configuration_changes", []), revision)
        run.analysis_enabled = analysis_enabled
        run.analysis_inputs = progress.get("analysis_inputs", {})
        if not isinstance(run.analysis_inputs, dict):
            raise LabError("invalid saved configuration analysis inputs")
        if any(item["revision"] > revision for item in workload.dns_inputs.values()):
            raise LabError("saved DNS inputs exceed the investigation revision")
        workload.dns_revision = revision if dns_enabled else None
        run.dns_evidence = investigation_dns.evidence_from_checkpoint(progress.get("dns_evidence", []), run_id, revision)
        return run

    def _jobs(self, role):
        workstation = self.manifest["workstations"].get(role)
        return {key: job for key, job in self.workload.jobs.items() if job.get("manual") and job["source"] == workstation}

    def _hints(self, role):
        rows = []
        for hint in self.manifest.get("hints", []):
            if hint["role"] != role:
                continue
            available_at = self.manifest["start_at"] + hint["after"]
            row = {key: hint[key] for key in ("id", "title", "cost")}
            row.update(available_at=available_at, available=self.workload.clock >= available_at)
            if hint["id"] in self.revealed_hints:
                row.update(text=hint["text"], revealed_at=self.revealed_hints[hint["id"]])
            rows.append(row)
        return rows

    def view(self, role):
        base = {"ok": True, "run_id": self.id, "role": role, "revision": self.revision,
                "title": self.manifest["title"], "time": self.workload.clock, "completed": self.assessment is not None,
                "progress_saved": self.progress_saved}
        if self.report_storage is not None:
            base["report_storage"] = self.report_storage.copy()
        if role == "owner":
            return base
        lab = self.workload.lab
        rows = list(self.workload.observations)
        window = rows[-100:]
        totals = {"operations": self.workload.next_id - 1, "packets": lab.packet_counter,
                  "observations_dropped": self.workload.next_id - 1 - len(rows),
                  "packet_rows_retained": len(lab.simulation["events"]), "observation_limit": MAX_OBSERVATIONS}
        monitors = [row for key, row in self.workload.latest.items() if self.workload.jobs[key].get("alert_after")
                    or row["kind"] in ("snmp", "login", "session")]
        job_labels = {job_id: job["label"] for job_id, job in self.workload.jobs.items()}
        public = {**base, "brief": self.manifest["brief"], "workstation": self.manifest["workstations"][role],
                  "devices": self._devices(), "links": [vars(link).copy() for link in lab.links], "activity": totals,
                  "observations": deepcopy(window), "labels": job_labels, "monitors": deepcopy(monitors),
                  "probes": [{"id": key, "label": job["label"]} for key, job in self._jobs(role).items()],
                  "alerts": deepcopy(list(self.workload.alerts)), "acknowledged": self.acknowledged,
                  "verification": deepcopy(self.verification), "assessment": deepcopy(self.assessment)}
        if "intents" in self.manifest["rubric"]:
            public["recovery_intents"] = deepcopy(self.manifest["rubric"]["intents"])
        if self.configuration_changes:
            public["configuration_changes"] = deepcopy(self.configuration_changes)
        if self.dns_evidence:
            public["dns_evidence"] = [investigation_dns.summary(item) for item in self.dns_evidence]
        for key in ("difficulty", "objectives"):
            if key in self.manifest:
                public[key] = deepcopy(self.manifest[key])
        if "hints" in self.manifest:
            public["hints"] = self._hints(role)
        if role == "networking":
            public["policy"] = deepcopy(self._policy())
            public["can_undo_acl_change"] = self.last_rule is not None
            public["service_controls"] = self._services()
            public["can_undo_service_change"] = self.last_service is not None
            public["static_routes"] = self._routes()
            public["can_undo_route_change"] = self.last_route is not None
            public["interface_controls"] = self._interfaces()
            public["can_undo_interface_change"] = self.last_interface is not None
            if self.analysis_enabled and not self.assessment:
                public["analyzable_changes"] = [item["id"] for item in self.configuration_changes
                                                if item["id"] in self.analysis_inputs and "independent_analysis" not in item]
        else:
            public.update(_auth_feed(lab))
        return public

    def device_runtime(self, role, device):
        if role not in ROLES:
            raise AccessDenied("runtime evidence requires a workstation")
        evidence = runtime.view(self.workload.lab, label(device, 64), accounts=False)
        return {**evidence, "run_id": self.id, "revision": self.revision}

    def packets(self, role, ident, *, include_dns=True):
        if role not in ROLES:
            raise AccessDenied("packet evidence requires a workstation")
        row = self.workload.observation(ident)
        if row is None:
            raise LabError("observation is missing or no longer retained")
        packets = self.workload.packets(row)
        count = row["last_packet"] - row["first_packet"] + 1 if row["first_packet"] is not None else 0
        result = {"ok": True, "observation": deepcopy(row), "packets": packets, "omitted": count - len(packets)}
        if include_dns and row["kind"] == "dns":
            evidence = next((item for item in self.dns_evidence if item["binding"]["observation"] == ident), None)
            if evidence is not None:
                result["dns_evidence"] = deepcopy(evidence)
            elif role == "networking" and self.assessment is None and self.workload.dns_revision is not None:
                result["can_verify_dns"] = str(ident) in self.workload.dns_inputs
        return result

    def observations(self, role, before, query):
        if role not in ROLES:
            raise AccessDenied("operation evidence requires a workstation")
        if len(query) > 120:
            raise LabError("search at most 120 characters")
        matches = []
        for row in reversed(self.workload.observations):
            if before is not None and row["id"] >= before:
                continue
            reason = row.get("reason") or {}
            label = self.workload.jobs[row["job"]]["label"]
            searchable = (f"#{row['id']} {row['time']}s {row['source']} {row['target']} {label} "
                          f"{'success' if row['ok'] else 'failed'} {row.get('outcome','')} "
                          f"{reason.get('code','')} {reason.get('device','')} {reason.get('interface','')} "
                          f"{reason.get('service','')} {reason.get('route','')} {reason.get('next_hop','')} "
                          f"{row.get('session_id') or ''}")
            if "attachment" in reason:
                link = reason["attachment"]
                searchable += " " + " ".join([link["reason"], *(
                    f"{item['device']} {item['interface']}" for item in link["endpoints"]
                )])
            if query.casefold() in searchable.casefold():
                matches.append(row)
            if len(matches) == 51:
                break
        return {"ok": True, "observations": deepcopy(matches[:50]),
                "before": matches[49]["id"] if len(matches) == 51 else None}

    def metrics(self, role):
        if role != "soc":
            raise AccessDenied("monitoring metrics require a SOC workstation")
        workload = self.workload
        lines = [
            "# TYPE packet_tracker_sim_time_seconds gauge",
            f"packet_tracker_sim_time_seconds {workload.clock}",
            "# TYPE packet_tracker_sim_packet_events_total counter",
            f"packet_tracker_sim_packet_events_total {workload.lab.packet_counter}",
            "# TYPE packet_tracker_sim_probe_total counter",
        ]
        for (job, outcome), count in sorted(workload.probe_counts.items()):
            lines.append(f'packet_tracker_sim_probe_total{{probe="{job}",outcome="{outcome}"}} {count}')
        lines.append("# TYPE packet_tracker_sim_monitor_up gauge")
        for job, row in sorted(workload.latest.items()):
            if workload.jobs[job].get("alert_after") or row["kind"] == "snmp":
                lines.append(f'packet_tracker_sim_monitor_up{{probe="{job}"}} {int(row["ok"])}')
        return "\n".join(lines) + "\n"

    def events(self, role, **cursor):
        if role != "soc":
            raise AccessDenied("telemetry export requires a SOC workstation")
        return investigation_events.page(self.id, self.revision, self.workload, **cursor)

    def _rule(self, change):
        return _configuration_setting(self.workload.lab, change)

    def _edit_rule(self, change):
        previous = self._rule(change)
        apply_change(self.workload.lab, change)
        self.last_rule = {"change": deepcopy(change), "previous": previous, "saved": self._rule(change)}
        self.verification = None
        self.last_edit = self.workload.clock

    def _policy_preview(self, change):
        target = _configuration_target(change)
        old_setting = _configuration_setting(self.workload.lab, target)
        before, after = {}, {}
        current = self._recovery_sample(deepcopy(self.workload), before)
        trial = deepcopy(self.workload)
        apply_change(trial.lab, change)
        new_setting = _configuration_setting(trial.lab, target)
        proposed = self._recovery_sample(trial, after)

        def projection(row):
            actual = row["observation"]
            result = {"ok": actual["ok"], "reason": actual.get("reason"), "met": row["met"]}
            if "paths" in actual:
                result["paths"] = actual["paths"]
            return result

        def intent_projection(row):
            return {"met": row["met"], "evidence": {key: value for key, value in row["evidence"].items()
                                                     if key != "observation"}}

        return {
            "ok": True, "revision": self.revision,
            "impact": configuration_impact.compare(target, old_setting, new_setting, before, after),
            "preview": [{"label": before["label"], "expected": before["expected"],
                         "current": projection(before), "proposed": projection(after)}
                        for before, after in zip(current["checks"], proposed["checks"])],
            "intents": [{"assertion": before["assertion"], "current": intent_projection(before), "proposed": intent_projection(after)}
                        for before, after in zip(current["intents"], proposed["intents"])],
        }

    def _record_configuration(self, change, edit, *, undo=False):
        if change is None:
            return edit()  # Use the normal undo error for this operation.
        target = _configuration_target(change)
        old_setting = _configuration_setting(self.workload.lab, target)
        old_workload = deepcopy(self.workload)
        if undo:
            edit()
        else:
            edit(change)
        new_setting = _configuration_setting(self.workload.lab, target)
        before, after = {}, {}
        self._recovery_sample(old_workload, before)
        self._recovery_sample(deepcopy(self.workload), after)
        revision = self.revision + 1
        record = {
            "id": f"C{revision}", "revision": revision, "time": self.workload.clock,
            "action": "undone" if undo else "applied",
            "impact": configuration_impact.compare(target, old_setting, new_setting, before, after),
        }
        self.configuration_changes.append(record)
        if len(self.configuration_changes) > configuration_impact.HISTORY_LIMIT:
            expired = self.configuration_changes.pop(0)
            self.analysis_inputs.pop(expired["id"], None)
        if self.analysis_enabled:
            self._capture_analysis(record, old_workload.lab, before, after)

    def _capture_analysis(self, record, previous, before, after):
        rubric = self.manifest["rubric"]
        try:
            packet = change_analysis.prepare(self.id, record, (previous, self.workload.lab), (before, after),
                                             (rubric["affected"], rubric["control"]))
        except LabError as error:
            record["analysis_input"] = {"unavailable": str(error)}
        else:
            record["analysis_input"] = change_analysis.binding(packet)
            self.analysis_inputs[record["id"]] = packet
        # Retain the newest compatible inputs within the checkpoint budget.
        retained = {}
        remaining = change_analysis.MAX_INPUTS
        for item in reversed(self.configuration_changes):
            ident = item["id"]
            packet = self.analysis_inputs.get(ident)
            if packet is None:
                continue
            size = len(change_analysis.encode(packet))
            if size <= remaining:
                retained[ident] = packet
                remaining -= size
            elif "independent_analysis" not in item:
                item["analysis_input"]["unavailable"] = "the captured inputs aged out of the analysis storage budget"
        self.analysis_inputs = retained

    def _undo_rule(self):
        if self.last_rule is None:
            raise LabError("there is no Networking ACL change to undo")
        change, previous, saved = (self.last_rule[key] for key in ("change", "previous", "saved"))
        if self._rule(change) != saved:
            raise LabError("the ACL rule changed again; inspect current policy before editing")
        lab = self.workload.lab
        name, acl, sequence = (change[key] for key in ("device", "acl", "sequence"))
        if previous is None:
            rules = lab.devices[name].acls[acl]
            rules[:] = [rule for rule in rules if rule.sequence != sequence]
        else:
            lab.add_acl_rule(name, acl, previous["action"], previous["protocol"], previous["src"], previous["dst"],
                             sequence, previous["source_port"], previous["destination_port"])
        from .device_services import emit_log
        emit_log(lab, name, f"ACL {acl} sequence {sequence} reverted", evidence={"kind": "configuration", "device": name})
        self.last_rule = None
        self.verification = None
        self.last_edit = self.workload.clock

    def _service_enabled(self, change):
        return device_services.enabled(self.workload.lab.devices[change["device"]], change["service"])

    def _edit_service(self, change):
        previous = self._service_enabled(change)
        if previous == change["enabled"]:
            raise LabError("the service already has that configuration")
        apply_change(self.workload.lab, change)
        self.last_service = {**change, "enabled": previous}
        self.verification = None
        self.last_edit = self.workload.clock

    def _undo_service(self):
        change = self.last_service
        if change is None:
            raise LabError("there is no Networking service change to undo")
        if self._service_enabled(change) == change["enabled"]:
            raise LabError("the service changed again; inspect current state before editing")
        apply_change(self.workload.lab, change)
        self.last_service = None
        self.verification = None
        self.last_edit = self.workload.clock

    def _edit_route(self, change):
        route = static_route(self.workload.lab, change["device"], change["network"])
        previous = route.next_hop
        if previous == change["next_hop"]:
            raise LabError("the static route already has that next hop")
        apply_change(self.workload.lab, change)
        self.last_route = {"change": change.copy(), "previous": previous}
        self.verification = None
        self.last_edit = self.workload.clock

    def _undo_route(self):
        if self.last_route is None:
            raise LabError("there is no Networking static route change to undo")
        change = self.last_route["change"]
        current = static_route(self.workload.lab, change["device"], change["network"])
        if current.next_hop != change["next_hop"]:
            raise LabError("the static route changed again; inspect current routing before editing")
        apply_change(self.workload.lab, {**change, "next_hop": self.last_route["previous"]})
        self.last_route = None
        self.verification = None
        self.last_edit = self.workload.clock

    def _interface_enabled(self, change):
        return self.workload.lab._iface(change["device"], change["interface"]).admin_up

    def _edit_interface(self, change):
        previous = self._interface_enabled(change)
        if previous == change["up"]:
            raise LabError("the interface already has that administrative state")
        apply_change(self.workload.lab, change)
        self.last_interface = {**change, "up": previous}
        self.verification = None
        self.last_edit = self.workload.clock

    def _undo_interface(self):
        change = self.last_interface
        if change is None:
            raise LabError("there is no Networking interface change to undo")
        if self._interface_enabled(change) == change["up"]:
            raise LabError("the interface changed again; inspect current state before editing")
        apply_change(self.workload.lab, change)
        self.last_interface = None
        self.verification = None
        self.last_edit = self.workload.clock

    def _recovery_sample(self, workload, decisions=None):
        rubric = self.manifest["rubric"]
        lab = workload.lab
        observations = {}

        def probe(job):
            if job not in observations:
                if decisions is None:
                    observations[job] = workload.probe(job)
                else:
                    with forwarding_evidence.capture(lab) as evidence:
                        observed = workload.probe(job)
                    observations[job] = observed
                    decisions[job] = {**evidence, "label": workload.jobs[job]["label"],
                                      "result": {"ok": observed["ok"], "reason": observed.get("reason")}}
            return observations[job]

        checks = []
        for job, expected in rubric["recovery_checks"].items():
            observed = probe(job)
            code = (observed.get("reason") or {}).get("code")
            met = observed["ok"] if expected == "success" else not observed["ok"] and code in POLICY_DENIAL
            checks.append({"label": workload.jobs[job]["label"], "expected": expected, "met": met,
                           "observation": observed})
        intents = []
        for assertion in rubric.get("intents", []):
            if assertion["kind"] == "path":
                observed = probe(assertion["job"])
            elif assertion["kind"] == "interface":
                observed = interface_evidence.interface_state(lab, assertion["device"], assertion["interface"])
            else:
                device = lab.devices[assertion["device"]]
                service = assertion["service"]
                transport, port = device_services.PORTS[service]
                observed = {"device": device.name, "service": service, "transport": transport, "port": port,
                            "listening": device_services.listening(device, service), "powered": device.powered}
            intents.append(network_intent.check(assertion, observed))
        return {"time": workload.clock, "checks": checks, "intents": intents}

    def _verify(self):
        first = self._recovery_sample(self.workload)
        self.workload.advance(RECOVERY_INTERVAL)
        samples = [first, self._recovery_sample(self.workload)]
        passed = all(check["met"] for sample in samples for check in (*sample["checks"], *sample["intents"]))
        self.verification = {"passed": passed, "samples": deepcopy(samples)}

    def _submit(self, body):
        if self.verification is None or not self.verification["passed"]:
            raise LabError("complete the recovery and policy checks before submitting")
        lab = self.workload.lab
        findings = finding_spec(lab, body)
        observations = {key: self.workload.observation(integer(body[key], 1, 1_000_000_000))
                        for key in ("baseline", "failure", "control")}
        if any(row is None for row in observations.values()):
            raise LabError("one or more cited observation IDs are missing or no longer retained")
        if len({row["id"] for row in observations.values()}) != 3:
            raise LabError("cite three distinct observations")
        note = body["summary"]
        if not isinstance(note, str) or not note.strip() or len(note) > 1600:
            raise LabError("enter a report summary of up to 1600 characters")
        baseline, failure, control = (observations[key] for key in ("baseline", "failure", "control"))
        rubric = self.manifest["rubric"]
        failed = failure["job"] == rubric["affected"] and not failure["ok"]
        reason = failure.get("reason") or {}
        runtime_event = None
        component_matches = (failed and all(value == rubric.get(key) for key, value in findings.items())
                             and _supports_finding(findings, reason))
        component_criterion = "Identified the failing device and interface from evidence"
        if "route" in findings:
            component_criterion = "Identified the failing static route from forwarding evidence"
        if "service" in findings:
            event_id = integer(body.get("endpoint_event"), 1, 10**12)
            events = (lab.devices[findings["device"]].runtime or {}).get("events", [])
            runtime_event = next((event for event in events if event["id"] == event_id), None)
            if runtime_event is None:
                raise LabError("the cited endpoint event is missing or no longer retained on that device")
            component_matches = component_matches and _supports_service_finding(
                runtime_event, findings["service"], baseline, failure
            )
            component_criterion = "Identified the failing service and cited its endpoint evidence"
        elif "endpoint_event" in body:
            raise LabError("endpoint events are used with service findings")
        alert = next((alert for alert in self.workload.alerts if alert["id"] == self.acknowledged), None)
        samples = self.verification["samples"]
        citations = configuration_impact.citations(self.configuration_changes, body.get("change_citations", []), samples)
        dns_citations = investigation_dns.citations(self.dns_evidence, body.get("dns_citations", []))
        checks = [check for sample in samples for check in sample["checks"]]
        intent_checks = [check for sample in samples for check in sample["intents"]]
        recovery_criterion = ("Verified workflows and network intent in both recovery samples" if intent_checks
                              else "Verified allowed workflows in both recovery samples")
        cutoff = self.last_edit if self.last_edit is not None else samples[0]["time"]
        outcomes = {
            "acknowledgement": alert and alert["monitor"] == rubric["affected"],
            "baseline": baseline["job"] == rubric["affected"] and baseline["ok"] and baseline["time"] < failure["time"],
            "failure": failed,
            "control": control["job"] == rubric["control"] and control["ok"] and failure["time"] <= control["time"] <= cutoff,
            "finding": component_matches,
            "recovery": all(check["met"] for check in checks if check["expected"] == "success")
                        and all(check["met"] for check in intent_checks),
            "policy": all(check["met"] for check in checks if check["expected"] == "policy_denied"),
            "summary": True,
        }
        hints_used = [
            {**{key: hint[key] for key in ("id", "role", "cost")}, "revealed_at": self.revealed_hints[hint["id"]]}
            for hint in self.manifest.get("hints", []) if hint["id"] in self.revealed_hints
        ]
        grade = investigation_assessment.grade(outcomes, rubric.get("weights", {}),
                                              titles={"finding": component_criterion, "recovery": recovery_criterion},
                                              hints_used=hints_used)
        self.assessment = {**grade, "finding": findings, "evidence": deepcopy(observations), "summary": note,
                           "capture": self.packets("soc", failure["id"], include_dns=False),
                           "verification": deepcopy(self.verification), "submitted_at": self.workload.clock}
        if runtime_event is not None:
            self.assessment["endpoint_evidence"] = {"device": findings["device"], "event": deepcopy(runtime_event)}
        if citations:
            self.assessment["configuration_changes"] = deepcopy(citations)
        if dns_citations:
            self.assessment["dns_evidence"] = deepcopy(dns_citations)

    def action(self, role, body):
        action = body.get("action")
        limits = {
            "advance": (set(ROLES), {"seconds"}), "probe": (set(ROLES), {"job"}),
            "verify": (set(ROLES), set()), "acknowledge": ({"soc"}, {"alert_id"}),
            "reveal_hint": (set(ROLES), {"hint_id"}),
            "preview_acl_rule": ({"networking"}, {"change"}), "set_acl_rule": ({"networking"}, {"change"}),
            "undo_acl_change": ({"networking"}, set()),
            "preview_service_state": ({"networking"}, {"change"}), "set_service_state": ({"networking"}, {"change"}),
            "undo_service_change": ({"networking"}, set()),
            "preview_static_route": ({"networking"}, {"change"}), "set_static_route": ({"networking"}, {"change"}),
            "undo_route_change": ({"networking"}, set()),
            "preview_interface_state": ({"networking"}, {"change"}), "set_interface_state": ({"networking"}, {"change"}),
            "undo_interface_change": ({"networking"}, set()),
            "submit": ({"soc"}, {"device", "baseline", "failure", "control", "summary"}),
        }
        if not isinstance(action, str) or action not in limits:
            raise LabError("unknown investigation action")
        roles, parameters = limits[action]
        if role not in roles:
            raise AccessDenied("this workstation cannot perform that action")
        optional = {"interface", "service", "route", "endpoint_event", "change_citations", "dns_citations"} if action == "submit" else ()
        fields(body, {"action", "run_id", "revision"} | parameters, optional)
        if integer(body["revision"], 0, 1_000_000_000) != self.revision:
            raise StaleRevision("the investigation changed; refresh the workstation")
        if self.assessment is not None:
            raise LabError("this investigation is complete")
        if action in ("advance", "probe", "verify") and self.workload.dns_revision is not None:
            self.workload.dns_revision = self.revision + 1
        if action == "advance":
            seconds = integer(body["seconds"], 1, 60)
            if self.workload.clock + seconds > MAX_TIME:
                raise LabError("investigation reached its simulation time limit")
            self.workload.advance(seconds)
            self.verification = None
        elif action == "probe":
            ident = body["job"]
            if not isinstance(ident, str) or ident not in self._jobs(role):
                raise AccessDenied("probe is outside this workstation's authorized checks")
            self.workload.probe(ident)
        elif action == "acknowledge":
            ident = body["alert_id"]
            if ident not in {alert["id"] for alert in self.workload.alerts if alert["status"] == "open"}:
                raise LabError("acknowledge an open alert")
            self.acknowledged = ident
        elif action == "reveal_hint":
            ident = body["hint_id"]
            hint = next((row for row in self._hints(role) if row["id"] == ident), None)
            if hint is None:
                raise AccessDenied("hint is outside this workstation's scope")
            if not hint["available"]:
                raise LabError("this hint is still locked")
            if ident in self.revealed_hints:
                return self.view(role)
            self.revealed_hints[ident] = self.workload.clock
        elif action in {"preview_acl_rule", "set_acl_rule"}:
            change = change_spec(self.workload.lab, body["change"])
            if change["kind"] != "acl_rule" or not editable_change(self.manifest, change):
                raise AccessDenied("this ACL is outside Networking's change scope")
            if action == "preview_acl_rule":
                return self._policy_preview(change)
            self._record_configuration(change, self._edit_rule)
        elif action == "undo_acl_change":
            self._record_configuration(self.last_rule and self.last_rule["change"], self._undo_rule, undo=True)
        elif action in {"preview_service_state", "set_service_state"}:
            change = change_spec(self.workload.lab, body["change"])
            if change["kind"] != "service_state" or not editable_change(self.manifest, change):
                raise AccessDenied("this service is outside Networking's change scope")
            if action == "preview_service_state":
                return self._policy_preview(change)
            self._record_configuration(change, self._edit_service)
        elif action == "undo_service_change":
            self._record_configuration(self.last_service, self._undo_service, undo=True)
        elif action in {"preview_static_route", "set_static_route"}:
            change = change_spec(self.workload.lab, body["change"])
            if change["kind"] != "static_route" or not editable_change(self.manifest, change):
                raise AccessDenied("this static route is outside Networking's change scope")
            if action == "preview_static_route":
                return self._policy_preview(change)
            self._record_configuration(change, self._edit_route)
        elif action == "undo_route_change":
            self._record_configuration(self.last_route and self.last_route["change"], self._undo_route, undo=True)
        elif action in {"preview_interface_state", "set_interface_state"}:
            change = change_spec(self.workload.lab, body["change"])
            if change["kind"] != "interface_state" or not editable_change(self.manifest, change):
                raise AccessDenied("this interface is outside Networking's change scope")
            if action == "preview_interface_state":
                return self._policy_preview(change)
            self._record_configuration(change, self._edit_interface)
        elif action == "undo_interface_change":
            self._record_configuration(self.last_interface, self._undo_interface, undo=True)
        elif action == "verify":
            if self.workload.clock + RECOVERY_INTERVAL > MAX_TIME:
                raise LabError("insufficient simulation time for two recovery samples")
            self._verify()
        elif action == "submit":
            self._submit(body)
        self.revision += 1
        return self.view(role)


class Sessions:
    def __init__(self, report_file=None, *, linux_runtime=None):
        self._runs = {}
        self._lock = RLock()
        self._reports = ReportArchive(report_file) if report_file is not None else None
        self._analyzer = BatfishRunner.configured()
        self._linux_runtime = linux_runtime
        self._dns_enabled = linux_runtime is not None and linux_runtime.enabled

    def start(self, challenge=None, *, profile=None):
        with self._lock:
            self._make_room()
            if challenge is not None and profile is not None:
                raise LabError("choose a challenge package or a reference profile")
            if challenge is None:
                challenge = reference_package("policy" if profile is None else profile)
            lab, manifest = validate(challenge)
            run = Investigation(lab, manifest, analysis_enabled=self._analyzer is not None, dns_enabled=self._dns_enabled)
            tokens = {role: token_urlsafe(32) for role in INVITATION_ROLES}
            run.invitation_digests = {role: invitation_digest(token) for role, token in tokens.items()}
            self._runs[run.id] = run
            return {"ok": True, "run_id": run.id, "tokens": tokens, "revision": run.revision}

    def _make_room(self):
        if len(self._runs) < MAX_SESSIONS:
            return
        saved = next((key for key, run in self._runs.items() if run.progress_saved), None)
        if saved is None:
            raise LabError("close an investigation before opening another")
        del self._runs[saved]

    def _access(self, run_id, token):
        if not isinstance(run_id, str) or not 1 <= len(run_id) <= 64:
            raise AccessDenied("invalid investigation invitation")
        run = self._runs.get(run_id)
        if run is not None:
            role = invitation_role(run.invitation_digests, token)
            if role is None:
                raise AccessDenied("invalid investigation invitation")
            if not run.progress_saved or self._reports.checkpoint_revision(run_id) == run.revision:
                return run, role
            del self._runs[run_id]
        stored = self._reports.read_checkpoint(run_id, token) if self._reports else None
        if stored is None:
            raise AccessDenied("invalid investigation invitation")
        revision, digests, snapshot = stored
        run = Investigation.from_checkpoint(run_id, revision, digests, snapshot,
                                            analysis_enabled=self._analyzer is not None, dns_enabled=self._dns_enabled)
        self._make_room()
        self._runs[run_id] = run
        return run, invitation_role(digests, token)

    def view(self, run_id, token, observation=None):
        with self._lock:
            run, role = self._access(run_id, token)
            return run.view(role) if observation is None else run.packets(role, observation)

    def metrics(self, run_id, token):
        with self._lock:
            run, role = self._access(run_id, token)
            return run.metrics(role)

    def device_runtime(self, run_id, token, device):
        with self._lock:
            run, role = self._access(run_id, token)
            return run.device_runtime(role, device)

    def retained_report(self, run_id, token):
        report = self._reports.read(run_id, token) if self._reports else None
        if report is None:
            raise AccessDenied("retained report unavailable for this invitation")
        return report

    def observations(self, run_id, token, before, query):
        with self._lock:
            run, role = self._access(run_id, token)
            return run.observations(role, before, query)

    def events(self, run_id, token, **cursor):
        with self._lock:
            run, role = self._access(run_id, token)
            return run.events(role, **cursor)

    def _analyze_configuration(self, body, token):
        with self._lock:
            run, role = self._access(body.get("run_id"), token)
            if role != "networking":
                raise AccessDenied("independent analysis requires a Networking workstation")
            fields(body, {"action", "run_id", "revision", "change_id"})
            if integer(body["revision"], 0, 1_000_000_000) != run.revision:
                raise StaleRevision("the investigation changed; refresh the workstation")
            if run.assessment is not None:
                raise LabError("this investigation is complete")
            ident = label(body["change_id"], 11)
            record = next((item for item in run.configuration_changes if item["id"] == ident), None)
            if record is None:
                raise LabError("the configuration change is missing or no longer retained")
            if "independent_analysis" in record:
                return run.view(role)
            if self._analyzer is None:
                raise RuntimeUnavailable("Enable the optional local Batfish analyzer first.")
            packet = run.analysis_inputs.get(ident)
            if packet is None or record.get("analysis_input") != change_analysis.binding(packet):
                raise LabError("compatible forwarding inputs are unavailable for this change")
            packet = deepcopy(packet)

        try:
            result = self._analyzer.analyze(packet)
        except (RuntimeBusy, RuntimeCancelled) as error:
            raise StaleRevision(str(error)) from error

        with self._lock:
            run, role = self._access(body["run_id"], token)
            candidate = deepcopy(run)
            record = next((item for item in candidate.configuration_changes if item["id"] == ident), None)
            if candidate.assessment is not None or record is None or record.get("analysis_input") != result["binding"]:
                raise StaleRevision("the analyzed change is no longer available for this investigation")
            if "independent_analysis" in record:
                return run.view(role)
            record["independent_analysis"] = result
            candidate.revision += 1
            if candidate.progress_saved:
                self._reports.write_checkpoint(run.id, candidate.revision, run.invitation_digests,
                                               candidate.checkpoint(), expected_revision=run.revision)
            self._runs[run.id] = candidate
            return candidate.view(role)

    def _verify_dns_observation(self, body, token):
        with self._lock:
            run, role = self._access(body.get("run_id"), token)
            if role != "networking":
                raise AccessDenied("isolated DNS verification requires a Networking workstation")
            fields(body, {"action", "run_id", "revision", "observation"})
            revision = integer(body["revision"], 0, 1_000_000_000)
            if revision != run.revision:
                raise StaleRevision("the investigation changed; refresh the workstation")
            if run.assessment is not None:
                raise LabError("this investigation is complete")
            observation = integer(body["observation"], 1, 1_000_000_000)
            if any(item["binding"]["observation"] == observation for item in run.dns_evidence):
                return run.view(role)
            if not self._dns_enabled:
                raise RuntimeUnavailable("Enable the isolated Linux runtime before verifying DNS.")
            captured = run.workload.dns_inputs.get(str(observation))
            if captured is None:
                raise LabError("compatible captured DNS inputs are unavailable for this observation")
            captured = deepcopy(captured)

        try:
            result = self._linux_runtime.replay_dns(captured["modeled"])
        except (RuntimeBusy, RuntimeCancelled) as error:
            raise StaleRevision(str(error)) from error

        with self._lock:
            run, role = self._access(body["run_id"], token)
            if run.revision != revision or run.workload.dns_inputs.get(str(observation)) != captured:
                raise StaleRevision("the investigation changed during isolated DNS verification; refresh the workstation")
            candidate = deepcopy(run)
            record = investigation_dns.record(run.id, captured, result)
            candidate.dns_evidence = [*candidate.dns_evidence, record][-investigation_dns.EVIDENCE_LIMIT:]
            candidate.revision += 1
            if candidate.progress_saved:
                self._reports.write_checkpoint(run.id, candidate.revision, run.invitation_digests,
                                               candidate.checkpoint(), expected_revision=run.revision)
            self._runs[run.id] = candidate
            return candidate.view(role)

    def action(self, body, token):
        if body.get("action") == "analyze_configuration":
            return self._analyze_configuration(body, token)
        if body.get("action") == "verify_dns_observation":
            return self._verify_dns_observation(body, token)
        with self._lock:
            run, role = self._access(body.get("run_id"), token)
            action = body.get("action")
            if action in ("close", "save_progress"):
                fields(body, {"action", "run_id", "revision"})
                if role != "owner":
                    raise AccessDenied("this action requires the investigation owner")
                if integer(body["revision"], 0, 1_000_000_000) != run.revision:
                    raise StaleRevision("the investigation changed; refresh the workstation")
                if action == "close":
                    if run.progress_saved:
                        self._reports.remove_checkpoint(run.id, run.revision)
                    del self._runs[run.id]
                    return {"ok": True, "closed": run.id}
                if not self._reports or run.assessment is not None:
                    raise LabError("only an unfinished investigation with local storage can save progress")
                if run.progress_saved:
                    return run.view(role)
                candidate = deepcopy(run)
                candidate.revision += 1
                candidate.progress_saved = True
                self._reports.write_checkpoint(run.id, candidate.revision, run.invitation_digests, candidate.checkpoint())
                self._runs[run.id] = candidate
                return candidate.view(role)
            if action in ("preview_acl_rule", "preview_service_state", "preview_static_route", "preview_interface_state"):
                return run.action(role, body)
            # Publish only a successful candidate, including changes to clock and telemetry.
            candidate = deepcopy(run)
            result = candidate.action(role, body)
            if self._reports is not None and action == "submit":
                try:
                    self._reports.record_with_digests(run.id, run.manifest["title"], run.invitation_digests,
                                                      candidate.assessment,
                                                      checkpoint_revision=run.revision if run.progress_saved else None)
                except LabError as exc:
                    if run.progress_saved:
                        raise
                    candidate.report_storage = {"retained": False, "error": str(exc)}
                else:
                    candidate.report_storage = {"retained": True}
                    candidate.progress_saved = False
                result["report_storage"] = candidate.report_storage.copy()
                result["progress_saved"] = candidate.progress_saved
            elif run.progress_saved and candidate.revision != run.revision:
                self._reports.write_checkpoint(run.id, candidate.revision, run.invitation_digests,
                                               candidate.checkpoint(), expected_revision=run.revision)
            self._runs[run.id] = candidate
            return result


def _reference_citations(run, finding):
    rubric = run.manifest["rubric"]
    observations = list(run.workload.observations)
    affected = [row for row in observations if row["job"] == rubric["affected"]]
    controls = [row for row in observations if row["job"] == rubric["control"] and row["ok"]]
    service = finding.get("service")
    events = (run.workload.lab.devices[finding["device"]].runtime or {}).get("events", [])
    for failure in reversed(affected):
        reason = failure.get("reason") or {}
        if failure["ok"] or not _supports_finding(finding, reason):
            continue
        control = next((row for row in controls if row["time"] >= failure["time"]), None)
        if control is None:
            continue
        for baseline in reversed(affected):
            if not baseline["ok"] or baseline["time"] >= failure["time"]:
                continue
            citations = {"baseline": baseline["id"], "failure": failure["id"], "control": control["id"]}
            if service is None:
                return citations
            event = next((row for row in events if _supports_service_finding(row, service, baseline, failure)), None)
            if event is not None:
                return {**citations, "endpoint_event": event["id"]}
    return None


def validate_challenge(challenge):
    """Rehearse the supplied repair and submission in a disposable investigation."""
    lab, manifest = validate(challenge)
    run = Investigation(lab, manifest)
    rubric = manifest["rubric"]
    alerts = [row for row in run.workload.alerts if row["monitor"] == rubric["affected"]]
    alert = next((row for row in alerts if row["status"] == "open"), None)
    finding = finding_spec(lab, rubric)
    citations = _reference_citations(run, finding)
    result = {"ok": True, "valid": True, "devices": len(lab.devices), "links": len(lab.links),
              "initial_alert_observed": bool(alerts), "diagnostic_contrast_observed": citations is not None,
              "reference_repair_passed": None,
              "reference_attempt": {"status": "unverified", "reason": "No reference repair was supplied."}}
    if not manifest.get("reference_repair"):
        return result

    def act(role, action, **values):
        return run.action(role, {"run_id": run.id, "revision": run.revision, "action": action, **values})

    repair_actions = {"acl_rule": "set_acl_rule", "service_state": "set_service_state", "static_route": "set_static_route",
                      "interface_state": "set_interface_state"}
    try:
        if alert is not None:
            act("soc", "acknowledge", alert_id=alert["id"])
        for change in manifest["reference_repair"]:
            act("networking", repair_actions[change["kind"]], change=change)
        act("soc", "verify")
    except LabError as error:
        result.update(reference_repair_passed=False, reference_attempt={"status": "failed", "reason": str(error)})
        return result
    result["reference_repair_passed"] = run.verification["passed"]
    if rubric.get("intents"):
        result["reference_intent_checks"] = [
            {"time": sample["time"], "intents": sample["intents"]} for sample in run.verification["samples"]
        ]
    if not run.verification["passed"]:
        result["reference_attempt"] = {"status": "failed", "reason": "The recovery or policy checks failed."}
        return result
    if alert is None or citations is None:
        result["reference_attempt"] = {"status": "unverified",
                                       "reason": "The opening state lacks an actionable alert or complete citations."}
        return result
    try:
        act("soc", "submit", **finding, **citations, summary="Reference rehearsal using retained observation evidence.")
    except LabError as error:
        result["reference_attempt"] = {"status": "failed", "reason": str(error)}
        return result
    report = run.assessment
    result["reference_attempt"] = {
        "status": "passed" if all(row["met"] for row in report["criteria"]) else "failed",
        "assessment": {key: report[key] for key in ("score", "maximum", "criteria")},
    }
    return result
