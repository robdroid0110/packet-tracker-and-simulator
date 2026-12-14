# Optional Advanced Mode: ecosystem and architecture research

**Research date:** 2026-11-07. This document is a decision proposal, not an implemented mode. Measurements and reproducible simulator defects are in [Functional, performance and UI evaluation](PHASE_EVALUATION.md). External product claims are linked to primary documentation where available; user opinions are labeled as individual reports.

## Recommendation

Keep the current interface and Python-backed simulated engine as the default. First fix correctness, local API authorization and the measured graph bottleneck. Then evaluate an **opt-in worker** that runs selected virtual or container nodes, controlled through the same backend used by the GUI and agents. The Advanced toggle should reveal capabilities and prerequisites; it should not silently convert existing nodes or make a lightweight lab launch virtual machines.

A first useful advanced experiment is two legally distributable Linux guests or containers connected in an **isolated** virtual network, with lifecycle, console and capture exposed through the normal API. A later, explicitly separate experiment must prove communication between an emulated node and a simulated device. Today Packet Tracker and Simulator's ping path is a model computation, not an Ethernet interface that can be attached directly to QEMU. Showing both kinds of icon on a canvas would not by itself produce a working hybrid network.

The local [QEMU probe](performance/qemu.json) started this host's Linux kernel with no network, disk or initramfs: KVM reported enabled and reached the expected missing-root panic in 0.59 s; TCG did so in 2.81 s. These are **single small kernel experiments**, not router image boot times, appliance validation, hybrid-network evidence or a general KVM-versus-TCG speedup. It verifies that this particular Linux host can initialize QEMU/KVM.

## What other products actually offer

| Product | Verified strengths and constraints | Relevance |
| --- | --- | --- |
| legacy network simulator | vendor describes a network **simulation and visualization** teaching tool for networking, IoT and cybersecurity, with no hardware required. Its Simulation Mode exposes steps. vendor Networking Academy. | Fast onboarding, familiar canvas, bounded labs, step-by-step explanation and exercises. Compatibility with every IOS command or hardware timing should not be assumed. |
| GNS3 | Its [controller/compute design](https://docs.gns3.com/docs-3.1-en/web-ui/manage-computes) separates project/API control from local or remote compute nodes. It can run QEMU and container workloads, alongside some built-in modeled components. [Getting started](https://docs.gns3.com/docs). | Adopt the separation of control and execution, resource inspection, image/template metadata, packet capture and remote workers as patterns. Real images do not automatically reproduce every physical ASIC or platform feature. |
| EVE-NG | [Vendor features](https://www.eve-ng.net/index.php/features/) include a browser topology designer, KVM acceleration, capture and real-network interaction; features vary by edition. Its [official licensing page](https://www.eve-ng.net/index.php/documentation/license/) distinguishes BSD-covered PHP/C components from proprietary UI, Go and other components. The vendor [download page](https://www.eve-ng.net/index.php/download/) says the older Community edition reached end of support in June 2026; its [comparison](https://www.eve-ng.net/index.php/features-compare/) lists a limited Freemium tier. | Useful as a UX and image-lifecycle reference. Do not describe the entire product or its UI as unrestricted open source, and verify current edition terms before using it. |
| vendor Modeling Labs | vendor supplies reference platform images and supports other VM images; the vendor's FAQ explicitly notes exceptions to physical-device feature equivalence. Its community catalog separates shareable node definitions from restricted images. | Compatibility should be a per-image contract with a stated version, supported features and legal rights. |
| Containerlab | [Containerlab](https://containerlab.dev/) orchestrates Linux containers and virtual wiring, and can also launch some VM-based devices via integrations. | Declarative topology, image kinds, per-node configuration and reproducible lab definitions are useful patterns; containers still share a host kernel. |
| Mininet / Open vSwitch | [Mininet](https://github.com/mininet/mininet) models hosts, switches and links with Linux networking; [OVS](https://github.com/openvswitch/ovs/blob/main/README.rst) supplies a programmable virtual switch and VLAN features. | Proven building blocks for Linux worker experiments; their networking and privilege requirements are different from a pure browser app. |

GNS3's current documentation also describes [AI packet-analysis tooling](https://docs.gns3.com/docs-3.1-en/ai-tools/use-ai-packet-analysis). Agent integration alone should therefore not be marketed as an exclusive differentiator. A stronger opportunity is reliable, inspectable actions with the same authoritative state as a beginner-friendly workspace.

### Community signals, not a representative survey

The following are individual discussions or issue reports, not independently reproduced product defects or statistics about all users:

- In a [legacy network simulator/GNS3 discussion](https://www.reddit.com/r/ccna/comments/11vrovq/gns3_vs_packet_tracer/), learners praise legacy network simulator's ease and visible packet steps while describing missing commands; another commenter reports GNS3 setup, client/server updates and image acquisition as hurdles.
- A [legacy network simulator learner](https://www.reddit.com/r/ccna/comments/1tthicp/jitl_mega_lab_constant_issues/) reports DHCP/phone lab frustration, while another [dark-mode discussion](https://www.reddit.com/r/u_Random_Freak_Here/comments/1tsmfig/packet_tracer_900_gui_text_completely_invisible/) reports invisible text. These are user experiences, not proof of current defects on every version.
- A [GNS3 navigation request](https://github.com/GNS3/gns3-gui/issues/3712) asks for easier panning in large topologies. A different [issue report](https://github.com/GNS3/gns3-gui/issues/3840) describes long add/remove times and crashes for a particular large VM image and version. This suggests progress, cancellation, nonblocking image operations and navigation deserve attention; it does not establish how frequently they occur.
- In a [GNS3/EVE discussion](https://www.reddit.com/r/networking/comments/1brr3st/gns3_vs_eve_ng/), users report different setup and image-boot experiences. One [network lab discussion](https://www.reddit.com/r/networking/comments/10s2qx9/what_are_some_waysvendors_to_do_virtual_labs/) calls out setup and vendor image licensing. These are subjective and image-dependent.

Opportunities suggested by both these signals and our own tests: expose whether a device is simulated or virtualized and its known limitations; provide helpful network failure explanations; make image setup, size and licensing clear; preserve simple navigation and usable offline labs; avoid blocking the UI during image hashing or boot; and give agents structured results, progress, cancel, and exact verification rather than only CLI text.

## Proposed architecture, preserving Normal Mode

```mermaid
flowchart LR
    UI[Existing canvas and device windows] --> API[Authoritative Packet Tracker and Simulator API]
    AG[Agents / CLI] --> API
    API --> SIM[Normal: current simulator]
    API --> REG[Optional provider registry and job state]
    REG --> WORK[Opt-in local or remote worker]
    WORK --> VM[QEMU / KVM / WHPX guest]
    WORK --> CTR[Linux container / namespace]
    WORK --> NET[Isolated virtual wiring + capture]
    SIM -. future explicit frame adapter .-> NET
```

**Control plane.** A project retains one authoritative topology, identities, configuration and capability registry. Each node has an explicit execution provider (`simulated`, `qemu`, `container`, later another provider) and state (`stopped`, `starting`, `running`, `failed`). The toggle controls which options are visible; selecting it alone must not start workloads or change existing nodes. Agent and GUI operations both call the same versioned API. Planned operations include validate image, create/start/stop, console, capture, inspect resources, connect/disconnect, reconcile job, and export diagnostics. Long tasks return job IDs, progress, cancellation and typed error causes rather than holding the request lock.

**Execution plane.** An optional worker owns process lifetime, per-project storage, temporary sockets and virtual links. QEMU uses QMP over a protected local socket. Linux can use KVM, TAP/veth/bridge/namespace mechanisms; the exact backend should be capability-detected, and creating host networking requires appropriate privileges. Avoid an always-root control server. Separate bounded privileged networking operations from unprivileged orchestration. Rootless Docker reduces daemon privilege but is not proof that arbitrary TAP/bridge operations or all network appliances can run without extra capabilities. [Docker rootless](https://docs.docker.com/engine/security/rootless/), [Docker security](https://docs.docker.com/engine/security/).

**Compatibility and lifecycle.** Store image metadata, digest, architecture, firmware, resource hints and licensing provenance separately from user-provided image content. Validate architecture/boot method/NIC/console before launch. Use per-node writable overlays; never modify the base image. Explicitly represent stopped/disconnected/unknown state, recover orphaned workers after restart, bound CPU/RAM/disk and clean up only resources owned by that lab. Snapshots need clear semantics for VM disk/RAM and simulated state; export should never bundle restricted vendor images automatically.

**Existing projects.** Native JSON currently loads known fields rather than promising to preserve arbitrary unknown extensions. Before introducing a provider schema, design versioning, unknown-field handling and downgrade warnings; test opening older labs in the new version and prevent an older version from silently discarding advanced metadata. Existing saved labs should continue to open in Normal Mode. This is a design requirement, not a completed migration.

### The hybrid boundary is the hard part

A QEMU Ethernet NIC emits real frames; Packet Tracker and Simulator currently derives paths, ARP/MAC learning and packet events through model functions. A future boundary adapter would need to translate both directions while preserving at least Ethernet frame ordering, MAC addresses, ARP, IPv4/IPv6, VLAN tags/native VLAN, broadcast/multicast, MTU, packet loss, link/power state, checksums and error handling. It must define how STP BPDUs and routing protocols are handled and avoid running duplicate switch/routing logic. TCP sessions, DHCP, NAT/firewall state, and real appliance control traffic cannot be assumed to work merely because one ICMP echo works.

The simulator's discrete virtual time and a VM's real-time execution also differ: pause/step/rewind cannot promise to rewind a running guest. A hybrid project needs an explicit clock policy, timestamp domain, capture point, event ordering and clearly labeled best-effort behavior. On disconnection, no unbounded frame queue or implicit attachment to a host NIC. A credible milestone would demonstrate two-way ARP plus IPv4/IPv6 echo and a TCP exchange, tagged/untagged VLAN isolation, down/up behavior, and packet capture against an independent reference, with malformed frames and bounded queues. None has been demonstrated in this phase.

### Platform choices

| Platform | Feasible path | Trade-offs / evidence |
| --- | --- | --- |
| Linux | Local optional QEMU/KVM or Linux container worker; potentially Linux bridge/veth/TAP, with explicit privilege and network isolation. | KVM works on the test host. Image, CPU architecture and kernel capabilities still control success. |
| Windows | Keep browser/desktop frontend; run a Linux worker in WSL 2 or a managed VM, or assess QEMU's Windows Hypervisor Platform accelerator for a native provider. | These are alternatives to prototype, not verified functionality here. WSL 2 has configurable [nested virtualization and networking modes](https://learn.microsoft.com/windows/wsl/wsl-config); real L2 bridging and host/VPN behavior need separate tests. |
| Browser | Existing UI already talks to a Python server; a hosted browser can operate an authenticated remote worker. A local WebAssembly model is a separate project. | Browser WebAssembly is sandboxed and follows browser permissions, so it is not a route to native KVM/TAP access from a normal webpage. Software CPU emulation inside a browser is possible but has its own resource/performance limits. [MDN WebAssembly concepts](https://developer.mozilla.org/en-US/docs/WebAssembly/Guides/Concepts). |

[QEMU's platform matrix](https://www.qemu.org/docs/master/system/introduction.html) lists KVM for Linux, WHPX for Windows and TCG software emulation on multiple operating systems. Accelerator availability, nested virtualization, image CPU architecture, Windows edition/policies, and drivers must be detected at runtime. Do not assume an x86 appliance can boot on an ARM host with hardware acceleration, or that an image built for a physical appliance boots in a VM.

## Indicative resources and complexity

These are **planning ranges, not benchmarked guarantees**. Actual NOS/vendor minimums, active protocols, boot spikes, host OS and lab size dominate. Guest-configured RAM is not the same as measured host RSS. QEMU kernel measurements above have no real guest filesystem, network workload or router software.

| Capability | Indicative starting resources | Complexity and caveats |
| --- | --- | --- |
| Normal simulator | No additional guest/image; current measured 214-device server RSS 51 MiB after eight edits, plus browser PSS about 491 MiB on this host. | Browser PSS includes Chromium overhead; ping time is currently the limiting issue in the measured lab. |
| Containerized lightweight service/router | Start budgeting 1 shared vCPU and roughly 64–512 MiB RAM per simple node, plus image storage; vendor NOS containers can need several GiB. | Medium/high. Image setup and virtual interfaces; shared host kernel; rootless networking may not support desired L2 topologies. No local container benchmark was run. |
| Small Linux VM | Often 1 vCPU and 512 MiB–2 GiB guest RAM, plus a base image and growing writable overlay; actual requirements depend on OS. | Medium/high. KVM/WHPX availability, image format, console and guest drivers. The probe's 512 MiB configured guest is not an appliance sizing result. |
| Network OS VM | Plan 1–4+ vCPU and 1–8+ GiB per node as a **placeholder only**, plus potentially multiple GiB per image/overlay; use each vendor's exact requirements. | High. Some appliances use more, need special NIC/CPU/firmware, have hardware gaps or require separate entitlements. Boot storms can saturate cores and storage. |
| Worker VM on Windows / remote | Reserve its own OS memory plus all guest allocations, storage for base images and overlays, and network bandwidth. | High. GNS3's [VM guidance](https://docs.gns3.com/docs-3.1-en/gns3-vm/gns3-vm-usage) suggests 4 GiB free and 20 GiB disk as a starting point for its VM, not for an arbitrary collection of appliances. |
| External network bridge | No universal CPU/RAM estimate; throughput and latency depend on packet path, capture and filtering. | High. Host permissions, isolation, VLAN behavior, firewall policy and loops affect real networks; no bridge benchmark or real-network test was performed. |
| Hybrid simulated/virtual node | At least both runtimes plus frame adapter queues and capture buffers. | Very high. Requires the packet/clock semantics and regression matrix above. No hybrid throughput or memory measurement exists yet. |

## Cross-platform performance and language choices

| Component | Evidence | Recommended next step | Language decision |
| --- | --- | --- | --- |
| L2 reachability, STP and link lookup | `link_for` was called ~889k times in the profiled 214-device ping; the scoped Python POC showed a large improvement for one flow. | Add topology-revision-aware endpoint adjacency and VLAN tree reuse; differential-test invalidation and concurrency. Benchmark unprofiled p50/p95 over several runs on multiple machines. | **Stay in Python first.** If a correct indexed implementation still misses measured targets, prototype a compact pure graph kernel in Rust or C++ and compare end-to-end including conversion. |
| OSPF/RIP/EIGRP | Current code recomputes global routes and OSPF uses hop traversal without the full area/interface model; area/network correctness already fails. | Correct the model and incrementally recompute affected components. Add reference/differential tests. Use heaps/adjacency indexes only with measured benefit. | Faster code must not entrench wrong semantics. Native code is conditional on a measured remaining hotspot. |
| Rendering and client state | At 324 devices full redraw with two frames was 81.7 ms median in one run; drag preview is already incremental. | Preserve DOM/UI style; update only changed nodes/links, index links by endpoint, coalesce updates and profile layout/paint. Consider canvas/WebGL only if incremental DOM cannot meet a defined target. | JavaScript/browser API changes first. Rust/Wasm does not accelerate DOM mutation by itself. |
| API/state/history | Full JSON responses and global lock; 100 edits increased RSS and delayed a competing read in the test. | Field selection/deltas, version IDs, compact history, async jobs and bounded queues; preserve existing API clients. | Python first; compare serialization/time and process isolation before adding Go or Rust. |
| Packet data plane / captures | No real frame bridge exists, so there is no measured packet data-plane hotspot. | Build a correctness-first isolated worker/adapter and benchmark throughput, latency and loss on real guests. Reuse system tools where appropriate. | Consider C/Rust or kernel networking only after a representative bridge exists and profiling justifies it. |
| Optional worker | New process needs reliable subprocess, network and lifecycle control, not necessarily maximum raw speed. | First compare an isolated Python worker with existing tools and a service API; measure startup, idle RSS, error recovery and portability. | Go/Rust may be useful for a small distributable worker if operational data justifies a second language; it would add build/debug/release work. |
| Browser-only simulator | Current web client requires a Python service. | Decide offline browser-only support separately; prototype a small deterministic model or evaluate a Python/Wasm runtime and measure download, startup, RAM, persistence and parity. | Rust→Wasm is plausible for pure kernels, with a native Python adapter, but cross-boundary serialization, threading, debugging and separate platform tests are real costs. |

A native or Wasm prototype should keep a stable, explicit data contract, pass topology once or incrementally rather than serialize a large JSON graph for every packet, and match Python reference outputs. Establish a break-even point, wheel/binary size, Linux/Windows installation and browser Worker support. Do not promise a multiplier before that measurement. C++ offers mature networking and Qt integration but would introduce a second memory-management and build ecosystem; rewriting the UI in Qt would also weaken browser parity. No full-language migration is justified by this phase.

## Reuse and licensing review

This is a technical inventory, not a legal determination. The repository has a third-party `netsim/pkt_codec/LICENSE`, but no project-root license was found in tracked files; clarify the project's own distribution license before incorporating external code. Retain attribution and notices for any selected version and review transitive dependencies.

| Candidate | Useful piece | License / integration considerations |
| --- | --- | --- |
| [GNS3 controller/server](https://docs.gns3.com/docs/contribute/contribute-to-gns3) / [uBridge](https://github.com/GNS3/ubridge) | Controller/worker separation, QEMU lifecycle and capture; uBridge connects UDP/TAP/other endpoints and has filters. | GNS3 and uBridge state GPLv3 licensing. A separately run existing service is a candidate integration pattern, but process/API boundaries do not automatically answer every derivative-work or distribution question. Review intended distribution, source and notices. uBridge's documented platform/capabilities must be checked for the specific version. |
| [QEMU](https://github.com/qemu/qemu/blob/master/LICENSE) | Established virtual machine execution, QMP, NICs and accelerators. | QEMU as a whole is GPLv2; individual files/firmware carry different terms. Invoking an installed program still requires a packaging/distribution review and does not license guest images. |
| [Containerlab](https://raw.githubusercontent.com/srl-labs/containerlab/main/LICENSE) | Declarative topology and virtual container/VM wiring. | Its top-level license is BSD 3-clause; retain notices and check each dependency and image. Platform/privilege requirements remain. |
| [Mininet](https://github.com/mininet/mininet/blob/master/LICENSE) | Topology generation, Linux namespaces and veth-based links. | BSD 3-clause with notices; Linux-centric behavior and permissions apply. |
| [FRRouting](https://raw.githubusercontent.com/FRRouting/frr/master/COPYING) | Real open-source routing protocols in a Linux guest/container for comparison and advanced labs. | Project reports mixed per-file licenses and considers the composite binary GPLv2-or-later; inspect exact release and images. FRR CLI/behavior is not vendor IOS. |
| [Open vSwitch](https://github.com/openvswitch/ovs/blob/main/README.rst) | Programmable virtual switching, VLANs and useful capture/forwarding patterns. | Mostly Apache 2.0; the `datapath` directory and some files have other terms, including GPLv2. Choose the actual component after compatibility review. |
| [Wireshark/TShark](https://www.wireshark.org/faq) | Mature capture analysis and pcap workflow. | GPL terms, separate capture permissions and platform packaging apply. A pcap file can be an interoperability boundary; it does not by itself grant rights to copy code. |
| legacy network simulator / EVE-NG proprietary components | Study documented behavior and independent user workflows. | Do not copy proprietary UI/assets, IOS binaries or restricted source. vendor explicitly states that CML-provided vendor images are licensed for CML use; possession of an image or an account does not automatically grant permission to run it elsewhere. Each actual entitlement and image license must be checked. [EVE terms](https://www.eve-ng.net/index.php/documentation/license/) distinguish proprietary components. |

## Prioritized roadmap and measurable gates

Effort below is relative (S/M/L/XL), not a delivery-time promise. Targets are proposed acceptance criteria on a documented reference machine; they are not current results.

| Order | Work | Severity / user value | Effort | Proposed gate |
| --- | --- | --- | --- | --- |
| 1 | Fix independent STP components and OSPF interface/area semantics; accurately label unsupported protocol cases. | P1 correctness / very high | L | Counterexamples above pass, plus disconnected VLANs, redundant links, area mismatch, save/load and protocol regression tests. Compare to an independent implementation where feasible. |
| 2 | Secure local browser/API control with origin/Host checks and an explicit agent authorization design. | P1 security / very high | M–L | Cross-origin probes fail without a capability; same-origin UI, desktop, CLI and documented agents continue to work; test Qt and Chromium separately. |
| 3 | Introduce topology-versioned graph indexes and operation-safe STP reuse. | P1 performance / very high | L | Same results and forwarding state on all existing and new fault cases; invalidate on every topology/port/physical change. On a defined benchmark host, aim for p95 under 250 ms for the 115-device ping after warmup, with at least 20 samples; prove rather than assume the target. |
| 4 | Reduce full-state edits/history, add typed verification and nonblocking batch jobs. | P2 / high | L | Measure per-operation memory, concurrent read latency, crash recovery and undo equivalence; preserve compatibility and report partial execution clearly. |
| 5 | Responsive overflow, keyboard canvas access and selective redraw. | P2 / high | M–L | No clipped essential controls at chosen supported sizes; keyboard-only device open/move/link workflow and screen-reader checks; define and measure p95 frame budget on reference devices. |
| 6 | Optional isolated two-node worker using available, legally distributable images; API and GUI parity. | P2 / high | XL | Repeatable Linux lifecycle and cleanup, console, packet capture, resource limits, image provenance, no impact on Normal Mode. Then test Windows worker path separately. |
| 7 | Frame-boundary hybrid experiment with explicit clock and capability limits. | P2 / strategic | XL | The ARP/VLAN/IP/TCP/failure/capture matrix above passes against independent peers; only then consider a preview for users. |
| 8 | Conditional native/Wasm kernels and broader integrations. | Evidence-dependent | M–XL | A correct optimized Python baseline still misses a stated target; an isolated native/Wasm prototype wins end-to-end including data transfer and packaging on target platforms. |

Review priorities after collecting repeatable multi-machine and user-study evidence. Real networking, remote workers and image execution expand the trust boundary, so the authorization and isolation work is a prerequisite rather than an optional polish item.
