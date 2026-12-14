# Connected enterprise benchmark

Measured on Linux x86-64 with Python 3.14.10, a Core i9-13900H and 32 GiB RAM. Each generated fixture contains the routed reference enterprise plus a connected annex on its own VLAN. The last annex client resolves and opens the shared intranet by name. The timed 30-second workload drives the same 24 modeled operations at every size. It measures scaling when the remaining devices are attached and quiet. Browser results use local headless Chromium at 1440×900. These are small samples on one host.

| Devices and links | Named HTTP median | 30 simulated seconds | CPU time for workload | Save / reload | Worker peak RSS | Canvas ready | Full redraw median | Incident-link drag median |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50 | 8.30 ms | 124.28 ms | 123.84 ms | 10.64 / 8.33 ms | 26.71 MiB | 277 ms | 8.60 ms | 0.10 ms |
| 100 | 17.76 ms | 128.18 ms | 127.63 ms | 19.48 / 11.58 ms | 26.71 MiB | 290 ms | 15.75 ms | 0.20 ms |
| 200 | 30.73 ms | 130.17 ms | 129.76 ms | 39.39 / 16.84 ms | 28.93 MiB | 383 ms | 29.25 ms | 0.25 ms |
| 500 | 78.48 ms | 147.13 ms | 146.51 ms | 143.75 / 39.34 ms | 34.81 MiB | 676 ms | 80.65 ms | 0.40 ms |
| 1,000 | 153.92 ms | 179.66 ms | 178.84 ms | 445.85 / 91.07 ms | 45.46 MiB | 1,527 ms | 180.85 ms | 0.60 ms |

The workload emitted 181 modeled packet events at each size. This is roughly 1,456 events/s at 50 devices and 1,007 events/s at 1,000. One event may represent a hop or an application observation. Server startup to readiness was 103–303 ms. The browser-reported JavaScript heap rose from approximately 5.5 MB to 19.9 MB. These historical timings are synchronous redraw measurements. The later comparison measures real packet steps and full state reads in Chromium and native Qt. [Active and live results](#active-client-workloads-and-live-canvas-updates)

## Reproduced defects and improvements

- **P1, large lab reopens unsuccessfully.** Add at least 455 floor devices to the default building, save native JSON, then reopen. The former automatic layout eventually produced coordinates beyond the loader's 10,000-unit bound. The 1,000-device test had 447 invalid positions. New automatic placements continue in another column block. The loader restores older files with the recognizable overflow pattern while keeping valid positions intact. A regression covers both a new 1,000-device save and legacy recovery.
- **P1, repeated forwarding calculations.** The original 500-device HTTP median was 636.35 ms. A profiled call invoked physical carrier validation 192,330 times and VLAN eligibility 70,024 times. The modeled HTTP request and transport now share operation-scoped forwarding state with cached carrier and per-VLAN port eligibility. At 500 devices the median was 78.48 ms, or about 8.1× faster. The post-fix 1,000-device fixture served HTTP in 153.92 ms median. Behavioral comparisons cover complete model state and outcomes around VLAN, address, cable, NAT and interface changes. [Earlier forwarding experiments](FORWARDING_PERFORMANCE.md)
- **P2, heavy full refresh.** The 1,000-device DOM redraw takes about 181 ms, with approximately 117 ms median for the geometry-only refresh. The incident-link drag computation takes 0.60 ms. Large-lab work should target projection and incremental DOM updates while keeping existing drag behavior.

Use the following provisional gates on this reference host for the next comparison. A 50-device investigation should open within three seconds and a normal full redraw should stay within a 16.7 ms frame at 100 devices. At 1,000 devices aim for under 200 ms per named HTTP request, 500 ms per save, 2 seconds to first canvas and 2 ms median for incident-link updates. Lower expected render refresh time after introducing incremental topology updates. Establish tail latency and all-active-host budgets from repeat workloads before selecting a runtime rewrite.

Python currently meets the measured forwarding budget after algorithmic reuse. Test a Rust or C++ native graph component only against a remaining profile hotspot, including conversion and call overhead. WebAssembly could host a measured computation kernel across Linux, Windows and browsers, while rendering performance still depends on the JS/DOM boundary. Go may be useful for a concurrent optional worker if lifecycle and I/O measurements justify a second toolchain. The present results support keeping a shared authoritative Python model and improving the browser's update granularity first.

## Active-client workloads and live canvas updates

The December 11 comparison used disposable copies of the same routed enterprise fixtures on the Core i9-13900H Linux reference host. The baseline was the integrated checkout before the performance changes, at `b989807` with existing local work. The harness selects all annex PCs or every fourth annex PC. Each selected client runs one modeled operation per simulated minute. One quarter of the jobs use named HTTP and the rest use DNS. Each row below is the median of two consecutive 60-second windows in a fresh engine process. The original fixed-load test remains available. [Fixture generator and workload harness](../tools/benchmark_enterprise.py) · [Raw samples and fixture hashes](performance/enterprise-active-scale.json)

| Devices and links | Active annex clients | 60 simulated seconds before | After forwarding reuse | Modeled events per window |
| ---: | ---: | ---: | ---: | ---: |
| 50 | 3 | 16.05 ms | 6.29 ms | 18 |
| 100 | 49 | 450.23 ms | 120.78 ms | 274 |
| 200 | 140 | 2,306.80 ms | 582.43 ms | 770 |
| 500 | 412 | 15,033.56 ms | 3,469.73 ms | 2,266 |
| 1,000 | 867 | 61,642.50 ms | 12,902.42 ms | 4,770 |

At 1,000 devices, the every-fourth-client run used 217 clients and improved from 15.33 to 3.22 seconds per minute. The all-annex run completed the same 1,734 successful operations and recorded 9,540 modeled events across the two minutes. It retained 512 observations and 2,000 packet rows as before. CPU time per simulated minute fell from 61.50 to 12.87 seconds. Peak engine RSS went from 45.56 to 47.27 MiB. These results measure a specific DNS and HTTP mix over two minutes, with annex clients sharing one subnet and common services.

The 200-device profile found repeated Layer 2 breadth-first searches, address ownership scans and VLAN eligibility checks. The same 35 operations fell from 7.80 million to 2.05 million profiled calls. Actual path searches went from 440 to 74 and ownership scans went from 484 to 39. The engine keeps results in the existing synchronous forwarding scope. The workload shares that scope across probes separated by no configuration changes. Pending or due-capable simulator tasks keep per-probe scope because a task such as DHCP renewal can move an address between operations. The cache stays outside the saved lab. [Forwarding regressions](../tests/test_forwarding_scopes.py)

The browser and Qt harness opens the regular application at 1440 × 900, pauses Simulation Mode, steps a real ICMP PDU and verifies new capture rows. It also reads unchanged snapshots over HTTP, moves a router through the command API, and drags it with the mouse and checks the saved position. Timed actions include HTTP and rendering through two animation-frame callbacks. Each table entry is the median of five actions from one session. The raw report also records startup, synchronous topology and layout cost, one eight-move drag, and process-tree CPU, RSS and PSS. [Live workspace harness](../tools/benchmark_live_canvas.cjs)

| Devices | Chromium packet step before → after | Qt packet step before → after | Chromium unchanged snapshot before → after | Qt unchanged snapshot before → after |
| ---: | ---: | ---: | ---: | ---: |
| 50 | 68 → 50 ms | 79 → 62 ms | 57 → 33 ms | 66 → 49 ms |
| 100 | 121 → 66 ms | 117 → 72 ms | 91 → 50 ms | 122 → 52 ms |
| 200 | 195 → 83 ms | 217 → 94 ms | 177 → 50 ms | 211 → 53 ms |
| 500 | 627 → 167 ms | 809 → 186 ms | 690 → 67 ms | 603 → 84 ms |
| 1,000 | 1,864 → 366 ms | 1,859 → 353 ms | 1,387 → 131 ms | 1,593 → 156 ms |

- Stable logical snapshots keep the same device and cable elements while events and packet markers update. Positions, power, IP labels, device images, link status, groups and workspace preferences participate in the comparison. Navigation or direct geometry edits still invalidate the previous drawing. At 1,000 devices the topology and layout portion of an unchanged packet step fell from 247 to 5.9 ms in Chromium and from 315 to 6.5 ms in Qt.
- The dominant remaining server cost before the projection fix was producing the same expensive link rows for autosave and the HTTP state response. Each projection computed unused cable geometry and repeatedly looked up endpoints for bridge lights. Now the state path computes carrier and the existing reason directly, with the forwarding index and per-VLAN light cache. Physical distance remains part of the carrier check when enabled and is available through physical diagnostics. In five direct action breakdowns at 1,000 devices, autosave fell from 580 to 81 ms and response projection from 556 to 59 ms. The response still contained approximately 2.66 MB of JSON. The complete canonical state immediately after fixture reload matched the baseline at all five sizes. [Action timings](performance/enterprise-active-scale.json) · State comparison (local development evidence; not distributed)
- At 1,000 devices, first canvas took 0.94 seconds in Chromium and 1.13 seconds in Qt, down from 1.75 and 2.07 seconds in the paired runs. During the 15 actions and drag, UI CPU time fell from 14.25 to 4.82 seconds in Chromium and 21.39 to 9.89 seconds in Qt. UI process-tree PSS after the interaction fell from 985 to 825 MiB in Chromium and 1,077 to 954 MiB in Qt. The backend sampled after the same actions used 200 MiB PSS with Chromium and 185 MiB with Qt. These process-tree snapshots are host-specific and include renderers.
- Actual geometry remains the next canvas bottleneck. A 1,000-device router move still took 609 ms in Chromium and 692 ms in Qt through the two frame waits. The single measured pointer drag with save took 1.12 and 1.73 seconds respectively. Larger and longer trials, Windows, and representative Wi-Fi, policy and session mixes need their own comparison. Native Qt screen recording (local development evidence; not distributed)

## Policy and session investigations

Five fresh 46-device runs per case on the same Linux host measured direct calls through `Sessions`. Start includes constructing, validating and advancing the initial case. Preview runs current and proposed recovery checks in isolated copies. Verify runs two samples 15 simulated seconds apart. Measurements exclude HTTP serialization, browser rendering and report archive I/O.

| Operation | Policy median wall / CPU | Session median wall / CPU |
| --- | ---: | ---: |
| Start | 373.15 / 371.53 ms | 358.06 / 356.79 ms |
| Inspect device runtime | 0.09 / 0.09 ms | 0.09 / 0.09 ms |
| Preview repair | 74.07 / 73.78 ms | 79.59 / 79.30 ms |
| Apply scoped repair | 9.31 / 9.27 ms | 9.27 / 9.24 ms |
| Verify recovery | 121.76 / 121.28 ms | 121.57 / 121.18 ms |

After recovery, twelve 60-second advances produced 633 operations and 4,530 packet events in 3.67 seconds wall time and 3.66 seconds of CPU time. Retention held 2,000 packet events, dropped 201 older operation records and kept one active session. The process reached 33.12 MiB peak RSS across both cases and the extended run. [Raw samples](performance/session-investigation.json)

## Routing intent investigation

Five fresh 47-device runs measured the alternate firewall uplink through the same direct `Sessions` interface. Preview ran the current and proposed recovery checks, including the forward path, return path and HTTP listener. Each verification ran two samples. Times exclude HTTP serialization, UI rendering and report archive I/O.

| Operation | Median wall / CPU |
| --- | ---: |
| Start and load initial incident | 436.43 / 434.73 ms |
| Preview | 103.35 / 102.91 ms |
| Apply scoped route edit | 10.63 / 10.58 ms |
| Verify recovery and intent | 155.60 / 155.00 ms |

The process peaked at 28.58 MiB RSS during these samples. Each preview and verification reused the same transport probe for the forward and return assertions within that sample. [Raw samples](performance/routing-intent.json)

## Observation export and external ingestion

One Linux desktop-server sample used two private enterprise runs and Collector Contrib 0.148.0 on loopback. Five 128-record API reads took 2.00 ms median. Forwarding the full retained journal took 117.53 ms across four pages and included process startup, HTTP requests and Collector ACKs. The 18-record continuation took 90.49 ms. The Collector file held 708,120 bytes across both runs. Peak RSS was 40.84 MiB for the simulator process and 177.11 MiB for the Collector process. These are process high-water marks for the whole check, including lab starts and routing assessment. [Raw measurements](performance/investigation-telemetry.json) · [Verification tool](../tools/check_investigation_telemetry.py)

The measured setup uses one shared collector for two lab runs. Collector startup and disk use are optional costs. The sample gives a reference for local export and ingestion without a hosted backend or per-device process. It leaves sustained ingestion, queue limits and downstream durability to future measurements.

## Challenge validation rehearsal

Five runs per built-in profile validated an in-memory package and rehearsed the reference workflow through the same role actions as a participant. The timed call loaded the design, generated the opening evidence, applied the authorized repair, ran both recovery samples and submitted a scored report. All 15 submissions earned 100/100.

| Profile | Devices | Median wall | Median CPU |
| --- | ---: | ---: | ---: |
| Policy | 46 | 434.57 ms | 432.47 ms |
| Session | 46 | 426.30 ms | 424.20 ms |
| Routing | 47 | 507.28 ms | 505.79 ms |

Peak RSS was 28.63 MiB across the process, measured with Linux `VmHWM`. The earlier recovery-only check returned median wall times of roughly 428, 412 and 500 ms in three runs per profile. These small local samples cover validation and the added submission check. HTTP transfer and GUI rendering have separate costs. [Raw rehearsal samples](performance/challenge-rehearsal.json)

## Saving and reopening an unfinished investigation

A 46-device session case ran for 786 simulated seconds and produced 723 observations and 5,241 packet events. The checkpoint preserved the bounded windows of 512 observations and 2,000 packet events, along with an active session and the pending workload. Five independent opens returned identical workstation state.

| Operation | Wall | CPU |
| --- | ---: | ---: |
| Initial owner save | 51.44 ms | 51.32 ms |
| Manual HTTP check, in-memory case, median of five | 24.45 ms | 24.38 ms |
| Manual HTTP check with a durable commit, median of five | 56.97 ms | 56.82 ms |
| First workstation read from a fresh session manager, median of five | 31.82 ms | 31.73 ms |

The final snapshot was 1,289,629 bytes before compression and 110,934 bytes in SQLite. The database occupied 233,472 bytes after repeated writes. The Python process peaked at 44.76 MiB during the benchmark, including the original and reopened cases. Each write serializes the current snapshot and commits it before confirming the action. These measurements cover a local temporary database, one host and direct calls. [Raw samples](performance/investigation-checkpoints.json)

## Interface availability investigation

Five direct runs of the 46-device case measured a fresh start, two isolated preview branches, the scoped state change, and two verification samples. Five rehearsals separately validated the package through final report submission. The test asserted transport recovery while departmental policy controls stayed denied. All five rehearsals earned 100/100.

| Operation | Median wall | Median CPU |
| --- | ---: | ---: |
| Start | 409.81 ms | 409.00 ms |
| Preview | 99.24 ms | 99.03 ms |
| Apply repair | 7.32 ms | 7.30 ms |
| Verify recovery and policy | 152.63 ms | 152.26 ms |
| Rehearse the reference submission | 495.75 ms | 494.51 ms |

Peak RSS was 30.75 MiB across the process. These direct calls exclude HTTP transport, rendering and persistence. [Raw samples](performance/interface-investigation.json)

## Isolated Linux HTTP provider

On the 46-device reference lab, five loopback API checks per client measured the denied HR path and allowed Finance path. The worker started only for Finance and produced HTTP 200 in all five trials. Median capture size was 1,268 bytes. No child process remained after any check.

| Measurement | Median |
| --- | ---: |
| Denied check including HTTP | 14.36 ms |
| Allowed check including HTTP | 322.38 ms |
| Isolated worker lifetime | 306.70 ms |
| Worker CPU time including children | 145.45 ms |
| Client peak RSS | 20.15 MiB |
| Largest child peak RSS | 20.44 MiB |

Three launches per configuration measured a 102.42 ms median startup and 30.99 MiB idle RSS with the provider off, and 108.74 ms and 31.03 MiB with it enabled. Every one-second idle sample had zero worker processes and zero process CPU scheduler ticks. These are source-engine timings on one Linux host. Peak RSS values were measured separately per process. [Raw samples](performance/linux-runtime.json)

## Isolated Linux DNS provider

Five loopback API trials per outcome ran serially on the 46-device enterprise fixture, using the source engine on the same Linux host. The tests interleaved HR denials with Finance A, CNAME/A and NXDOMAIN checks. Every outcome released the shared worker slot and preserved the saved topology. Allowed DNS requests returned a two-frame PCAP from the `dnsmasq` 2.93 exchange. A separate run used the same harness and sample count for the HTTP control. [Raw samples](performance/isolated-service-checks.json)

| Outcome | API latency, median | Worker lifetime, median | CPU time including worker children, median | Capture bytes, median |
| --- | ---: | ---: | ---: | ---: |
| DNS denied by policy | 13.26 ms | — | — | 0 |
| DNS A | 266.29 ms | 247.83 ms | 174.68 ms | 262 |
| DNS CNAME and A | 251.29 ms | 234.09 ms | 174.60 ms | 294 |
| DNS NXDOMAIN | 253.25 ms | 234.29 ms | 172.96 ms | 244 |
| HTTP denied by policy | 13.54 ms | — | — | 0 |
| HTTP 200 | 569.86 ms | 552.36 ms | 172.48 ms | 1,268 |

Median DNS RSS high-water marks were 19.87–19.98 MiB for the worker and 19.87–19.98 MiB for its largest child. Those values are per-process peaks. End-to-end time includes the model gate, process startup, capture, teardown and local HTTP JSON transfer. The earlier HTTP run measured 322.38 ms with similar capture size. These small runs establish a local range and do not isolate the cause of the difference or characterize tails. [Earlier HTTP results](#isolated-linux-http-provider)

Connected 100- and 200-device fixtures reused the enterprise VLAN 80 annex generator. The last annex client queried the shared DNS server successfully in all five trials at each size, with both modeled legs crossing `CORE`. The control from HR was denied before startup in all ten trials. The 100-device median was 263.71 ms for the allowed check and 19.02 ms for denial. The 200-device median was 272.88 ms and 25.89 ms respectively. These trials exercise single-check latency with attached quiet endpoints and include the larger model snapshot cost. [Raw larger-fixture samples](performance/isolated-service-checks.json) · Local experiment (local development evidence; not distributed)

Set `PLAYWRIGHT_MODULE` to the local `playwright-core` package. Run the acceptance harness with `PT_RUNTIME_SERVICE=dns` or `http` and `PT_BENCHMARK_PATH` pointing to a new JSON file. Benchmark mode runs the loopback requests without launching Chromium or Qt. [Harness](../tools/check_isolated_runtime.cjs)

## Historical DNS evidence in investigations

Five paired starts at each size loaded connected snapshots and ran the first 51 simulated seconds of the same DNS investigation. Each trial then repaired the scoped ACL, verified the approved and denied controls, checked the historical denial and collected a genuine DNS capture from the recovered observation. The samples are local engine calls on Linux. They include lab loading, native observation capture or worker execution as applicable. HTTP, authentication, Qt rendering and SQLite writes have separate costs. [Raw samples](performance/investigation-dns-evidence.json) · Local benchmark script (local development evidence; not distributed)

| Devices | Modeled start, median | Start with DNS inputs, median | Historical denial, median | Real DNS verification, median |
| ---: | ---: | ---: | ---: | ---: |
| 46 | 352.63 ms | 347.00 ms | 0.82 ms | 195.77 ms |
| 75 | 358.75 ms | 356.57 ms | 0.90 ms | 198.79 ms |
| 100 | 371.28 ms | 365.75 ms | 0.86 ms | 205.98 ms |
| 200 | 386.05 ms | 374.86 ms | 0.75 ms | 213.76 ms |

Ten opening DNS input records occupied 5,470 bytes of compact JSON at every size. The PCAP held 296 bytes and its retained evidence record used about 1.72 kB. Peak driver RSS was 43.86 MiB across the complete run. The start medians varied by 2–11 ms within the paired samples. The supported private-case limit of 75 devices also passed the `Sessions` admission and worker path. The 100- and 200-device trials used the same engine with connected fixtures and a prevalidated manifest. [Case format and workflow](../INVESTIGATION.md#cite-an-isolated-dns-check)

## Independent configuration analysis

The recorded Batfish run started its private coordinator in 0.91 s and compared 21 selected TCP checks across eight 47-node snapshots in 15.85 s. The analyzer peaked at 980.67 MiB process RSS with a 768 MiB Java heap cap. The overall time includes the Python client startup, snapshot parsing and questions. The separate three-node Linux forwarding comparison completed in 3.65 s. These are one-run results on this host. [Batfish measurements](performance/batfish-bidirectional.json) · [Linux measurements](performance/namespace-bidirectional.json) · Screen recording (local development evidence; not distributed)

### Configuration change evidence

Seven direct action samples per version compared the existing preview with the preview that also records selected IPv4 decisions. The test used a 47-device, 48-link lab and applied the EDGE-FW return route after restoring the forward route.

| Measure | Previous | With evidence |
| --- | ---: | ---: |
| Preview median | 107.13 ms | 107.01 ms |
| Apply median | 3.47 ms | 106.64 ms |
| Compact preview JSON | 4,183 bytes | 11,162 bytes |
| Compact checkpoint after two edits | 508,754 bytes | 525,318 bytes |

Apply runs fresh comparisons on two disposable copies before the server publishes the edit. The timing excludes HTTP, rendering and SQLite. The seven-sample process peaks were 33.59 MiB and 31.54 MiB. The run measures one enterprise case. [Raw samples](performance/configuration-impact.json)

The expanded Batfish check ran locally in 19.88 s and peaked at 983.04 MiB. All 470 device files across ten snapshots parsed without reported issues. Twenty-three of 25 selected TCP checks agreed, including both return-path variants and their external control. Two stale-next-hop checks remained inconclusive. The independent runner keeps individual parser records and issues for review. Raw analyzer output (local development evidence; not distributed)

### Linked independent verification

The recorded Linux Qt investigation ran Batfish 2026.08.27.3685 on two captured snapshots of the 47-device lab. Startup took 914.06 ms. The analyzer completed four TCP checks per snapshot in 8.80 s total and peaked at 978.24 MiB with a 768 MiB heap cap. All eight checks agreed. The compact retained evidence was 17,610 bytes. The representative captured input pair from the same fixture was 97,953 bytes. These measurements cover one opted-in run on this host. Raw report evidence (local development evidence; not distributed) · [Measurements](performance/configuration-impact.json)

Controller-kill tests observed three processes in each isolated worker group. Killing the controller at Java startup and during snapshot loading left zero live workers after 28.86 ms and 483.54 ms respectively. A separate malformed-snapshot test preserved one Batfish parser issue and four inconclusive probe results. Cleanup measurements (local development evidence; not distributed) · Parser diagnostic evidence (local development evidence; not distributed)

## Reproduce

```sh
folder=$(mktemp -d /tmp/packet-tracker-enterprise.XXXXXX)
python3 tools/benchmark_enterprise.py "$folder"
for size in 50 100 200 500 1000; do
  PLAYWRIGHT_MODULE=/path/to/playwright-core PT_CANVAS_FIXTURE="$folder/lab-$size.json" node tools/benchmark_diagram.cjs
done
```

Raw timing samples are in [model and persistence measurements](performance/enterprise-workload.json) and [browser measurements](performance/enterprise-canvas.json). The folder holds generated fixtures only.

To add active traffic and measure actual UI operations, use a fresh fixture and output directory. Set `PT_EXPECT_CANVAS_REUSE=1` to assert device and link reuse during unchanged steps and refreshes. Setting `PT_QT_PYTHON` uses the native desktop, and `PT_UI_RECORD` records the last size inside an isolated 1440 × 900 Xvfb display.

```sh
folder=$(mktemp -d /tmp/packet-tracker-active.XXXXXX)
python3 tools/benchmark_enterprise.py "$folder" --active
export PT_FIXTURES="$folder"
export PLAYWRIGHT_MODULE=/path/to/playwright-core
PT_EXPECT_CANVAS_REUSE=1 PT_UI_OUTPUT="$folder/chromium.json" node tools/benchmark_live_canvas.cjs
env -u WAYLAND_DISPLAY -u QT_QPA_PLATFORMTHEME -u DBUS_SESSION_BUS_ADDRESS QT_QPA_PLATFORM=xcb \
  PT_QT_PYTHON="$PWD/.build-env/bin/python" PT_EXPECT_CANVAS_REUSE=1 \
  PT_UI_OUTPUT="$folder/qt.json" PT_UI_RECORD="$folder/qt.mp4" \
  xvfb-run -a -s '-screen 0 1440x900x24' node tools/benchmark_live_canvas.cjs
```
