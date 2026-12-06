(() => {
  'use strict';

  const path = '/api/device-runtime';
  const linuxPath = '/api/linux-runtime';
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };

  function button(label, run) {
    const control = element('button', label);
    control.type = 'button';
    control.addEventListener('click', run);
    return control;
  }

  function table(root, name, columns, rows) {
    const section = element('section');
    section.append(element('h3', name));
    if (!rows.length) {
      section.append(element('p', `No ${name.toLowerCase()}.`));
      root.append(section);
      return;
    }
    const scroll = element('div');
    scroll.className = 'runtime-table';
    const listing = element('table');
    listing.setAttribute('aria-label', name);
    const headings = element('tr');
    columns.forEach(label => {
      const heading = element('th', label);
      heading.scope = 'col';
      headings.append(heading);
    });
    listing.append(element('thead'));
    listing.tHead.append(headings);
    const entries = element('tbody');
    for (const row of rows) {
      const item = element('tr');
      for (const value of row) {
        const cell = element('td');
        if (value instanceof Node) cell.append(value);
        else cell.textContent = value ?? '—';
        item.append(cell);
      }
      entries.append(item);
    }
    listing.append(entries);
    scroll.append(listing);
    section.append(scroll);
    root.append(section);
  }

  function render(root, runtime, mutate) {
    root.replaceChildren();
    const activity = runtime.activity;
    const summary = element('p', `Modeled CPU ${activity.modeled_cpu_percent}% · Memory ${activity.modeled_memory_mib} MiB · ` +
      `${activity.tx_events} sent, ${activity.rx_events} received and ${activity.local_events} local events over ${activity.window_seconds} s`);
    root.append(summary);
    if (activity.trace_window_truncated) root.append(element('p', 'The packet log covers part of this interval.'));

    const applications = runtime.applications.map(app => {
      const row = [app.label, app.running ? 'Running' : app.installed ? 'Stopped' : 'Available'];
      if (mutate) {
        const actions = element('div');
        actions.className = 'runtime-actions';
        const operations = app.installed ? [app.running ? 'Stop' : 'Start', 'Remove'] : ['Install'];
        for (const label of operations) {
          const control = button(label, () => mutate({action: 'runtime_package', package: app.id, operation: label.toLowerCase()}));
          control.setAttribute('aria-label', `${label} ${app.label}`);
          actions.append(control);
        }
        row.push(actions);
      }
      return row;
    });
    table(root, 'Applications', mutate ? ['Application', 'State', 'Actions'] : ['Application', 'State'], applications);
    table(root, 'Processes', ['Process', 'Service', 'State'], runtime.processes.filter(process => process.running)
      .map(process => [process.id, process.service.toUpperCase(), 'Running']));
    table(root, 'Listening ports', ['Service', 'Transport', 'Port', 'IPv4 addresses'], runtime.listeners.map(port =>
      [port.service.toUpperCase(), port.transport.toUpperCase(), port.port, port.addresses.join(', ') || 'Unassigned']));

    const connections = runtime.connections.map(session => {
      const row = [session.id, session.protocol.toUpperCase(), session.username,
        `${session.source} · ${session.source_ip}:${session.source_port}`,
        `${session.target} · ${session.destination_ip}:${session.destination_port}`,
        `#${session.authentication_packet}`, `${session.expires_at.toFixed(3)} s`];
      if (mutate) {
        const actions = element('div');
        actions.className = 'runtime-actions';
        if (runtime.device === session.source) actions.append(button('Keepalive', () => mutate({
          action: 'runtime_session_probe', server: session.target, session_id: session.id,
        })));
        actions.append(button('Close session', () => mutate({
          action: 'runtime_session_close', server: session.target, session_id: session.id,
        })));
        row.push(actions);
      }
      return row;
    });
    const connectionColumns = ['Session ID', 'Service', 'Account', 'Client socket', 'Server socket', 'Auth packet', 'Idle deadline'];
    if (mutate) connectionColumns.push('Actions');
    table(root, 'Active sessions', connectionColumns, connections);

    if (mutate) {
      const entry = element('details');
      entry.append(element('summary', 'Open SSH session'));
      const form = element('form');
      for (const [name, label, type] of [['server', 'Modeled server', 'text'], ['username', 'Account', 'text'], ['password', 'Password', 'password']]) {
        const field = element('label', label);
        const input = element('input');
        input.name = name;
        input.type = type;
        input.required = true;
        input.autocomplete = 'off';
        field.append(input);
        form.append(field);
      }
      form.append(element('button', 'Connect'));
      form.addEventListener('submit', event => {
        event.preventDefault();
        const login = Object.fromEntries(new FormData(form));
        form.elements.password.value = '';
        mutate({action: 'runtime_session_open', protocol: 'ssh', ...login});
      });
      entry.append(form);
      root.append(entry);
    }
    table(root, 'Endpoint events', ['ID', 'Time', 'Event', 'Service', 'Client', 'Reason', 'Session ID', 'Auth packet'],
      [...runtime.events].reverse().map(event => [`#${event.id}`, `${event.time.toFixed(3)} s`,
        event.kind.replaceAll('_', ' '), event.service.toUpperCase(), event.source, event.reason?.replaceAll('_', ' '),
        event.session_id, event.authentication_packet ? `#${event.authentication_packet}` : null]));
  }

  async function request(url, body) {
    const response = await fetch(url, body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : undefined);
    const data = await response.json();
    if (!response.ok || !data.ok) throw Error(data.error || 'Runtime request failed');
    return data;
  }

  function captureDownload(wire) {
    const bytes = Uint8Array.from(atob(wire.pcap), character => character.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], {type: 'application/vnd.tcpdump.pcap'}));
    const link = element('a');
    link.href = url;
    link.download = 'isolated-http.pcap';
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function attachLinuxCheck(parent, target) {
    const url = linuxPath + '?' + new URLSearchParams({device: target});
    let initial;
    try { initial = await request(url); } catch { return; }
    if (!parent.isConnected || !initial.enabled) return;
    const section = element('details');
    section.append(element('summary', 'Isolated HTTP check'));
    const options = element('div');
    const feedback = element('p');
    feedback.setAttribute('role', 'status');
    const result = element('div');
    section.append(options, feedback, result);
    parent.append(section);

    function showOptions(info) {
      options.replaceChildren();
      if (!info.available || !info.addresses.length || !info.sources.length) {
        feedback.textContent = info.unavailable_reason || 'Assign IPv4 addresses to a client and this server.';
        return;
      }
      const form = element('form');
      function choice(label, name, values) {
        const field = element('label', label);
        const select = element('select');
        select.name = name;
        for (const value of values) select.add(new Option(value, value));
        field.append(select);
        form.append(field);
      }
      choice('Modeled client', 'source', info.sources);
      choice('Server IPv4', 'address', info.addresses);
      const run = element('button', 'Run isolated HTTP check');
      form.append(run);
      options.append(form);
      const jobStatus = element('p', 'Execution provider idle');
      const refresh = button('Refresh execution status', () => refreshJob());
      let activeId = null, pending = false, generation = 0;
      const cancel = button('Cancel displayed execution job', async () => {
        const id = activeId;
        if (!id) return;
        cancel.disabled = true;
        try {
          await request(linuxPath + '/cancel', {job_id: id});
          jobStatus.textContent = 'Cancellation requested · ' + id.slice(0, 8);
        } catch (error) {
          jobStatus.textContent = error.message;
        } finally {
          await refreshJob();
        }
      });
      cancel.disabled = true;
      options.append(jobStatus, refresh, cancel);
      async function refreshJob() {
        const sequence = ++generation;
        try {
          const state = await request(linuxPath);
          if (sequence !== generation || !jobStatus.isConnected) return;
          const active = state.lifecycle?.active;
          activeId = active?.id || null;
          cancel.disabled = !activeId || active.phase === 'cancelling';
          jobStatus.textContent = active ? 'Execution ' + active.phase + ' · ' + active.id.slice(0, 8) :
            'Execution provider idle' + (state.lifecycle?.last ? ' · Last job: ' + state.lifecycle.last.outcome : '');
        } catch (error) {
          if (sequence !== generation) return;
          activeId = null;
          cancel.disabled = true;
          jobStatus.textContent = error.message;
        }
      }
      refreshJob();
      form.addEventListener('submit', async event => {
        event.preventDefault();
        if (run.disabled) return;
        run.disabled = true;
        pending = true;
        const poll = setInterval(() => {
          if (!pending || !section.isConnected) clearInterval(poll);
          else refreshJob();
        }, 200);
        result.replaceChildren();
        feedback.textContent = 'Checking the modeled path and isolated service…';
        try {
          const check = await request(linuxPath + '/probe', {target, ...Object.fromEntries(new FormData(form))});
          const {modeled, wire} = check;
          const reason = modeled.reason;
          feedback.textContent = wire ? `HTTP ${wire.status} · ${wire.capture_bytes} capture bytes · Worker stopped` :
            `Blocked by the model · ${[reason?.code, reason?.device, reason?.interface].filter(Boolean).join(' · ')} · Worker idle`;
          table(result, 'Modeled paths', ['Direction', 'Devices'], ['forward', 'reply'].map(direction =>
            [direction === 'forward' ? 'Forward' : 'Reply', modeled.paths[direction].join(' → ') || '—']));
          if (wire) {
            result.append(element('p', `Isolated Ethernet ${wire.client} → ${wire.server} · GET /health`),
              button('Download Ethernet capture', () => captureDownload(wire)));
          }
        } catch (error) {
          feedback.textContent = error.message;
        } finally {
          pending = false;
          clearInterval(poll);
          run.disabled = false;
          await refreshJob();
        }
      });
    }
    showOptions(initial);
  }

  function open(device, body) {
    const root = element('div');
    root.className = 'pt-runtime-panel';
    const heading = element('header');
    const contents = element('div');
    const advanced = element('div');
    const feedback = element('p');
    feedback.setAttribute('role', 'status');
    heading.append(element('h2', 'Device runtime'), button('Refresh', () => load()));
    root.append(heading, feedback, advanced, contents);
    body.replaceChildren(root);
    let busy = false;

    async function load() {
      if (busy) return;
      busy = true;
      feedback.textContent = 'Reading device runtime…';
      try {
        const data = await request(path + '?' + new URLSearchParams({device: device.name}));
        if (!root.isConnected) return;
        render(contents, data, mutate);
        feedback.textContent = '';
      } catch (error) {
        feedback.textContent = error.message;
      } finally {
        busy = false;
      }
    }

    async function mutate(action) {
      if (busy) return;
      busy = true;
      try {
        const {result} = await request(path + '/action', {device: device.name, ...action});
        const data = await request(path + '?' + new URLSearchParams({device: device.name}));
        if (!root.isConnected) return;
        render(contents, data, mutate);
        feedback.textContent = result.queued ? 'Queued. Advance simulation on the main workspace.' :
          result.ok ? `Completed${result.outcome ? ` · ${result.outcome}` : ''}` :
          (result.reason?.code || result.outcome || 'Operation failed').replaceAll('_', ' ');
      } catch (error) {
        feedback.textContent = error.message;
      } finally {
        busy = false;
      }
    }
    if (device.kind === 'server') attachLinuxCheck(advanced, device.name);
    load();
  }

  const priorTabs = tabsFor;
  tabsFor = device => [...priorTabs(device), 'runtime'];
  const priorConfig = renderConfig;
  renderConfig = (device, body) => dialogTab === 'runtime' ? open(device, body) : priorConfig(device, body);
  window.PacketTrackerRuntimePanel = {render};
})();
