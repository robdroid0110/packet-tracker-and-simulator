(() => {
  'use strict';

  const path = '/api/linux-runtime';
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

  async function request(url, body) {
    const response = await fetch(url, body && {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok || !data.ok) throw Error(data.error || 'Runtime request failed');
    return data;
  }

  function table(root, name, columns, rows) {
    root.append(element('h3', name));
    if (!rows.length) {
      root.append(element('p', `No ${name.toLowerCase()}.`));
      return;
    }
    const scroll = element('div');
    scroll.className = 'isolated-runtime-table';
    const listing = element('table');
    listing.setAttribute('aria-label', name);
    const heading = listing.createTHead().insertRow();
    for (const column of columns) {
      const cell = element('th', column);
      cell.scope = 'col';
      heading.append(cell);
    }
    const contents = listing.createTBody();
    for (const values of rows) {
      const row = contents.insertRow();
      for (const value of values) row.insertCell().textContent = value;
    }
    scroll.append(listing);
    root.append(scroll);
  }

  function download(wire, service) {
    const bytes = Uint8Array.from(atob(wire.pcap), character => character.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], {type: 'application/vnd.tcpdump.pcap'}));
    const link = element('a');
    link.href = url;
    link.download = `isolated-${service}.pcap`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function render(parent, target, info) {
    const {service} = info;
    const dns = service === 'dns';
    const protocol = service.toUpperCase();
    const section = element('details');
    section.append(element('summary', `Isolated ${protocol} check`));
    const feedback = element('p');
    feedback.setAttribute('role', 'status');
    parent.append(section);
    if (!info.available || !info.addresses.length || !info.sources.length) {
      feedback.textContent = info.unavailable_reason || 'Assign IPv4 addresses to a client and this server.';
      section.append(feedback);
      return;
    }

    const form = element('form');
    function labeled(label, control) {
      const field = element('div');
      field.className = 'isolated-runtime-field';
      const caption = element('label', label);
      control.id = `isolated-${service}-${control.name}`;
      caption.htmlFor = control.id;
      field.append(caption, control);
      form.append(field);
    }
    function choice(label, name, values) {
      const select = element('select');
      select.name = name;
      for (const value of values) select.add(new Option(value, value));
      labeled(label, select);
    }
    choice(dns ? 'Modeled DNS client' : 'Modeled client', 'source', info.sources);
    choice(dns ? 'DNS server IPv4' : 'Server IPv4', 'address', info.addresses);
    if (dns) {
      const input = element('input');
      input.name = 'hostname';
      input.required = true;
      input.maxLength = 254;
      input.autocomplete = 'off';
      input.spellcheck = false;
      const names = element('datalist');
      names.id = 'isolated-dns-hostnames';
      for (const hostname of info.hostnames) names.append(new Option(hostname, hostname));
      input.setAttribute('list', names.id);
      input.value = info.hostnames[0] || '';
      labeled('DNS hostname', input);
      form.append(names);
    }
    const run = element('button', `Run isolated ${protocol} check`);
    form.append(run);

    const jobStatus = element('p', 'Execution provider idle');
    const result = element('div');
    const refresh = button('Refresh execution status', refreshJob);
    const cancel = button('Cancel displayed execution job', async () => {
      const id = activeId;
      if (!id) return;
      cancel.disabled = true;
      try {
        await request(path + '/cancel', {job_id: id});
      } catch (error) {
        feedback.textContent = error.message;
      } finally {
        await refreshJob();
      }
    });
    const controls = element('div');
    controls.className = 'isolated-runtime-actions';
    controls.append(refresh, cancel);
    section.append(form, jobStatus, controls, feedback, result);
    let activeId = null, generation = 0;
    cancel.disabled = true;

    async function refreshJob() {
      const sequence = ++generation;
      try {
        const state = await request(path);
        if (sequence !== generation || !section.isConnected) return;
        const active = state.lifecycle.active;
        activeId = active?.id || null;
        cancel.disabled = !activeId || active.phase === 'cancelling';
        jobStatus.textContent = active ? 'Execution ' + active.phase + ' · ' + active.id.slice(0, 8) :
          'Execution provider idle' + (state.lifecycle.last ? ' · Last job: ' + state.lifecycle.last.outcome : '');
      } catch (error) {
        if (sequence !== generation || !section.isConnected) return;
        activeId = null;
        cancel.disabled = true;
        jobStatus.textContent = error.message;
      }
    }

    section.addEventListener('toggle', () => { if (section.open) refreshJob(); });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (run.disabled) return;
      run.disabled = true;
      const poll = setInterval(() => {
        if (!section.isConnected) clearInterval(poll);
        else refreshJob();
      }, 200);
      result.replaceChildren();
      feedback.textContent = 'Checking the modeled path and isolated service…';
      try {
        const payload = {target, ...Object.fromEntries(new FormData(form))};
        if (dns) payload.service = 'dns';
        const {modeled, wire} = await request(path + '/probe', payload);
        const reason = modeled.reason;
        feedback.textContent = wire ? `${protocol} ${dns ? wire.rcode : wire.status} · ${wire.capture_bytes} capture bytes · Worker stopped` :
          `Blocked by the model · ${[reason?.code, reason?.device, reason?.interface].filter(Boolean).join(' · ')} · Worker idle`;
        table(result, 'Modeled paths', ['Direction', 'Devices'], ['forward', 'reply'].map(direction =>
          [direction === 'forward' ? 'Forward' : 'Reply', modeled.paths[direction].join(' → ') || '—']));
        if (wire) {
          const exchange = dns ? `dnsmasq ${wire.provider_version} · ${wire.hostname} · Transaction ${wire.transaction_id}` : 'GET /health';
          result.append(element('p', `Isolated Ethernet ${wire.client} → ${wire.server} · ${exchange}`));
          if (dns) table(result, 'DNS answers', ['Name', 'Type', 'Value', 'TTL (s)'],
            wire.answers.map(record => [record.name, record.type, record.value, record.ttl]));
          result.append(button('Download Ethernet capture', () => download(wire, service)));
        }
      } catch (error) {
        feedback.textContent = error.message;
      } finally {
        clearInterval(poll);
        run.disabled = false;
        await refreshJob();
      }
    });
  }

  async function mount(parent, target) {
    const responses = await Promise.allSettled(['http', 'dns'].map(service =>
      request(path + '?' + new URLSearchParams({device: target, service}))));
    if (!parent.isConnected) return;
    for (const response of responses) {
      if (response.status === 'fulfilled' && response.value.enabled) {
        parent.classList.add('pt-isolated-runtime');
        render(parent, target, response.value);
      }
    }
  }

  window.PacketTrackerIsolatedRuntime = {mount};
  const previous = renderServices;
  renderServices = (device, body) => {
    previous(device, body);
    if (device.kind === 'server' && !window.PacketTrackerRuntimePanel) {
      const pane = element('div');
      body.prepend(pane);
      mount(pane, device.name);
    }
  };
})();
