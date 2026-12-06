# Isolated Linux HTTP check

Run a real `GET /health` over a temporary private Ethernet link after Packet Tracker verifies a modeled connection. The provider is available through the loopback Linux engine. Normal use continues to run the native simulator.

## Start and use the provider

The Linux host needs Python 3, util-linux `unshare`, iproute2 `ip`, `tcpdump` and working unprivileged user, PID and network namespaces. Start the engine explicitly with the provider enabled. Point it at a disposable state file for experiments.

```sh
experiment=$(mktemp -d)
PACKETTRACKER_LINUX_RUNTIME=1 python3 desktop.py --server --port 8765 --state "$experiment/lab.json"
```

The Linux executable accepts the same environment setting and server arguments. Set up a modeled PC or server client and a distinct IPv4 server with HTTP enabled. In the server device window, open **Runtime → Isolated HTTP check**, select the client and server address, then run the check. The result shows the modeled forward and reply paths. For a completed request, **Download Ethernet capture** saves `isolated-http.pcap` for Wireshark.

## API for local tools

| Operation | Contract |
| --- | --- |
| `GET /api/linux-runtime` | Provider state, runtime limits and fixed request |
| `GET /api/linux-runtime?device=SERVER` | Also lists the modeled server addresses and eligible clients |
| `POST /api/linux-runtime/probe` | JSON object with `source`, `target` and `address`. `target` is the server device name and `address` is one of its assigned IPv4 addresses. |
| `POST /api/linux-runtime/cancel` | JSON object with the exact current `job_id` from provider status. Cancellation is a request; the slot remains occupied until teardown completes. |

The loopback and Host checks apply to each operation. A browser request must use the same origin. The POST uses `Content-Type: application/json`. For example, with an existing Finance topology on the local engine, supply these run parameters.

```json
{"source":"FIN-01","target":"FIN-APP","address":"10.77.60.10"}
```

`outcome: "blocked"` returns the modeled reason, available paths and `wire: null`. `outcome: "completed"` returns `wire.status`, `body`, base64 `pcap`, captured bytes, temporary endpoint addresses, interface name and resource measurements. HTTP 400 indicates invalid input. Each successful probe also returns its unique `job_id`. HTTP 409 reports an occupied worker slot, a cancelled probe or a stale cancellation ID. HTTP 503 reports a disabled, unavailable or failed worker.

The local MCP adapter exposes `packet_tracker_linux_runtime` with `--linux-runtime`. Add `--write` to expose `packet_tracker_isolated_http` and `packet_tracker_cancel_execution`. These names map to the same HTTP operations. The remote MCP preview omits the isolated provider.

## Execution lifecycle

The reusable `netsim/execution_provider.py` controller admits one job per provider. Discovery includes `lifecycle.active` (ID, checking/running/cancelling phase, elapsed time), `lifecycle.last` (only the latest terminal job ID, outcome and elapsed time), and `lifecycle.closed`. A completed lifecycle job may represent a modeled denial; inspect the probe outcome rather than treating lifecycle completion as proof of real traffic. IDs are local ephemeral job identities, not credentials. Other same-user local clients can cancel the displayed job; stale IDs never cancel a subsequent job. No job history, secrets or captures are persisted by the lifecycle.

The Runtime panel can refresh and cancel the displayed job. Cancellation closes the worker's control pipe, waits for namespace teardown and uses bounded supervisor termination as a fallback. The original synchronous probe returns HTTP 409 after cancellation, not a successful capture. The next job is admitted only after the previous provider call has returned from cleanup. Graceful engine shutdown closes admission and requests cancellation; abrupt controller death is separately guarded by pipe EOF and the private PID namespace. Resource limits and the fixed fixture remain provider-specific. This is a reusable local lifecycle, not an OCI or VM manager or a per-user authorization system.

## Execution boundary

The engine copies the current lab under its state lock, then verifies TCP/80, the return path and the modeled HTTP listener from that snapshot. The check preserves the active saved lab. A successful model decision starts one worker for one request. A modeled denial returns immediately with the worker idle.

The worker uses separate client and service network namespaces joined by a veth pair. Both namespaces have loopback and one synthetic Ethernet interface. The isolated HTTP service binds `192.0.2.3:80`, and the wire client uses `192.0.2.2:49152`. The actual capture describes these temporary addresses. The modeled paths retain the topology's own device names and addresses. This is an application test across a guarded boundary. End-to-end Ethernet forwarding through modeled routers and switches remains open. [Linux network namespaces](https://man7.org/linux/man-pages/man7/network_namespaces.7.html) · [Virtual Ethernet devices](https://man7.org/linux/man-pages/man4/veth.4.html)

One request can run per engine. The worker applies an eight-second deadline, a 128 MiB address-space cap and three CPU seconds per process, and a 24 KiB capture limit. It watches the engine's pipe for shutdown, and a private PID namespace owns its children. The wire capture uses a temporary file and travels in the result. A new request gets a fresh worker. The provider executes its shipped health fixture. OCI images, QEMU guests and external bridges require separate providers. [Process namespace cleanup](https://man7.org/linux/man-pages/man7/pid_namespaces.7.html) · [Unshare lifecycle options](https://man7.org/linux/man-pages/man1/unshare.1.html)

## Verify in an isolated lab

```sh
PTS_TEST_LINUX_RUNTIME=1 python3 -m unittest discover -s tests -p test_isolated_runtime.py -v
```

The live checks use TShark to decode the real Ethernet frames, test modeled policy denial, and kill a controller while its namespace is active. The optional MCP case exercises worker discovery and execution through stdio. Cancellation uses a deliberately delayed capture fixture inside a real private namespace, checks teardown and retries with real tcpdump. Chromium and native Qt exercise the same cancellation control with `PT_TEST_CANCEL=1`.
