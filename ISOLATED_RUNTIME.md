# Isolated Linux HTTP and DNS checks

Run a real `GET /health` or DNS lookup over a temporary private Ethernet link after Packet Tracker verifies the modeled connection. The provider is opt-in on a loopback Linux engine. Ordinary labs use the native simulator.

## Start and use the provider

The Linux host needs Python 3, util-linux `unshare`, iproute2 `ip`, `tcpdump` and working unprivileged user, PID and network namespaces. DNS additionally requires `dnsmasq` and BIND `dig` available on `PATH`. The packaged app locates these host tools at runtime. Start the engine with the provider enabled and point it at a disposable state file for experiments.

```sh
experiment=$(mktemp -d /tmp/packet-tracker-runtime.XXXXXX)
PACKETTRACKER_LINUX_RUNTIME=1 python3 desktop.py --server --port 0 \
  --state "$experiment/lab.json" --ready-file "$experiment/ready.json"
```

Read the selected port from the ready file and open `http://127.0.0.1:PORT`. The Linux executable accepts the same settings and arguments. Configure a modeled client and a distinct IPv4 server, then enable HTTP or DNS on that server. Open the server's **Isolated HTTP check** or **Isolated DNS check** under **Services**, or under **Runtime** when the device runtime tab is present. Select the client and server address. For DNS, enter a hostname and run the check. The form suggests configured names and accepts a missing name for an NXDOMAIN check. **Download Ethernet capture** saves the completed exchange for Wireshark.

## API for local tools

Find `runtime.isolated_http` and `runtime.isolated_dns` in `GET /api/capabilities`. Use the runtime descriptor to check availability on the current engine.

| Operation | Contract |
| --- | --- |
| `GET /api/linux-runtime` | Shared job state and HTTP availability, limits and port. `service=dns` selects the DNS descriptor. |
| `GET /api/linux-runtime?device=SERVER&service=dns` | Also lists the modeled server addresses, eligible clients and up to 100 configured names. Use `service=http` or omit `service` for HTTP discovery. |
| `POST /api/linux-runtime/probe` | For HTTP, send `source`, `target` and `address`. For DNS, add `service: "dns"` and `hostname`. `target` names the modeled server and `address` must be one of its IPv4 addresses. |
| `POST /api/linux-runtime/cancel` | Send the exact active `job_id` from provider status. The slot remains occupied until teardown completes. |

The loopback and Host checks apply to each operation. A browser request must use the same origin. The POST uses `Content-Type: application/json`. These requests use existing addresses in the enterprise fixture.

- HTTP `{"source":"FIN-01","target":"FIN-APP","address":"10.77.60.10"}`
- DNS `{"source":"FIN-01","target":"DNS-01","address":"10.77.70.10","service":"dns","hostname":"intranet.enterprise.test"}`

`outcome: "blocked"` returns the modeled reason, available paths and `wire: null`. `outcome: "completed"` returns base64 `wire.pcap`, captured bytes, temporary endpoint addresses, interface name and resource measurements. HTTP adds `wire.status` and `wire.body`. DNS adds `wire.provider`, `wire.provider_version`, `wire.hostname`, `wire.rcode`, `wire.transaction_id` and `wire.answers`. Each answer gives the name, type, value and TTL in seconds. Every successful probe includes its unique `job_id`. HTTP 400 indicates invalid input. HTTP 409 reports an occupied slot, a cancelled probe or a stale cancellation ID. HTTP 503 reports a disabled, unavailable or failed worker.

The local MCP adapter exposes `packet_tracker_linux_runtime(device, service)` with `--linux-runtime`. Add `--write` to expose `packet_tracker_isolated_http`, `packet_tracker_isolated_dns` and `packet_tracker_cancel_execution`. These tools use the same HTTP operations and are scoped to the local adapter.

## Execution lifecycle

The reusable `netsim/execution_provider.py` controller admits one job. HTTP and DNS share the slot. Discovery includes `lifecycle.active` with the ID, phase and elapsed time, and `lifecycle.last` with the latest terminal ID, outcome and elapsed time. A completed lifecycle job may represent a modeled denial. Check `outcome` and `wire` for evidence of real traffic. Job IDs expire at teardown. Other same-user local clients can cancel by ID. The lifecycle keeps its status in memory.

The UI can refresh and cancel the displayed job. Cancellation closes the worker's control pipe, waits for namespace teardown and uses bounded supervisor termination as a fallback. The original synchronous probe returns HTTP 409 after cancellation. The next job is admitted after the previous provider call returns from cleanup. Graceful shutdown closes admission and requests cancellation. If the controller dies, pipe EOF causes the private PID namespace's supervisor to exit. [Process namespace cleanup](https://man7.org/linux/man-pages/man7/pid_namespaces.7.html) · [Unshare lifecycle options](https://man7.org/linux/man-pages/man1/unshare.1.html)

## Execution boundary

The engine copies the current lab under its state lock. It verifies both modeled legs and the service listener over TCP/80 for HTTP or UDP/53 for DNS. On a permit it starts one bounded worker. A modeled denial returns immediately with the worker idle. PCAPs are returned on demand and the check leaves the saved project intact.

The worker joins the client and service network namespaces with a private veth pair. Each namespace has loopback, one temporary Ethernet interface and an empty default-route table. The client uses `192.0.2.2:49152` and the worker service uses `192.0.2.3` on port 80 or 53. The PCAP records those temporary endpoints. `modeled.paths` identifies the lab devices and simulated direction. A general Ethernet bridge to the modeled topology remains open. [Linux network namespaces](https://man7.org/linux/man-pages/man7/network_namespaces.7.html) · [Virtual Ethernet devices](https://man7.org/linux/man-pages/man4/veth.4.html)

For DNS, the selected server's snapshot supplies a local A record, a bounded CNAME chain ending in a local A record, or a missing undelegated name. The worker provides that data to a fresh `dnsmasq` process using per-record TTLs, a query-local config and an empty upstream configuration. `dig` sends one non-recursive IPv4 UDP A query. The worker waits for both Ethernet frames and the engine checks the response code and answers against the snapshot. TCP DNS, delegation, recursion and full zone or cache reproduction are outside this interface. [dnsmasq manual](https://thekelleys.org.uk/dnsmasq/docs/dnsmasq-man.html) · [BIND dig manual](https://bind9.readthedocs.io/en/latest/manpages.html#dig-dns-lookup-utility)

The worker applies an eight-second deadline, a 128 MiB address-space cap and three CPU seconds per process, and a 24 KiB capture limit. Resource measurements report the worker's CPU time including children and per-process RSS high-water marks. Each request starts a fresh worker. OCI or VM workloads and remote network access require additional integration.

## Verify in an isolated lab

```sh
PTS_TEST_LINUX_RUNTIME=1 python3 -m unittest discover -s tests -p test_isolated_runtime.py -v
python3 -m unittest discover -s tests -p test_execution_provider.py -v
PLAYWRIGHT_MODULE=/path/to/playwright-core PT_RUNTIME_SERVICE=dns PT_TEST_CANCEL=1 \
  node tools/check_isolated_runtime.cjs
```

The live checks use TShark to decode Ethernet and verify both protocol legs, policy denial, saved-state preservation and teardown. The MCP case exercises tool discovery and execution through stdio. GUI verification uses a disposable 46-device enterprise lab. Set `PT_RUNTIME_SERVICE=http` for HTTP. Use `PT_QT_PYTHON` for the source Qt app or `PT_LINUX_APP` for the packaged Linux app. Set `PT_RECORD_PATH` to a new MP4 path when running against a 1440 × 900 Xvfb display. `PT_BENCHMARK_PATH` runs five isolated loopback API trials per outcome and writes the samples without opening a browser. [Measured results](research/ENTERPRISE_PERFORMANCE.md#isolated-linux-dns-provider) · [Acceptance harness](tools/check_isolated_runtime.cjs)
