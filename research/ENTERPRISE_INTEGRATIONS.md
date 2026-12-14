# Enterprise software and execution providers

## NetBrain and independent network analysis

NetBrain describes a live model assembled from device discoveries, configuration, CLI output and APIs. Its Dynamic Maps visualize observed topology and traffic paths. Network Intent and Golden Assessment compare observations with expected state, and change runbooks apply verification before and after a change. These are documented product workflows. Packet Tracker can apply the patterns to its own modeled state by recording intended flows separately, evaluating an isolated candidate, retaining structured paths and failures, and comparing them with later observations. A runbook should cite the snapshot and operation IDs it used. [Live Network Context](https://www.netbrain.com/features/live-network-context/) · [Network Intent](https://www.netbrain.com/features/network-intent/) · [Automation and change runbooks](https://www.netbrain.com/features/network-automation-tools/)

Batfish parses supported vendor configurations into an independent network model. Its differential reachability and filter questions compare snapshots and can return example flows whose disposition changed. An optional Batfish worker can cross-check a supported IOS/FRR snapshot before broader adoption. A useful first comparison takes one known permitted TCP/22 flow and one known denial, applies the same ACL change to both snapshots, and compares direction, evaluated filter and allowed/denied outcome. Packet Tracker's measured reachability checks evaluate selected flows. Batfish's symbolic search can cover a wider header space. Verify parser warnings and model support before interpreting a disagreement. Batfish is Apache-2.0 and its deployment sizing depends on snapshot complexity. [Batfish differential questions](https://batfish.readthedocs.io/en/latest/notebooks/differentialQuestions.html) · [Batfish source and license](https://github.com/batfish/batfish)

## Software candidates

Cost estimates below are starting budgets for disposable experiments unless attributed to the vendor. Actual use depends on release, topology, workload, retention, and image. The Packet Tracker dashboard, syslog and SNMP are modeled. Its SOC metrics endpoint emits Prometheus text over the local HTTP API.

| Tool | Suitable boundary | Resources and trade-offs |
| --- | --- | --- |
| Zabbix | A shared server can use HTTP items and Prometheus-formatted data. A real SNMP manager needs a wire-level SNMP adapter for selected modeled OIDs, addressing, and access control. | For a small experiment, budget 2 vCPU, 2–4 GiB RAM, and 5–20 GB for the server and database, then measure retained history. Use agentless monitoring for modeled routers and switches. [Zabbix item types](https://www.zabbix.com/documentation/current/en/manual/config/items/itemtypes) · [SNMP monitoring](https://www.zabbix.com/documentation/current/en/manual/config/items/itemtypes/snmp) |
| Wazuh | A single manager/indexer/dashboard deployment can receive real endpoint or exported defensive events through an applicable version's supported ingestion path. Map fields such as timestamp, source and correlation ID before forwarding. | Wazuh's quickstart recommends 4 vCPU, 8 GiB RAM and 50 GB for 1–25 agents and 90 days. For ordinary laptops, prefer modeled investigation unless a genuine deployment is needed for the exercise. [Wazuh architecture](https://documentation.wazuh.com/current/getting-started/components/index.html) · [Quickstart sizing](https://documentation.wazuh.com/current/quickstart.html) |
| Wireshark / TShark | Open actual PCAP or PCAPNG captured inside a deliberately isolated virtual link. Packet Tracker JSON observation exports continue to represent modeled events. | Offline decode is a short-lived process. Set capture duration and file-size limits. Wire formats let projects interoperate without embedding GPL analyzer code. [TShark manual](https://www.wireshark.org/docs/man-pages/tshark.html) |
| Zeek | Run offline against an actual capture and correlate `conn.log` and protocol logs with simulator evidence IDs and translated endpoint tuples. | Start with one analysis job and a bounded 10–25 MB classroom trace. CPU and output depend on packet count and protocol mix. [Zeek offline quickstart](https://docs.zeek.org/en/current/quickstart.html) |
| Suricata | Consume a capture offline or run one IDS on a mirrored isolated link. Translate EVE JSON flow identifiers into a shared timeline. | Start with 1–2 vCPU and 1–2 GiB for a small ruleset. Rule count, protocol reassembly, and packet rate dominate sizing. [EVE JSON documentation](https://docs.suricata.io/en/latest/output/eve/eve-json-output.html) |
| Grafana | Add a dashboard to a shared Prometheus-compatible data source fed by the SOC metrics endpoint. | Start with 1 vCPU, 512 MiB–1 GiB for the dashboard and budget collector storage separately. Pin the version and review its license for redistribution. [Prometheus data source](https://grafana.com/docs/grafana/latest/datasources/prometheus/) · [Grafana license](https://github.com/grafana/grafana/blob/main/LICENSE) |
| FRRouting | Run genuine FRR protocol daemons in a guest network. Compare route and neighbor tables and expose results through the runtime adapter. | Start with 128–512 MiB per small router and 1 shared CPU core for a few idle routers, then measure convergence under load. Zebra's role separating kernel forwarding from protocol daemons is useful even in the native model. [FRR Zebra architecture](https://docs.frrouting.org/projects/dev-guide/en/latest/zebra.html) · [FRR license](https://github.com/FRRouting/frr/blob/master/COPYING) |
| Containerlab | Evaluate as an execution provider consuming a generated lab manifest. Use node kind, resource, image provenance, and lifecycle declarations. | Use a Linux worker. Dozens of appliances can multiply RAM and storage demand. The platform documents Windows via Linux virtualization and multiple kinds including some VM-based routers. [Installation](https://containerlab.dev/install/) · [Node options](https://containerlab.dev/manual/nodes/) |

## Native, compatible, and real execution

1. **Native** keeps simulated interfaces, routing, ACLs, applications, and clocks in one `NetworkLab`. Its journal and scheduler stay bounded. This is the normal path on Linux, Windows, and browsers.
2. **Compatible application adapters** expose controlled views of observed state. The SOC metrics endpoint and versioned observation feed share the same journal and operation IDs. A shared Collector can ingest acknowledged pages when a lab needs an external consumer. [Prometheus exposition format](https://prometheus.io/docs/instrumenting/exposition_formats/) · [Scraper authorization configuration](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)
3. **Real applications** belong to an optional worker. A Linux network namespace can host a lightweight process in a distinct networking stack. An OCI container adds filesystem and resource controls while sharing the host kernel. QEMU with KVM can boot a separate kernel when simulator or container semantics are inadequate. Model resource ownership, start/stop, timeouts, resource limits and cleanup independently of the UI. A lab might start one 64–256 MiB service process, an OCI appliance sized in its manifest, or a VM budgeted at 256 MiB–4 GiB with image-appropriate storage. Record the actual image and measured resource consumption before allowing more nodes.

A hybrid topology needs a defined data boundary. For HTTP or telemetry exercises, a model-gated service request can pass through an adapter to one approved in-lab endpoint after checking the native forwarding path. For genuine Layer 2 interoperability, the simulator needs an Ethernet frame interface and a worker link such as TAP or a shared virtual bridge. Frame exchange requires valid MAC, ARP, VLAN, MTU and broadcast behavior, plus explicit backpressure and a mapping between wall and simulation clocks. Keep a per-lab isolated network with bounded egress to its modeled peers. Browser clients use the worker through the existing API. Windows can use a Linux worker or an appropriate hypervisor backend, with separate testing for each. [Hybrid runtime research](ADVANCED_MODE_RESEARCH.md)

The isolated Linux probe exercised a modeled ACL denial, then an approved path that started a bounded worker in a new user, PID and network namespace. The worker verified that its only interface was loopback, ran a genuine HTTP server and made one local request. TShark independently decoded `/health` and HTTP 200 from the 1,310-byte capture. Two samples used approximately 28–29 MiB peak worker RSS and 143–158 ms from launch through worker exit. The proof connects the modeled permit decision to service lifecycle. The actual Ethernet capture belongs to the namespace's loopback. A transparent frame bridge and production provider management remain separate milestones. [Probe](../tools/probe_namespace_runtime.py) · [Measured result](performance/namespace-runtime.json)

### Optional isolated HTTP provider

The Linux engine now exposes the health fixture through HTTP and local MCP. After checking a private snapshot's forward path, return path and HTTP listener, it runs an actual request between two private networks over a veth pair. The 46-device enterprise test blocked HR at the Finance ACL and returned HTTP 200 for Finance. TShark decoded both directions from the real Ethernet capture. An interrupted controller test verified teardown of the live client, service and capture processes. A packaged Linux Qt run and source Chromium reproduced the same modeled outcomes, and Chromium downloaded the decoded capture. [Use the provider](../ISOLATED_RUNTIME.md) · [Measurements](ENTERPRISE_PERFORMANCE.md#isolated-linux-http-provider)

The provider uses ephemeral documentation addresses on its actual wire. The native model supplies the separate routing and policy decision. A third-party router image, general packet bridge or shared external network would need a distinct provider and validation. [Linux virtual Ethernet](https://man7.org/linux/man-pages/man4/veth.4.html)

### Optional isolated DNS provider

The same Linux worker slot supports a real UDP A lookup after the modeled forward path, return path and DNS listener pass. A disposable `dnsmasq` receives only the selected query's modeled A and CNAME inputs. It can also answer NXDOMAIN for a selected undelegated missing name. The worker records the query and reply on its private veth link using a fresh client and daemon for each run. TShark decoded the transaction IDs, names, RCODEs, A and CNAME values and TTLs. A reply-only ACL and disabled listener both blocked startup. [Provider and API](../ISOLATED_RUNTIME.md) · [Measurements](ENTERPRISE_PERFORMANCE.md#isolated-linux-dns-provider)

### OpenTelemetry observation export

The optional forwarder maps each retained operation and retention gap to an OTLP/HTTP JSON log. The resource identifies the run, while attributes keep the operation ID, simulated timestamps, outcomes and evidence references. Worker wall-clock collection time is recorded as `observedTimeUnixNano`. The endpoint and Collector are separate processes. The simulator remains responsible for generating and authorizing the modeled evidence. [OTLP specification](https://opentelemetry.io/docs/specs/otlp/) · [Log data model](https://opentelemetry.io/docs/specs/otel/logs/data-model/)

This minimal Collector Contrib configuration accepts logs locally and writes its decoded output to a file in the working directory. Start the Collector with `otelcol-contrib --config collector.yaml`. Use a dedicated directory for test output. [Collector configuration guide](https://opentelemetry.io/docs/collector/configuration/)

```yaml
receivers:
  otlp:
    protocols:
      http:
        endpoint: 127.0.0.1:4318
exporters:
  file:
    path: investigation-logs.jsonl
service:
  telemetry:
    metrics:
      level: none
  pipelines:
    logs:
      receivers: [otlp]
      exporters: [file]
```

The isolated integration check used Collector Contrib 0.148.0 from its official release. The routed investigation achieved 100/100, and the Collector's output identified the same failed operation, next-hop diagnostic, forward path and packet reference as its retained report. The longer session investigation exported 512 retained operations and a gap covering IDs 1–172. The next fetch exported 18 new observations, and the file contained each retained and resumed ID exactly once. The proof also compared simulator packet and probe counters with Prometheus text and verified the active autosave stayed byte-identical. [Release](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.148.0) · [Integration check](../tools/check_investigation_telemetry.py) · [Measurements](performance/investigation-telemetry.json)

Run the check with `python3 tools/check_investigation_telemetry.py /path/to/otelcol-contrib`. It starts an isolated simulator and one loopback Collector, verifies the file exporter, then stops both. It covers operation metadata and correlation. General endpoint log shipping, production collector persistence and external network adapters remain separate work. [Export guide](../INVESTIGATION.md#telemetry-export)

### Independent Linux forwarding comparison

The three-node comparison used the same synthetic client, gateway and HTTP server addresses as the modeled fixture. A disposable Linux gateway connected the client and application namespaces over two veth pairs. Linux network namespaces isolate network devices, routing tables and firewall rules. The comparison applied the test rule in an nftables forwarding chain. [Linux network namespaces](https://man7.org/linux/man-pages/man7/network_namespaces.7.html) · [nftables chains](https://wiki.nftables.org/wiki-nftables/index.php?title=Configuring_chains)

| Phase | Packet Tracker | Isolated Linux |
| --- | --- | --- |
| Approved path | HTTP 200 | HTTP 200 from the actual service |
| TCP destination-port denial | `acl_in_denied` at the router's ingress interface | The client timed out and the forwarding rule counted one dropped packet |
| Restored path | HTTP 200 | HTTP 200 from the actual service |

The original sample took 1.61 seconds wall time, including the bounded denied request. The gateway worker peaked at 24.75 MiB RSS. That sample covers one routed IPv4/TCP rule and its reversal. The expanded benchmark below evaluates both directions. Run `python3 tools/compare_namespace_policy.py` on Linux with user namespaces, `ip`, `nsenter` and `nft`. [Probe](../tools/compare_namespace_policy.py) · [Original measurement](performance/namespace-policy-comparison.json)

### Independent bidirectional forwarding (2026-12-06)

The Batfish harness exported eight static IPv4/Ethernet snapshots of the 47-device, 48-link synthetic enterprise. Batfish 2026.08.27.3685 and pybatfish 2026.9.17.3748 parsed all 47 nodes per snapshot with no reported initialization issues. Of 21 selected TCP flow comparisons, 19 agreed, two were inconclusive and zero disagreed. In both stale-next-hop scenarios the selected next hop and prefix matched. Batfish reported `INSUFFICIENT_INFO` for delivery, so those two checks retain the inconclusive classification. [Snapshot format](https://batfish.readthedocs.io/en/latest/formats.html) · [Batfish flow dispositions](https://github.com/batfish/batfish/blob/master/docs/flow_dispositions/README.md)

| Scenario | Forward leg | Return leg | Comparison |
| --- | --- | --- | --- |
| Baseline partner flow | Accepted | Accepted | Agreed |
| Stale forward next hop | Insufficient information | Not attempted | Inconclusive |
| Alternate forward uplink | Accepted | Accepted | Agreed |
| Return-only ACL denial | Accepted | Denied out at EDGE-FW | Agreed |
| Stale return next hop | Accepted | Insufficient information | Inconclusive |
| Alternate return uplink | Accepted | Accepted via alternate next hop | Agreed |

The harness compares forward and reply evidence, exact routed nodes, and the ACL name, direction and device on a denial. It requires the selected static next hop in every applicable trace. The reported scope is selected TCP flows over static IPv4. Source selection, dynamic protocol convergence and exhaustive policy equivalence need separate tests.

The analyzer ran in private PID and loopback-only network namespaces, with a 768 MiB Java heap cap and two active processors. The Dec 11 recorded run took 15.85 s, with 980.67 MiB peak analyzer process RSS. Exit 3 denotes inconclusive checks and exit 1 denotes disagreements. The analyzer starts on demand. [Resource measurements](ENTERPRISE_PERFORMANCE.md#independent-configuration-analysis)

The separate three-node Linux kernel test reproduced forward and return-only policy denial, stale static next hop, link outage and recovery over private veth links. Return TCP source-port 80 denial incremented the isolated nftables counter. The stale reverse route selected `192.0.2.99` and the client timed out. Both repairs returned HTTP 200. The recorded run took 3.65 s. Screen recording (local development evidence; not distributed)

[Batfish harness](../tools/compare_batfish.py) · [Linux harness](../tools/compare_namespace_policy.py) · [Batfish evidence](performance/batfish-bidirectional.json) · [Linux evidence](performance/namespace-bidirectional.json)

Use a separately obtained compatible Batfish JAR, question templates, Java 21 and pybatfish in an isolated Python environment:

```sh
python tools/compare_batfish.py --assets /path/to/batfish-assets --java /path/to/java21/bin/java --report /path/to/new-report.json
python tools/compare_namespace_policy.py
python -m unittest discover -s tests -p test_independent_comparison.py -v
```

GNS3 documents built-in simulation, container nodes, and QEMU guests with different capabilities. Its controller/compute split is a useful orchestration reference. EVE-NG documents KVM, image templates and browser-accessible labs with edition-specific licensing. Packet Tracer's documented activity model and visible simulation steps are useful workflow references. Study these behaviors while using Packet Tracker's existing interface and original assets. Software licenses and guest-image entitlements are separate. Review the exact release and image terms before distribution, and prefer standard protocols, files, or separate worker processes when integrating third-party applications. [GNS3 emulators](https://docs.gns3.com/docs/emulators/which-emulators-should-i-use) · [EVE-NG licensing](https://www.eve-ng.net/index.php/documentation/license/) · [Cisco Activity Wizard](https://tutorials.ptnetacad.net/help/default/activityWizard.htm)

Zabbix 7 and later use AGPLv3, while GNS3 server source identifies GPLv3-or-later and Suricata distributes GPLv2 license text. Use their documented integration surfaces from independent Packet Tracker adapters. For any redistribution, check the obligations of the exact packages and bundled dependencies. Batfish's Apache-2.0 code is a candidate for reuse with its required notices. [Zabbix licenses](https://www.zabbix.com/license) · [GNS3 server licensing](https://github.com/GNS3/gns3-server/blob/master/setup.py) · [Suricata license](https://github.com/OISF/suricata/blob/main/COPYING) · [Batfish license](https://github.com/batfish/batfish#license-and-dependencies)

### Shared execution-provider lifecycle

The Linux HTTP fixture now uses a reusable single-job lifecycle in `netsim/execution_provider.py`. Admission, exact-ID cancellation, bounded terminal metadata and shutdown are separated from the provider-specific namespace and resource controls. Local HTTP, the device runtime UI and opt-in writable MCP use the same cancellation operation. Real cancellation and process teardown, stale-ID rejection, retry and unchanged lab state were verified. Chromium and native Qt also exercised the workflow. This is not a general-purpose VM/container manager or a multi-user access-control boundary. See [provider lifecycle and limitations](../ISOLATED_RUNTIME.md#execution-lifecycle).
