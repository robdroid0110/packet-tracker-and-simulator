# AI agent connection roadmap

Goal: install Packet Tracker, connect a compatible AI client once, describe network behaviour in natural language, and build and verify a simulated lab.

## 1. Local MCP foundation (first checkpoint)
- A stdio MCP adapter wraps the existing loopback API; no extra network listener.
- Discover capabilities and topology, configure supported simulated devices/VLANs/routes/ACLs, run typed reachability checks.
- Read-only by default; explicit write opt-in. No arbitrary shell or filesystem operations.
- Generate client configuration for the actual running port. Test handshake, discovery, calls, failures, and a permitted/denied test network.
- Review and fix, then verify native desktop integration before claiming the full checkpoint complete.

## 2. Connect AI interface and distribution
- Connect AI dialog with actual local port, client-specific setup, connection diagnostics and clear permissions.
- Bundle compatible runtime or install helper for Linux and Windows; avoid modifying existing agent settings without consent.
- Test Codex and Claude Code locally, reconnect after restart and resolve multiple running instances explicitly.
- Self-review, native desktop smoke, regression tests, packaging fixes.

## 3. Secure remote connection
- Evaluate supported remote MCP transports and client requirements. No public unauthenticated API or port forwarding.
- Explicit user pairing, scoped short-lived credentials, revocation, audit and mutation approval; local API security review separately.
- Test browser/cloud client with supported connector and actual account permissions; protect local lab data.
- Self-review threat model, negative tests, fixes.

## 4. Intent-based networking
- Structured intent for roles, endpoints, services, permitted and prohibited communication.
- Ask about ambiguous policy (e.g. teacher versus teacher workstation identity); preview plan before applying.
- Compile to supported VLANs, routing and ACLs, verify on an isolated copy, show unmet constraints and unsupported features.
- Apply reviewed changes transactionally, with rollback and evidence-backed reports.
- Test college/hospital examples, positive and negative reachability, service/protocol coverage and failure cases.
- Self-review, native GUI, full regression and documentation.

## Local source-checkout setup (initial adapter)
Install an MCP Python SDK in the Python environment used by the adapter (SDK 2.3.0 tested on Linux; SDK 1 compatibility path not yet verified):
```sh
python -m pip install 'mcp>=1,<3'
python tools/packet_tracker_mcp.py --port 8765 --config
```
Use the generated stdio server entry in a compatible local client. Add `--write` to both commands only if you want the agent to change the active simulated lab and run probes. Start the simulator first; if it uses a different port, specify it. Never expose the existing unauthenticated HTTP API to a LAN or the Internet.

The initial adapter exposes only a bounded configuration subset; capabilities may describe other features that are not exposed through MCP yet. Batch changes are not atomic. Read-only refers to the MCP tool surface, not a security boundary against other same-user local processes. Cloud clients cannot reach this stdio server without a separately implemented supported bridge. No client settings are modified automatically.

## Local client registration

From the checkout directory, using the Python interpreter that has the SDK installed:
```sh
codex mcp add packet-tracker -- python "$PWD/tools/packet_tracker_mcp.py" --port 8765 --write
claude mcp add --transport stdio packet-tracker -- python "$PWD/tools/packet_tracker_mcp.py" --port 8765 --write
```
Omit `--write` for inspection-only tools. These commands register an external server in the selected client; they are not required to run the simulator. For other stdio clients use the generated JSON from `--config`. Use the actual interpreter's absolute path when the client does not inherit the same PATH. The current source adapter is not bundled into the desktop binary.

## Verification performed
The isolated test lab verifies VLAN creation, router-on-a-stick, ACL enforcement, allowed staff-to-exam traffic and denied student-to-exam traffic. MCP initialization, discovery and tool execution are tested against the running local simulator. No real network traffic is generated.

## Remote connection preview (implemented in source)

Open **Connect AI** in the toolbar. Local mode generates a setup command/JSON for the actual simulator port; remote mode detects Tailscale installation and login. Install and sign in with Tailscale's own app (do not supply Tailscale credentials to Packet Tracker), enable Funnel in your tailnet, then explicitly start a remote connection. Read-only is the default; configuration requires separate opt-in. The connection uses an available dedicated HTTPS port (8443 or 10000) and a separate loopback-only MCP HTTP sidecar. The original simulator API is never the Funnel target. Other Serve/Funnel routes are preserved; no reset, sudo, or background-persistent Funnel rule is used.

When the route is configured, copy its HTTPS /mcp URL into the supported ChatGPT custom MCP server setup and select OAuth. When prompted for authorisation, generate a new one-time pairing code from the local dialog. Enter it only on your own Packet Tracker consent page after verifying the callback shown. The SDK implements OAuth endpoints and PKCE; the experimental local owner provider enforces one-time approval, resource binding, token expiry, refresh rotation and revocation. Codes are not stored in lab files. Stop remote access to revoke the session and shut down the owned foreground route. The remote MCP app exposes no raw simulator API or host shell. Existing local processes still have access to the unauthenticated local API; never expose it directly.

Dependencies for the remote preview: Python MCP SDK 2.x (tested 2.3.0), uvicorn, and Tailscale with Funnel support. Install them in the source-checkout Python environment. The dialog reports missing prerequisites and provides official Tailscale links. Native packaging, automatic client registration, permanent credentials/reconnection across simulator restarts, account-specific ChatGPT compatibility, a dedicated security review and live public Funnel validation remain pending. The HTTPS hostname and port may remain stable if unchanged, but the preview's in-memory OAuth registration and tokens do not survive server restart. Do not treat this preview as a production public service.

References:
- https://tailscale.com/docs/reference/tailscale-cli/funnel
- https://developers.openai.com/plugins/build/auth
- https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt

Next: establish a secure persistent credential/registration store and explicit pause/reconnect lifecycle; test a real Tailscale route and ChatGPT connection with the owner's explicit approval. Then complete native packaging and intent-based networking.

Live Linux preflight: the installed Tailscale client was signed in, but the ordinary user was denied permission to manage Funnel. No administrator settings were changed. Existing Serve/Funnel configuration was verified unchanged after each disposable-lab attempt. Native Qt acceptance passed with an isolated fake Funnel CLI.
