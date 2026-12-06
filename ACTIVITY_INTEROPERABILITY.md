# Activity (PKA) and network export (PKT): current interoperability status

This is an interoperability prototype, not a replacement for Packet Tracer's complete activity system. Keep native Packet Tracker JSON as the authoritative project. Do not submit exported PKT files as official Packet Tracer labs without verifying them in Packet Tracer first.

## Implemented

- Open PKA activities from the desktop file picker.
- Decode the encrypted container using the existing independently implemented codec.
- Read the legacy XML. If it contains invalid XML attribute characters, an optional non-networking lxml recovery parser can extract the readable data and warns about recovery. DTD and external entities are rejected.
- Import the CURRENT working network, not the instructor's answer snapshot. Preserve supported devices, logical coordinates, supported IP/IOS fields and cable endpoints.
- Present activity instructions as inert plain text, with chapter navigation and a saved "reviewed" flag for each chapter. The local activity state survives native JSON save/reload.
- Compare a limited supported set of IP/interface/routing fields to SHA-256 fingerprints from the answer network, without retaining the plaintext answer configuration or vendor comparison tree. The result is NOT an official grade.
- Display semantic link status in the desktop topology: green = up/forwarding, amber = STP blocked/discarding, red = down, black = console. Cable patterns distinguish copper/fibre/serial/crossover where supported.
- Experimental PKT network export via a desktop button. The codec output is self-consistent and can be decoded by our importer, but vendor compatibility is NOT established.

## Findings from the locally supplied CCNA Mega Lab activity

The user's PKA uses Packet Tracer 9.0 and contains three 31-device / 41-link network snapshots (current, initial reference, answer reference), 10 instruction pages, and a comparison tree with 42,368 nodes. Three malformed legacy attribute tokens required XML recovery. The importer preserved 31 devices and 41 links. The independent checker supports 336 fields; 78 matched on import. This is not a Packet Tracer completion percentage.

The original teacher activity, its binary media and decrypted instructor/answer data were inspected only on the authorised local machine. They are not committed, embedded as fixtures, or uploaded by this work.

## Known limitations

- Cisco/Packet Tracer firmware, device internals, unsupported IOS commands, WLC and wireless behaviour, physical-power model and multi-layer switch feature parity.
- Official activity grading, teacher scoring weights, locking, timers, scripts, hidden comparisons and original Check Results.
- Embedded activity images and exact rich-text page layout. The content is readable text, but not pixel-perfect.
- Complete saving back to PKA or reliable vendor-compatible PKT exports. The current PKT writer omits proprietary device subtrees and may be rejected by official Packet Tracer.
- The XML recovery stage is necessarily lossy for invalid attribute bytes. Never overwrite the source activity.

These are distinct large subsystems. Import success is not evidence of full simulation or grading compatibility.

## Verified desktop functionality

The desktop is PyQt6/QWebEngine, not the browser-only test harness. Using an isolated state file outside the Git repository, native desktop testing successfully loaded the 31-device activity, displayed all ten instruction pages in a learning window, marked and unmarked review progress, rendered 82 per-port status symbols, resized into a narrow split-screen layout, and saved an experimental PKT container. The container passed internal decode/import; official Packet Tracer acceptance remains unproven.

The repository's test_activity_interoperability.py uses original synthetic fixtures, with no proprietary lesson data. A private file can optionally be tested locally by setting PTS_TEST_PKA to its path.

For safety, import the source PKA into a separate simulator instance. Never overwrite the original activity.

### Independent activity window

The Activity toolbar opens a separate, non-modal desktop window using the same local simulator. It can be moved, resized, minimised and closed independently. Reopening restores the selected section and scroll position in the same local origin/profile; review progress is stored in the native lab. **Check results** reports supported field matches, mismatches and unavailable checks against the current configuration, not official vendor grading. The window refreshes current progress and rejects actions carrying an obsolete activity definition ID. Native Qt acceptance uses the real desktop launcher; the private supplied Mega Lab and original synthetic activity were tested without altering the source PKA. Physical multi-monitor placement depends on the window manager and has not been directly tested.
