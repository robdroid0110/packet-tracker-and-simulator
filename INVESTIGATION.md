# Enterprise SOC investigation

Open **SOC investigation** and choose the reference, session, routing, interface or DNS case. The policy, session, interface and DNS cases use a private enterprise with 46 devices, 46 links, five departmental VLANs, separate service VLANs, redundant shared-service uplinks, and a perimeter firewall. **Start routing investigation** adds an alternate firewall uplink and a maintenance router for a 47-device, 48-link case. The lab models DHCP relay, internal DNS, web applications, SSH with RADIUS-backed authentication, syslog and SNMP. The external network exists inside the simulation.

## Participant workflow

1. Read the incident brief on the **SOC workstation**. Acknowledge the monitor alert and compare recent successful and failed operations.
2. Use **Traffic** to filter events or search the retained journal. Open a capture by observation ID to inspect packet events, available forward and return paths, and any down physical attachment observed during the failure. Use **Service logs** to compare authentication, applications, interface changes and syslog. In **Device runtime**, select a device to inspect its listeners, running processes, sessions and endpoint journal. Record a healthy baseline, a failed observation, and a healthy independent control during the interruption.
3. Switch to the **Networking workstation**. **Network policy** shows editable ACLs and their bindings. **Device runtime** shows the services the creator has authorized Networking to start or stop. **Static routes** shows authorized IPv4 prefixes and their next hops. **Interfaces** shows permitted ports, their peers, configured administrative state and modeled line protocol. Preview changes to compare recovery checks in isolated copies, then apply the selected change. Undo restores the latest change in its category. A closed session needs a new successful connection.
4. Return to SOC and open **Incident report**. Verify recovery and policy. The simulator runs the checks twice, 15 simulated seconds apart. The approved workflows must recover, restricted controls must still be denied by policy, and any declared path, listener and interface requirements must pass.
5. Submit the affected device and its **Interface**, **Service** or **Static route**. Cite the endpoint event ID for a service finding or the affected IPv4 prefix for a route finding. Supply the three observation IDs and a summary. The report includes scores, citations, the retained failure capture and recovery checks, including applicable endpoint and path evidence.

When the case provides **Objectives and hints**, open it to see the difficulty, objectives and hints available to your workstation. The app shows each hint's unlock time and point cost before you reveal it. A timed hint unlocks as the simulation clock advances. The report records the evidence score and any hint costs.

**Run clock** advances traffic in five-second batches while the panel is open. You can also advance 15 seconds or run an authorized manual check. Open another browser or desktop window and join with its workstation invitation if two participants are working together. A revision conflict tells you to refresh after the other participant changes the run.

Each invitation grants one role in a private run on the local Packet Tracker server. The owner distributes workstation invitations. Participant responses expose authorized evidence and actions. The incident schedule, model credentials, grading keys, and reference repair remain private. The regular workspace and autosave are independent of each investigation.

### Compare and cite configuration changes

After previewing a Networking edit, expand **Configuration impact**. The setting comparison shows the exact before and after values. The probe comparison shows whether reachability and forwarding decisions changed for each selected check. **Changed IPv4 decisions** shows the forward or return leg, selected routes and next hops, egress interfaces, and the router ACL bindings and rules evaluated along the changed portion of the path. An **Unchanged** control means the observed outcome and captured decisions matched for that probe. **Inconclusive** means the comparison had no IPv4 transit to inspect or the observation limit prevented a complete match.

Applying or undoing an edit records a change ID such as `C8` in the private run. SOC can inspect those entries and select any retained IDs under **Configuration changes to cite** before submitting the incident report. A cited entry includes the recorded edit, the modeled comparison, and IDs from the later live verification samples for probes whose results changed in the comparison. The verification IDs refer to operations observed after the edit. A cited change can describe an attempted or undone repair. Report scoring continues to use the cited failure, independent control and successful recovery samples.

Saved progress keeps the eight most recent Networking edits and undo operations. The downloaded and retained report carries the cited entries, including the comparisons and later observation IDs. A preview runs against disposable copies and leaves the live revision and observations intact.

### Optional independent forwarding verification

On a Linux source engine, point `PACKETTRACKER_BATFISH_ASSETS` to an installed Batfish distribution with `allinone-bundle.jar` and its `questions` directory. The worker uses the Python environment at `venv/bin/python` inside that directory by default. Set `PACKETTRACKER_BATFISH_PYTHON` to another interpreter with pybatfish, or set `PACKETTRACKER_BATFISH_JAVA` to a compatible Java executable. Start Packet Tracker with those settings before recording the change.

Networking opens **Incident report → Configuration change evidence**, expands an eligible edit and selects **Run Batfish**. On each side of the change, Batfish evaluates up to four TCP flows observed by the modeled probes. The worker checks reachability, routed hops and selected static next hops on both legs. It checks the evaluated router ACL on a modeled ACL denial. The result records the exact change and revision, the two snapshot digests, the input digest, the analyzer and client versions, and the JAR digest. **Indeterminate analyzer traces and snapshots with parser issues appear as inconclusive.** Parser status and issue records remain in the evidence.

SOC can cite the same change in the completed incident report. The report carries the independent verdicts and the later modeled verification observations. Assessment still uses the challenge rubric and its modeled observations. Analyzer input files are kept in the private checkpoint while the change remains eligible. Older changes without captured inputs stay available for ordinary modeled review.

The provisioned engine runs one isolated analyzer at a time, with a 768 MiB Java heap and a 75-second deadline. The worker uses a private Linux network and PID namespace. The engine's control pipe lets the worker stop when its controller exits. Static snapshots export the supported IPv4 forwarding configuration and omit device accounts and application credentials. An unsupported configuration or the input retention limit can make a change ineligible for this check.

### Cite an isolated DNS check

Start the local engine with `PACKETTRACKER_LINUX_RUNTIME=1` before opening or advancing a case. It also needs `dnsmasq`, BIND `dig` and the shared Linux namespace tools. **Start DNS investigation** is a reference case with a portal lookup, an independent IT control and the existing management policy. Its modeled recovery and scoring work in the ordinary simulator. [Linux provider requirements](ISOLATED_RUNTIME.md)

1. On the Networking workstation, open **Traffic**, select **Packets for #ID** on a DNS observation, then choose **Verify isolated DNS**.
2. The result identifies the original hostname, resolver, both model paths, simulated time, observation ID and captured revision. A recorded denial shows its policy reason and leaves the worker idle. An allowed observation runs one real lookup with its captured local DNS records. Use **Download isolated DNS PCAP** for the query and reply frames.
3. In SOC, open that observation or select it under **Cite isolated DNS evidence** in **Incident report**. A completed, cited result includes the PCAP bytes and the input and capture digests. The retained report can reopen the file after restart. Scoring uses the modeled observations and recovery criteria.

Networking can verify observations inside the same private run. Both workstations can read the results. The owner and SOC can reopen cited evidence in a retained report. Saved progress keeps up to 16 recent compatible inputs and eight completed checks. A result remains bound to its original revision and simulated time after a repair. A revision change during a live check prevents publication and asks the caller to refresh.

The captured input records the actual modeled resolver and its policy decision for the observed source port. An input digest covers the run ID, observation, captured revision, time, packet references and DNS decision. The PCAP has its own SHA-256. The real worker uses temporary Ethernet endpoints and a generated local record set. Eligible inputs cover a direct IPv4 UDP A lookup, a local CNAME chain ending at an A record, an undelegated NXDOMAIN or a denied modeled path. Referrals, a translated resolver and a stale cached answer that conflicts with the current records make an observation ineligible. [Provider and PCAP endpoints](ISOLATED_RUNTIME.md)

## Save and resume progress

The owner can select **Save progress locally** during an unfinished investigation, then **Download resume file**. Choose **Leave saved investigation** to return to the setup panel. After restarting Packet Tracker with the same state file, choose **SOC investigation → Resume saved investigation** and load the downloaded file. Participants can also continue through **Join a workstation** with their original role invitation.

The resume file carries the run ID and all three invitations. Keep it with the case owner and share individual workstation invitations with participants. The simulator stores SHA-256 digests of the invitations in its local database. Cases begin in memory. Owner opt-in saves the current revision and commits each subsequent successful change before returning its result. The paused wall-clock interval leaves simulated time unchanged.

The local `*.investigations.sqlite3` sidecar holds up to four unfinished checkpoints beside the configured state file. Each version-1 checkpoint contains the private design, current network, future queue, clocks, packet and observation journals, alert state, endpoint sessions, revealed hints and pending undo and verification state. Each checkpoint is limited to 6 MB before compression, checked for integrity and loaded when an authorized workstation requests it. The live case cache can release an already saved case when opening another at its four-case limit.

**Close investigation** ends the run and discards its unfinished saved state after owner confirmation. Successful submission moves a saved attempt to the completed report archive in one transaction. If a checkpoint write or completion transaction fails, the previous revision remains available.

## Retained reports

After submitting, use **Download report invitation** to keep the run ID and SOC token. Open **SOC investigation → Open retained report** and enter those values to reopen the cited evidence and score, even after closing the case or restarting Packet Tracker. The original owner token can also reopen the report. The Networking invitation grants access to its live workstation.

The server retains the 12 most recent completed reports in a local `*.investigations.sqlite3` database alongside the configured state file. Each record stores the report, its integrity digest and SHA-256 digests of the authorized invitations. Downloads include the versioned report envelope and its SHA-256 digest. The digest covers UTF-8 JSON with sorted keys, ASCII escaping and compact separators. The report stays downloadable from the live workstation if the archive write fails.

## Telemetry export

From the SOC workstation, open **Traffic → Export telemetry** to download `investigation-events.ndjson`. Each line is a version-1 `packet-tracker.investigation-events` page. The export includes evidence from the live journal regardless of the current search filter. Observation IDs, diagnostic reasons, routed paths and packet references can be joined to the capture and incident report. The export selects operation metadata and omits credentials, invitations, raw configuration and the grading rubric.

When a failed connected-path or next-hop lookup can observe a down attachment at the destination or next hop, `reason.attachment` records the modeled hardware reason and the state of both ends at the time of failure. Each endpoint includes `device`, `interface`, `admin_up` and `powered`. The top-level forwarding reason still identifies where forwarding stopped. OTLP emits the attachment reason, attached port names and administratively down port names. This evidence covers the directly observed attachment. Diagnosis of arbitrary failed cables deeper in a Layer 2 path remains open.

HTTP and local MCP accept an exclusive `after` cursor, initially `0`. A first request without `through` captures the latest observation ID as its upper bound. Send the returned `cursor.next_after` and `cursor.through` on each continuation while `cursor.has_more` is true. Start a new snapshot with the last acknowledged cursor and omit `through`. Each page returns up to 128 operations in ascending ID order. If retention has removed IDs in the requested interval, `cursor.gap` gives the inclusive missing range. The bound stays fixed while the lab progresses. Journal retention still applies between pages, and `revision` and `counters` describe the live state when each page was read.

### Forward to OpenTelemetry

Use the owning workstation's **Download SOC invitation**. Start an OpenTelemetry Collector with an OTLP/HTTP logs receiver on `127.0.0.1:4318`, then forward while the investigation is live. [Verified Collector configuration](research/ENTERPRISE_INTEGRATIONS.md#opentelemetry-observation-export)

```sh
python3 tools/forward_investigation_events.py soc-invitation.json --port 8765
```

Each stdout line gives the acknowledged cursor, the number of submitted records, rejected-record count and collector warning flag. For a later snapshot use `--after` with the last line's `next_after`. To resume an interrupted snapshot, also pass its `through` bound. A timeout or HTTP failure leaves the last acknowledged cursor available for recovery. If a receiver accepts records but its response is lost, deduplicate observations by run ID and observation ID. A partial acceptance reports the number rejected and stops at the acknowledged cursor without replaying the page. [OTLP acknowledgement semantics](https://opentelemetry.io/docs/specs/otlp/#otlphttp-response)

The forwarder sends only to the local receiver and keeps the invitation at the simulator boundary. It submits operation and gap records as OTLP logs. It records wall-clock collection time separately from simulated timestamps. The export is finite per invocation and ACKs reflect receiver acceptance. Collector retention and downstream delivery depend on the configured pipeline. A saved attempt keeps its observation IDs and cursor across restart. [OpenTelemetry log timestamps](https://opentelemetry.io/docs/specs/otel/logs/data-model/#field-observedtimestamp)

## Creator workflow

Open **Creator tools**, choose a profile and click **Edit example package**, or load a JSON file and click **Edit selected package**. Edit workload probes, scheduled changes, reference repairs, workstation assignments, editable device scopes and the expected evidence. The same form controls title, brief, difficulty, objectives, scoring weights and timed hints. The native topology comes from the selected package. **Export challenge package** downloads the validated design as version-1 JSON. **Start from package** uses the currently edited package or the selected file to open a private session.

Open **Recovery assertions** to edit the checks loaded from the package or select **Add assertion**. For **Routed path**, choose a transport probe and direction, then add ordered or excluded devices. Use **Move earlier** and **Move later** to set the required order. An open assertion marks its probe reference as unavailable if that probe was renamed, removed or changed to another kind. For **Service listener**, choose the device, service and listening state. For **Interface state**, choose the device and port, then set the administrative state, modeled line protocol or both. **Validate package** reports the results for both recovery samples.

**Validate package** checks the schema and inspects the opening alert and evidence. When a reference repair is supplied, a disposable rehearsal uses the actual Networking actions, runs both recovery samples, and submits the SOC report with retained observations. A successful reference submission confirms the supplied workflow and maximum score in that opening state. Missing opening evidence leaves the submission unverified, and an action or recovery failure returns its reason. The creator can still start the structurally valid package and investigate those results.

The version-1 `packet-tracker.investigation` package has these fields.

| Field | Meaning |
| --- | --- |
| `format`, `version` | `packet-tracker.investigation`, integer `1` |
| `title`, `brief` | Participant-facing exercise text |
| `difficulty`, `objectives` | Optional difficulty label and up to eight participant-facing objectives |
| `hints` | Optional list of up to 12 timed hints assigned to individual workstation roles |
| `network` | Native lab snapshot with 3–75 devices and up to 200 links. Import starts with clean event, authentication, and playback state. |
| `workstations` | Two distinct PC names under `soc` and `networking` |
| `zones` | Optional device-to-department names for the inventory |
| `editable_acls` | Up to 16 authorized Networking ACLs, listed as objects with `device` and `name`. An empty array grants zero ACL permissions. |
| `editable_services` | Optional list of up to 16 configured services that Networking can start or stop, each with `device` and `service` |
| `editable_routes` | Optional list of up to 16 existing static routes. Each `device` and IPv4 `network` pair grants a next-hop edit on that exact prefix. |
| `editable_interfaces` | Optional list of up to 16 existing interfaces. Each `device` and `interface` pair grants admin up or down on that exact port. |
| `jobs` | Up to 48 typed modeled operations. Each has `id`, `kind`, `label`, `source`, `target`, and `offset`. Optional `interval`, `alert_after`, and `manual` select recurring work, alert thresholds, and workstation-run checks. |
| `changes` | Timed `offset` and `change` objects. Change kinds are `acl_rule`, `interface_state`, `service_state` and `static_route`. Changes at the same offset apply in package order before any probes at that offset. |
| `start_at` | Seconds to simulate before the participant opens the run, from 0 to 90 |
| `rubric` | Expected `affected` monitor ID, independent `control` ID, failure `device` with one of `interface`, `service` or `route`, and `recovery_checks` mapping job IDs to `success` or `policy_denied`. Optional `weights` and `intents` shape the assessment. |
| `reference_repair` | Optional ACL, service, static route or interface edits within Networking's authorized scope |

`login` and `session` require fictional `username` and `password`. Each session job opens its own authenticated connection and sends keepalives on subsequent runs. Its optional `protocol` is `ssh` by default and also accepts `telnet`. Its optional `timeout` is 5–3,600 simulated seconds, with a default of 120. Successful session observations include the session ID and the original authentication packet sequence.

`http` supports an optional `hostname` and `path`. `dns` requires `hostname` and checks that it resolves to the target's IP. `snmp` reads `sysName` using a configured `community`. `transport` checks the modeled forward and return paths for a service port without opening a session or checking the listener. `source` and `target` name nodes in the imported topology. Offsets and intervals use simulated seconds.

### Scoring and guidance

`rubric.weights` overrides the points for named evidence criteria. Discover the criterion IDs and defaults under `authoring.criteria` in the investigation schema. A weight is an integer from 0 to 100. The maximum is the sum of the resolved weights, which defaults to 100. The affected finding and two recovery samples still use simulator evidence. A completed report records each criterion's stable ID, result and points.

Set `difficulty` to `beginner`, `intermediate` or `advanced`. Each hint has a unique `id`, a `role` of `soc` or `networking`, a visible `title` and a private `text`. The optional integer `after` measures simulated seconds since the participant's opening time. The optional `cost` is a point deduction from 0 to 100. Both default to zero. The owning role sends `reveal_hint` with the hint ID and its current revision to see the text. A revealed hint counts once per attempt, and the final score has a floor of zero. The report records the IDs, roles, times and costs of revealed hints.

```json
{
  "id": "compare-paths",
  "role": "soc",
  "title": "Compare path evidence",
  "text": "Inspect the failed and healthy routes before submitting the report.",
  "after": 15,
  "cost": 5
}
```

### Network intent

An optional `rubric.intents` list accepts up to 12 checks. Each has a unique `id`, a participant-facing `label` and a supported kind. The HTTP schema and `packet_tracker_investigation_schema` expose `intents.kinds`, field length limits, path directions, the 16-device limit per waypoint list and supported listener services. Both authoring interfaces write the same version-1 fields.

| Kind | Fields and evidence |
| --- | --- |
| `path` | A `job` of kind `transport`, a `direction` of `forward` or `reply`, and `through`, `avoids` or both. The probe must succeed in both directions. The selected device sequence must contain `through` in order and omit every device in `avoids`. |
| `listener` | A `device`, modeled `service` and boolean `listening` expectation. The check reads the live listener state on the same simulation sample. |
| `interface` | A `device` and an existing `interface` with one or both of `admin_up` and `operational_up` as booleans. The sample records configured administrative state and modeled line protocol, including the effect of the peer and carrier. |

For example, a return path check can require an authorized firewall and core router.

```json
{"id":"return-firewall","label":"Replies return through the firewall","kind":"path",
 "job":"approved-web-path","direction":"reply","through":["EDGE-FW","CORE"]}
```

Path evidence lists routed hops and endpoints. Layer-2 switching still participates in the forwarding calculation. Successful transport alone can satisfy a reachability check while the route fails an intent check. Verification associates each path constraint with the same observation used by its probe. The package author can specify an approved device sequence without prescribing the exact next hop or configuration change. Packages with the earlier interface and service rubrics continue to load independently of the optional settings.

Packages may contain fictional service credentials and the answer key. Share a workstation invitation with participants. Share the creator package with other authors. Participant role scopes apply to the investigation API. The Packet Tracker desktop owner and other same-user processes retain local access to their simulator and files.

## HTTP and MCP

| API | Purpose |
| --- | --- |
| `GET /api/cyber-range/investigation/schema` | Format and operation discovery |
| `POST /api/cyber-range/investigation/action` | Creator actions `example`, `validate`, `export` and `start`. Example and start accept a `profile` of `policy`, `session`, `routing` or `interface`. Validate and export accept a `challenge`. Start accepts a custom `challenge` and returns `run_id` and role tokens. |
| `GET /api/cyber-range/investigation?run_id=ID` | Workstation projection with `Authorization: Bearer TOKEN`. The original invitation also reopens its saved workstation after restart. |
| `GET /api/cyber-range/investigation?run_id=ID&observation=NUMBER` | Retained modeled capture correlated to one operation |
| `GET /api/cyber-range/investigation/runtime?run_id=ID&device=NAME` | Scoped device runtime with a SOC or Networking invitation. Includes listeners, process and connection state, retained events and modeled resource use. |
| `GET /api/cyber-range/investigation/report?run_id=ID` | Completed `archive` envelope and `sha256` with the original SOC or owner invitation |
| `GET /api/cyber-range/investigation/observations?run_id=ID&query=TEXT&before=NUMBER` | Search 50 observations per page. Use the returned `before` cursor for older matches. |
| `GET /api/cyber-range/investigation/events?run_id=ID&after=NUMBER&through=NUMBER&limit=NUMBER` | Versioned chronological operation pages and retention gaps for a live SOC invitation. The three cursor parameters are optional. |
| `GET /api/cyber-range/investigation/metrics?run_id=ID` | SOC metrics in Prometheus text format. Counters count actual completed modeled operations and packet events. |

Preview actions return an additive `impact` object with `version`, `basis`, `target`, `current_setting`, `proposed_setting` and `probes`. Probe entries identify the job and its two outcomes. Their `decisions` list gives changed portions of captured IPv4 transits with the direction and modeled hops. A hop can include the selected route and a router ACL's direction, interface, evaluated packet fields and matched rule or implicit decision. `capture_limited` and `omitted_details` expose the per-probe and serialized detail limits published in the schema. Both the browser and local MCP use this projection.

SOC and Networking workstation views include `configuration_changes` after the first recorded edit. Each entry has `id`, `revision`, `time`, `action` and `impact`. SOC can pass an optional `change_citations` array of distinct retained IDs to `submit`. Selected entries gain `later_verification` with job IDs, simulated times and observation IDs in the assessment. The current revision and the SOC or Networking invitation remain required for the applicable mutations. Version-1 progress files and reports load with or without the optional evidence fields.

Networking can call `analyze_configuration` with `run_id`, the current `revision` and a `change_id` listed in `analyzable_changes`. The same action is available through writable local `packet_tracker_investigation_action`. Its response is the Networking view with the new `independent_analysis` attached to the retained change. Results from earlier scopes stay bound to their captured inputs when an unrelated mutation advances the live revision. Repeating a completed analysis returns the existing result. The archived report projects the same object on any cited change.

Use `verify_dns_observation` on the same action route with `run_id`, the current `revision`, the integer `observation` and a Networking bearer token. Packet Tracker derives the source, resolver and hostname from the recorded input. `GET /api/cyber-range/investigation?run_id=ID&observation=NUMBER` returns `can_verify_dns` for Networking when enabled or `dns_evidence` for either workstation once the check is retained. The record includes base64 `wire.pcap` for a real exchange. A recorded denial returns `outcome: "blocked"` and `wire: null`. The unfiltered view returns DNS evidence summaries. Submit distinct observation IDs in the SOC action's optional `dns_citations` array to include full results in the report. `GET /api/capabilities` advertises `investigation.dns_evidence`.

Local MCP uses the existing `packet_tracker_investigation_action` and `packet_tracker_investigation_view` tools. Start the adapter with `--investigations --write --linux-runtime` to run the worker. Completed evidence can be read with the normal investigation tools and role invitation. Use `PT_CHECK_DNS=1` with `tools/check_investigation.cjs` for the GUI check. Use `PTS_TEST_LINUX_RUNTIME=1` with `tests/test_investigation_dns.py` for the live HTTP and stdio tests.

All participant POST actions include `run_id`, `revision`, and the role's bearer token. The server publishes a candidate only after validation succeeds. Stale revisions return HTTP 409. Unauthorized actions return HTTP 403. The owner token closes the run. Networking uses `preview_service_state` or `set_service_state` with a `change` containing `kind: "service_state"`, `device`, `service` and a boolean `enabled`. `undo_service_change` restores the previous enabled state. For a service finding, SOC submits `service` and a device-local integer `endpoint_event` in place of `interface`. A service stop between baseline and failure can be cited directly or through the matching session close. Submission returns `report_storage.retained` with an error message if the archive write failed.

For the creator, `validate` distinguishes package validity from the rehearsal outcome in `reference_attempt.status`. The values are `passed`, `failed` and `unverified`. The result provides a reference score when the rehearsal reaches submission, or a reason if it stops earlier. `export` returns a normalized `challenge` designed to be passed directly to `start`. Participant hint actions carry `hint_id`. Since both actions use the existing investigation endpoint, opt-in writable MCP can call them through `packet_tracker_investigation_action`.

Use `save_progress` with `run_id`, the current `revision` and the owner bearer token. Successful opt-in returns `progress_saved: true` and a new revision. Original invitations can reopen their roles through the normal GET endpoint or `packet_tracker_investigation_view`. Stale revisions stay invalid after restart. Tools that retain the `start` response can construct the GUI-compatible invitation file by adding `format: "packet-tracker.investigation-invitations"` and `version: 1` to its `run_id` and `tokens`. The investigation schema describes this format.

Use `preview_static_route` and `set_static_route` with a `change` containing `kind: "static_route"`, router `device`, IPv4 `network` and IPv4 `next_hop`. Preview returns current and candidate results with `paths.forward` and `paths.reply` for transport probes and the intent outcomes. `undo_route_change` restores the previous next hop if the route still has the value Networking applied. For a route finding, SOC submits the failing IPv4 prefix as `route`. Verification samples include probe results and each intent check with its observation ID or endpoint state.

Use `preview_interface_state` or `set_interface_state` with a `change` containing `kind: "interface_state"`, `device`, `interface` and boolean `up`. `undo_interface_change` restores the previous administrative state if the port still has the state Networking set. Read `interface_controls` in the Networking workstation and `interface_events` in the SOC workstation. To submit an interface finding, cite the failed observation and the device and port whose administrative shutdown the capture records. The same actions and schema are available through local MCP.

Normal device configuration exposes the separate typed `remote_login` and `runtime_session_open` actions for modeled SSH or Telnet. A transport denial leaves no server authentication receipt. A reached authentication records the outcome locally and forwards it to the configured simulated syslog collector if reachable.

In **Connect AI → Local AI client**, select **Include SOC investigation tools** to add `--investigations` to the generated setup command. Add `--write` to start private runs, validate supplied packages, or send authorized participant mutations. Use `packet_tracker_investigation_schema`, `packet_tracker_investigation_view` and `packet_tracker_investigation_action`. The view tool accepts `device` for scoped runtime, `observation` for a capture, or `query` and `before` for search. Use `packet_tracker_investigation_report` with the original SOC or owner token to reopen a completed report. The investigation API requires a loopback listener and a local Host header.

`packet_tracker_investigation_events(run_id, token, after=0, through=null, limit=null)` provides the same export pages over local MCP. It uses the SOC invitation and is available in the opt-in read-only tool set.

```sh
python3 tools/packet_tracker_mcp.py --port 8765 --investigations --write --config
python3 -m unittest discover -s tests -p 'test_investigation.py' -v
python3 -m unittest discover -s tests -p 'test_network_intent.py' -v
PLAYWRIGHT_MODULE=/path/to/playwright-core node tools/check_investigation.cjs
PLAYWRIGHT_MODULE=/path/to/playwright-core PT_QT_PYTHON="$PWD/.build-env/bin/python" \
  QT_QPA_PLATFORM=xcb xvfb-run -a node tools/check_investigation.cjs
```

The journal retains 512 completed operations, the simulator retains its newest 2,000 playback events and each endpoint retains 96 runtime events. Capture exports include the count of events outside retention. The native incident report grades structured evidence and verified policy. The summary is retained as written. The modeled capture is JSON metadata. Cited isolated DNS checks can include their separate Ethernet PCAP. [Enterprise backlog](research/ENTERPRISE_SOC_ROADMAP.md)
