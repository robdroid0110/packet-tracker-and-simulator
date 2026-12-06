# Connected enterprise benchmark

Measured on Linux x86-64 with Python 3.14.10, a Core i9-13900H and 32 GiB RAM. Each generated fixture contains the routed reference enterprise plus a connected annex on its own VLAN. The last annex client resolves and opens the shared intranet by name. The timed 30-second workload drives the same 24 modeled operations at every size. It measures scaling when the remaining devices are attached and quiet. Browser results use local headless Chromium at 1440×900. These are small samples on one host.

| Devices and links | Named HTTP median | 30 simulated seconds | CPU time for workload | Save / reload | Worker peak RSS | Canvas ready | Full redraw median | Incident-link drag median |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50 | 8.30 ms | 124.28 ms | 123.84 ms | 10.64 / 8.33 ms | 26.71 MiB | 277 ms | 8.60 ms | 0.10 ms |
| 100 | 17.76 ms | 128.18 ms | 127.63 ms | 19.48 / 11.58 ms | 26.71 MiB | 290 ms | 15.75 ms | 0.20 ms |
| 200 | 30.73 ms | 130.17 ms | 129.76 ms | 39.39 / 16.84 ms | 28.93 MiB | 383 ms | 29.25 ms | 0.25 ms |
| 500 | 78.48 ms | 147.13 ms | 146.51 ms | 143.75 / 39.34 ms | 34.81 MiB | 676 ms | 80.65 ms | 0.40 ms |
| 1,000 | 153.92 ms | 179.66 ms | 178.84 ms | 445.85 / 91.07 ms | 45.46 MiB | 1,527 ms | 180.85 ms | 0.60 ms |

The workload emitted 181 modeled packet events at each size. This is roughly 1,456 events/s at 50 devices and 1,007 events/s at 1,000. One event may represent a hop or an application observation. Server startup to readiness was 103–303 ms. The browser-reported JavaScript heap rose from approximately 5.5 MB to 19.9 MB. Browser process RSS, native Qt render latency, and sustained traffic from every attached endpoint need separate measurements. Timings include normal noise from task scheduling, and the small sample cannot characterize tail latencies.

## Reproduced defects and improvements

- **P1, large lab reopens unsuccessfully.** Add at least 455 floor devices to the default building, save native JSON, then reopen. The former automatic layout eventually produced coordinates beyond the loader's 10,000-unit bound. The 1,000-device test had 447 invalid positions. New automatic placements continue in another column block. The loader restores older files with the recognizable overflow pattern while keeping valid positions intact. A regression covers both a new 1,000-device save and legacy recovery.
- **P1, repeated forwarding calculations.** The original 500-device HTTP median was 636.35 ms. A profiled call invoked physical carrier validation 192,330 times and VLAN eligibility 70,024 times. The modeled HTTP request and transport now share operation-scoped forwarding state with cached carrier and per-VLAN port eligibility. At 500 devices the median was 78.48 ms, or about 8.1× faster. The post-fix 1,000-device fixture served HTTP in 153.92 ms median. Behavioral comparisons cover complete model state and outcomes around VLAN, address, cable, NAT and interface changes. [Earlier forwarding experiments](FORWARDING_PERFORMANCE.md)
- **P2, heavy full refresh.** The 1,000-device DOM redraw takes about 181 ms, with approximately 117 ms median for the geometry-only refresh. The incident-link drag computation takes 0.60 ms. Large-lab work should target projection and incremental DOM updates while keeping existing drag behavior.

Use the following provisional gates on this reference host for the next comparison. A 50-device investigation should open within three seconds and a normal full redraw should stay within a 16.7 ms frame at 100 devices. At 1,000 devices aim for under 200 ms per named HTTP request, 500 ms per save, 2 seconds to first canvas and 2 ms median for incident-link updates. Lower expected render refresh time after introducing incremental topology updates. Establish tail latency and all-active-host budgets from repeat workloads before selecting a runtime rewrite.

Python currently meets the measured forwarding budget after algorithmic reuse. Test a Rust or C++ native graph component only against a remaining profile hotspot, including conversion and call overhead. WebAssembly could host a measured computation kernel across Linux, Windows and browsers, while rendering performance still depends on the JS/DOM boundary. Go may be useful for a concurrent optional worker if lifecycle and I/O measurements justify a second toolchain. The present results support keeping a shared authoritative Python model and improving the browser's update granularity first.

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

## Reproduce

```sh
folder=$(mktemp -d /tmp/packet-tracker-enterprise.XXXXXX)
python3 tools/benchmark_enterprise.py "$folder"
for size in 50 100 200 500 1000; do
  PLAYWRIGHT_MODULE=/path/to/playwright-core PT_CANVAS_FIXTURE="$folder/lab-$size.json" node tools/benchmark_diagram.cjs
done
```

Raw timing samples are in [model and persistence measurements](performance/enterprise-workload.json) and [browser measurements](performance/enterprise-canvas.json). The folder holds generated fixtures only.
