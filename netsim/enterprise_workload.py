"""Deterministic scheduled operations over one isolated NetworkLab."""

from collections import Counter, deque
from contextlib import nullcontext
from copy import deepcopy
from heapq import heapify, heappop, heappush

from . import device_services, investigation_dns, runtime, simulation
from .authentication import remote_login
from .model import HttpTransitError, LabError


MAX_OBSERVATIONS = 512
MAX_ALERTS = 64
POLICY_DENIAL = {"acl_in_denied", "acl_out_denied", "host_firewall_denied"}


def host_ip(lab, name):
    return device_services.endpoint(lab, name)[1]


def static_route(lab, name, network):
    device = lab._device(name)
    matches = [route for route in device.routes if route.source == "static" and route.network == network]
    if device.kind != "router" or len(matches) != 1:
        raise LabError("choose one existing static route on a router")
    return matches[0]


def apply_change(lab, change):
    """Apply a validated modeled change through the ordinary simulator methods."""
    name = change["device"]
    kind = change["kind"]
    if kind == "acl_rule":
        rule = lab.add_acl_rule(name, change["acl"], change["action"], change["protocol"],
                               change["source"], change["destination"], change["sequence"],
                               change.get("source_port"), change.get("destination_port"))
        message = f"ACL {change['acl']} sequence {rule.sequence} updated"
    elif kind == "interface_state":
        lab.set_interface_state(name, change["interface"], change["up"], record=True)
        return
    elif kind == "service_state":
        enabled = change["enabled"]
        device_services.apply(lab, {"action": "service", "device": name,
                                    "service": change["service"], "enabled": enabled})
        message = f"{change['service'].upper()} service {'enabled' if enabled else 'disabled'}"
    elif kind == "static_route":
        route = static_route(lab, name, change["network"])
        route.next_hop = change["next_hop"]
        message = f"Static route {route.network} next hop set to {route.next_hop or 'unassigned'}"
    else:
        raise LabError("unsupported modeled change")
    device_services.emit_log(lab, name, message, evidence={"kind": "configuration", "device": name})


def _transport(lab, job):
    source, target = job["source"], job["target"]
    address = host_ip(lab, target)
    transport, port = device_services.PORTS[job["service"]]
    details = {}
    ok, forward, reply = lab._transit(source, address, transport, destination_port=port, diagnostic=details)
    reason = details.get("reason")
    failed_direction = details.get("stage", "forward")
    if not ok:
        if failed_direction == "reply":
            reply = details.get("hops", [target])
        else:
            forward = details.get("hops", [source])
        reason = {**(reason or {"code": "transport_unreachable"}), "stage": failed_direction}
        failed_route = details.get("failed_route")
        if failed_route and failed_route["source"] == "static":
            reason["route"] = failed_route["network"]
    if ok or len(forward) > 1:
        lab._trace_packet(transport.upper(), forward, "Forwarding control request", True,
                          headers=device_services._service_headers(lab, source, address, job["service"]))
    if ok or len(reply) > 1:
        lab._trace_packet(transport.upper(), reply, "Forwarding control return path", True,
                          headers=device_services._service_headers(lab, source, address, job["service"], reply=True))
    if not ok:
        hop = reason.get("device", source)
        header = device_services._service_headers(lab, source, address, job["service"],
                                                  reply=reason["stage"] == "reply")
        lab._packet_event(transport.upper(), hop, hop, "Forwarding control denied or unreachable", False,
                          headers={**header, "diagnostic": reason})
    return {"ok": ok, "reason": reason, "destination_ip": address, "paths": {"forward": forward, "reply": reply}}


def _probe(lab, job, dns_trace=None):
    kind, source, target = job["kind"], job["source"], job["target"]
    if kind == "login":
        reply = remote_login(lab, {"device": source, "server": target, "protocol": "ssh",
                                   "username": job["username"], "password": job["password"]})
        return {"ok": reply["ok"], "outcome": reply["outcome"], "reason": reply["reason"],
                "authentication_packet": reply["endpoint_log"]["packet_sequence"] if reply["endpoint_log"] else None,
                "identity_packet": reply["identity_log"]["packet_sequence"] if reply["identity_log"] else None}
    if kind == "http":
        host = job.get("hostname") or host_ip(lab, target)
        reply = lab.http_request(source, f"http://{host}{job.get('path', '/')}")
        return {"ok": reply["ok"] and reply.get("server") == target,
                "response": reply["status"], "server": reply["server"], "destination_ip": reply["resolved_ip"]}
    if kind == "dns":
        resolved = device_services.resolve_dns(lab, source, job["hostname"], trace=dns_trace)
        return {"ok": resolved == host_ip(lab, target), "response": resolved}
    if kind == "snmp":
        value = device_services.snmp(lab, {"device": source, "server": target, "operation": "get",
                                           "oid": "sysName", "community": job["community"]})
        return {"ok": True, "response": value}
    if kind == "transport":
        return _transport(lab, job)
    raise LabError("unknown workload probe")


class Workload:
    def __init__(self, lab, jobs, changes):
        self.lab = lab
        self.jobs = {job["id"]: job for job in jobs}
        self.changes = changes
        self.queue = [(job["offset"], 1, job["id"]) for job in jobs]
        self.queue.extend((change["offset"], 0, index) for index, change in enumerate(changes))
        heapify(self.queue)
        self.clock = 0
        self.next_id = 1
        self.observations = deque(maxlen=MAX_OBSERVATIONS)
        self.alerts = deque(maxlen=MAX_ALERTS)
        self.latest = {}
        self.streaks = {}
        self.active_alerts = {}
        self.probe_counts = Counter()
        self.session_peers = {}
        self.dns_revision = None
        self.dns_inputs = {}

    def _session_probe(self, job):
        lab = self.lab
        key = job["id"]
        runtime.expire(lab)
        peer = self.session_peers.get(key)
        device = lab.devices.get(peer[0]) if peer else None
        active = runtime.find_session(device, peer[1]) if device else None
        if active is None:
            result = runtime.open_session(lab, {"device": job["source"], "server": job["target"],
                                               "protocol": job.get("protocol", "ssh"),
                                               "username": job["username"], "password": job["password"],
                                               "timeout": job.get("timeout", runtime.SESSION_TIMEOUT)})
        else:
            result = runtime.probe_session(lab, device, active)
        session = result.get("session")
        if session is None:
            self.session_peers.pop(key, None)
            return {key: value for key, value in result.items() if key != "session"}
        self.session_peers[key] = session["target"], session["id"]
        return {"ok": True, "outcome": "keepalive" if active else result["outcome"],
                "session_id": session["id"], "authentication_packet": session["authentication_packet"],
                "runtime_device": session["target"]}

    def _monitor(self, job, row):
        threshold = job.get("alert_after")
        if not threshold:
            return
        key = job["id"]
        if row["ok"]:
            self.streaks[key] = 0
            active = self.active_alerts.pop(key, None)
            if active is not None:
                active.update(status="recovered", recovery_observation=row["id"], recovered_at=row["time"])
            return
        self.streaks[key] = self.streaks.get(key, 0) + 1
        if self.streaks[key] == threshold:
            alert = {"id": f"A{row['id']}", "monitor": key, "source": row["source"], "target": row["target"],
                     "kind": job["kind"], "opened_at": row["time"], "observation": row["id"], "status": "open"}
            self.active_alerts[key] = alert
            self.alerts.append(alert)

    def probe(self, job_id, *, scheduled=False):
        job = self.jobs[job_id]
        dns_trace = [] if job["kind"] == "dns" else None
        before = self.lab.packet_counter
        try:
            # These probes update evidence and learned state while the topology
            # stays stable. Reuse forwarding lookups across service exchanges.
            with self.lab._forwarding_scope():
                output = self._session_probe(job) if job["kind"] == "session" else _probe(self.lab, job, dns_trace)
        except HttpTransitError as exc:
            output = {"ok": False, "reason": exc.reason, "destination_ip": exc.address}
        except LabError:
            output = {"ok": False, "reason": investigation_dns.failure(dns_trace) or {"code": "modeled_service_unavailable"}}
        after = self.lab.packet_counter
        row = {**output, "id": self.next_id, "time": self.clock, "observed_at": self.lab.simulation["master_time"],
               "job": job_id, "scheduled": scheduled,
               "kind": job["kind"], "source": job["source"], "target": job["target"],
               "first_packet": before + 1 if after > before else None,
               "last_packet": after if after > before else None}
        self.next_id += 1
        if self.dns_inputs and len(self.observations) == MAX_OBSERVATIONS:
            self.dns_inputs.pop(str(self.observations[0]["id"]), None)
        self.observations.append(row)
        if self.dns_revision is not None and dns_trace:
            captured = investigation_dns.capture(self.lab, row, dns_trace, self.dns_revision)
            if captured is not None:
                if len(self.dns_inputs) >= investigation_dns.INPUT_LIMIT:
                    del self.dns_inputs[next(iter(self.dns_inputs))]
                self.dns_inputs[str(row["id"])] = captured
        self.latest[job_id] = row
        self.probe_counts[(job_id, "success" if row["ok"] else "failure")] += 1
        if scheduled:
            self._monitor(job, row)
        return row

    def advance(self, seconds):
        target = self.clock + seconds
        while self.queue and self.queue[0][0] <= target:
            at, member, ident = self.queue[0]
            if member == 0:
                heappop(self.queue)
                self._advance_clock(at)
                apply_change(self.lab, self.changes[ident]["change"])
            else:
                scheduled = self.lab.simulation
                # Simulation tasks can change an endpoint while time advances.
                # Share only between scheduled probes with no such work and
                # end the scope before every explicit configuration change.
                pending = scheduled["pending"] or any(pdu["next_due"] is not None for pdu in scheduled["pdus"].values())
                scope = nullcontext() if pending else self.lab._forwarding_scope()
                with scope:
                    self._advance_probes(target)
        self._advance_clock(target)

    def _advance_probes(self, target):
        while self.queue and self.queue[0][0] <= target and self.queue[0][1] == 1:
            at, member, ident = heappop(self.queue)
            self._advance_clock(at)
            self.probe(ident, scheduled=True)
            interval = self.jobs[ident].get("interval")
            if interval is not None:
                heappush(self.queue, (at + interval, member, ident))

    def _advance_clock(self, target):
        delta = max(0, target - self.lab.simulation["master_time"])
        simulation.advance(self.lab, delta)
        self.clock = target

    def checkpoint(self):
        state = {"clock": self.clock, "next_id": self.next_id, "queue": list(self.queue),
                 "observations": list(self.observations), "alerts": list(self.alerts),
                 "latest": self.latest, "streaks": self.streaks, "active_alerts": self.active_alerts,
                 "probe_counts": [(job, outcome, count) for (job, outcome), count in self.probe_counts.items()],
                 "session_peers": self.session_peers}
        if self.dns_inputs:
            state["dns_inputs"] = self.dns_inputs
        return state

    @classmethod
    def from_checkpoint(cls, lab, jobs, changes, state):
        workload = cls(lab, jobs, changes)
        if not isinstance(state, dict) or state.keys() - {"dns_inputs"} != workload.checkpoint().keys():
            raise LabError("invalid saved investigation workload")
        clock, next_id = state["clock"], state["next_id"]
        if type(clock) is not int or clock < 0 or type(next_id) is not int or next_id < 1:
            raise LabError("invalid saved investigation clock or observation sequence")
        observations = state["observations"]
        retained = min(next_id - 1, MAX_OBSERVATIONS)
        if (not isinstance(observations, list) or len(observations) != retained
                or any(not isinstance(row, dict) or row.get("id") != ident or row.get("job") not in workload.jobs
                       for ident, row in enumerate(observations, next_id - retained))):
            raise LabError("invalid saved investigation observations")

        queue = state["queue"]
        if not isinstance(queue, list) or len(queue) > len(jobs) + len(changes):
            raise LabError("invalid saved investigation schedule")
        for at, member, ident in queue:
            if type(at) is not int or at <= clock or type(member) is not int:
                raise LabError("invalid saved investigation schedule time")
            if member == 0:
                if type(ident) is not int or not 0 <= ident < len(changes) or at != changes[ident]["offset"]:
                    raise LabError("invalid saved investigation configuration change")
            elif member != 1 or ident not in workload.jobs:
                raise LabError("invalid saved investigation probe")
        totals = Counter({(job, outcome): count for job, outcome, count in state["probe_counts"]})
        if (any(job not in workload.jobs or outcome not in {"success", "failure"} or type(count) is not int or count < 1
                for (job, outcome), count in totals.items()) or sum(totals.values()) != next_id - 1):
            raise LabError("invalid saved investigation probe counts")
        alerts = state["alerts"]
        if not isinstance(alerts, list) or len(alerts) > MAX_ALERTS:
            raise LabError("invalid saved investigation alerts")
        by_id = {alert["id"]: alert for alert in alerts}
        for key in ("latest", "streaks", "session_peers", "active_alerts"):
            values = state[key]
            if not isinstance(values, dict) or values.keys() - workload.jobs.keys():
                raise LabError("invalid saved investigation monitor or session state")
        workload.clock, workload.next_id = clock, next_id
        workload.queue = [tuple(entry) for entry in queue]
        heapify(workload.queue)
        workload.observations.extend(observations)
        workload.alerts.extend(alerts)
        workload.active_alerts = {job: by_id.get(alert["id"], alert) for job, alert in state["active_alerts"].items()}
        workload.latest = state["latest"]
        workload.streaks = state["streaks"]
        workload.session_peers = state["session_peers"]
        workload.probe_counts = totals
        workload.dns_inputs = investigation_dns.inputs_from_checkpoint(state.get("dns_inputs", {}), observations)
        return workload

    def packets(self, row):
        first, last = row["first_packet"], row["last_packet"]
        if first is None:
            return []
        return [deepcopy(packet) for packet in self.lab.simulation["events"] if first <= packet["seq"] <= last]

    def observation(self, ident):
        return next((row for row in self.observations if row["id"] == ident), None)
