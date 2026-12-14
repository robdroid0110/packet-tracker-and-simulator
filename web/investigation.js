(() => {
  const openButton = document.querySelector('#investigationBtn');
  if (!openButton || document.documentElement.classList.contains('pt-device-only')) return;

  const endpoint = '/api/cyber-range/investigation';
  const resumeFileFormat = 'packet-tracker.investigation-invitations';
  const names = { soc: 'SOC', networking: 'Networking' };
  const dialog = document.createElement('dialog');
  dialog.className = 'cyber-range-dialog investigation-dialog';
  dialog.setAttribute('aria-labelledby', 'investigationTitle');
  dialog.innerHTML = `
    <form method="dialog"><button class="cyber-close" aria-label="Close investigation panel">×</button></form>
    <h2 id="investigationTitle">Enterprise SOC investigation</h2>
    <p id="investigationStatus" role="status" aria-live="polite"></p>
    <section id="invSetup">
      <button id="invStart" type="button">Start reference investigation</button>
      <button id="invStartSession" type="button">Start session investigation</button>
      <button id="invStartRouting" type="button">Start routing investigation</button>
      <button id="invStartInterface" type="button">Start interface investigation</button>
      <button id="invStartDns" type="button">Start DNS investigation</button>
      <details>
        <summary>Join a workstation</summary>
        <form id="invJoin">
          <label>Run ID <input name="run" required autocomplete="off"></label>
          <label>Invitation token <input name="token" type="password" required autocomplete="off"></label>
          <button>Join</button>
        </form>
      </details>
      <details>
        <summary>Resume saved investigation</summary>
        <form id="invResume">
          <label>Investigation invitation file <input type="file" name="invitation" accept=".json,application/json" required></label>
          <button>Resume investigation</button>
        </form>
      </details>
      <details>
        <summary>Open retained report</summary>
        <form id="invRetained">
          <label>Report run ID <input name="run" required autocomplete="off"></label>
          <label>Report invitation token <input name="token" type="password" required autocomplete="off"></label>
          <button>Read report</button>
        </form>
        <section id="invRetainedContent" aria-label="Retained incident report"></section>
      </details>
      <details>
        <summary>Creator tools</summary>
        <label>Challenge package <input id="invPackage" type="file" accept=".json,application/json"></label>
        <button id="invValidate" type="button">Validate package</button>
        <button id="invStartCustom" type="button">Start from package</button>
        <label>Example package <select id="invExampleProfile">
          <option value="policy">Reference investigation</option>
          <option value="session">Session investigation</option>
          <option value="routing">Routing investigation</option>
          <option value="interface">Interface investigation</option>
          <option value="dns">DNS investigation</option>
        </select></label>
        <button id="invExample" type="button">Download example package</button>
        <button id="invEditExample" type="button">Edit example package</button>
        <button id="invEditFile" type="button">Edit selected package</button>
        <button id="invExport" type="button">Export challenge package</button>
        <section id="invEditor" aria-label="Challenge editor" hidden></section>
        <section id="invValidation"></section>
      </details>
    </section>
    <section id="invWorkspace" hidden>
      <p id="invBrief"></p>
      <div class="inv-actions" id="invWorkstations"></div>
      <p id="invClock"></p>
      <div class="inv-actions">
        <button id="invRefresh" type="button">Refresh workstation</button>
        <button id="invAdvance" type="button">Advance 15 seconds</button>
        <button id="invPlay" type="button" aria-pressed="false">Run clock</button>
        <button id="invLeave" type="button">Leave workstation</button>
      </div>
      <nav class="inv-actions" aria-label="Investigation views" id="invTabs"></nav>
      <section id="invView" aria-label="Workstation content"></section>
    </section>`;
  document.body.append(dialog);

  const byId = id => dialog.querySelector(`#${id}`);
  const status = text => { byId('investigationStatus').textContent = text; };
  let access = null;
  let owner = null;
  let model = null;
  let currentView = 'dashboard';
  let runtimeDevice = '';
  let busy = false;
  let clockTimer = null;
  let playing = false;
  let readDraft = null;
  let packageRevision = 0;

  function element(tag, value, parent) {
    const node = document.createElement(tag);
    if (value !== undefined) node.textContent = value;
    if (parent) parent.append(node);
    return node;
  }

  function button(parent, text, callback, pressed) {
    const node = element('button', text, parent);
    node.type = 'button';
    if (pressed !== undefined) node.setAttribute('aria-pressed', String(pressed));
    node.addEventListener('click', callback);
    return node;
  }

  function table(parent, title, headings, rows) {
    const wrap = element('div', undefined, parent);
    wrap.className = 'soc-table-wrap';
    const node = element('table', undefined, wrap);
    element('caption', title, node);
    const header = element('tr', undefined, element('thead', undefined, node));
    for (const heading of headings) element('th', heading, header).scope = 'col';
    const body = element('tbody', undefined, node);
    for (const row of rows) {
      const line = element('tr', undefined, body);
      for (const value of row) {
        const cell = element('td', undefined, line);
        if (value instanceof Node) cell.append(value);
        else cell.textContent = value ?? '—';
      }
    }
    if (!rows.length) element('td', 'No observations yet', element('tr', undefined, body)).colSpan = headings.length;
    return node;
  }

  function downloadFile(contents, filename, type) {
    const url = URL.createObjectURL(new Blob([contents], { type }));
    const link = element('a');
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function download(value, filename) {
    downloadFile(JSON.stringify(value, null, 2), filename, 'application/json');
  }

  async function request({ run, token, body, observation, search, device, retained, telemetry, schema } = {}) {
    const headers = {};
    if (token) headers.Authorization = `Bearer ${token}`;
    if (body) headers['Content-Type'] = 'application/json';
    const params = new URLSearchParams(run ? { run_id: run } : {});
    if (observation !== undefined) params.set('observation', observation);
    if (device !== undefined) params.set('device', device);
    if (search) {
      params.set('query', search.query);
      if (search.before) params.set('before', search.before);
    }
    if (telemetry) {
      params.set('after', telemetry.after);
      if (telemetry.through !== undefined) params.set('through', telemetry.through);
    }
    let route = '';
    if (search) route = '/observations';
    if (device !== undefined) route = '/runtime';
    if (retained) route = '/report';
    if (telemetry) route = '/events';
    if (schema) route = '/schema';
    const response = await fetch(body ? `${endpoint}/action` : `${endpoint}${route}?${params}`, {
      method: body ? 'POST' : 'GET', headers, body: body ? JSON.stringify(body) : undefined,
    });
    const data = await response.json();
    if (!response.ok || !data.ok) {
      const error = new Error(data.error || `Request failed (${response.status})`);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  async function perform(operation, { showProgress = true } = {}) {
    if (busy) return false;
    busy = true;
    if (showProgress) status('Working…');
    try {
      await operation();
      if (showProgress) status('');
      return true;
    } catch (error) {
      status(error.message);
      return false;
    } finally {
      busy = false;
    }
  }

  async function openWorkstation(run, token) {
    const view = await request({ run, token });
    if (!names[view.role]) throw new Error('Use a SOC or Networking invitation to join a workstation.');
    if (access?.run !== run) runtimeDevice = '';
    access = { run, token };
    model = view;
    currentView = 'dashboard';
    render();
  }

  async function start(options = {}) {
    if (owner) throw new Error('Close the current investigation before starting another.');
    const result = await request({ body: { action: 'start', ...options } });
    owner = { run: result.run_id, tokens: result.tokens };
    await openWorkstation(owner.run, owner.tokens.soc);
  }

  async function ownerAction(action) {
    const { run, tokens } = owner;
    const current = await request({ run, token: tokens.owner });
    return request({ token: tokens.owner, body: { action, run_id: run, revision: current.revision } });
  }

  function leaveInvestigation() {
    stopClock();
    owner = null;
    access = null;
    model = null;
    byId('investigationTitle').textContent = 'Enterprise SOC investigation';
    status('');
    render();
  }

  async function resumeInvestigation(file) {
    if (!file || file.size > 4096) throw new Error('Choose a saved investigation invitation file.');
    const invitation = JSON.parse(await file.text());
    const roles = ['owner', 'soc', 'networking'];
    if (invitation?.format !== resumeFileFormat || invitation.version !== 1 || typeof invitation.run_id !== 'string'
        || !roles.every(role => typeof invitation.tokens?.[role] === 'string' && /^[!-~]{1,128}$/.test(invitation.tokens[role]))) {
      throw new Error('Choose the invitation file downloaded from a saved investigation.');
    }
    const run = invitation.run_id;
    const [control, soc, networking] = await Promise.all(roles.map(role => request({ run, token: invitation.tokens[role] })));
    if (!control.progress_saved || control.role !== 'owner' || soc.role !== 'soc' || networking.role !== 'networking') {
      throw new Error('Saved progress requires the original owner and workstation invitations.');
    }
    owner = { run, tokens: Object.fromEntries(roles.map(role => [role, invitation.tokens[role]])) };
    access = { run, token: owner.tokens.soc };
    model = soc;
    currentView = 'dashboard';
    runtimeDevice = '';
    render();
  }

  function change(action, values = {}, quiet = false) {
    return perform(async () => {
      const selected = access;
      const body = { action, run_id: selected.run, revision: model.revision, ...values };
      try {
        model = await request({ token: selected.token, body });
        if (model.completed) stopClock();
      } catch (error) {
        if (error.status === 409) {
          model = await request({ ...selected });
          render();
        }
        throw error;
      }
      render(action === 'advance');
    }, { showProgress: !quiet });
  }

  function stopClock() {
    playing = false;
    clearTimeout(clockTimer);
    byId('invPlay').setAttribute('aria-pressed', 'false');
    byId('invPlay').textContent = 'Run clock';
  }

  function startClock() {
    if (playing || model.completed) return;
    playing = true;
    byId('invPlay').setAttribute('aria-pressed', 'true');
    byId('invPlay').textContent = 'Pause clock';
    const next = async () => {
      if (!playing || !dialog.open) return;
      if (!busy && !await change('advance', { seconds: 5 }, true)) {
        stopClock();
        return;
      }
      if (playing) clockTimer = setTimeout(next, 5000);
    };
    clockTimer = setTimeout(next, 5000);
  }

  const observationName = row => `#${row.id} · ${row.time}s · ${row.source} → ${row.target} · ${row.ok ? 'success' : 'failed'}`;

  function viewDashboard(parent) {
    const totals = model.activity;
    element('p', `${totals.operations} completed operations · ${totals.packets} observed packet events`, parent);
    const alerts = model.alerts.map(alert => {
      const action = element('span');
      if (alert.id === model.acknowledged) action.textContent = 'Acknowledged';
      else if (model.role === 'soc' && alert.status === 'open' && !model.completed) {
        button(action, `Acknowledge ${alert.id}`, () => change('acknowledge', { alert_id: alert.id }));
      }
      return [alert.id, model.labels[alert.monitor], `${alert.opened_at}s`, alert.status, `#${alert.observation}`, action];
    });
    table(parent, 'Alerts', ['Alert', 'Monitor', 'Opened', 'State', 'Observation', 'Action'], alerts);
    table(parent, 'Latest monitor results', ['Check', 'Source', 'Target', 'Time', 'Result'], model.monitors.map(row =>
      [model.labels[row.job], row.source, row.target, `${row.time}s`, row.outcome || (row.ok ? 'Success' : 'Failed')]));
    if (model.probes.length && !model.completed) {
      const controls = element('div', undefined, parent);
      controls.className = 'inv-actions';
      for (const probe of model.probes) button(controls, `Run ${probe.label}`, () => change('probe', { job: probe.id }));
    }
    const inventory = element('details', undefined, parent);
    element('summary', `Topology · ${Object.keys(model.devices).length} devices · ${model.links.length} links`, inventory);
    drawTopology(inventory);
    table(inventory, 'Device inventory', ['Device', 'Zone', 'Type', 'IPv4 interfaces'], Object.entries(model.devices).map(
      ([name, node]) => [name, node.zone, node.kind, Object.entries(node.interfaces).map(([port, ip]) => `${port} ${ip}`).join(', ')]));
  }

  function viewGuidance(parent) {
    if (model.difficulty) element('p', `Difficulty · ${model.difficulty}`, parent);
    if (model.objectives?.length) {
      element('h3', 'Objectives', parent);
      const list = element('ul', undefined, parent);
      for (const objective of model.objectives) element('li', objective, list);
    }
    if (model.hints?.length) element('h3', 'Workstation hints', parent);
    for (const hint of model.hints || []) {
      const row = element('section', undefined, parent);
      element('h4', hint.title, row);
      if (hint.revealed_at !== undefined) {
        element('p', hint.text, row).className = 'inv-hint-text';
      } else {
        const cost = hint.cost ? ` (${hint.cost} points)` : '';
        const reveal = button(row, `Reveal ${hint.title}${cost}`,
          () => change('reveal_hint', { hint_id: hint.id }));
        reveal.disabled = !hint.available || model.completed;
        if (!hint.available) element('p', `Available at ${hint.available_at}s simulated.`, row);
      }
    }
  }

  function drawTopology(parent) {
    const graph = element('canvas', undefined, parent);
    graph.width = 1024;
    graph.height = 540;
    graph.setAttribute('aria-label', 'Enterprise topology overview. The device inventory follows.');
    const ctx = graph.getContext('2d');
    const nodes = Object.values(model.devices);
    const minX = Math.min(...nodes.map(node => node.x));
    const minY = Math.min(...nodes.map(node => node.y));
    const scale = Math.min((graph.width - 108) / Math.max(1, Math.max(...nodes.map(node => node.x)) - minX),
      (graph.height - 64) / Math.max(1, Math.max(...nodes.map(node => node.y)) - minY));
    const point = name => [(model.devices[name].x - minX) * scale + 54, (model.devices[name].y - minY) * scale + 30];
    ctx.strokeStyle = '#7e9bb4';
    for (const link of model.links) {
      ctx.beginPath();
      ctx.moveTo(...point(link.a_device));
      ctx.lineTo(...point(link.b_device));
      ctx.stroke();
    }
    ctx.font = '12px system-ui';
    ctx.textAlign = 'center';
    for (const [name, node] of Object.entries(model.devices)) {
      const [x, y] = point(name);
      ctx.fillStyle = { pc: '#077586', router: '#113d67', switch: '#125489', server: '#555393' }[node.kind] || '#45536a';
      ctx.fillRect(x - 7, y - 5, 14, 10);
      ctx.fillStyle = '#152538';
      ctx.fillText(name, x, y + 21);
    }
  }

  function viewTraffic(parent) {
    if (model.activity.observations_dropped) {
      element('p', `${model.activity.observations_dropped} older observations were removed by retention.`, parent);
    }
    const filters = element('form', undefined, parent);
    filters.className = 'inv-actions';
    const search = element('input', undefined, filters);
    search.type = 'search';
    search.maxLength = 120;
    search.setAttribute('aria-label', 'Filter observations');
    search.placeholder = 'Filter by device, result or ID';
    element('button', 'Search retained observations', filters);
    if (model.role === 'soc') button(filters, 'Export telemetry', () => perform(exportTelemetry, { showProgress: false }));
    const rows = element('div', undefined, parent);
    const pages = element('div', undefined, parent);
    const detail = element('div', undefined, parent);
    let results = null;
    async function showCapture(ident) {
      const selected = access;
      const result = await request({ ...selected, observation: ident });
      if (!detail.isConnected || access !== selected) return;
      const { dns_evidence, can_verify_dns, ...modeled } = result;
      detail.replaceChildren();
      element('h4', observationName(result.observation), detail);
      if (result.observation.session_id) element('p', `Session ${result.observation.session_id}`, detail);
      if (result.observation.authentication_packet) {
        element('p', `Authentication packet #${result.observation.authentication_packet}`, detail);
      }
      if (result.observation.paths) {
        table(detail, 'Observed routed paths', ['Direction', 'Device sequence'], [
          ['Forward', pathLabel(result.observation.paths.forward)], ['Return', pathLabel(result.observation.paths.reply)]
        ]);
      }
      renderAttachment(detail, result.observation.reason?.attachment);
      if (result.omitted) element('p', `${result.omitted} packet events are outside capture retention.`, detail);
      table(detail, 'Captured simulation events', ['Sequence', 'Protocol', 'From', 'To', 'Event'],
        result.packets.map(packet => [packet.seq, packet.protocol, packet.source, packet.destination, packet.detail]));
      button(detail, 'Download modeled capture', () => download(modeled, `observation-${ident}.json`));
      if (dns_evidence) renderDnsEvidence(detail, dns_evidence);
      if (can_verify_dns === false) element('p', 'Isolated DNS input is unavailable for this observation.', detail);
      if (can_verify_dns) button(detail, 'Verify isolated DNS', () => perform(async () => {
        stopClock();
        try {
          model = await request({ token: selected.token, body: { action: 'verify_dns_observation',
            run_id: selected.run, revision: model.revision, observation: ident } });
        } catch (error) {
          if (error.status === 409) model = await request({ ...selected });
          throw error;
        }
        await showCapture(ident);
      }));
      detail.scrollIntoView({ block: 'nearest' });
    }
    const renderRows = () => {
      rows.replaceChildren();
      const entries = results?.observations ?? model.observations.slice().reverse()
        .filter(row => [observationName(row), model.labels[row.job], row.reason?.code, row.reason?.device, row.reason?.interface,
          row.reason?.service, row.reason?.route, row.reason?.next_hop, row.outcome, row.session_id,
          row.reason?.attachment?.reason, ...(row.reason?.attachment?.endpoints || []).map(port => `${port.device} ${port.interface}`)]
          .join(' ').toLowerCase().includes(search.value.toLowerCase()));
      table(rows, results ? 'Retained operations' : 'Recent operations', ['ID', 'Time', 'Check', 'Path', 'Result', 'Capture'], entries
        .map(row => {
          const capture = button(null, `Packets for #${row.id}`, () => perform(() => showCapture(row.id)));
          return [row.id, `${row.time}s`, model.labels[row.job], `${row.source} → ${row.target}`,
            row.reason ? [row.reason.code, row.reason.device, row.reason.interface, row.reason.service,
              row.reason.route, row.reason.next_hop].filter(Boolean).join(' · ') :
              row.outcome || row.response || (row.ok ? 'Success' : 'Failed'), capture];
        }));
      pages.replaceChildren();
      if (results?.before) button(pages, 'Older matching operations', () => loadResults(results.before));
    };
    function loadResults(before) {
      perform(async () => {
        results = await request({ ...access, search: { query: search.value.trim(), before } });
        detail.replaceChildren();
        renderRows();
      });
    }
    filters.addEventListener('submit', event => { event.preventDefault(); loadResults(); });
    search.addEventListener('input', () => { results = null; renderRows(); });
    renderRows();
  }

  async function exportTelemetry() {
    const invitation = access;
    const pages = [];
    let observations = 0;
    let expired = 0;
    let after = 0;
    let through;
    status('Preparing telemetry export…');
    for (;;) {
      const page = await request({ ...invitation, telemetry: { after, through } });
      pages.push(JSON.stringify(page));
      observations += page.events.length;
      const { gap } = page.cursor;
      if (gap) expired += gap.last_id - gap.first_id + 1;
      if (!page.cursor.has_more) break;
      if (page.cursor.next_after <= after) throw new Error('Telemetry export cursor did not advance.');
      after = page.cursor.next_after;
      through = page.cursor.through;
    }
    downloadFile(pages.join('\n') + '\n', 'investigation-events.ndjson', 'application/x-ndjson');
    const count = `${observations} ${observations === 1 ? 'observation' : 'observations'}`;
    const gaps = expired ? ` The file also records ${expired} expired observation IDs.` : '';
    status(`Prepared telemetry export with ${count}.${gaps}`);
  }

  function viewLogs(parent) {
    table(parent, 'Collected system log', ['Simulator time', 'Collector', 'Host', 'Message', 'Packet'], model.syslog.map(row =>
      [Number(row.time).toFixed(3), row.collector, row.hostname, row.message, row.evidence?.packet_sequence]));
    table(parent, 'Endpoint service logs', ['Packet', 'Service', 'Device', 'Client', 'Request', 'Result'], model.service_logs.map(row =>
      [row.entry.packet_sequence, row.kind, row.device, row.entry.client,
        row.entry.name || row.entry.path || row.entry.username, row.entry.status ?? row.entry.outcome]));
    if (model.interface_events?.length) {
      table(parent, 'Interface events', ['Time', 'Device', 'Interface', 'Administrative state', 'Line protocol'],
        model.interface_events.map(row => [`${row.time}s`, row.device, row.interface,
          row.admin_up ? 'Up' : 'Down', row.operational_up ? 'Up' : 'Down']));
    }
  }

  function renderAttachment(parent, link) {
    if (!link) return;
    element('p', `Attachment state · ${link.reason}`, parent);
    table(parent, 'Observed attachment', ['Device', 'Interface', 'Administrative state', 'Power'], link.endpoints.map(port =>
      [port.device, port.interface, port.admin_up ? 'Up' : 'Down', port.powered ? 'On' : 'Off']));
  }

  function renderDnsEvidence(parent, record) {
    const { binding, modeled, wire } = record;
    const details = element('details', undefined, parent);
    details.open = true;
    element('summary', `Isolated DNS evidence for #${binding.observation}`, details);
    element('p', `${modeled.hostname} · ${modeled.source} → ${modeled.target} · ${binding.time}s simulated · revision ${binding.revision}`, details);
    element('p', `Input SHA-256 ${binding.sha256.slice(0, 12)}…`, details).title = binding.sha256;
    table(details, 'Captured DNS paths', ['Direction', 'Device sequence'], [
      ['Forward', pathLabel(modeled.paths.forward)], ['Return', pathLabel(modeled.paths.reply)],
    ]);
    if (!wire) {
      const reason = modeled.reason;
      element('p', `Captured policy decision · ${[reason?.code, reason?.device, reason?.interface].filter(Boolean).join(' · ')} · Worker idle`, details);
      return;
    }
    element('p', `dnsmasq ${wire.provider_version} · DNS ${wire.rcode} · ${wire.client} → ${wire.server} · ${wire.capture_bytes} capture bytes`, details);
    element('p', `PCAP SHA-256 ${record.capture_sha256.slice(0, 12)}…`, details).title = record.capture_sha256;
    if (wire.answers.length) {
      table(details, 'Isolated DNS answers', ['Name', 'Type', 'Value', 'TTL (s)'],
        wire.answers.map(row => [row.name, row.type, row.value, row.ttl]));
    }
    if (wire.pcap) button(details, 'Download isolated DNS PCAP', () => downloadFile(
      Uint8Array.from(atob(wire.pcap), character => character.charCodeAt(0)),
      `observation-${binding.observation}-dns.pcap`, 'application/vnd.tcpdump.pcap'
    ));
  }

  function input(parent, text, name, value = '') {
    const label = element('label', text, parent);
    const field = element('input', undefined, label);
    field.name = name;
    field.value = value;
    field.required = true;
    return field;
  }

  function select(parent, text, name, options) {
    const label = element('label', text, parent);
    const field = element('select', undefined, label);
    field.name = name;
    field.required = true;
    for (const [value, display] of options) element('option', display, field).value = value;
    return field;
  }

  function portText(value) {
    return value ? `${value.op} ${value.first}${value.last === null ? '' : ` ${value.last}`}` : '';
  }

  function readPort(value) {
    const parts = value.trim().split(/\s+/);
    if (!parts[0]) return undefined;
    if (parts.length === 1) return Number(parts[0]);
    return { op: parts[0], first: Number(parts[1]), ...(parts.length === 3 ? { last: Number(parts[2]) } : {}) };
  }

  function pathLabel(path) {
    return path?.length ? path.join(' → ') : '—';
  }

  function intentExpectation(intent) {
    if (intent.kind === 'interface') {
      const desired = [['admin_up', 'administrative'], ['operational_up', 'line protocol']]
        .filter(([key]) => key in intent)
        .map(([key, name]) => `${name} ${intent[key] ? 'up' : 'down'}`);
      return [`${intent.device} ${intent.interface}`, ...desired].join(' · ');
    }
    if (intent.kind === 'listener') {
      return `${intent.device} ${intent.service.toUpperCase()} ${intent.listening ? 'listening' : 'closed'}`;
    }
    const direction = intent.direction === 'reply' ? 'Return' : 'Forward';
    const through = intent.through?.length ? `via ${pathLabel(intent.through)}` : '';
    const avoids = intent.avoids?.length ? `avoid ${intent.avoids.join(', ')}` : '';
    return [direction, through, avoids].filter(Boolean).join(' · ');
  }

  function intentEvidence(check) {
    const result = check.evidence;
    if (check.assertion.kind === 'path') return pathLabel(result.path);
    if (check.assertion.kind === 'interface') return intentExpectation({ kind: 'interface', ...result });
    return `${result.transport.toUpperCase()}/${result.port} · ${result.listening ? 'Listening' : 'Closed'}`;
  }

  function configurationTarget(target) {
    const setting = target.kind === 'acl_rule' ? `${target.acl} rule ${target.sequence}`
      : target.network || target.interface || target.service;
    return `${target.device} · ${setting}`;
  }

  function configurationValue(target, setting) {
    if (!setting) return 'Absent';
    if (target.kind === 'static_route') return setting.next_hop || 'Unassigned';
    if (target.kind === 'interface_state') return intentExpectation({ kind: 'interface', ...setting });
    if (target.kind === 'service_state') return setting.listening ? 'Listening' : setting.enabled ? 'Enabled' : 'Stopped';
    const ports = [portText(setting.source_port), portText(setting.destination_port)].filter(Boolean);
    return [setting.action, setting.protocol, `${setting.src} → ${setting.dst}`, ...ports].join(' · ');
  }

  function forwardingDecisions(hops) {
    if (!hops.length) return '—';
    const list = element('ul');
    for (const hop of hops) {
      const route = hop.route;
      const selection = route ? [route.network, route.next_hop && `via ${route.next_hop}`, hop.egress, route.source]
        .filter(Boolean).join(' ') : '';
      const result = hop.failure || (hop.delivered ? 'Delivered' : '');
      const row = element('li', [hop.device, selection, result].filter(Boolean).join(' · '), list);
      for (const filter of hop.filters) {
        const rule = filter.rule ? `rule ${filter.rule.sequence}` : filter.match.replaceAll('_', ' ');
        element('div', `${filter.interface} ${filter.direction} · ${filter.acl} ${rule} · ${filter.action}`, row);
      }
    }
    return list;
  }

  function renderConfigurationImpact(parent, impact) {
    const { target, current_setting: before, proposed_setting: after, probes } = impact;
    const outcome = result => result.ok ? 'Success' : result.reason?.code || 'Failed';
    const verdict = { changed: 'Changed', unchanged: 'Unchanged', inconclusive: 'Inconclusive' };
    table(parent, 'Modeled setting comparison', ['Setting', 'Before', 'After'],
      [[configurationTarget(target), configurationValue(target, before), configurationValue(target, after)]]);
    table(parent, 'Modeled probe comparison', ['Probe', 'Before', 'After', 'Forwarding comparison'], probes.map(probe => [
      probe.label, outcome(probe.current), outcome(probe.proposed),
      [verdict[probe.comparison], probe.capture_limited && 'Trace limit reached', probe.omitted_details && 'Partial details']
        .filter(Boolean).join(' · '),
    ]));
    const rows = probes.flatMap(probe => probe.decisions.map(decision => [
      probe.label, [decision.flow.protocol.toUpperCase(), decision.flow.address,
        decision.flow.destination_port && `port ${decision.flow.destination_port}`].filter(Boolean).join(' '),
      decision.direction === 'reply' ? 'Return' : 'Forward',
      forwardingDecisions(decision.current), forwardingDecisions(decision.proposed),
    ]));
    if (rows.length) {
      table(parent, 'Changed IPv4 decisions', ['Probe', 'Request destination', 'Direction', 'Before', 'After'], rows)
        .classList.add('inv-change-decisions');
    }
  }

  function renderIndependentAnalysis(parent, analysis) {
    const outcomes = { agreed: 'Agreed', disagreed: 'Disagreed', inconclusive: 'Inconclusive' };
    const phases = [['before', 'Before'], ['after', 'After']];
    element('p', `Batfish ${analysis.batfish} · Change ${analysis.binding.change_id} · Revision ${analysis.binding.change_revision}`, parent);
    table(parent, 'Independent forwarding checks', ['Snapshot', 'Probe', 'Result', 'Details'], phases.flatMap(([key, label]) =>
      analysis.snapshots[key].checks.map(check => [label, check.label, outcomes[check.status],
        check.reason?.replaceAll('_', ' ') || `${check.native_outcome} · ${check.address}`])));
    const routes = phases.flatMap(([key, label]) => analysis.snapshots[key].checks.flatMap(check => (check.routes || [])
      .map(route => [label, check.label, route.direction === 'reply' ? 'Return' : 'Forward',
        `${route.device} · ${route.prefix}`, route.packet_tracker, route.batfish.join(', ')])));
    if (routes.length) {
      table(parent, 'Independent next-hop checks', ['Snapshot', 'Probe', 'Direction', 'Route', 'Modeled', 'Batfish'], routes);
    }
    const inputs = element('details', undefined, parent);
    element('summary', 'Independent snapshot details', inputs);
    table(inputs, 'Forwarding input digests', ['Input', 'SHA-256'], [
      ...phases.map(([key, label]) => [label, analysis.binding.snapshot_sha256[key]]),
      ['Change inputs', analysis.binding.input_sha256],
      ['Batfish JAR', analysis.jar_sha256],
    ]);
    for (const [key, label] of phases) {
      const parser = analysis.snapshots[key].parser;
      const problems = parser.files.filter(file => file.Status !== 'PASSED');
      if (!problems.length && !parser.issues.length) continue;
      element('h5', `${label} snapshot parser diagnostics`, inputs);
      element('pre', JSON.stringify({ files: problems, issues: parser.issues }, null, 2), inputs)
        .classList.add('inv-parser-diagnostics');
    }
  }

  function renderConfigurationChanges(parent, records, { cite = false, analyze = false } = {}) {
    if (!records?.length) return;
    const group = element('details', undefined, parent);
    group.className = 'inv-configuration-changes';
    element('summary', cite ? 'Configuration changes to cite' : 'Configuration change evidence', group);
    for (const record of records) {
      if (cite) {
        const label = element('label', undefined, group);
        const checkbox = element('input', undefined, label);
        checkbox.type = 'checkbox';
        checkbox.name = 'change_citations';
        checkbox.value = record.id;
        element('span', `Cite ${record.id}`, label);
      }
      const row = element('details', undefined, group);
      row.dataset.changeId = record.id;
      const action = record.action === 'undone' ? 'Undone' : 'Applied';
      element('summary', `${record.id} · ${action} · ${configurationTarget(record.impact.target)} · ${record.time}s`, row);
      function show() {
        if (!row.open) return;
        row.removeEventListener('toggle', show);
        if (record.independent_analysis) {
          renderIndependentAnalysis(row, record.independent_analysis);
        } else if (analyze && model.analyzable_changes?.includes(record.id)) {
          button(row, `Run Batfish for ${record.id}`, async () => {
            if (!await change('analyze_configuration', { change_id: record.id })) return;
            const refreshed = parent.querySelector(`[data-change-id="${record.id}"]`);
            if (refreshed) {
              refreshed.parentElement.open = true;
              refreshed.open = true;
              refreshed.querySelector('summary')?.focus();
            }
          });
        } else if (record.analysis_input?.unavailable) {
          element('p', record.analysis_input.unavailable, row);
        }
        renderConfigurationImpact(row, record.impact);
        if (record.later_verification?.length) {
          const labels = new Map(record.impact.probes.map(probe => [probe.job, probe.label]));
          table(row, 'Later verification observations', ['Probe', 'Time', 'Observation'],
            record.later_verification.map(item => [labels.get(item.job), `${item.time}s`, `#${item.observation}`]));
        }
      }
      row.addEventListener('toggle', show);
    }
  }

  function preview(comparison, action, proposed, title) {
    perform(async () => {
      comparison.replaceChildren();
      const pending = element('div', undefined, comparison);
      const result = await request({ token: access.token, body: { action,
        run_id: access.run, revision: model.revision, change: proposed } });
      if (!pending.isConnected) return;
      comparison.replaceChildren();
      const outcome = row => row.ok ? 'Success' : row.reason?.code || 'Failed';
      table(comparison, title, ['Check', 'Expected', 'Current', 'Proposed'], result.preview.map(row =>
        [row.label, row.expected.replaceAll('_', ' '), outcome(row.current), outcome(row.proposed)]));
      if (['preview_static_route', 'preview_interface_state'].includes(action) &&
          !result.intents?.some(row => row.assertion.kind === 'path')) {
        const paths = result.preview.filter(row => row.current.paths || row.proposed.paths).flatMap(row =>
          [['Forward', 'forward'], ['Return', 'reply']].map(([label, direction]) =>
            [row.label, label, pathLabel(row.current.paths?.[direction]), pathLabel(row.proposed.paths?.[direction])]));
        if (paths.length) table(comparison, 'Predicted routed paths', ['Check', 'Direction', 'Current', 'Proposed'], paths);
      }
      if (result.intents?.length) {
        table(comparison, 'Predicted intent checks', ['Check', 'Requirement', 'Current', 'Proposed'], result.intents.map(
          ({ assertion, current, proposed: after }) => {
            const summary = result => `${result.met ? 'Passed' : 'Failed'} · ${intentEvidence({ assertion, evidence: result.evidence })}`;
            return [assertion.label, intentExpectation(assertion), summary(current), summary(after)];
          }));
      }
      if (result.impact) {
        const detail = element('details', undefined, comparison);
        element('summary', 'Configuration impact', detail);
        detail.addEventListener('toggle', function show() {
          if (!detail.open) return;
          detail.removeEventListener('toggle', show);
          renderConfigurationImpact(detail, result.impact);
        });
      }
      comparison.scrollIntoView({ block: 'nearest' });
    });
  }

  function viewPolicy(parent) {
    if (model.can_undo_acl_change && !model.completed) {
      button(parent, 'Undo latest ACL change', () => change('undo_acl_change'));
    }
    const editor = element('section');
    editor.hidden = true;
    for (const item of model.policy) {
      const block = element('details', undefined, parent);
      element('summary', `${item.device} · ${item.acl} · ${item.bindings.map(binding => `${binding.interface} ${binding.direction}`).join(', ')}`, block);
      const edit = rule => {
        editor.replaceChildren();
        editor.hidden = false;
        element('h4', `Edit ${item.device} / ${item.acl} / ${rule.sequence}`, editor);
        const form = element('form', undefined, editor);
        const action = select(form, 'Action', 'action', [['permit', 'Permit'], ['deny', 'Deny']]);
        action.value = rule.action;
        const protocol = select(form, 'Protocol', 'protocol', ['ip', 'icmp', 'tcp', 'udp'].map(value => [value, value.toUpperCase()]));
        protocol.value = rule.protocol;
        input(form, 'Source', 'source', rule.src);
        input(form, 'Destination', 'destination', rule.dst);
        input(form, 'Source port', 'source_port', portText(rule.source_port)).required = false;
        input(form, 'Destination port', 'destination_port', portText(rule.destination_port)).required = false;
        element('button', 'Preview policy change', form).value = 'preview';
        element('button', 'Apply policy change', form).value = 'apply';
        const comparison = element('div', undefined, editor);
        form.addEventListener('input', () => comparison.replaceChildren());
        form.addEventListener('submit', event => {
          event.preventDefault();
          const values = Object.fromEntries(new FormData(form));
          const proposed = { ...values, kind: 'acl_rule', device: item.device, acl: item.acl, sequence: rule.sequence,
            source_port: readPort(values.source_port), destination_port: readPort(values.destination_port) };
          if (event.submitter?.value === 'apply') {
            change('set_acl_rule', { change: proposed });
            return;
          }
          preview(comparison, 'preview_acl_rule', proposed, 'Predicted policy impact');
        });
        action.focus();
        editor.scrollIntoView({ block: 'nearest' });
      };
      table(block, 'Current ACL rules', ['Sequence', 'Action', 'Protocol', 'Source', 'Destination', 'Ports', 'Edit'], item.rules.map(rule =>
        [rule.sequence, rule.action, rule.protocol, rule.src, rule.dst, [portText(rule.source_port), portText(rule.destination_port)].filter(Boolean).join(' → '),
          model.completed ? '' : button(null, `Edit rule ${rule.sequence}`, () => edit(rule))]));
    }
    parent.append(editor);
  }

  function viewRouting(parent) {
    if (model.can_undo_route_change && !model.completed) {
      button(parent, 'Undo latest route change', () => change('undo_route_change'));
    }
    const editor = element('section');
    function edit(route) {
      editor.replaceChildren();
      element('h4', `Edit ${route.device} / ${route.network}`, editor);
      const form = element('form', undefined, editor);
      form.className = 'inv-actions';
      const hop = input(form, 'Next hop IPv4 address', 'next_hop', route.next_hop || '');
      hop.maxLength = 15;
      element('button', 'Preview route change', form).value = 'preview';
      element('button', 'Apply route change', form).value = 'apply';
      const comparison = element('div', undefined, editor);
      form.addEventListener('input', () => comparison.replaceChildren());
      form.addEventListener('submit', event => {
        event.preventDefault();
        const proposed = { kind: 'static_route', device: route.device, network: route.network, next_hop: hop.value.trim() };
        if (event.submitter?.value === 'apply') change('set_static_route', { change: proposed });
        else preview(comparison, 'preview_static_route', proposed, 'Predicted routing impact');
      });
      hop.focus();
      editor.scrollIntoView({ block: 'nearest' });
    }
    table(parent, 'Managed static routes', ['Router', 'Destination network', 'Next hop', 'Interface', 'Metric', 'Edit'],
      model.static_routes.map(route => [route.device, route.network, route.next_hop, route.interface, route.metric,
        model.completed ? '' : button(null, `Edit ${route.device} route ${route.network}`, () => edit(route))]));
    parent.append(editor);
  }

  function viewInterfaces(parent) {
    if (model.can_undo_interface_change && !model.completed) {
      button(parent, 'Undo latest interface change', () => change('undo_interface_change'));
    }
    const comparison = element('div');
    table(parent, 'Managed interfaces', ['Device', 'Interface', 'Peer', 'Administrative state', 'Line protocol', 'Controls'],
      model.interface_controls.map(row => {
        const controls = element('span');
        if (!model.completed) {
          controls.className = 'inv-actions';
          const proposed = { kind: 'interface_state', device: row.device, interface: row.interface, up: !row.admin_up };
          const verb = row.admin_up ? 'Disable' : 'Enable';
          const name = `${row.device} ${row.interface}`;
          button(controls, `Preview ${verb.toLowerCase()} ${name}`, () =>
            preview(comparison, 'preview_interface_state', proposed, 'Predicted interface impact'));
          button(controls, `${verb} ${name}`, () => change('set_interface_state', { change: proposed }));
        }
        return [row.device, row.interface, row.peer ? `${row.peer.device} ${row.peer.interface}` : '—',
          row.admin_up ? 'Up' : 'Down', row.operational_up ? 'Up' : 'Down', controls];
      }));
    parent.append(comparison);
  }

  function viewRuntime(parent) {
    if (model.service_controls?.length) {
      if (model.can_undo_service_change && !model.completed) {
        button(parent, 'Undo latest service change', () => change('undo_service_change'));
      }
      const comparison = element('div');
      table(parent, 'Managed services', ['Device', 'Service', 'State', 'Controls'], model.service_controls.map(item => {
        const protocol = item.service.toUpperCase();
        const state = item.listening ? 'Listening' : item.enabled ? 'Enabled · unavailable' : 'Stopped';
        const controls = element('span');
        if (!model.completed) {
          const proposed = { kind: 'service_state', device: item.device, service: item.service, enabled: !item.enabled };
          const verb = item.enabled ? 'Stop' : 'Start';
          button(controls, `Preview ${verb.toLowerCase()} ${protocol} on ${item.device}`, () =>
            preview(comparison, 'preview_service_state', proposed, 'Predicted service impact'));
          button(controls, `${verb} ${protocol} on ${item.device}`, () => change('set_service_state', { change: proposed }));
        }
        return [item.device, protocol, state, controls];
      }));
      parent.append(comparison);
    }

    const form = element('form', undefined, parent);
    form.className = 'inv-actions';
    const options = [['', 'Select a device'], ...Object.keys(model.devices).sort().map(name => [name, name])];
    const picker = select(form, 'Device', 'device', options);
    picker.value = runtimeDevice;
    element('button', 'Inspect device runtime', form);
    const feedback = element('p', undefined, parent);
    feedback.setAttribute('role', 'status');
    const panel = element('div', undefined, parent);
    panel.className = 'pt-runtime-panel';
    let reading = 0;
    async function load() {
      const device = picker.value;
      const sequence = ++reading;
      panel.replaceChildren();
      feedback.textContent = 'Reading device runtime…';
      try {
        const data = await request({ ...access, device });
        if (sequence !== reading || !panel.isConnected || picker.value !== device) return;
        window.PacketTrackerRuntimePanel.render(panel, data);
        feedback.textContent = `${device} · runtime at ${data.time.toFixed(3)} simulated seconds`;
      } catch (error) {
        if (sequence === reading && panel.isConnected && picker.value === device) feedback.textContent = error.message;
      }
    }
    picker.addEventListener('change', () => {
      feedback.textContent = '';
      panel.replaceChildren();
    });
    form.addEventListener('submit', event => {
      event.preventDefault();
      runtimeDevice = picker.value;
      load();
    });
    if (runtimeDevice) load();
  }

  function viewReport(parent) {
    if (model.verification) renderVerification(parent, model.verification);
    else if (model.recovery_intents?.length) {
      table(parent, 'Recovery requirements', ['Check', 'Requirement'],
        model.recovery_intents.map(assertion => [assertion.label, intentExpectation(assertion)]));
    }
    if (model.assessment) {
      renderAssessment(parent, model.assessment);
      button(parent, 'Download incident report', () => download(model.assessment, 'enterprise-incident-report.json'));
      if (model.report_storage?.error) element('p', model.report_storage.error, parent);
      if (model.report_storage?.retained && model.role === 'soc') {
        button(parent, 'Download report invitation', () =>
          download({ run_id: access.run, token: access.token }, 'investigation-report-invitation.json'));
      }
      return;
    }
    button(parent, 'Verify recovery and policy', () => { stopClock(); change('verify'); });
    if (model.role !== 'soc') {
      renderConfigurationChanges(parent, model.configuration_changes, { analyze: true });
      return;
    }
    const form = element('form', undefined, parent);
    form.className = 'inv-report-form';
    input(form, 'Affected device', 'device');
    const component = select(form, 'Affected component', 'component',
      [['interface', 'Interface'], ['service', 'Service'], ['route', 'Static route']]);
    const subject = element('div', undefined, form);
    function componentFields() {
      subject.replaceChildren();
      if (component.value === 'service') {
        input(subject, 'Affected service', 'service');
        const event = input(subject, 'Endpoint event ID', 'endpoint_event');
        event.inputMode = 'numeric';
        event.pattern = '[0-9]+';
      } else if (component.value === 'route') input(subject, 'Affected route prefix', 'route');
      else input(subject, 'Affected interface', 'interface');
    }
    component.addEventListener('change', componentFields);
    componentFields();
    const suggested = element('datalist', undefined, form);
    suggested.id = 'invObservedIds';
    for (const row of model.observations.slice().reverse()) {
      const option = element('option', observationName(row), suggested);
      option.value = row.id;
    }
    for (const [text, name] of [['Healthy baseline', 'baseline'], ['Failed operation', 'failure'], ['Independent healthy control', 'control']]) {
      const field = input(form, text, name);
      field.inputMode = 'numeric';
      field.pattern = '[0-9]+';
      field.setAttribute('list', suggested.id);
      field.placeholder = 'Observation ID';
    }
    const note = element('textarea', undefined, element('label', 'Investigation summary', form));
    note.name = 'summary';
    note.maxLength = 1600;
    note.required = true;
    renderConfigurationChanges(form, model.configuration_changes, { cite: true });
    if (model.dns_evidence?.length) {
      const citations = element('fieldset', undefined, form);
      element('legend', 'Cite isolated DNS evidence', citations);
      for (const record of model.dns_evidence) {
        const ident = record.binding.observation;
        const label = element('label', `Observation #${ident} · ${record.wire?.rcode || record.modeled.reason?.code}`, citations);
        const checkbox = element('input');
        checkbox.type = 'checkbox';
        checkbox.name = 'dns_citations';
        checkbox.value = ident;
        label.prepend(checkbox);
      }
    }
    const submit = element('button', 'Submit incident report', form);
    submit.disabled = !model.verification?.passed;
    form.addEventListener('submit', event => {
      event.preventDefault();
      const data = new FormData(form);
      const values = Object.fromEntries(data);
      delete values.component;
      if (data.has('change_citations')) values.change_citations = data.getAll('change_citations');
      if (data.has('dns_citations')) values.dns_citations = data.getAll('dns_citations').map(Number);
      for (const key of ['baseline', 'failure', 'control']) values[key] = Number(values[key]);
      if (values.endpoint_event !== undefined) values.endpoint_event = Number(values.endpoint_event);
      change('submit', values);
    });
  }

  function renderVerification(parent, verification) {
    element('p', verification.passed ? 'Recovery and policy checks passed.' : 'Some recovery or policy checks failed.', parent);
    table(parent, 'Recovery samples', ['Time', 'Check', 'Expected result', 'Observation', 'Result'],
      verification.samples.flatMap(sample => sample.checks.map(check =>
        [`${sample.time}s`, check.label, check.expected.replaceAll('_', ' '), `#${check.observation.id}`, check.met ? 'Passed' : 'Failed'])));
    renderIntentResults(parent, 'Network intent checks', verification.samples);
  }

  function renderIntentResults(parent, title, samples) {
    const rows = samples.flatMap(sample => (sample.intents || []).map(check => [
      `${sample.time}s`, check.assertion.label, intentExpectation(check.assertion), intentEvidence(check),
      check.evidence.observation ? `#${check.evidence.observation}`
        : check.assertion.kind === 'interface' ? 'Interface state' : 'Endpoint state',
      check.met ? 'Passed' : 'Failed',
    ]));
    if (rows.length) {
      const results = table(parent, title, ['Time', 'Check', 'Requirement', 'Observed', 'Evidence', 'Result'], rows);
      results.classList.add('inv-intent-results');
    }
  }

  function renderAssessment(parent, report) {
    element('h3', `Assessment · ${report.score}/${report.maximum}`, parent);
    if (report.hints_used?.length) {
      element('p', `Evidence score ${report.base_score}/${report.maximum} · ${report.hint_penalty} points for hints`, parent);
    }
    table(parent, 'Assessment criteria', ['Criterion', 'Points', 'Result'], report.criteria.map(row =>
      [row.title, row.points, row.met ? 'Met' : 'Unmet']));
    table(parent, 'Cited operations', ['Role', 'Observation', 'Time', 'Path', 'Result'],
      Object.entries(report.evidence).map(([kind, row]) => [kind, `#${row.id}`, `${row.time}s`,
        `${row.source} → ${row.target}`, row.reason?.code || row.outcome || (row.ok ? 'Success' : 'Failed')]));
    renderAttachment(parent, report.evidence.failure?.reason?.attachment);
    renderConfigurationChanges(parent, report.configuration_changes);
    for (const item of report.dns_evidence || []) renderDnsEvidence(parent, item);
    element('p', report.summary, parent);
    if (report.endpoint_evidence) {
      const { device, event } = report.endpoint_evidence;
      element('p', `Endpoint evidence ${device} #${event.id} · ${event.kind.replaceAll('_', ' ')}`, parent);
    }
  }

  function render(clockOnly = false) {
    byId('invSetup').hidden = Boolean(model);
    byId('invWorkspace').hidden = !model;
    if (!model) return;
    byId('invClock').textContent = `${names[model.role]} workstation · ${model.workstation} · ${model.time}s simulated`;
    if (clockOnly && !['dashboard', 'guidance'].includes(currentView)) return;
    byId('investigationTitle').textContent = model.title;
    byId('invBrief').textContent = model.brief;
    byId('invAdvance').disabled = model.completed;
    byId('invPlay').disabled = model.completed;
    const stations = byId('invWorkstations');
    stations.replaceChildren();
    byId('invLeave').hidden = owner?.run === access.run;
    if (owner?.run === access.run) {
      for (const role of ['soc', 'networking']) {
        button(stations, `${names[role]} workstation`, () => { stopClock(); perform(() => openWorkstation(owner.run, owner.tokens[role])); }, model.role === role);
        button(stations, `Download ${names[role]} invitation`, () => download({ run_id: owner.run, token: owner.tokens[role] }, `${role}-invitation.json`));
      }
      if (model.progress_saved) {
        button(stations, 'Download resume file', () => download({
          format: resumeFileFormat, version: 1, run_id: owner.run, tokens: owner.tokens,
        }, 'investigation-invitations.json'));
        button(stations, 'Leave saved investigation', leaveInvestigation);
      } else if (!model.completed) {
        button(stations, 'Save progress locally', () => {
          stopClock();
          perform(async () => {
            status('Saving investigation progress…');
            await ownerAction('save_progress');
            model = await request({ ...access });
            render();
            status('Progress saved locally. Download the resume file to return after a restart.');
          }, { showProgress: false });
        });
      }
      button(stations, 'Close investigation', () => {
        stopClock();
        if (model.progress_saved && !confirm('Close this investigation and discard its saved progress?')) return;
        perform(async () => {
          await ownerAction('close');
          leaveInvestigation();
        });
      });
    }
    const tabs = byId('invTabs');
    tabs.replaceChildren();
    const views = { dashboard: ['Dashboard', viewDashboard], traffic: ['Traffic', viewTraffic], runtime: ['Device runtime', viewRuntime],
      ...(model.difficulty || model.objectives?.length || model.hints?.length ? { guidance: ['Objectives and hints', viewGuidance] } : {}),
      ...(model.role === 'soc' ? { logs: ['Service logs', viewLogs] } : {}),
      ...(model.policy?.length ? { policy: ['Network policy', viewPolicy] } : {}),
      ...(model.static_routes?.length ? { routing: ['Static routes', viewRouting] } : {}),
      ...(model.interface_controls?.length ? { interfaces: ['Interfaces', viewInterfaces] } : {}),
      report: ['Incident report', viewReport] };
    for (const [key, [title]] of Object.entries(views)) {
      button(tabs, title, () => {
        if (['policy', 'report', 'runtime', 'routing', 'interfaces'].includes(key)) stopClock();
        currentView = key;
        render();
        tabs.querySelector('[aria-pressed=true]')?.focus();
      }, currentView === key);
    }
    const content = byId('invView');
    content.replaceChildren();
    views[currentView][1](content);
  }

  async function packageFile() {
    const file = byId('invPackage').files[0];
    if (!file || file.size > 2_000_000) throw new Error('Select a challenge JSON file smaller than 2 MB.');
    return JSON.parse(await file.text());
  }

  function numberField(parent, label, name, value, maximum) {
    const field = input(parent, label, name, value);
    field.type = 'number';
    field.min = '0';
    field.max = maximum;
    return field;
  }

  function invalidateValidation() {
    packageRevision += 1;
    const output = byId('invValidation');
    if (output.hasChildNodes()) status('Challenge changed. Validate the current package.');
    output.replaceChildren();
  }

  function draftList(parent, title, label, entries, limit, create, describe, editor) {
    const group = element('details', undefined, parent);
    group.className = 'inv-draft-list';
    element('summary', title, group);
    const listing = element('div', undefined, group);
    const rows = new Map();
    const add = button(group, `Add ${label}`, () => { addRow(create(), true); invalidateValidation(); });
    function addRow(item, open) {
      const row = element('details', undefined, listing);
      const heading = element('summary', describe(item), row);
      let read = () => item;
      function mount() {
        const fields = element('div', undefined, row);
        fields.className = 'inv-draft-fields';
        read = editor(fields, item);
        button(row, `Remove ${label}`, () => {
          rows.delete(row);
          row.remove();
          add.disabled = false;
          add.focus();
          invalidateValidation();
        });
        const updateHeading = () => { heading.textContent = describe(read()); };
        row.addEventListener('input', updateHeading);
        row.addEventListener('change', updateHeading);
      }
      rows.set(row, () => read());
      row.addEventListener('toggle', () => { if (row.open && row.children.length === 1) mount(); });
      row.open = open;
      add.disabled = rows.size >= limit;
      if (open) {
        mount();
        row.querySelector('input, select')?.focus();
      }
    }
    for (const item of entries) addRow(item, false);
    return () => Array.from(rows.values(), read => read());
  }

  function draftFields(parent, values, required, optional, specs) {
    const readers = [...required, ...optional].map(key => {
      const spec = specs[key];
      const original = values[key];
      const display = (spec.format ? spec.format(original) : original) ?? '';
      const field = spec.choices
        ? select(parent, spec.label, key, [['', spec.placeholder ?? 'Choose an option'],
          ...spec.choices.map(value => Array.isArray(value) ? value : [value, value])])
        : input(parent, spec.label, key, display);
      if (spec.choices) field.value = String(display);
      if (spec.integer) {
        field.type = 'number';
        [field.min, field.max] = spec.integer;
      }
      if (spec.password) field.type = 'password';
      field.required = required.includes(key);
      return () => [key, field.value === '' && !field.required ? undefined
        : spec.parse ? spec.parse(field.value) : spec.integer ? field.valueAsNumber : field.value];
    });
    return () => Object.fromEntries(readers.map(read => read()).filter(([, value]) => value !== undefined));
  }

  function workloadEditor(form, challenge, schema) {
    const rules = schema.authoring;
    const devices = challenge.network.devices;
    const deviceNames = Object.keys(devices).sort();
    const endpoints = deviceNames.filter(name => Object.values(devices[name].interfaces || {}).some(port => port.ip));
    const labels = {
      login: 'Authentication', session: 'Management session', http: 'HTTP request', dns: 'DNS lookup',
      snmp: 'SNMP health', transport: 'Transport path',
      acl_rule: 'ACL rule', interface_state: 'Interface state', service_state: 'Service state', static_route: 'Static route',
    };
    const picks = kinds => Object.keys(kinds).map(kind => [kind, labels[kind]]);
    const yesNo = [['true', 'Yes'], ['false', 'No']];
    const boolean = (label, choices = yesNo) => ({ label, choices, parse: value => value === 'true' });
    const portToken = value => /^\d+$/.test(value) ? Number(value) : value;
    const portField = label => ({ label,
      format: value => value && typeof value === 'object'
        ? [value.op, value.first, value.last].filter(part => part != null).join(' ') : value,
      parse: value => {
        const parts = value.trim().split(/\s+/);
        const [op, first, last] = parts;
        if (parts.length === 1) return portToken(op);
        if (parts.length !== (op === 'range' ? 3 : 2)) return value;
        return { op, first: portToken(first), ...(last === undefined ? {} : { last: portToken(last) }) };
      },
    });
    const specs = {
      id: { label: 'Probe ID' }, label: { label: 'Probe name' },
      source: { label: 'Source device', choices: endpoints }, target: { label: 'Target device', choices: endpoints },
      offset: { label: 'First run (seconds)', integer: [0, rules.max_time] },
      interval: { label: 'Repeat interval (seconds)', integer: [10, 3600] },
      alert_after: { label: 'Alert after failed checks', integer: [1, 5] },
      manual: boolean('Allow workstation to run this probe'),
      username: { label: 'Modeled account' }, password: { label: 'Modeled password', password: true },
      protocol: { label: 'Session protocol', choices: ['ssh', 'telnet'], placeholder: 'SSH (default)' },
      timeout: { label: 'Idle timeout (seconds)', integer: [5, 3600] },
      hostname: { label: 'Hostname' }, path: { label: 'HTTP path' },
      community: { label: 'Modeled SNMP community', password: true },
      service: { label: 'Service', choices: rules.services },
    };
    const startAt = numberField(form, 'Opening time (seconds)', 'start_at', challenge.start_at, rules.max_start);
    const jobs = draftList(form, 'Workload probes', 'probe', challenge.jobs, rules.max_jobs,
      () => ({ kind: 'transport', offset: 0 }), item => item.label || item.id || 'New probe', (parent, item) => {
        const kind = select(parent, 'Probe type', 'kind', picks(rules.job_fields));
        kind.value = item.kind;
        const base = draftFields(parent, item, ['id', 'label', 'source', 'target', 'offset'], ['interval', 'alert_after', 'manual'], specs);
        const dynamic = element('div', undefined, parent);
        let readExtra;
        function refresh(values) {
          dynamic.replaceChildren();
          const { required = [], optional = [] } = rules.job_fields[kind.value] || {};
          readExtra = draftFields(dynamic, values, required, optional, specs);
        }
        kind.addEventListener('change', () => refresh({}));
        refresh(item);
        return () => ({ kind: kind.value, ...base(), ...readExtra() });
      });
    const changes = (title, label, entries, timed) => draftList(form, title, label, entries, rules.max_changes,
      () => ({ change: { kind: 'interface_state' }, offset: 30 }),
      ({ change, offset }) => [
        ...(timed ? [offset === null || Number.isNaN(offset) ? 'Scheduled' : `${offset}s`] : []),
        labels[change.kind], change.device, change.interface || change.service || change.network || change.acl,
      ].filter(Boolean).join(' · '),
      (parent, item) => {
        const kind = select(parent, 'Change type', 'kind', picks(schema.change_kinds));
        kind.value = item.change.kind;
        const device = select(parent, 'Changed device', 'device', [['', 'Choose a device'], ...deviceNames.map(name => [name, name])]);
        device.value = item.change.device || '';
        const offset = timed ? numberField(parent, 'Scheduled at (seconds)', 'offset', item.offset, rules.max_time) : null;
        if (offset) offset.min = '1';
        const dynamic = element('div', undefined, parent);
        let read;
        function refresh(values) {
          dynamic.replaceChildren();
          const target = devices[device.value] || {};
          const { required = [], optional = [] } = schema.change_kinds[kind.value] || {};
          read = draftFields(dynamic, values, required, optional, {
            ...specs,
            interface: { label: 'Interface', choices: Object.keys(target.interfaces || {}).sort() },
            up: boolean('Administrative state', [['true', 'Up'], ['false', 'Down']]),
            enabled: boolean('Service state', [['true', 'Enabled'], ['false', 'Stopped']]),
            acl: { label: 'ACL', choices: Object.keys(target.acls || {}).sort() },
            action: { label: 'Rule action', choices: ['permit', 'deny'] },
            protocol: { label: 'Protocol', choices: ['ip', 'icmp', 'tcp', 'udp'] },
            source: { label: 'Source network or host' }, destination: { label: 'Destination network or host' },
            sequence: { label: 'Rule sequence', integer: [1, 65535] },
            source_port: portField('Source port'), destination_port: portField('Destination port'),
            network: { label: 'Static route prefix' }, next_hop: { label: 'IPv4 next hop' },
          });
        }
        kind.addEventListener('change', () => refresh({}));
        device.addEventListener('change', () => refresh(read()));
        refresh(item.change);
        return () => ({ ...(timed ? { offset: offset.valueAsNumber } : {}),
          change: { kind: kind.value, device: device.value, ...read() } });
      });
    const scheduled = changes('Scheduled changes', 'scheduled change', challenge.changes, true);
    const repair = changes('Reference repairs', 'reference repair',
      (challenge.reference_repair || []).map(change => ({ change })), false);
    const scope = (key, title, label, field, choices) => draftList(form, title, label, challenge[key] || [],
      rules.max_editable, () => ({}), item => `${item.device || 'Device'} · ${item[field] || label}`, (parent, item) => {
        const device = select(parent, 'Managed device', 'device',
          [['', 'Choose a device'], ...deviceNames.map(name => [name, name])]);
        device.value = item.device || '';
        const inputs = element('div', undefined, parent);
        let read;
        function refresh(value) {
          inputs.replaceChildren();
          read = draftFields(inputs, { [field]: value }, [field], [], {
            [field]: { label: `Managed ${label}`, choices: choices(devices[device.value] || {}) },
          });
        }
        device.addEventListener('change', () => refresh());
        refresh(item[field]);
        return () => ({ device: device.value, ...read() });
      });
    const interfaces = scope('editable_interfaces', 'Editable interfaces', 'interface', 'interface',
      device => Object.keys(device.interfaces || {}).sort());
    const services = scope('editable_services', 'Editable services', 'service', 'service',
      device => Object.keys(device.config?.services || {}).filter(name => rules.services.includes(name)));
    const routes = scope('editable_routes', 'Editable routes', 'route', 'network',
      device => (device.routes || []).filter(route => route.source === 'static').map(route => route.network));
    const acls = scope('editable_acls', 'Editable ACLs', 'ACL', 'name', device => Object.keys(device.acls || {}).sort());
    const stations = element('details', undefined, form);
    element('summary', 'Workstation roles', stations);
    const pcNames = deviceNames.filter(name => devices[name].kind === 'pc');
    const workstations = draftFields(stations, challenge.workstations, ['soc', 'networking'], [], {
      soc: { label: 'SOC workstation device', choices: pcNames },
      networking: { label: 'Networking workstation device', choices: pcNames },
    });
    const grading = element('details', undefined, form);
    element('summary', 'Assessment evidence', grading);
    const affected = input(grading, 'Affected probe ID', 'affected', challenge.rubric.affected);
    const control = input(grading, 'Independent control probe ID', 'control', challenge.rubric.control);
    const probeIds = element('datalist', undefined, grading);
    probeIds.id = 'invDraftProbeIds';
    affected.setAttribute('list', probeIds.id);
    control.setAttribute('list', probeIds.id);
    const populateIds = () => {
      probeIds.replaceChildren();
      for (const job of jobs()) {
        if (job.id) element('option', job.label || job.id, probeIds).value = job.id;
      }
    };
    grading.addEventListener('toggle', () => { if (grading.open) populateIds(); });
    grading.addEventListener('focusin', populateIds);
    form.addEventListener('input', () => { if (grading.open) populateIds(); });
    const finding = select(grading, 'Finding type', 'component',
      [['interface', 'Interface'], ['service', 'Service'], ['route', 'Static route']]);
    finding.value = ['interface', 'service', 'route'].find(key => key in challenge.rubric) || 'interface';
    const findingDevice = select(grading, 'Expected device', 'device', deviceNames.map(name => [name, name]));
    findingDevice.value = challenge.rubric.device;
    const component = element('div', undefined, grading);
    let readComponent;
    function renderComponent(value) {
      component.replaceChildren();
      readComponent = draftFields(component, { [finding.value]: value }, [finding.value], [], {
        interface: { label: 'Expected interface', choices: Object.keys(devices[findingDevice.value]?.interfaces || {}).sort() },
        service: { label: 'Expected service', choices: rules.services },
        route: { label: 'Expected static prefix' },
      });
    }
    finding.addEventListener('change', () => renderComponent());
    findingDevice.addEventListener('change', () => renderComponent());
    renderComponent(challenge.rubric[finding.value]);
    const criteria = draftList(grading, 'Recovery checks', 'recovery check',
      Object.entries(challenge.rubric.recovery_checks).map(([job, expected]) => ({ job, expected })),
      rules.max_recovery_checks, () => ({ expected: 'success' }), item => `${item.job || 'Probe'} · ${item.expected}`,
      (parent, item) => {
        const job = input(parent, 'Recovery probe ID', 'job', item.job);
        job.setAttribute('list', probeIds.id);
        const expected = select(parent, 'Expected outcome', 'expected', [['success', 'Success'], ['policy_denied', 'Policy denied']]);
        expected.value = item.expected;
        return () => ({ job: job.value, expected: expected.value });
      });
    const rubric = () => {
      const checks = criteria();
      if (new Set(checks.map(item => item.job)).size !== checks.length) {
        throw new Error('Choose one recovery outcome for each probe.');
      }
      return { affected: affected.value, control: control.value, device: findingDevice.value, ...readComponent(),
        recovery_checks: Object.fromEntries(checks.map(item => [item.job, item.expected])) };
    };
    return { jobs, read: () => ({ jobs: jobs(), changes: scheduled(), start_at: startAt.valueAsNumber,
      reference_repair: repair().map(item => item.change), editable_interfaces: interfaces(),
      editable_acls: acls(), editable_services: services(), editable_routes: routes(), workstations: workstations(), rubric: rubric() }) };
  }

  function intentWaypoints(parent, title, names, selected, limit, ordered) {
    const group = element('fieldset', undefined, parent);
    element('legend', title, group);
    const list = element(ordered ? 'ol' : 'ul', undefined, group);
    const add = button(group, ordered ? 'Add required waypoint' : 'Add excluded waypoint', () => {
      row('').focus();
      refresh();
      invalidateValidation();
    });
    function refresh() {
      add.disabled = list.children.length >= limit;
      if (!ordered) return;
      for (const item of list.children) {
        item.querySelector('[data-move="earlier"]').disabled = !item.previousElementSibling;
        item.querySelector('[data-move="later"]').disabled = !item.nextElementSibling;
      }
    }
    function row(value) {
      const item = element('li', undefined, list);
      const pick = select(item, 'Waypoint device', 'waypoint', [['', 'Choose a device'], ...names.map(name => [name, name])]);
      pick.value = value;
      const controls = element('div', undefined, item);
      if (ordered) {
        const earlier = button(controls, 'Move earlier', () => move(item.previousElementSibling, item));
        const later = button(controls, 'Move later', () => move(item, item.nextElementSibling));
        earlier.dataset.move = 'earlier';
        later.dataset.move = 'later';
        function move(first, second) {
          list.insertBefore(second, first);
          refresh();
          pick.focus();
          invalidateValidation();
        }
      }
      button(controls, 'Remove waypoint', () => {
        const next = (item.nextElementSibling || item.previousElementSibling)?.querySelector('select');
        item.remove();
        refresh();
        (next || add).focus();
        invalidateValidation();
      });
      return pick;
    }
    for (const value of selected) row(value);
    refresh();
    return () => [...list.querySelectorAll('select')].map(pick => pick.value);
  }

  function recoveryIntentEditor(form, challenge, schema, getJobs) {
    const devices = challenge.network.devices;
    const names = Object.keys(devices).sort();
    const types = { path: 'Routed path', listener: 'Service listener', interface: 'Interface state' };
    const kindChoices = Object.keys(schema.kinds).map(kind => [kind, types[kind]]);
    const stateChoices = [['true', 'Up'], ['false', 'Down']];
    const asBoolean = value => value === 'true';
    const updateProbe = (field, value = field.value, jobs = getJobs()) => {
      const choices = new Map(jobs.filter(job => job.kind === schema.path.job_kind && job.id)
        .map(job => [job.id, job.label && job.label !== job.id ? `${job.label} · ${job.id}` : job.id]));
      const missing = value && !choices.has(value);
      field.replaceChildren(new Option('Choose a transport probe', ''), ...Array.from(choices, ([id, label]) => new Option(label, id)));
      if (missing) field.add(new Option(`${value} · unavailable`, value));
      field.value = value;
      field.setCustomValidity(missing ? 'Choose a transport probe from the current draft.' : '');
    };
    const refresh = () => {
      const fields = form.querySelectorAll('[data-intent-probe]');
      if (!fields.length) return;
      const jobs = getJobs();
      for (const field of fields) updateProbe(field, field.value, jobs);
    };
    const read = draftList(form, 'Recovery assertions', 'assertion', challenge.rubric.intents || [], schema.maximum,
      () => ({ kind: 'path', direction: schema.path.directions[0] }),
      assertion => assertion.label || assertion.id || types[assertion.kind] || 'New assertion', (parent, item) => {
        const id = input(parent, 'Assertion ID', 'id', item.id);
        id.maxLength = schema.max_id_length;
        const label = input(parent, 'Assertion name', 'label', item.label);
        label.maxLength = schema.max_label_length;
        const type = select(parent, 'Assertion type', 'kind', kindChoices);
        type.value = item.kind;
        const fields = element('div', undefined, parent);
        let readFields;
        function render(values) {
          fields.replaceChildren();
          if (type.value === 'path') {
            const probe = select(fields, 'Transport probe', 'job', []);
            probe.dataset.intentProbe = '';
            updateProbe(probe, values.job || '');
            probe.addEventListener('focus', () => updateProbe(probe));
            probe.addEventListener('change', () => probe.setCustomValidity(''));
            const direction = select(fields, 'Path direction', 'direction', schema.path.directions.map(value =>
              [value, value === 'reply' ? 'Return' : 'Forward']));
            direction.value = values.direction || schema.path.directions[0];
            const waypoints = element('div', undefined, fields);
            waypoints.className = 'inv-intent-waypoints';
            const limit = schema.path.maximum_waypoints_per_list;
            const through = intentWaypoints(waypoints, 'Ordered waypoints', names, values.through || [], limit, true);
            const avoids = intentWaypoints(waypoints, 'Excluded waypoints', names, values.avoids || [], limit, false);
            readFields = () => {
              const path = { job: probe.value, direction: direction.value };
              for (const [key, picks] of [['through', through()], ['avoids', avoids()]]) {
                if (picks.length || Object.hasOwn(values, key)) path[key] = picks;
              }
              return path;
            };
            return;
          }
          const device = select(fields, 'Assertion device', 'device', [['', 'Choose a device'], ...names.map(name => [name, name])]);
          device.value = values.device || '';
          const settings = element('div', undefined, fields);
          settings.className = 'inv-intent-fields';
          let readSettings;
          function selectSettings(settingsValues) {
            settings.replaceChildren();
            const { required, optional } = schema.kinds[type.value];
            readSettings = draftFields(settings, settingsValues, required.filter(key => key !== 'device'), optional, {
              service: { label: 'Modeled service', choices: schema.listener.services },
              listening: { label: 'Listening state', choices: [['true', 'Listening'], ['false', 'Stopped']], parse: asBoolean },
              interface: { label: 'Assertion interface', choices: Object.keys(devices[device.value]?.interfaces || {}).sort() },
              admin_up: { label: 'Administrative state', choices: stateChoices, placeholder: 'Any state', parse: asBoolean },
              operational_up: { label: 'Line protocol', choices: stateChoices, placeholder: 'Any state', parse: asBoolean },
            });
          }
          if (type.value === 'interface') {
            device.addEventListener('change', () => {
              selectSettings({ ...readSettings(), interface: '' });
            });
          }
          selectSettings(values);
          readFields = () => ({ device: device.value, ...readSettings() });
        }
        type.addEventListener('change', () => render({}));
        render(item);
        return () => ({ id: id.value, label: label.value, kind: type.value, ...readFields() });
      });
    return { read, refresh };
  }

  async function editPackage(challenge) {
    const schema = await request({ schema: true });
    if (challenge?.format !== schema.format || challenge.version !== schema.version || !challenge.rubric?.recovery_checks ||
        !challenge.network?.devices || !Array.isArray(challenge.jobs) || !Array.isArray(challenge.changes) || !challenge.workstations) {
      throw new Error('Select an investigation challenge with a rubric.');
    }
    const intents = challenge.rubric.intents || [];
    if (!Array.isArray(intents) || intents.some(intent => !Object.hasOwn(schema.intents.kinds, intent?.kind) ||
        ['through', 'avoids'].some(key => Object.hasOwn(intent, key) && !Array.isArray(intent[key])))) {
      throw new Error('Select a challenge with supported recovery assertion types and waypoint lists.');
    }
    const rules = schema.authoring;
    const editor = byId('invEditor');
    editor.replaceChildren();
    const form = element('form', undefined, editor);
    form.addEventListener('submit', event => event.preventDefault());
    form.addEventListener('input', invalidateValidation);
    form.className = 'inv-authoring';
    const title = input(form, 'Challenge title', 'title', challenge.title);
    title.maxLength = 100;
    const briefing = element('textarea', undefined, element('label', 'Participant brief', form));
    briefing.value = challenge.brief;
    briefing.required = true;
    briefing.maxLength = 2400;
    const difficulty = select(form, 'Difficulty', 'difficulty',
      [['', 'Choose difficulty'], ...rules.difficulties.map(value => [value, value])]);
    difficulty.required = false;
    difficulty.value = challenge.difficulty || '';
    const objectives = element('textarea', undefined, element('label', 'Objectives (one per line)', form));
    objectives.value = (challenge.objectives || []).join('\n');
    objectives.rows = 3;
    const workload = workloadEditor(form, challenge, schema);

    const scoring = element('details', undefined, form);
    element('summary', 'Scoring weights', scoring);
    const weights = Object.fromEntries(rules.criteria.map(criterion => [
      criterion.id, numberField(scoring, `${criterion.id} points`, criterion.id,
        challenge.rubric.weights?.[criterion.id] ?? criterion.default, rules.max_weight),
    ]));
    const assertions = recoveryIntentEditor(form, challenge, schema.intents, workload.jobs);

    const hints = element('details', undefined, form);
    element('summary', 'Timed workstation hints', hints);
    const hintRows = element('div', undefined, hints);
    const add = button(hints, 'Add hint', () => { addHint({}); invalidateValidation(); });
    function addHint(hint) {
      const row = element('fieldset', undefined, hintRows);
      element('legend', 'Hint', row);
      input(row, 'Hint ID', 'id', hint.id).maxLength = 32;
      input(row, 'Hint title', 'title', hint.title).maxLength = 100;
      const hintText = element('textarea', undefined, element('label', 'Hint text', row));
      hintText.value = hint.text || '';
      hintText.name = 'text';
      hintText.rows = 2;
      hintText.maxLength = 600;
      hintText.required = true;
      const role = select(row, 'Hint workstation', 'role', Object.entries(names));
      role.value = hint.role || 'soc';
      numberField(row, 'Unlock after (seconds)', 'after', hint.after ?? 0, rules.max_time - challenge.start_at);
      numberField(row, 'Hint point cost', 'cost', hint.cost ?? 0, rules.max_hint_cost);
      button(row, 'Remove hint', () => { row.remove(); add.disabled = false; invalidateValidation(); });
      add.disabled = hintRows.children.length >= rules.max_hints;
    }
    for (const hint of challenge.hints || []) addHint(hint);
    editor.hidden = false;
    invalidateValidation();
    readDraft = () => {
      assertions.refresh();
      const invalid = form.querySelector('input:invalid, select:invalid, textarea:invalid');
      if (invalid) {
        for (let group = invalid.closest('details'); group; group = group.parentElement.closest('details')) group.open = true;
        invalid.reportValidity();
        throw new Error('Complete the highlighted challenge field.');
      }
      const scenario = workload.read();
      const draft = {
        ...challenge, ...scenario, title: title.value, brief: briefing.value,
        objectives: objectives.value.split('\n').map(text => text.trim()).filter(Boolean),
        rubric: { ...scenario.rubric, intents: assertions.read(),
          weights: Object.fromEntries(Object.entries(weights).map(([key, field]) => [key, field.valueAsNumber])) },
        hints: Array.from(hintRows.children, row => {
          const values = Object.fromEntries(Array.from(row.querySelectorAll('[name]'), field => [field.name, field.value]));
          return { ...values, after: Number(values.after), cost: Number(values.cost) };
        }),
      };
      if (difficulty.value) draft.difficulty = difficulty.value;
      else delete draft.difficulty;
      return draft;
    };
    title.focus();
  }

  const selectedPackage = () => readDraft ? readDraft() : packageFile();

  byId('invStart').addEventListener('click', () => perform(() => start()));
  byId('invStartSession').addEventListener('click', () => perform(() => start({ profile: 'session' })));
  byId('invStartRouting').addEventListener('click', () => perform(() => start({ profile: 'routing' })));
  byId('invStartInterface').addEventListener('click', () => perform(() => start({ profile: 'interface' })));
  byId('invStartDns').addEventListener('click', () => perform(() => start({ profile: 'dns' })));
  byId('invJoin').addEventListener('submit', event => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    perform(() => openWorkstation(values.get('run').trim(), values.get('token').trim()));
  });
  byId('invResume').addEventListener('submit', event => {
    event.preventDefault();
    const form = event.currentTarget;
    perform(async () => {
      await resumeInvestigation(form.elements.invitation.files[0]);
      form.reset();
    });
  });
  byId('invRetained').addEventListener('submit', event => {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    form.elements.token.value = '';
    const content = byId('invRetainedContent');
    content.replaceChildren();
    perform(async () => {
      const data = await request({ run: values.get('run').trim(), token: values.get('token').trim(), retained: true });
      const archive = data.archive;
      element('h3', archive.title, content);
      element('p', `Completed ${new Date(archive.completed_at).toLocaleString()}`, content);
      renderAssessment(content, archive.report);
      renderVerification(content, archive.report.verification);
      button(content, 'Download retained report', () =>
        download({ archive, sha256: data.sha256 }, 'retained-incident-report.json'));
    });
  });
  byId('invValidate').addEventListener('click', async () => {
    const results = byId('invValidation');
    results.replaceChildren();
    const revision = packageRevision;
    let result;
    if (await perform(async () => { result = await request({ body: { action: 'validate', challenge: await selectedPackage() } }); })) {
      if (revision !== packageRevision) {
        status('Challenge changed. Validate the current package.');
        return;
      }
      status(`Package valid · ${result.devices} devices · initial alert ${result.initial_alert_observed ? 'observed' : 'missing'} · ` +
        `diagnostic contrast ${result.diagnostic_contrast_observed ? 'observed' : 'missing'} · ` +
        `reference repair ${result.reference_repair_passed === null ? 'not supplied' : result.reference_repair_passed ? 'passed' : 'failed'}`);
      const attempt = result.reference_attempt;
      if (attempt?.assessment) {
        const { score, maximum } = attempt.assessment;
        element('p', `Reference submission ${attempt.status} · ${score}/${maximum}`, results);
      } else if (attempt) element('p', `Reference submission ${attempt.status}. ${attempt.reason}`, results);
      renderIntentResults(results, 'Reference repair intent checks', result.reference_intent_checks || []);
    }
  });
  byId('invStartCustom').addEventListener('click', () => perform(async () => start({ challenge: await selectedPackage() })));
  byId('invPackage').addEventListener('change', () => {
    readDraft = null;
    byId('invEditor').hidden = true;
    invalidateValidation();
  });
  byId('invEditFile').addEventListener('click', () => perform(async () => editPackage(await packageFile())));
  byId('invExport').addEventListener('click', () => perform(async () => {
    const result = await request({ body: { action: 'export', challenge: await selectedPackage() } });
    downloadFile(JSON.stringify(result.challenge), 'enterprise-investigation.challenge.json', 'application/json');
  }));
  async function examplePackage() {
    const profile = byId('invExampleProfile').value;
    return request({ body: { action: 'example', profile } });
  }
  byId('invEditExample').addEventListener('click', () => perform(async () => editPackage((await examplePackage()).challenge)));
  byId('invExample').addEventListener('click', () => perform(async () => {
    const profile = byId('invExampleProfile').value;
    download((await examplePackage()).challenge, `enterprise-${profile}.challenge.json`);
  }));
  byId('invRefresh').addEventListener('click', () => perform(async () => { model = await request({ ...access }); render(); }));
  byId('invAdvance').addEventListener('click', () => { stopClock(); change('advance', { seconds: 15 }); });
  byId('invPlay').addEventListener('click', () => { if (playing) stopClock(); else startClock(); });
  byId('invLeave').addEventListener('click', () => {
    stopClock();
    access = null;
    model = null;
    render();
  });
  dialog.addEventListener('close', stopClock);
  openButton.addEventListener('click', () => {
    if (!dialog.open) dialog.showModal();
    if (access) perform(async () => { model = await request({ ...access }); render(); });
  });
})();
