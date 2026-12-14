#!/usr/bin/env python3
"""Build a 60-device, ten-district, OSPF-routed ladder-mesh demonstration.

Uses the existing live agent API so every placement and cable is reflected in
the GUI. Refuses to modify a nonempty lab. Run against an isolated local server.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8766")
    parser.add_argument("--delay", type=float, default=0.09)
    args = parser.parse_args()
    if not args.url.startswith("http://127.0.0.1:") and not args.url.startswith("http://localhost:"):
        parser.error("Only localhost servers are accepted; do not expose the control API.")
    def request(path, body=None):
        payload = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            args.url + path, payload,
            headers={"Content-Type": "application/json"} if payload else {},
            method="POST" if body is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as response:
                return json.load(response)
        except urllib.error.HTTPError as ex:
            raise RuntimeError(f"{path}: HTTP {ex.code}: {ex.read(900)!r}") from ex
    state = request("/api/state")
    if state.get("devices") or state.get("links"):
        raise RuntimeError("Refusing to overwrite a nonempty lab; use an isolated, empty instance.")
    print("START: Live 60-device district topology; isolated lab confirmed empty", flush=True)
    number = 0
    def command(text, *, pause=True):
        nonlocal number
        result = request("/api/command", {"command": text})
        if not result.get("ok", False) or str(result.get("output", "")).startswith("ERROR:"):
            raise RuntimeError(f"Command failed: {text}: {result}")
        number += 1
        if number % 12 == 0:
            print(f"  {number:03} commands applied; latest: {text}", flush=True)
        if pause:
            time.sleep(args.delay)
        return result
    centers = [180, 510, 840, 1170, 1500]
    names = [
        "Northwest", "Market", "Hospital", "Education", "Northeast",
        "Southeast", "Industrial", "Research", "University", "Southwest"
    ]
    sites = []
    for n in range(1, 11):
        top = n <= 5
        column = n - 1 if top else 10 - n
        x = centers[column]
        sites.append({"n": n, "name": names[n-1], "x": x, "top": top,
                      "router_y": 350 if top else 470,
                      "switch_y": 212 if top else 608,
                      "client_y": 90 if top else 735})

    # First show the ten-router backbone and its access switches.
    for site in sites:
        n = site["n"]
        command(f"add router R{n:02d} {site['x']} {site['router_y']}")
    print("PHASE 1/5: 10 backbone routers visible", flush=True)
    for site in sites:
        n = site["n"]
        command(f"add switch SW{n:02d} {site['x']} {site['switch_y']}")
    print("PHASE 2/5: 10 access switches visible", flush=True)

    # Thirty wired endpoints, three per site.
    for site in sites:
        n, x, y = site["n"], site["x"], site["client_y"]
        for j, offset in enumerate((-102, 0, 102), 1):
            pc = (n - 1) * 3 + j
            command(f"add pc PC{pc:02d} {x+offset} {y}")
    print("PHASE 3/5: 30 PCs visible (50 base devices)", flush=True)

    # Four engine-backed servers and two simplified wired APs.
    for n in (2, 4, 7, 9):
        site = sites[n-1]
        command(f"add server SRV{n:02d} {site['x']+115} {site['switch_y']+5}")
    for n in (3, 8):
        site = sites[n-1]
        command(f"add-model accesspoint-pt AP{n:02d} {site['x']-115} {site['switch_y']+5}")

    # Catalog-only mobile/tablet illustrations, deliberately not claimed to
    # have working wireless simulation or attached to imaginary radio links.
    for n in (3, 8):
        site = sites[n-1]
        y = 293 if site["top"] else 525
        command(f"add-model smartphone-pt PHONE{n:02d} {site['x']-118} {y}")
        command(f"add-model tabletpc-pt TAB{n:02d} {site['x']+125} {y}")
    print("PHASE 4/5: 60 devices visible (4 servers, 2 APs, 2 phones, 2 tablets)", flush=True)

    # Build a ten-router perimeter ring, with three clean vertical rungs.
    # Router interface plan: g0/0 LAN, g0/1 clockwise, g0/2 counter-clockwise,
    # g0/3 optional ladder rung on internal router pairs.
    core_edges = []
    for i in range(1, 11):
        j = i + 1 if i < 10 else 1
        core_edges.append((i, "g0/1", j, "g0/2"))
    for i, j in ((2, 9), (3, 8), (4, 7)):
        core_edges.append((i, "g0/3", j, "g0/3"))
    for i, ai, j, bj in core_edges:
        command(f"connect R{i:02d} {ai} R{j:02d} {bj}")
    print("BACKBONE: 13 redundant links (10 ring + 3 ladder cross-links)", flush=True)

    for site in sites:
        n = site["n"]
        command(f"connect R{n:02d} g0/0 SW{n:02d} g0/1")
        for j in range(1, 4):
            pc = (n - 1) * 3 + j
            command(f"connect PC{pc:02d} eth0 SW{n:02d} fa0/{j}")
    for n in (2, 4, 7, 9):
        command(f"connect SRV{n:02d} eth0 SW{n:02d} fa0/4")
    for n in (3, 8):
        command(f"connect AP{n:02d} eth0 SW{n:02d} fa0/5")
    print("LINKS: all wired end devices and AP uplinks attached", flush=True)

    # Numbered /30 backbone segments and one /24 network per district.
    for idx, (i, ai, j, bj) in enumerate(core_edges, 1):
        command(f"ip R{i:02d} {ai} 10.254.{idx}.1/30", pause=False)
        command(f"ip R{j:02d} {bj} 10.254.{idx}.2/30", pause=False)
    for site in sites:
        n = site["n"]
        command(f"ip R{n:02d} g0/0 10.20.{n}.1/24", pause=False)
        for j in range(1, 4):
            pc = (n - 1) * 3 + j
            command(f"ip PC{pc:02d} eth0 10.20.{n}.{j+9}/24", pause=False)
            command(f"gateway PC{pc:02d} 10.20.{n}.1", pause=False)
    for n in (2, 4, 7, 9):
        command(f"ip SRV{n:02d} eth0 10.20.{n}.50/24", pause=False)
        command(f"gateway SRV{n:02d} 10.20.{n}.1", pause=False)
    for n in (3, 8):
        command(f"ip AP{n:02d} eth0 10.20.{n}.60/24", pause=False)
        command(f"gateway AP{n:02d} 10.20.{n}.1", pause=False)

    for site in sites:
        command(f"ospf R{site['n']:02d} enable", pause=False)
    print("PHASE 5/5: All addresses, gateways and OSPF configured", flush=True)

    # Grouping is visual only, with all device positions/network states intact.
    for site in sites:
        n = site["n"]
        members = [f"R{n:02d}", f"SW{n:02d}"]
        members += [f"PC{(n-1)*3+j:02d}" for j in range(1, 4)]
        if n in (2, 4, 7, 9):
            members.append(f"SRV{n:02d}")
        if n in (3, 8):
            members += [f"AP{n:02d}", f"PHONE{n:02d}", f"TAB{n:02d}"]
        result = request("/api/workspace-tools/action", {
            "action": "diagram_group",
            "name": f"District {n:02d} - {site['name']}",
            "members": members,
        })
        if not result.get("ok", False):
            raise RuntimeError(f"Could not group district {n}: {result}")
    print("LAYOUT: 10 named district regions created", flush=True)

    final = request("/api/state")
    devices = final["devices"]
    links = final["links"]
    counts = {
        "router": len([d for d in devices.values() if d["kind"] == "router"]),
        "switch": len([d for d in devices.values() if d["kind"] == "switch"]),
        "pc": len([d for d in devices.values() if d["kind"] == "pc"]),
        "server": len([d for d in devices.values() if d["kind"] == "server"]),
    }
    print("FINAL COUNTS", json.dumps({"devices": len(devices), "links": len(links), **counts}), flush=True)
    if len(devices) != 60 or len(links) != 59:
        raise AssertionError("Unexpected topology size; expected 60 devices / 59 wired connections.")

    checks = [
        ("PC01", "10.20.10.12"),  # far side
        ("PC03", "10.20.6.10"),
        ("PC08", "10.20.9.11"),
        ("PC15", "10.20.7.10"),
        ("PC28", "10.20.2.50"),  # server service subnet
        ("PC19", "10.20.4.50"),
        ("PC26", "10.20.3.60"),  # AP uplink IP
    ]
    failed = []
    for source, dst in checks:
        response = request("/api/v1/connectivity/ping",
                           {"source": source, "destination_ip": dst})
        outcome = response.get("result", response)
        reachable = outcome.get("reachable")
        print("PING", source, "->", dst, "reachable:", reachable,
              "details:", str(outcome.get("reason", outcome.get("status", "")))[:180], flush=True)
        if reachable is not True:
            failed.append((source, dst, outcome))
    if failed:
        raise RuntimeError(f"{len(failed)} ping validations failed: {failed[:3]}")
    print("COMPLETE: 60-device/59-link city ladder-mesh; 7 cross-network pings passed", flush=True)
    print("SIMULATOR", args.url, flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("BUILD FAILED:", repr(error), file=sys.stderr, flush=True)
        raise
