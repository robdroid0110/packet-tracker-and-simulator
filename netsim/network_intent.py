"""Typed forwarding and endpoint state requirements for a modeled lab."""

from .device_services import PORTS
from .model import LabError
from .simulation import label


MAX_INTENTS = 12
MAX_WAYPOINTS = 16
MAX_ID_LENGTH = 32
MAX_LABEL_LENGTH = 100
INTERFACE_FLAGS = ("admin_up", "operational_up")
KINDS = {
    "path": {"required": ["job", "direction"], "optional": ["through", "avoids"]},
    "listener": {"required": ["device", "service", "listening"], "optional": []},
    "interface": {"required": ["device", "interface"], "optional": list(INTERFACE_FLAGS)},
}


def schema():
    return {
        "common_fields": ["id", "label", "kind"],
        "kinds": KINDS,
        "maximum": MAX_INTENTS,
        "max_id_length": MAX_ID_LENGTH,
        "max_label_length": MAX_LABEL_LENGTH,
        "path": {
            "job_kind": "transport", "directions": ["forward", "reply"],
            "delivery": "The transport probe must succeed in both directions",
            "through": "Ordered routed waypoints",
            "avoids": "Routed devices that must be absent",
            "maximum_waypoints_per_list": MAX_WAYPOINTS,
        },
        "listener": {"services": list(PORTS), "listening": "boolean"},
        "interface": {"admin_up": "Configured administrative state", "operational_up": "Modeled line protocol state",
                      "requirements": "Supply one or both boolean states"},
    }


def validate(intents, jobs, devices):
    if not isinstance(intents, list) or len(intents) > MAX_INTENTS:
        raise LabError(f"enter up to {MAX_INTENTS} network intent checks")
    seen = set()
    for intent in intents:
        kind = intent.get("kind") if isinstance(intent, dict) else None
        if not isinstance(kind, str) or kind not in KINDS:
            raise LabError("unknown network intent kind")
        required = {"id", "label", "kind", *KINDS[kind]["required"]}
        if not required <= intent.keys() or intent.keys() - required - set(KINDS[kind]["optional"]):
            raise LabError("missing or unexpected network intent fields")
        ident = label(intent["id"], MAX_ID_LENGTH)
        label(intent["label"], MAX_LABEL_LENGTH)
        if ident in seen:
            raise LabError("duplicate network intent ID")
        seen.add(ident)
        if kind == "path":
            job = jobs.get(label(intent["job"], 32))
            if job is None or job["kind"] != "transport":
                raise LabError("path intent requires a transport probe")
            if intent["direction"] not in ("forward", "reply"):
                raise LabError("path intent direction must be forward or reply")
            through, avoids = (intent.get(key, []) for key in ("through", "avoids"))
            for waypoints in (through, avoids):
                if (not isinstance(waypoints, list) or len(waypoints) > MAX_WAYPOINTS
                        or any(not isinstance(name, str) or name not in devices for name in waypoints)
                        or len(set(waypoints)) != len(waypoints)):
                    raise LabError("path intent waypoints must be unique modeled devices")
            if not (through or avoids) or set(through).intersection(avoids):
                raise LabError("path intent requires nonconflicting waypoints to include or avoid")
        elif kind == "listener":
            if (label(intent["device"], 64) not in devices or label(intent["service"], 32) not in PORTS
                    or type(intent["listening"]) is not bool):
                raise LabError("listener intent requires a modeled device, service and boolean listening state")
        else:
            name, port = label(intent["device"], 64), label(intent["interface"], 64)
            if name not in devices or port not in devices[name].interfaces:
                raise LabError("interface intent requires an existing modeled interface")
            expected = [intent[key] for key in INTERFACE_FLAGS if key in intent]
            if not expected or any(type(state) is not bool for state in expected):
                raise LabError("interface intent requires a boolean administrative or operational state")
            if intent.get("admin_up") is False and intent.get("operational_up") is True:
                raise LabError("a shutdown interface cannot be operationally up")


def check(intent, observed):
    """Evaluate observed state without applying a change or generating traffic."""
    if intent["kind"] == "path":
        path = observed.get("paths", {}).get(intent["direction"], [])
        hops = iter(path)
        met = (observed["ok"] and bool(path) and all(name in hops for name in intent.get("through", []))
               and not set(path).intersection(intent.get("avoids", [])))
        evidence = {"observation": observed["id"], "path": path, "reachable": observed["ok"],
                    "reason": observed.get("reason")}
    elif intent["kind"] == "listener":
        met = observed["listening"] is intent["listening"]
        evidence = observed
    else:
        met = all(observed[key] is intent[key] for key in INTERFACE_FLAGS if key in intent)
        evidence = observed
    return {"assertion": intent, "met": met, "evidence": evidence}
