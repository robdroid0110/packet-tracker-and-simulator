"""Original segmented enterprise used as a baseline for defensive exercises."""

from . import device_services
from .model import NetworkLab


DEPARTMENTS = (
    ("Networking", "NET", 10, 3),
    ("Cybersecurity", "SOC", 20, 3),
    ("IT", "IT", 30, 4),
    ("Finance", "FIN", 40, 6),
    ("HR", "HR", 50, 5),
)
CORE = "CORE"
FIREWALL = "EDGE-FW"
SERVICES_ACL = "SHARED-SERVICES"
MGMT_RULE = 10
DNS = "DNS-01"
DHCP = "DHCP-01"
AAA = "AUTH-01"
JUMP = "OPS-JUMP"
SIEM = "SIEM-01"
MONITOR = "NMS-01"
PARTNER_NETWORK = "198.51.100.0/24"
MAINTENANCE_RELAY = "MAINT-RELAY"


def subnet(vlan):
    return f"10.77.{vlan}.0/24"


def address(vlan, host):
    return f"10.77.{vlan}.{host}"


def configure_service(lab, device, service, **settings):
    return device_services.apply(lab, {"action": "service", "device": device, "service": service, **settings})


def build(*, partner_paths=False):
    """Return a new routed lab and its inventory. All links and services are modeled."""
    lab = NetworkLab()
    inventory = {}

    def device(name, kind, zone, x, y, model=""):
        lab.add_device(kind, name, x, y, model)
        inventory[name] = {"zone": zone, "kind": kind}

    def ethernet_host(name, kind, zone, switch, port, x, y, *, vlan=None, ip=None, gateway=None):
        device(name, kind, zone, x, y)
        lab.connect(switch, port, name, "eth0")
        if vlan is not None:
            lab.set_switchport_access(switch, port, vlan)
        if ip is not None:
            lab.set_ip(name, "eth0", ip + "/24")
            lab.set_gateway(name, gateway)
        inventory[name]["vlan"] = vlan

    def trunk(switch, access_port, distribution_port, tags):
        lab.connect(switch, access_port, "DIST-SW", distribution_port)
        lab.set_switchport_trunk(switch, access_port, tags)
        lab.set_switchport_trunk("DIST-SW", distribution_port, tags)

    device(CORE, "router", "Networking", 730, 140)
    device(FIREWALL, "router", "Perimeter", 1330, 140, "ASA 5506")
    device("DIST-SW", "switch", "Networking", 730, 270)
    lab.connect(CORE, "g0/0", "DIST-SW", "g0/1")
    lab.set_switchport_trunk("DIST-SW", "g0/1", [10, 20, 30, 40, 50, 60, 65, 70])
    lab.connect(CORE, "g0/1", FIREWALL, "g0/0")
    lab.set_ip(CORE, "g0/1", "10.77.254.1/30")
    lab.set_ip(FIREWALL, "g0/0", "10.77.254.2/30")
    lab.add_static_route(CORE, "0.0.0.0/0", next_hop="10.77.254.2")
    for vlan in (10, 20, 30, 40, 50, 60, 65, 70):
        lab.add_subinterface(CORE, "g0/0", vlan, address(vlan, 1) + "/24")
        lab.add_static_route(FIREWALL, subnet(vlan), next_hop="10.77.254.1")

    for index, (zone, prefix, vlan, count) in enumerate(DEPARTMENTS, 1):
        x = (index - 1) * 260 + 110
        switch = prefix + "-SW"
        device(switch, "switch", zone, x, 410)
        trunk(switch, "g0/1", f"fa0/{index}", [vlan])
        for host in range(1, count + 1):
            ethernet_host(f"{prefix}-{host:02}", "pc", zone, switch, f"fa0/{host}",
                          x + 90 * ((host - 1) % 3 - 1), 530 + 105 * ((host - 1) // 3), vlan=vlan)

    device("FIN-SVC-SW", "switch", "Finance services", 890, 760)
    trunk("FIN-SVC-SW", "g0/1", "fa0/6", [60, 65])
    for index, (name, vlan) in enumerate((("FIN-APP", 60), ("FIN-DATA", 65)), 1):
        ethernet_host(name, "server", "Finance services", "FIN-SVC-SW", f"fa0/{index}",
                      790 + 130 * index, 875, vlan=vlan, ip=address(vlan, 10), gateway=address(vlan, 1))

    device("SERVICES-SW", "switch", "Shared services", 390, 760)
    trunk("SERVICES-SW", "g0/1", "fa0/7", [70])
    trunk("SERVICES-SW", "g0/2", "fa0/8", [70])
    services = (DNS, DHCP, AAA, JUMP, SIEM, MONITOR, "INTRANET", "HR-APP")
    for index, name in enumerate(services, 1):
        ethernet_host(name, "server", "Shared services", "SERVICES-SW", f"fa0/{index}",
                      170 + (index - 1) % 4 * 145, 875 + (index - 1) // 4 * 105,
                      vlan=70, ip=address(70, index + 9), gateway=address(70, 1))

    device("EXTERNAL-SW", "switch", "External", 1580, 300)
    lab.connect(FIREWALL, "g0/1", "EXTERNAL-SW", "g0/1")
    lab.set_ip(FIREWALL, "g0/1", "203.0.113.1/24")
    for index in (1, 2):
        ethernet_host(f"EXT-{index:02}", "pc", "External", "EXTERNAL-SW", f"fa0/{index}",
                      1450 + 110 * index, 430, ip=f"203.0.113.{index + 9}", gateway="203.0.113.1")
    device("DMZ-SW", "switch", "DMZ", 1380, 550)
    lab.connect(FIREWALL, "g0/2", "DMZ-SW", "g0/1")
    lab.set_ip(FIREWALL, "g0/2", "198.51.100.1/24")
    ethernet_host("PARTNER-PORTAL", "server", "DMZ", "DMZ-SW", "fa0/1", 1380, 670,
                  ip="198.51.100.10", gateway="198.51.100.1")

    for name, info in inventory.items():
        if lab.devices[name].interfaces.get("eth0") and lab.devices[name].interfaces["eth0"].ip:
            info["ip"] = str(lab.devices[name].interfaces["eth0"].ipv4.ip)
    configure_service(lab, DHCP, "dhcp")
    for zone, prefix, vlan, count in DEPARTMENTS:
        lab.add_dhcp_pool(DHCP, prefix, subnet(vlan), address(vlan, 1), address(vlan, 100),
                          address(vlan, 199), inventory[DNS]["ip"])
        lab.set_helper_address(CORE, f"g0/0.{vlan}", inventory[DHCP]["ip"])
        for host in range(1, count + 1):
            name = f"{prefix}-{host:02}"
            lab.dhcp_request(name, "eth0")
            inventory[name]["ip"] = str(lab.devices[name].interfaces["eth0"].ipv4.ip)

    configure_service(lab, DNS, "dns")
    pages = (
        ("INTRANET", "intranet.enterprise.test", "Employee intranet"),
        ("FIN-APP", "finance.enterprise.test", "Finance application"),
        ("FIN-DATA", "ledger.enterprise.test", "Finance records service"),
        ("HR-APP", "hr.enterprise.test", "Employee services"),
        ("PARTNER-PORTAL", None, "Partner portal"),
    )
    for name, dns_name, page in pages:
        configure_service(lab, name, "http")
        lab.set_http_page(name, "/", f"<h1>{page}</h1>")
        if dns_name:
            lab.dns_record(DNS, dns_name, inventory[name]["ip"])
            inventory[name]["dns_name"] = dns_name

    configure_service(lab, SIEM, "syslog")
    configure_service(lab, AAA, "radius")
    configure_service(lab, JUMP, "ssh")
    configure_service(lab, JUMP, "snmp", community="enterprise-monitor")
    lab.devices[JUMP].config.update(aaa_server=inventory[AAA]["ip"], aaa_protocol="radius",
                                   aaa_secret="enterprise-example-secret")
    device_services.apply(lab, {"action": "aaa_client", "device": AAA, "client_ip": inventory[JUMP]["ip"],
                                "secret": "enterprise-example-secret", "name": JUMP})
    for name in (CORE, FIREWALL, AAA, JUMP, "INTRANET", "FIN-APP", "HR-APP"):
        device_services.apply(lab, {"action": "logging", "device": name, "server": inventory[SIEM]["ip"]})

    def acl(device_name, name, action, protocol, source, target, sequence=None, **ports):
        lab.add_acl_rule(device_name, name, action, protocol, source,
                         inventory[target]["ip"] if target in inventory else target, sequence, **ports)

    for seq, client in ((MGMT_RULE, "SOC-01"), (20, "IT-01"), (30, "NET-01")):
        acl(CORE, SERVICES_ACL, "permit", "tcp", inventory[client]["ip"], JUMP, seq, destination_port=22)
    acl(CORE, SERVICES_ACL, "deny", "tcp", "any", JUMP, 40, destination_port=22)
    acl(CORE, SERVICES_ACL, "permit", "tcp", subnet(50), "HR-APP", 50, destination_port=80)
    acl(CORE, SERVICES_ACL, "deny", "tcp", "any", "HR-APP", 60, destination_port=80)
    acl(CORE, SERVICES_ACL, "permit", "ip", "any", "any", 70)
    lab.set_access_group(CORE, "g0/0.70", SERVICES_ACL, "out")
    acl(CORE, "FINANCE-APPLICATION", "permit", "tcp", subnet(40), "FIN-APP", destination_port=80)
    lab.set_access_group(CORE, "g0/0.60", "FINANCE-APPLICATION", "out")
    acl(CORE, "FINANCE-DATA", "permit", "tcp", inventory["FIN-APP"]["ip"], "FIN-DATA", destination_port=80)
    lab.set_access_group(CORE, "g0/0.65", "FINANCE-DATA", "out")
    # The records service's return traffic also enters the Finance application VLAN.
    acl(CORE, "FINANCE-APPLICATION", "permit", "tcp", inventory["FIN-DATA"]["ip"], "FIN-APP", source_port=80)

    acl(FIREWALL, "EXTERNAL-IN", "permit", "tcp", "203.0.113.0/24", "PARTNER-PORTAL", destination_port=80)
    lab.set_access_group(FIREWALL, "g0/1", "EXTERNAL-IN", "in")
    acl(FIREWALL, "DMZ-IN", "permit", "tcp", inventory["PARTNER-PORTAL"]["ip"], "203.0.113.0/24", source_port=80)
    lab.set_access_group(FIREWALL, "g0/2", "DMZ-IN", "in")

    for index, (zone, _, vlan, _) in enumerate(DEPARTMENTS):
        lab.add_note(48 + 260 * index, 360, f"{zone} · VLAN {vlan}")
    lab.add_note(160, 720, "Shared services · VLAN 70")
    lab.add_note(825, 720, "Finance services · VLANs 60, 65")
    lab.add_note(1515, 245, "Simulated external network")
    if partner_paths:
        _partner_transit(lab, inventory)
    return lab, inventory


def _partner_transit(lab, inventory):
    """Add a second firewall uplink and an isolated maintenance relay."""
    lab.add_subinterface(CORE, "g0/0", 80, "10.77.254.17/29")
    lab.set_switchport_trunk("DIST-SW", "g0/1", [10, 20, 30, 40, 50, 60, 65, 70, 80])
    lab.add_device("router", MAINTENANCE_RELAY, 1090, 265)
    inventory[MAINTENANCE_RELAY] = {"kind": "router", "zone": "Perimeter", "ip": "10.77.254.19"}
    for name, port, address, switchport in (
        (FIREWALL, "g0/3", "10.77.254.18/29", "fa0/9"),
        (MAINTENANCE_RELAY, "g0/0", "10.77.254.19/29", "fa0/10"),
    ):
        lab.connect(name, port, "DIST-SW", switchport)
        lab.set_switchport_access("DIST-SW", switchport, 80)
        lab.set_ip(name, port, address)
    lab.add_static_route(CORE, PARTNER_NETWORK, next_hop="10.77.254.2")
    lab.add_static_route(MAINTENANCE_RELAY, PARTNER_NETWORK, next_hop="10.77.254.18")
    client, portal = (inventory[name]["ip"] for name in ("SOC-01", "PARTNER-PORTAL"))
    lab.add_acl_rule(FIREWALL, "PARTNER-OPS", "permit", "tcp", client, portal, 10, destination_port=80)
    lab.add_acl_rule(FIREWALL, "PARTNER-OPS", "deny", "tcp", "any", portal, 20, destination_port=80)
    lab.add_acl_rule(FIREWALL, "PARTNER-OPS", "permit", "ip", "any", "any", 30)
    for interface in ("g0/0", "g0/3"):
        lab.set_access_group(FIREWALL, interface, "PARTNER-OPS", "in")
    lab.add_acl_rule(FIREWALL, "DMZ-IN", "permit", "tcp", portal, client, source_port=80)
