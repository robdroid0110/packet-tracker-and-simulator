"""Generate a Batfish snapshot for the supported static Ethernet/IPv4 model."""

from ipaddress import IPv4Address, IPv4Network
import json
import re

from .acl_ports import normalize
from .hardware import physical_status
from .model import LabError


NODE_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,62}")
ACL_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]{0,62}")
NETWORK_PORT = re.compile(r"(g|fa)(\d+(?:/\d+){1,2}(?:\.\d+)?)")
GUEST_PORT = re.compile(r"eth\d+")
HOST_KINDS = {"pc", "server"}


def _port_name(device, port):
    if device.kind in HOST_KINDS and GUEST_PORT.fullmatch(port):
        return port
    match = NETWORK_PORT.fullmatch(port)
    if device.kind in {"router", "switch"} and match:
        media, number = match.groups()
        return {"g": "GigabitEthernet", "fa": "FastEthernet"}[media] + number
    if device.kind in {"router", "switch"} and GUEST_PORT.fullmatch(port):
        return "Ethernet" + port[3:]
    raise LabError(f"unsupported Batfish interface {device.name} {port}")


def _network_operand(value):
    network = IPv4Network(value)
    if network.prefixlen == 0:
        return "any"
    if network.prefixlen == 32:
        return f"host {network.network_address}"
    return f"{network.network_address} {network.hostmask}"


def _ports(predicate):
    if predicate is None:
        return []
    predicate = normalize(predicate)
    result = [predicate["op"], str(predicate["first"])]
    if predicate["op"] == "range":
        result.append(str(predicate["last"]))
    return result


def _validate_device(device):
    if device.kind not in HOST_KINDS | {"router", "switch"}:
        raise LabError(f"unsupported Batfish device {device.name} ({device.kind})")
    if (device.ospf_enabled or device.nat_static or device.nat_overload
            or any(route.source not in {"connected", "static"} for route in device.routes)
            or any(device.config.get(key) for key in ("eigrp", "rip", "bgp", "multilayer_switch",
                                                      "host_firewall", "port_forwards", "pppoe_session",
                                                      "hsrp", "vrrp", "dhcp_snooping", "dynamic_arp_inspection"))):
        raise LabError(f"unsupported forwarding configuration on {device.name}")
    for port in device.interfaces.values():
        if port.media not in {"console", "copper"} or port.channel_group or port.nat_role or port.bridge_group:
            raise LabError(f"unsupported forwarding interface {device.name} {port.name}")


def _ios(device, hostname):
    lines = ["version 15.2", f"hostname {hostname}", "!"]
    if device.kind == "switch":
        for vlan in sorted(device.vlans - {1}):
            lines.extend([f"vlan {vlan}", "!"])
    for port in device.interfaces.values():
        if port.media == "console":
            continue
        lines.append(f"interface {_port_name(device, port.name)}")
        if device.kind == "switch":
            lines.append(" switchport")
            if port.mode == "trunk":
                vlans = ",".join(str(tag) for tag in port.allowed_vlans) or "none"
                lines.extend([" switchport trunk encapsulation dot1q", " switchport mode trunk",
                              f" switchport trunk native vlan {port.native_vlan}", f" switchport trunk allowed vlan {vlans}"])
            else:
                lines.extend([" switchport mode access", f" switchport access vlan {port.access_vlan}"])
        if port.encapsulation_vlan is not None:
            lines.append(f" encapsulation dot1Q {port.encapsulation_vlan}")
        if port.ipv4:
            lines.append(f" ip address {port.ipv4.ip} {port.ipv4.netmask}")
        for direction, acl in (("in", port.ip_access_group_in), ("out", port.ip_access_group_out)):
            if acl is not None:
                if acl not in device.acls or not ACL_NAME.fullmatch(acl):
                    raise LabError(f"unsupported ACL binding on {device.name} {port.name}")
                lines.append(f" ip access-group {acl} {direction}")
        lines.extend([" no shutdown" if port.admin_up and device.powered else " shutdown", "!"])
    for name, rules in sorted(device.acls.items()):
        if not ACL_NAME.fullmatch(name) or not rules:
            raise LabError(f"unsupported ACL definition {device.name} {name}")
        lines.append(f"ip access-list extended {name}")
        for rule in sorted(rules, key=lambda item: item.sequence):
            if (rule.action not in {"permit", "deny"} or rule.protocol not in {"ip", "icmp", "tcp", "udp"}
                    or not 1 <= rule.sequence <= 2_147_483_647):
                raise LabError(f"unsupported ACL rule {device.name} {name}")
            operands = [str(rule.sequence), rule.action, rule.protocol, _network_operand(rule.src),
                        *_ports(rule.source_port), _network_operand(rule.dst), *_ports(rule.destination_port)]
            lines.append(" " + " ".join(operands))
        lines.append("!")
    for route in device.routes:
        if route.source != "static":
            continue
        if not route.next_hop or route.interface or route.metric != 1:
            raise LabError(f"unsupported static route {device.name} {route.network}")
        prefix = IPv4Network(route.network)
        lines.append(f"ip route {prefix.network_address} {prefix.netmask} {IPv4Address(route.next_hop)}")
    return "\n".join([*lines, "end", ""])


def _host(device, hostname):
    ports = [port for port in device.interfaces.values() if port.media != "console"]
    if len(ports) != 1:
        raise LabError(f"Batfish host {device.name} requires one Ethernet interface")
    port = ports[0]
    if not port.ipv4:
        raise LabError(f"Batfish host {device.name} requires an IPv4 address")
    name = _port_name(device, port.name)
    data = {"name": name, "prefix": str(port.ipv4)}
    if device.default_gateway:
        data["gateway"] = str(IPv4Address(device.default_gateway))
    return {"hostname": hostname, "hostInterfaces": {name: data}}


def _json(value):
    return json.dumps(value, sort_keys=True, indent=2) + "\n"


def snapshot_files(lab):
    """Return relative input files. Read only the modeled IPv4 forwarding configuration."""
    if not lab.devices:
        raise LabError("a Batfish snapshot requires a lab with devices")
    files, runtime = {}, {}
    hostnames = set()
    for name, device in sorted(lab.devices.items()):
        hostname = name.lower()
        if not NODE_NAME.fullmatch(name) or hostname in hostnames:
            raise LabError(f"invalid or ambiguous Batfish node name {name}")
        hostnames.add(hostname)
        _validate_device(device)
        if device.kind in HOST_KINDS:
            files[f"hosts/{hostname}.json"] = _json(_host(device, hostname))
            unavailable = {_port_name(device, port.name): {"lineUp": False} for port in device.interfaces.values()
                           if port.media != "console" and not (port.admin_up and device.powered)}
            if unavailable:
                runtime[hostname] = unavailable
        else:
            files[f"configs/{hostname}.cfg"] = _ios(device, hostname)
    edges = []
    for link in lab.links:
        if all(lab._iface(node, port).media == "console" for node, port in link.endpoints()):
            continue
        _, reason = physical_status(lab, link)
        if reason not in {"operational", "interface shutdown", "device powered off"}:
            raise LabError(f"unsupported Ethernet link state: {reason}")
        ends = [{"hostname": node.lower(), "interfaceName": _port_name(lab.devices[node], port)}
                for node, port in link.endpoints()]
        edges.append({"node1": ends[0], "node2": ends[1]})
    files["batfish/layer1_topology.json"] = _json({"edges": edges})
    if runtime:
        files["batfish/runtime_data.json"] = _json({"runtimeData": runtime})
    return files
