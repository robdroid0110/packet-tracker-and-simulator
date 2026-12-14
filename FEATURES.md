# Current feature matrix

Packet Tracker and Simulator shares one modeled network state across the desktop, browser and local agent API. This is a capability inventory, not a claim of full Cisco device or protocol emulation.

| Area | Available | Boundaries |
| --- | --- | --- |
| Desktop | Neutral application chrome, logical/physical workspaces, blank startup, independent recovery sessions, device dialogs and separate activity window | Native Linux Qt tested; current Windows target needs direct verification |
| Logical canvas | Original filled device icons, cable-type styles, endpoint lights, model/name labels, layout preview/undo, selection, grouping, zoom, packet envelopes | Optional external user artwork is local only; exact vendor UI parity is not claimed |
| Networking | Modeled IPv4/IPv6, routing, switching, VLANs, STP, EtherChannel, ACLs, NAT, DHCP, DNS and selected applications | Feature coverage varies by model; not cycle-accurate or a full network OS |
| Simulation | Scheduled PDUs, playback, filters, packet-event detail and modeled reachability | Modeled traces are not real packet captures |
| File compatibility | Native JSON, partial PKT/PKA import, instruction navigation, supported-field checks, experimental network-only PKT export | Full vendor grading, export validation and fidelity not claimed |
| AI and automation | Local HTTP API, batch commands, capability discovery, local MCP with explicit write access | AI model is external; remote OAuth/Tailscale pairing experimental |
| Defensive training | Private policy, authentication/session, routing, interface and DNS investigations; scoped repair, recovery checks, reports, creator rehearsals | Not a universal CTF engine or production SOC |
| Runtime | Modeled authenticated sessions, processes and listeners; optional model-gated real HTTP and DNS workers with PCAP, shared cancellation lifecycle | Linux prerequisites; bounded fixtures, no general-purpose VM/container engine |
| DNS investigation | Captured observation inputs, optional real DNS evidence, digest-bound PCAP citations and retained reports | Direct IPv4 UDP A, bounded local CNAME, NXDOMAIN and modeled denial only |
| Change analysis | Scoped configuration impact comparisons; independent static Batfish comparisons where enabled | Selected forwarding checks; inconclusive results remain inconclusive |
| Scaling | Connected fixtures to 1,000 devices, measured active DNS/HTTP workload and unchanged-canvas reuse | See measured workload and host; actual large edits and transfers remain expensive |

## Evidence and reference

- [Protocol and UI coverage](HELP_COVERAGE.md)
- [Desktop and recovery](DESKTOP_APPLICATIONS.md)
- [Activity interoperability](ACTIVITY_INTEROPERABILITY.md)
- [Agent manual](AGENT_MANUAL.md) and [MCP](AI_AGENT_ROADMAP.md)
- [Investigation guide](INVESTIGATION.md) and [isolated runtime](ISOLATED_RUNTIME.md)
- [Integration evidence](research/ENTERPRISE_INTEGRATIONS.md) and [performance measurements](research/ENTERPRISE_PERFORMANCE.md)

The public screenshots and GIF show the real source interface using synthetic projects and the original redistributable artwork. An external artwork directory is optional; the application does not download or distribute third-party device art.
