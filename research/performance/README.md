# Experiment artifacts

[Evaluation, methodology, limitations and reproduction commands](../PHASE_EVALUATION.md) explains these results. Raw data are one-machine observations, not a capacity guarantee.

- `scale.json`: bounded topology, persistence, ping profile, API and concurrency measurements.
- `ping_poc.json`: operation-scoped Python lookup/cache experiment with selected semantic comparisons.
- `forwarding_scoped.json`: later same-machine comparison of the committed implementation with the preceding revision, including direct ping, first simulation step and HTTP ping. See [method and limits](../FORWARDING_PERFORMANCE.md).
- `simulation.json`: discrete-event stepping measurements.
- `batch.json`: concurrent agent batch/read and server memory observations.
- `ui.json`: headless Chromium responsiveness, UI timings, memory and viewport observations.
- `canvas_keyboard.json`: later before/after 214-device redraw, drag and browser-memory samples with keyboard canvas access. Each version has one run; redraw samples include two frame waits.
- `ui_surfaces.json`: sampled device-tab and desktop-tool navigation inventory; this does not verify all controls.
- `correctness.json`: STP component and OSPF network/area counterexamples.
- `mixed_routing.json`: interconnected OSPF, EIGRP and RIP domains with static-route recovery.
- `web_origin.json`: isolated cross-origin browser mutation probe and its narrow limits.
- `qemu.json`: isolated kernel boot with QEMU/KVM and TCG, without disk or network.
- `enterprise-workload.json` and `enterprise-canvas.json` record connected 50–1,000-device forwarding, save/load, process memory, startup and canvas benchmarks. See [enterprise results](../ENTERPRISE_PERFORMANCE.md).
- `enterprise-active-scale.json` compares active DNS and HTTP workloads and real Chromium and Qt operations at 50–1,000 devices. It includes fixture digests, repeated timings, process usage and the breakdown of save and state projection cost. [Methods and findings](../ENTERPRISE_PERFORMANCE.md#active-client-workloads-and-live-canvas-updates)
- `session-investigation.json` records policy and session timings, retention and peak RSS after an extended modeled workload. [Investigation measurements](../ENTERPRISE_PERFORMANCE.md#policy-and-session-investigations)
- `routing-intent.json` records the 47-device startup, route preview, apply and verification timings. [Routing measurements](../ENTERPRISE_PERFORMANCE.md#routing-intent-investigation)
- `interface-investigation.json` records the 46-device interface outage startup, preview, apply, verification and scored rehearsal. [Availability measurements](../ENTERPRISE_PERFORMANCE.md#interface-availability-investigation)
- `namespace-runtime.json` records the isolated Linux HTTP worker and decoded wire capture from the model-gated experiment.
- `linux-runtime.json` records provider startup and idle costs, and allowed and denied checks through the 46-device lab API. [Provider measurements](../ENTERPRISE_PERFORMANCE.md#isolated-linux-http-provider)
- `namespace-policy-comparison.json` records one independent permit, deny and restore comparison over Linux veth links and an nftables forwarding rule. [Method and scope](../ENTERPRISE_INTEGRATIONS.md#independent-linux-forwarding-comparison)
- `batfish-bidirectional.json` and `namespace-bidirectional.json` record the Dec 11 independent analysis and Linux kernel tests. They retain per-flow paths and filter decisions, agreed and inconclusive results, and recovery measurements. [Method and scope](../ENTERPRISE_INTEGRATIONS.md#independent-bidirectional-forwarding-2026-12-06)

The measurement scripts are in `tools/`; their synthetic fixture files are generated under `/tmp` and are not user labs. Read the method before comparing numbers across systems.
