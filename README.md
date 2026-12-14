# Packet Tracker and Simulator — Open-Source Cisco Packet Tracer Alternative

**Free, MIT-licensed network simulator and defensive cybersecurity training platform for Linux and Windows. No application login or built-in telemetry.**

Build and configure virtual networks, practise CCNA skills, investigate enterprise SOC incidents, create scored defensive CTF-style challenges, and automate topology construction through an AI agent. The local simulation engine, desktop workspace, browser interface and agent API share the same network state.

[Project website](https://robdroid0110.github.io/packet-tracker-and-simulator/) · [Quick start](#installation-on-linux-and-windows) · [Networking labs](#ccna-networking-practice-labs) · [SOC and CTF training](#soc-training-and-defensive-ctf-labs) · [AI agents](#ai-powered-network-topology-automation) · [File compatibility](#opening-pkt-and-pka-files) · [Comparison with GNS3](#packet-tracker-vs-gns3)

![Current application interface showing a 97-device simulated network](assets/screenshots/network-topology.png)

## Cisco Packet Tracer alternative

Packet Tracker is an independent, open-source alternative for learning and testing network configurations without physical equipment or a mandatory vendor account. Use a familiar visual topology editor, simulated device consoles, packet events, routing and switching tools, and built-in practice labs.

Current modeled capabilities include:

- IPv4 addressing, static routing, simplified OSPF, IPv6 static routing, SLAAC and DHCPv6.
- VLANs, 802.1Q trunks, router-on-a-stick, STP, EtherChannel, CDP and LLDP.
- DHCP and relay, DNS, HTTP, FTP/TFTP, email, AAA, syslog, SNMP, IPv4 ACLs and NAT.
- Connectivity tests, traceroute, packet-event inspection, simulation playback and scheduled traffic.
- Native JSON projects, logical and physical workspaces, original device artwork and console Tab completion.

Protocol implementations are intentionally simplified; supported behavior varies by device. Not every catalog entry has a complete simulation model. See the [feature coverage](HELP_COVERAGE.md), [device reference](OPERATING_MODES_DEVICES_REFERENCE.md) and [connectivity API](CONNECTIVITY_VERIFICATION.md).

### Desktop workspace

The desktop opens a new blank workspace on each normal launch, preserving previous projects in independent recovery sessions. The neutral black, white and grey interface surrounds a classic-style logical canvas with original filled network symbols, simple cable-type colours and live upward-green/downward-red triangle and amber-circle port indicators. The default artwork is independently drawn. An optional local-only PNG artwork profile can display user-provided graphics; proprietary graphics are not distributed with the project. The screenshots and demonstration show the public default interface. Learning activities open in a movable, resizable, non-modal window with section navigation and supported-field results; the main topology stays interactive. Linux Qt source and earlier packaged activity workflows have been tested. Physical multi-monitor placement and native Windows verification remain pending.

![Independent learning activity window with a synthetic practice lab](assets/screenshots/activity-window.png)

## Network simulation without login

The core simulator runs locally without an application account, cloud subscription or built-in analytics. Lab configurations, packet events and investigation progress stay on the machine unless the user exports them or connects an external service.

An AI provider, optional Tailscale connection or external telemetry receiver may have its own account and data-handling requirements. Do not expose the unauthenticated simulator HTTP API directly to a LAN or the Internet. See [security](SECURITY.md).

## AI-powered network topology automation

A compatible external AI agent can discover the simulator's capabilities, inspect the topology, issue supported configuration commands and verify modeled connectivity. The AI model is not bundled and requires a separately configured client.

![Actual API-driven build of a 97-device star topology in the current interface](assets/demos/agent-star-build.gif)

[Watch the application recording](assets/demos/agent-star-build.mp4) · [Reproduce the 369-command demo](tools/demo_agent_star.py) · [Capture the public interface](tools/capture_public_media.cjs)

From a source checkout, open **Connect AI** to generate local MCP setup for a compatible client such as Codex CLI or Claude Code. The stdio adapter defaults to read-only; write access is explicit. Optional local tools cover investigations and the isolated Linux HTTP/DNS fixtures. Full natural-language intent compilation and transactional whole-network validation remain development goals. The Tailscale/OAuth remote connection is experimental; live ChatGPT pairing is not verified and credentials do not persist across restart.

- [Agent manual](AGENT_MANUAL.md)
- [MCP setup and limitations](AI_AGENT_ROADMAP.md)
- [API feature contract](API_FEATURE_CONTRACT.md)

## SOC training and defensive CTF labs

Packet Tracker includes a lightweight cyber range for security operations, network troubleshooting and evidence-based defensive CTF-style exercises. Private training labs are separate from the active workspace.

| Capability | Current scope |
| --- | --- |
| Enterprise investigations | Policy, authentication/session, routing, interface availability and DNS cases in 46–47-device networks |
| SOC and networking roles | Scoped workstation invitations, packet and service evidence, permitted repair previews and undo |
| Assessment | Evidence citations, repeated recovery and denied-policy checks, scores, timed hints and reports |
| Challenge authoring | Versioned packages, editable workloads, scheduled changes, role scopes and reference rehearsals |
| Progress | Opt-in saved investigations, local report archive and resume after backend restart |
| DNS evidence | Model-gated real DNS query, PCAP and input/capture digests retained with cited investigation reports when the optional Linux worker is enabled |
| Change analysis | Compare current and proposed scoped configurations and selected forwarding paths; optional independent Batfish evidence preserves inconclusive verdicts |
| Telemetry | Bounded observation export and optional local OpenTelemetry forwarding |

Open **SOC investigation** to start a reference case, or **Creator tools** to validate a custom challenge. See the [investigation guide](INVESTIGATION.md), [cyber range reference](CYBER_RANGE.md), and [integration evidence](research/ENTERPRISE_INTEGRATIONS.md).

This is a defensive training environment, not a general-purpose exploitation platform or a universal CTF engine. The modeled events and logs are not live production SOC telemetry.

## Lightweight device runtime and real Linux HTTP and DNS checks

Modeled device processes, listeners, authenticated SSH/Telnet sessions and endpoint activity can be inspected in the Runtime tab. The optional Linux HTTP provider checks the simulator's TCP forward and return paths and listener before executing one real HTTP health request over a temporary private veth pair. The DNS provider similarly gates a non-recursive IPv4 UDP A query against the recorded local records and both model paths, using dnsmasq and dig. Both providers return genuine Ethernet capture for analysis in Wireshark/TShark; a modeled denial does not start a real worker.

The shared execution lifecycle exposes local job status and exact-ID cancellation through the Runtime panel, API and opt-in writable MCP. Independent static Batfish comparison parsed ten 47-device snapshots: 23 of 25 selected TCP checks agreed and two were inconclusive. The scoped change-analysis workflow retains captured inputs and comparison evidence. An isolated Linux kernel experiment independently reproduced forward and return failures and recovery. See [integration evidence](research/ENTERPRISE_INTEGRATIONS.md).

The isolated HTTP/DNS fixtures are not a general container or VM runtime, nor do they transmit real Ethernet frames through the simulated routers. Linux namespace prerequisites and explicit opt-in apply. [Isolated runtime guide](ISOLATED_RUNTIME.md).

## Opening .pkt and .pka files

Use **File → Open** to import supported Cisco Packet Tracer `.pkt` and `.pka` activities. Import previews report warnings before replacing the active lab. Supported activity instructions and configuration checks are local; official grading and full file fidelity are not claimed.

Native JSON is the authoritative save format. Experimental `.pkt` export is network-only and has not been validated in the vendor application. Keep original files and save an independent native copy.

[File import](FILE_IMPORT.md) · [Activity interoperability](ACTIVITY_INTEROPERABILITY.md)

## Packet Tracker vs GNS3

These tools serve overlapping but different needs. Packet Tracker prioritises a lightweight modeled network, familiar educational workspace, agent API and defensive investigations. [GNS3](https://www.gns3.com/) is designed around network emulation and simulation with virtual appliances and images. Choose GNS3 where real device operating-system behavior is required and suitable images are available. Choose Packet Tracker for lightweight modeled labs, local automation and its built-in training workflows. Packet Tracker is not a drop-in replacement for either GNS3 or Cisco Packet Tracer.

| Area | Packet Tracker | GNS3 |
| --- | --- | --- |
| Main approach | Native modeled network; optional bounded Linux HTTP/DNS fixtures | Network emulation and simulation |
| Typical starting point | Built-in modeled devices and sample labs | Virtual appliances and supported images |
| Device OS fidelity | Simplified simulated behavior | Depends on the appliance and image |
| AI and SOC | Local MCP adapter and built-in scored defensive investigations | Separate integrations and lab design as needed |

![Simulation event list and playback controls](assets/screenshots/simulation-events.png)

## CCNA networking practice labs

Open **File → Open Samples** for original concept, DHCP, design and troubleshooting exercises. Practise IP addressing, VLANs, trunking, inter-VLAN routing, ACLs, DNS and HTTP recovery. Use the modeled consoles and packet-event views to investigate failures, then run the independent sample checks.

[Sample lab guide](SAMPLES_TRANSLATION_REFERENCE.md). This is independent educational software, not an official CCNA grading or certification product.

## Installation on Linux and Windows

### Run from source

The core local server uses Python 3.12 or newer (CI targets Python 3.12). Clone the repository, start the server and open the local address in a browser:

```sh
git clone https://github.com/robdroid0110/packet-tracker-and-simulator.git
cd packet-tracker-and-simulator
python3 server.py --host 127.0.0.1 --port 8765
```

Open <http://127.0.0.1:8765>. On Windows use the installed Python command (for example, `py -3 server.py --host 127.0.0.1 --port 8765`). No proprietary device images are required for the built-in models.

### Desktop application

- Linux: install PyQt6 and PyQt6-WebEngine in a suitable Python environment and run `python3 desktop.py`. Optionally install the user application-menu entry with `python3 tools/install_linux_desktop.py`.
- Windows: the launcher uses the local browser or Edge app window. Run `py -3 desktop.py`. Build Windows executables on Windows. Latest native Windows validation is pending.
- Optional MCP and Linux execution have separate dependencies; see their guides above.

[Desktop installation and packaging](DESKTOP_APPLICATIONS.md) · [GitHub releases](https://github.com/robdroid0110/packet-tracker-and-simulator/releases)

Source availability does not imply that a current verified binary exists for every platform.

## Verification, performance and development

The December 14 publication checkout passed 586 tests (584 passed, two skipped), including optional Linux runtime and a supplied CCNA activity that remained byte-identical. The command reference audit validated 65 profiles. Chromium topology/simulation acceptance and native Qt activity tests also passed. Earlier development verification includes Chromium investigation acceptance and local MCP checks. A December 11 paired benchmark of a connected 1,000-device fixture with 867 active annex clients completed the same 1,734 modeled DNS/HTTP operations over two simulated minutes; median wall time for a 60-second simulated window fell from 61.64 to 12.90 seconds. The median native Qt packet step fell from 1,859 to 353 ms on the reference machine. These are bounded, host-specific measurements, not guarantees for arbitrary networks or real appliance emulation. See [enterprise performance methods and results](research/ENTERPRISE_PERFORMANCE.md) and [integration scope](research/ENTERPRISE_INTEGRATIONS.md).

Run the standard regression suite from the repository root:

```sh
python3 -m unittest discover -s tests -q
python3 tools/audit_command_reference.py
```

Optional tests require their documented prerequisites and fixtures. Check [CI runs](https://github.com/robdroid0110/packet-tracker-and-simulator/actions) for the public branch's actual verification.

## Feature status and contributing

[Current feature matrix](FEATURES.md) · [Architecture](ARCHITECTURE.md) · [Feature coverage](HELP_COVERAGE.md) · [Agent API](AGENT_MANUAL.md) · [SOC investigations](INVESTIGATION.md) · [Enterprise roadmap](research/ENTERPRISE_SOC_ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

Every completed feature should share the authoritative simulator, UI, agent control plane and relevant tests. Planned capabilities include richer intent-based network validation, additional isolated runtime providers, more simultaneous workload benchmarks, broader file interoperability and native Windows verification.

Licensed under [MIT](LICENSE); see [third-party notices](THIRD_PARTY_NOTICES.md). Packet Tracker and Simulator is independent and is not affiliated with, endorsed by or sponsored by Cisco or GNS3. Cisco Packet Tracer, CCNA and GNS3 are referenced for interoperability, educational context and factual comparison.
