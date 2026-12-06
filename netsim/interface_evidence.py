"""Interface and attachment state observed by the simulator."""

from .hardware import physical_status


def interface_state(lab, device, interface):
    port = lab._iface(device, interface)
    return {"device": device, "interface": interface, "admin_up": port.admin_up,
            "operational_up": lab._iface_effective_up(device, interface)}


def failed_attachment(lab, device, interface):
    """Describe a down cable attached to the supplied endpoint."""
    link = lab.link_for(device, interface)
    if link is None:
        return None
    up, reason = physical_status(lab, link)
    if up:
        return None
    return {"reason": reason, "endpoints": [
        {"device": name, "interface": port, "admin_up": lab._iface(name, port).admin_up,
         "powered": lab.devices[name].powered}
        for name, port in link.endpoints()
    ]}
