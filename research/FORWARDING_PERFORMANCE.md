# Forwarding performance follow-up

Date: 2026-11-07. This follows the historical [scaling evaluation](PHASE_EVALUATION.md). The comparison uses the same isolated synthetic campus fixtures and the same machine, with the earlier implementation from commit `9878426` and this implementation. [Raw timings and behavioral hashes](performance/forwarding_scoped.json) include both wall and direct-process CPU time.

## Measured results

The direct ping is PC1 to the campus web server through the routed and switched topology. Each figure is the median of two runs on freshly loaded copies of the same saved fixture; loading is outside the timed interval. Both implementations returned the same path and the same ARP, MAC and NAT tables for each fixture.

| Devices / links | Previous direct ping | Scoped direct ping | Observed ratio |
| --- | ---: | ---: | ---: |
| 16 / 17 | 61.46 ms | 5.68 ms | 10.8× |
| 49 / 50 | 533.03 ms | 10.90 ms | 48.9× |
| 115 / 116 | 4,888.25 ms | 24.69 ms | 198× |
| 214 / 215 | 13,672.18 ms | 26.21 ms | 522× |

A single first Simulation Mode step for a PC1-to-WEB PDU at 115 devices took **9,339.51 ms before and 52.18 ms after**. The first event, the simulation state and the modeled ARP/MAC/NAT tables matched. A single localhost HTTP `/api/command` ping at 214 devices took **13,526.11 ms before and 158.23 ms after**; the reply text and response size matched. The HTTP measurement includes server work, autosaving an isolated temporary lab and serializing the complete state; it is not network latency. These are small samples from one Linux machine with background activity, not capacity guarantees or p95 measurements. The optimization does not speed up every API or UI action by these ratios.

A separate single run of the new implementation on a 324-device, 325-link fixture completed the routed PC1-to-WEB ping in 30.20 ms and a cross-VLAN workstation ping in 101.01 ms. These were run while other tests/build work were active; no matched previous-version run was made for these two measurements. They do not establish an upper capacity limit.

## Implementation and correctness

A private, operation-local context indexes cable endpoints once and memoizes the spanning tree for each VLAN as it is needed. Ping and traceroute share this context across their constituent path searches; standalone Layer 2 path searches have their own scope. Simulation Mode reuses the same context while planning the forward/reply paths of a PDU on an isolated candidate lab, then discards it before running service actions. The index preserves the previous first-link behavior if a malformed topology contains duplicate endpoints. Public spanning-tree queries still return their own ordinary results.

The derived data is never stored in the lab, snapshots, undo history, or JSON, so a later operation builds a fresh view after a cable, interface, device, VLAN or other topology change. The context is restored even if an operation raises an exception and is kept separate for different labs and request execution contexts. The HTTP server continues to serialize lab commands with its existing lock. Direct simultaneous mutation and forwarding on the same `NetworkLab` object has never been thread-safe and still requires external synchronization; do not mutate a topology inside the private forwarding scope. The cache uses temporary memory proportional to indexed links and the VLAN trees touched by that operation; peak memory was not measured here.

Behavioral comparisons cover IPv4, IPv6, traceroute, ACL denial, NAT, redundant-switch STP, power, interface, VLAN and cable changes, simulation events, nested separate labs, exceptions, save/load, and undo/redo. An isolated HTTP test interleaves link-state edits and pings from multiple agent clients and checks each ping against its returned state. The test does not prove correctness for every protocol or every possible topology, and the simulator's existing modeling limitations remain.

There are no changes to the GUI, API schemas, command syntax, or saved lab format. Existing API clients receive the same response types. Some other actions still compute full lab state and snapshots; this optimization does not address those costs, browser rendering, routing protocol fidelity, or the partial vendor `.pkt` importer.

## Verification

The full Python suite passed 375 tests. Source-browser checks passed for workspace interactions, OSPF configuration, campus/branch/industrial labs, and desktop-sized layouts. The rebuilt Linux executable passed the workspace and three-lab browser checks, a native Qt workspace smoke test, and an isolated 214-device API ping (161.50 ms in one run). These GUI checks are regressions of sampled workflows, not proof of complete interface or device coverage.

## Reproduce

All generated fixtures and comparison servers must be separate from user labs. The following creates a new temporary directory, builds the four synthetic fixtures there, and compares against the immediately preceding revision without overwriting historical results:

```sh
export PT_BENCH_DIR="$(mktemp -d /tmp/packet-tracker-forwarding.XXXXXX)"
mkdir "$PT_BENCH_DIR/fixtures" "$PT_BENCH_DIR/baseline"
python3 - <<'PY'
import os
from pathlib import Path
from tools.benchmark_scale import fixture
folder = Path(os.environ['PT_BENCH_DIR']) / 'fixtures'
for size in (0, 3, 9, 18):
    fixture(size).save(str(folder / f'{size}.json'))
PY
git archive 9878426 | tar -x -C "$PT_BENCH_DIR/baseline"
python3 tools/benchmark_forwarding.py \
  --baseline "$PT_BENCH_DIR/baseline" \
  --fixtures "$PT_BENCH_DIR/fixtures" \
  --output "$PT_BENCH_DIR/results.json"
python3 -m unittest discover -s tests -p 'test_forwarding_scopes.py' -v
```

The benchmark starts an isolated server on an ephemeral port using a temporary copy of a fixture and terminates that server afterward. It checks the sampled forwarding results and simulation data before writing its output. Baseline code is extracted into a temporary directory and does not alter the current checkout. The old `tools/probe_ping_index.py` remains available as a historical experiment and disables the new optimization while comparing its four variants.
