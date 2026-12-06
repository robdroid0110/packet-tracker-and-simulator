# Sample labs and translation

The official sample/design-pattern guide describes concept builders, skill builders, design challenges and troubleshooting activities. Packet Tracker and Simulator includes six original examples based on those patterns. They use Packet Tracker and Simulator's own format and simulator; they are not copies of vendor activities.

Open **File → Open Samples…**, choose a sample and load it. This replaces the current workspace as **one undoable edit**: Undo restores the previous lab and Redo restores the sample. Save the lab normally if you want a separate persistent copy. The sample dialog stays available for its instructions and **Check current lab**. Checks run on a deep copy, so they do not change ARP, MAC tables, captures or the user's topology.

| Pattern | Example | Verification |
|---|---|---|
| Concept builder | Step through ARP/ICMP across a switch | Client-to-server connectivity; inspect packets and learned state separately |
| Skill builder | Obtain a router DHCP lease | Client reaches the router after configuration |
| Design challenge | Design two routed IPv4 subnets | Bidirectional reachability, distinct non-overlapping subnets and correct router gateways; multiple addressing plans work |
| Skill builder | Trace and filter simulated HTTP | Router ACL denies HTTP, ICMP and TCP/443 remain reachable, and the page returns HTTP 200 after detaching the ACL |
| Troubleshooting | Repair a disabled switch port | Client-to-server connectivity after repair |
| Troubleshooting | Restore DNS without weakening network policy | Repair UDP/53 forwarding and the missing A record while preserving the TCP/443 restriction |

## Trace and filter simulated HTTP

Load this sample to create **Client → R1 → Web**. Use the commands in the sample
dialog to request Web's `lesson.html` file, inspect the server's access log,
block TCP port 80 on R1, and verify recovery after removing the ACL binding.
The grader tests TCP and ICMP forwarding and verifies the page on an isolated
copy with the inbound ACL detached. Reloading the sample resets the exercise.

The modeled host console supports `curl URL`, `cat FILE`, `write FILE "TEXT"`,
and `http-service status|start|stop|log` on Web. Use
`http-service publish PATH FILE` to serve the current contents of a simulated
server file. A file that is missing at request time returns HTTP 404.
The last 64 requests that reached the service are saved with the lab. On Web,
**Services → HTTP** lists published paths and lets you edit their backing files.
Open **HTTP access log** there to see recent requests and their packet sequences.

Agents can load and grade the same sample using ID `skill-http-acl`.
Discover the console syntax under `services.host_runtime` in
`GET /api/device-config/schema`. Submit the command to
`POST /api/device-config/action` with `device`, `action: "host_command"`,
and `command`. In Simulation mode, use the playback controls or API to run
queued requests. Routing failures from curl include the resolved IP and a
structured reason with the stage and, when available, the device and interface.
See [File import](FILE_IMPORT.md) for vendor format support.

## Restore DNS without weakening network policy

Load `troubleshoot-dns-policy` from **File → Open Samples…**. This original
exercise begins with a DNS-blocking inbound ACL on R1 and a missing A record.
A denied query must not appear in the resolver's log. After repairing DNS
forwarding, the missing name returns NXDOMAIN; restoring the A record allows
the client to resolve and load the lesson by hostname. The grader verifies
the correct enabled resolver, the hostname, HTTP by name and address, ICMP,
and continued TCP/443 denial at R1. Checks run on a copy with empty DNS caches.

Use `nslookup NAME` on Client and `dns-service status|start|stop|log` on Web.
Services → DNS contains the query log with client, name, outcome and packet
sequence. The latest 64 queries that reach an enabled resolver persist in the
native lab. Tab completion supports the new console commands. Queued DNS
captures preserve modeled UDP/53 endpoints, including DNS within HTTP tasks.
The simulation is not a real DNS daemon or packet capture of host traffic.

## Agent API and CLI

- `GET /api/samples?language=eng` lists examples and instructions; use `spa` for Spanish. An unknown language returns 400.
- `POST /api/samples/action` with `{"action":"load","id":"skill-dhcp"}` loads the lab and autosaves. `{"action":"check","id":"skill-dhcp"}` returns JSON in `output`; `passed` and individual checks describe the result. Invalid IDs fail without changing lab state or saved bytes.
- `sample load skill-dhcp` and `sample check skill-dhcp` are equivalent Agent Shell commands. The capability registry exposes `samples.library`.
- `GET /api/samples/translation-template` returns the source template. `POST /api/samples/validate-translation` validates a candidate JSON object without writing it.

## Translating sample content

English, Spanish, Russian, Simplified Chinese, Hindi, Arabic, Portuguese, French, Bengali, Indonesian and Japanese sample titles/instructions are included. Arabic instructions use right-to-left layout. Translations should be reviewed by proficient speakers before relying on them for teaching. The language selector affects sample content only; the rest of Packet Tracker and Simulator and its help have not yet been translated. Sample language is a dialog choice rather than a saved-lab property.

To create another pack:

```sh
python3 tools/sample_translation.py template > new-language.json
# Edit id, language name, titles and instructions in UTF-8.
python3 tools/sample_translation.py validate new-language.json
# Add the reviewed pack as netsim/data/sample_languages/<id>.json.
```

Use a three-letter lowercase language ID and a matching filename. Each translated entry needs both fields. The four original examples are required. The HTTP and DNS exercises fall back to English in packs that omit them. Placeholder tokens such as `%1`, `%n`, `[[NAME]]` and `{name}` must be preserved; translation validation rejects changed placeholders, invalid structure and oversized entries. Unicode text is displayed as text, not executable HTML. Packs are code-owned files loaded on request; the validation endpoint does not install files.

## Verification

Run `python3 -m unittest discover -s tests -q` and `python3 tools/verify_modes_devices.py --artifacts /tmp/packet-tracker-samples-evidence`. The isolated tests exercise all six examples, two-way undo/redo, real DHCP/repair/design outcomes, non-mutating checks, HTTP integration, Unicode and malformed translations. The Chromium run exercises the File menu, translated instructions, sample loading/checking and Undo, while verifying that the user's autosave bytes are unchanged.
