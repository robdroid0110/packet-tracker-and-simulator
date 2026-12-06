/* Run a private enterprise investigation in Chromium or the native Qt desktop. */
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { setTimeout: delay } = require('node:timers/promises');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '..');
const nativePython = process.env.PT_QT_PYTHON;

async function waitFor(check, description, child) {
  for (let i = 0; i < 200; i++) {
    const result = await check();
    if (result) return result;
    if (child?.exitCode !== null && child?.exitCode !== undefined) throw Error(`${description}: process exited`);
    await delay(80);
  }
  throw Error(`Timed out waiting for ${description}`);
}

async function localPort() {
  const probe = net.createServer().listen(0, '127.0.0.1');
  await once(probe, 'listening');
  const { port } = probe.address();
  await new Promise(resolve => probe.close(resolve));
  return port;
}

async function stop(process, signal = 'SIGTERM') {
  if (!process || process.exitCode !== null || process.signalCode !== null) return;
  process.kill(signal);
  await once(process, 'exit');
}

async function downloadText(page, button, filename) {
  if (!nativePython) {
    const download = page.waitForEvent('download');
    await button.click();
    const file = await download;
    assert.equal(file.suggestedFilename(), filename);
    return fs.readFile(await file.path(), 'utf8');
  }
  // Read the Qt download blob before the native file chooser opens.
  await page.evaluate(filename => {
    const click = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () {
      if (this.download !== filename) return click.call(this);
      HTMLAnchorElement.prototype.click = click;
      fetch(this.href).then(response => response.text()).then(value => { window.testDownload = value; });
    };
  }, filename);
  await button.click();
  await page.waitForFunction(() => typeof window.testDownload === 'string');
  return page.evaluate(() => {
    const value = window.testDownload;
    delete window.testDownload;
    return value;
  });
}

async function check(page, url, labPath) {
  const response = await fetch(url + '/api/command', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ command: 'add pc Existing' }),
  });
  assert((await response.json()).ok);
  const before = await fs.readFile(labPath);
  page.setDefaultTimeout(12_000);
  if (!nativePython) await page.goto(url);
  const open = page.getByRole('button', { name: 'SOC investigation', exact: true });
  const dialog = page.getByRole('dialog', { name: 'Enterprise SOC investigation' });
  const button = name => dialog.getByRole('button', { name, exact: typeof name === 'string' });
  await open.click();
  await button('Start reference investigation').click();
  await dialog.getByText(/SOC workstation · SOC-01 · 51s simulated/).waitFor();
  await dialog.getByText('Topology · 46 devices · 46 links').click();
  await dialog.getByRole('table', { name: 'Device inventory' }).getByText('FIN-DATA', { exact: true }).waitFor();
  await button(/^Acknowledge A\d+$/).click();
  await dialog.getByText('Acknowledged', { exact: true }).waitFor();

  await button('Traffic').click();
  await dialog.getByRole('searchbox', { name: 'Filter observations' }).fill('SOC-01');
  const operations = dialog.getByRole('table', { name: 'Recent operations' });
  const failure = operations.getByRole('row').filter({ hasText: 'acl_out_denied · CORE · g0/0.70' }).last();
  const failureId = await failure.getByRole('cell').first().innerText();
  await failure.getByRole('button', { name: `Packets for #${failureId}` }).click();
  await dialog.getByRole('table', { name: 'Captured simulation events' }).getByText('SSH', { exact: true }).first().waitFor();
  const healthy = operations.getByRole('row').filter({ hasText: 'SOC management sign-in' }).filter({ hasText: 'accepted' }).first();
  const baselineId = await healthy.getByRole('cell').first().innerText();
  await dialog.getByRole('searchbox', { name: 'Filter observations' }).fill('IT management sign-in');
  const controlId = await operations.getByRole('row').filter({ hasText: 'accepted' }).first().getByRole('cell').first().innerText();
  await button('Service logs').click();
  await dialog.getByText(/RADIUS authentication credentials_rejected/).first().waitFor();
  await dialog.getByText(/RADIUS authentication accepted/).first().waitFor();

  await button('Networking workstation').click();
  await dialog.getByText(/Networking workstation · NET-01/).waitFor();
  assert.equal(await button('Service logs').count(), 0);
  await button('Network policy').click();
  const policy = dialog.locator('details').filter({ hasText: 'CORE · SHARED-SERVICES · g0/0.70 out' });
  await policy.locator('summary').click();
  await policy.getByRole('button', { name: 'Edit rule 10', exact: true }).click();
  await dialog.getByRole('combobox', { name: 'Action', exact: true }).selectOption('permit');
  await button('Preview policy change').click();
  await dialog.getByRole('table', { name: 'Predicted policy impact' }).getByText('acl_out_denied', { exact: true }).first().waitFor();
  await button('Apply policy change').click();
  await dialog.getByText('Edit CORE / SHARED-SERVICES / 10').waitFor({ state: 'hidden' });
  await button('SOC workstation').click();

  await button('Incident report').click();
  await button('Verify recovery and policy').click();
  await dialog.getByText('Recovery and policy checks passed.').waitFor();
  await dialog.getByLabel('Affected device').fill('CORE');
  await dialog.getByLabel('Affected interface').fill('g0/0.70');
  await dialog.getByLabel('Healthy baseline').fill(baselineId);
  await dialog.getByLabel('Failed operation').fill(failureId);
  await dialog.getByLabel('Independent healthy control').fill(controlId);
  await dialog.getByLabel('Investigation summary').fill('A scoped ACL change restored management access. Independent login and policy controls were verified.');
  await button('Submit incident report').click();
  await dialog.getByRole('heading', { name: 'Assessment · 100/100' }).waitFor();

  if (!nativePython) {
    const download = page.waitForEvent('download');
    await button('Download incident report').click();
    const report = JSON.parse(await fs.readFile(await (await download).path(), 'utf8'));
    assert.equal(report.score, 100);
    await page.setViewportSize({ width: 620, height: 740 });
    assert(await dialog.evaluate(node => node.getBoundingClientRect().right <= innerWidth && node.scrollWidth <= node.clientWidth + 1));
  }
  await button('Close investigation').click();
  await button('Start reference investigation').waitFor();
  assert((await fs.readFile(labPath)).equals(before), 'private investigation changed the active autosave');
}

async function checkSessionInvestigation(page, labPath, restart) {
  const saved = await fs.readFile(labPath);
  const dialog = page.getByRole('dialog', { name: /^Enterprise (SOC|session) investigation$/ });
  const button = name => dialog.getByRole('button', { name, exact: typeof name === 'string' });
  const started = page.waitForResponse(response => response.url().endsWith('/investigation/action')
    && response.request().postDataJSON()?.profile === 'session' && response.status() === 201);
  await button('Start session investigation').click();
  const run = await (await started).json();
  await dialog.getByRole('heading', { name: 'Enterprise session investigation' }).waitFor();
  await button(/^Acknowledge A\d+$/).click();
  await dialog.getByText('Acknowledged', { exact: true }).waitFor();

  await button('Traffic').click();
  const operations = dialog.getByRole('table', { name: 'Recent operations' });
  const sessionRows = operations.getByRole('row').filter({ hasText: 'SOC management session' });
  const baselineId = await sessionRows.filter({ hasText: 'established' }).getByRole('cell').first().innerText();
  const failure = sessionRows.filter({ hasText: 'modeled_service_disabled · OPS-JUMP · ssh' }).last();
  const failureId = await failure.getByRole('cell').first().innerText();
  await failure.getByRole('button', { name: `Packets for #${failureId}` }).click();
  await dialog.getByRole('table', { name: 'Captured simulation events' }).getByText('Service is not listening').waitFor();
  const controlId = await operations.getByRole('row').filter({ hasText: 'SOC management forwarding control' })
    .first().getByRole('cell').first().innerText();
  const contents = await downloadText(page, button('Export telemetry'), 'investigation-events.ndjson');
  const pages = contents.trim().split('\n').map(line => JSON.parse(line));
  assert(pages.every(data => data.run_id === run.run_id && data.format === 'packet-tracker.investigation-events'));
  assert(!contents.includes(run.tokens.soc), 'telemetry included the workstation invitation');
  const exported = pages.flatMap(data => data.events);
  await dialog.getByRole('status').getByText(`Prepared telemetry export with ${exported.length} observations.`).waitFor();
  const failed = exported.find(operation => operation.id === Number(failureId));
  assert.equal(failed.reason.code, 'modeled_service_disabled');
  const baseline = exported.find(operation => operation.id === Number(baselineId));
  assert.equal(baseline.outcome, 'established');
  assert(baseline.authentication_packet > 0, 'session telemetry lost the authentication packet reference');

  const inspect = async () => {
    await button('Device runtime').click();
    await dialog.getByRole('combobox', { name: 'Device', exact: true }).selectOption('OPS-JUMP');
    await button('Inspect device runtime').click();
    await dialog.getByText(/OPS-JUMP · runtime at/).waitFor();
  };
  await inspect();
  const events = dialog.getByRole('table', { name: 'Endpoint events' });
  const close = events.getByRole('row').filter({ hasText: 'session closed' }).filter({ hasText: 'service stopped' });
  const eventId = (await close.getByRole('cell').first().innerText()).slice(1);
  assert.equal(await dialog.getByRole('table', { name: 'Listening ports' }).getByText('22', { exact: true }).count(), 0);
  assert.equal(await button('Start SSH on OPS-JUMP').count(), 0);

  await button('Networking workstation').click();
  await dialog.getByText(/Networking workstation · NET-01/).waitFor();
  await button('Device runtime').click();
  await button('Preview start SSH on OPS-JUMP').click();
  await dialog.getByRole('table', { name: 'Predicted service impact' }).getByText('modeled_service_disabled').first().waitFor();
  await button('Start SSH on OPS-JUMP').click();
  await button('Stop SSH on OPS-JUMP').waitFor();
  await button('Undo latest service change').click();
  await button('Start SSH on OPS-JUMP').click();
  await button('Stop SSH on OPS-JUMP').waitFor();

  await button('SOC workstation').click();
  await button('Incident report').click();
  await button('Verify recovery and policy').click();
  await dialog.getByText('Recovery and policy checks passed.').waitFor();
  await inspect();
  await dialog.getByRole('table', { name: 'Listening ports' }).getByText('22', { exact: true }).waitFor();
  await dialog.getByRole('table', { name: 'Active sessions' }).getByText(/SOC-01/).first().waitFor();
  await button('Save progress locally').click();
  await dialog.getByText('Progress saved locally. Download the resume file to return after a restart.').waitFor();
  const invitationFile = 'investigation-invitations.json';
  const resume = await downloadText(page, button('Download resume file'), invitationFile);
  assert.deepEqual(JSON.parse(resume).tokens, run.tokens);
  const endpoint = '/api/cyber-range/investigation';
  const evidencePaths = [['', ''], ['', `&observation=${failureId}`], ['/runtime', '&device=OPS-JUMP'], ['/events', '']];
  const collect = async base => Promise.all(evidencePaths.map(async ([route, extra]) => {
    const result = await fetch(base + endpoint + route + '?run_id=' + run.run_id + extra,
      { headers: { Authorization: `Bearer ${run.tokens.soc}` } });
    assert.equal(result.status, 200);
    return result.json();
  }));
  const before = await collect(new URL(page.url()).origin);
  assert.equal(before[0].time, 66);
  assert(before[0].progress_saved && before[0].verification.passed);
  const sessionId = before[2].connections.find(session => session.source === 'SOC-01').id;
  await button('Leave saved investigation').click();
  await button('Start session investigation').waitFor();

  const reloaded = await restart();
  await page.goto(reloaded);
  await page.getByRole('button', { name: 'SOC investigation', exact: true }).click();
  await dialog.getByText('Resume saved investigation', { exact: true }).click();
  await dialog.getByLabel('Investigation invitation file').setInputFiles({
    name: invitationFile, mimeType: 'application/json', buffer: Buffer.from(resume),
  });
  await button('Resume investigation').click();
  await dialog.getByText('SOC workstation · SOC-01 · 66s simulated', { exact: true }).waitFor();
  assert.deepEqual(await collect(reloaded), before, 'restart changed the evidence, verification or session');
  const stale = await fetch(reloaded + endpoint + '/action', {
    method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${run.tokens.soc}` },
    body: JSON.stringify({ action: 'advance', run_id: run.run_id, revision: before[0].revision - 1, seconds: 15 }),
  });
  assert.equal(stale.status, 409);
  const anonymous = await fetch(reloaded + endpoint + '?run_id=' + run.run_id);
  assert.equal(anonymous.status, 403);
  await inspect();
  await dialog.getByRole('table', { name: 'Active sessions' }).getByText(sessionId, { exact: true }).waitFor();
  await button('Incident report').click();
  await dialog.getByText('Recovery and policy checks passed.').waitFor();
  await dialog.getByLabel('Affected device').fill('OPS-JUMP');
  await dialog.getByLabel('Affected component').selectOption('service');
  await dialog.getByLabel('Affected service').fill('ssh');
  await dialog.getByLabel('Endpoint event ID').fill(eventId);
  await dialog.getByLabel('Healthy baseline').fill(baselineId);
  await dialog.getByLabel('Failed operation').fill(failureId);
  await dialog.getByLabel('Independent healthy control').fill(controlId);
  await dialog.getByLabel('Investigation summary').fill('Forwarding remained available while the SSH listener stopped and the session closed.');
  await button('Submit incident report').click();
  await dialog.getByRole('heading', { name: 'Assessment · 100/100' }).waitFor();
  await dialog.getByText(`Endpoint evidence OPS-JUMP #${eventId} · session closed`).waitFor();
  if (!nativePython) {
    const download = page.waitForEvent('download');
    await button('Download incident report').click();
    const report = JSON.parse(await fs.readFile(await (await download).path(), 'utf8'));
    assert.equal(report.endpoint_evidence.event.reason, 'service_stopped');
    assert(await dialog.evaluate(node => node.getBoundingClientRect().right <= innerWidth && node.scrollWidth <= node.clientWidth + 1));
  }
  await button('Close investigation').click();
  await button('Start session investigation').waitFor();
  await dialog.getByText('Open retained report', { exact: true }).click();
  await dialog.getByLabel('Report run ID').fill(run.run_id);
  await dialog.getByLabel('Report invitation token').fill(run.tokens.soc);
  await button('Read report').click();
  const retained = dialog.getByRole('region', { name: 'Retained incident report' });
  await retained.getByRole('heading', { name: 'Assessment · 100/100' }).waitFor();
  await retained.getByRole('table', { name: 'Cited operations' }).getByText(`#${failureId}`, { exact: true }).waitFor();
  assert((await fs.readFile(labPath)).equals(saved), 'session investigation changed the active autosave');
  return run;
}

async function checkRoutingInvestigation(page, url, labPath) {
  const saved = await fs.readFile(labPath);
  const dialog = page.getByRole('dialog', { name: /^(Enterprise SOC investigation|Partner portal recovery)$/ });
  const button = name => dialog.getByRole('button', { name, exact: typeof name === 'string' });
  await dialog.getByText('Creator tools', { exact: true }).click();
  await dialog.getByLabel('Example package').selectOption('routing');
  await button('Edit example package').click();
  const draft = dialog.getByRole('region', { name: 'Challenge editor' });
  await draft.getByLabel('Challenge title').waitFor();
  assert.equal(await draft.getByLabel('Challenge title').inputValue(), 'Enterprise routing investigation');
  const response = await fetch(url + '/api/cyber-range/investigation/action', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'example', profile: 'routing' }),
  });
  const { challenge } = await response.json();
  challenge.reference_repair[0].next_hop = '10.77.254.18';
  await dialog.getByLabel('Challenge package').setInputFiles({
    name: 'routing.challenge.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(challenge)),
  });
  await button('Edit selected package').click();
  await draft.getByLabel('Challenge title').fill('Partner portal recovery');
  await draft.getByLabel('Difficulty').selectOption('intermediate');
  const objective = 'Restore the portal through an approved firewall route.';
  await draft.getByLabel('Objectives (one per line)').fill(objective);
  await draft.getByText('Scoring weights', { exact: true }).click();
  await draft.getByLabel('finding points', { exact: true }).fill('25');
  await draft.getByText('Recovery assertions', { exact: true }).click();
  await draft.getByLabel('Recovery assertions (JSON)').fill(JSON.stringify([...challenge.rubric.intents, {
    id: 'approved-uplink', kind: 'interface', label: 'Alternate uplink has carrier',
    device: 'EDGE-FW', interface: 'g0/3', admin_up: true, operational_up: true,
  }], null, 2));
  await draft.getByText('Timed workstation hints', { exact: true }).click();
  await button('Add hint').click();
  await draft.getByLabel('Hint ID').fill('compare-paths');
  await draft.getByLabel('Hint title').fill('Compare path evidence');
  const hint = 'Inspect forward and return paths for a failed check and a healthy baseline.';
  await draft.getByLabel('Hint text').fill(hint);
  await draft.getByLabel('Unlock after (seconds)').fill('15');
  await draft.getByLabel('Hint point cost').fill('5');
  await button('Validate package').click();
  await dialog.getByText('Reference submission passed · 110/110', { exact: true }).waitFor();
  const rehearsal = dialog.getByRole('table', { name: 'Reference repair intent checks' });
  await rehearsal.getByRole('row').filter({ hasText: 'Alternate uplink has carrier' })
    .getByText('Passed', { exact: true }).first().waitFor();
  await draft.getByLabel('Difficulty').selectOption('advanced');
  await rehearsal.waitFor({ state: 'hidden' });
  const filename = 'enterprise-investigation.challenge.json';
  const exported = JSON.parse(await downloadText(page, button('Export challenge package'), filename));
  assert.equal(exported.hints[0].after, 15);
  assert.equal(exported.difficulty, 'advanced');
  assert.equal(exported.rubric.weights.finding, 25);
  assert.equal(exported.rubric.intents.at(-1).kind, 'interface');
  await dialog.getByLabel('Challenge package').setInputFiles({
    name: filename, mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(exported)),
  });
  await button('Start from package').click();
  await dialog.getByRole('heading', { name: 'Partner portal recovery' }).waitFor();
  await button(/^Acknowledge A\d+$/).click();
  await dialog.getByText('Acknowledged', { exact: true }).waitFor();
  await button('Traffic').click();
  const operations = dialog.getByRole('table', { name: 'Recent operations' });
  const portal = operations.getByRole('row').filter({ hasText: 'SOC partner portal path' });
  const failed = portal.filter({ hasText: 'next_hop_missing · CORE · 198.51.100.0/24' }).last();
  const failureId = await failed.getByRole('cell').first().innerText();
  const baselineId = await portal.filter({ hasText: 'Success' }).first().getByRole('cell').first().innerText();
  const controlId = await operations.getByRole('row').filter({ hasText: 'Partner portal traffic' }).first().getByRole('cell').first().innerText();
  await failed.getByRole('button', { name: `Packets for #${failureId}` }).click();
  await dialog.getByRole('table', { name: 'Observed routed paths' }).getByText('SOC-01 → CORE', { exact: true }).waitFor();
  assert.equal(await button('Static routes').count(), 0);

  await button('Objectives and hints').click();
  await dialog.getByText(objective, { exact: true }).waitFor();
  const reveal = button('Reveal Compare path evidence (5 points)');
  assert(await reveal.isDisabled());
  await button('Advance 15 seconds').click();
  await reveal.click();
  await dialog.getByText(hint, { exact: true }).waitFor();
  await button('Networking workstation').click();
  await button('Objectives and hints').click();
  assert.equal(await dialog.getByText(hint, { exact: true }).count(), 0);
  await button('Static routes').click();
  const managed = dialog.getByRole('table', { name: 'Managed static routes' });
  const editor = async nextHop => {
    await button('Edit CORE route 198.51.100.0/24').click();
    await dialog.getByLabel('Next hop IPv4 address').fill(nextHop);
  };
  await editor('10.77.254.19');
  await button('Preview route change').click();
  await dialog.getByRole('table', { name: 'Predicted intent checks' }).getByText(/Failed · SOC-01 → CORE → MAINT-RELAY/).waitFor();
  await managed.getByText('10.77.254.20', { exact: true }).waitFor();
  await button('Apply route change').click();
  await managed.getByText('10.77.254.19', { exact: true }).waitFor();
  await button('Incident report').click();
  await button('Verify recovery and policy').click();
  await dialog.getByRole('table', { name: 'Network intent checks' }).getByText('Failed', { exact: true }).first().waitFor();

  await button('Static routes').click();
  await button('Undo latest route change').click();
  await managed.getByText('10.77.254.20', { exact: true }).waitFor();
  await editor('10.77.254.18');
  await button('Preview route change').click();
  await dialog.getByRole('table', { name: 'Predicted intent checks' }).getByText(/Passed · SOC-01 → CORE → EDGE-FW/).waitFor();
  await button('Apply route change').click();
  await managed.getByText('10.77.254.18', { exact: true }).waitFor();

  await button('SOC workstation').click();
  await button('Incident report').click();
  await button('Verify recovery and policy').click();
  await dialog.getByText('Recovery and policy checks passed.').waitFor();
  await dialog.getByRole('table', { name: 'Network intent checks' }).getByRole('row')
    .filter({ hasText: 'Alternate uplink has carrier' }).getByText('Passed', { exact: true }).first().waitFor();
  await dialog.getByLabel('Affected device').fill('CORE');
  await dialog.getByLabel('Affected component').selectOption('route');
  await dialog.getByLabel('Affected route prefix').fill('198.51.100.0/24');
  await dialog.getByLabel('Healthy baseline').fill(baselineId);
  await dialog.getByLabel('Failed operation').fill(failureId);
  await dialog.getByLabel('Independent healthy control').fill(controlId);
  await dialog.getByLabel('Investigation summary').fill('The alternate firewall uplink restored the partner path and passed the listener and policy checks.');
  await button('Submit incident report').click();
  await dialog.getByRole('heading', { name: 'Assessment · 105/110' }).waitFor();
  await dialog.getByText('Evidence score 110/110 · 5 points for hints', { exact: true }).waitFor();
  if (!nativePython) {
    assert(await dialog.evaluate(node => node.getBoundingClientRect().right <= innerWidth && node.scrollWidth <= node.clientWidth + 1));
  }
  await button('Close investigation').click();
  await button('Start routing investigation').waitFor();
  assert((await fs.readFile(labPath)).equals(saved), 'routing investigation changed the active autosave');
}

async function checkInterfaceInvestigation(page, labPath) {
  const saved = await fs.readFile(labPath);
  const dialog = page.getByRole('dialog', { name: /^Enterprise (SOC|interface) investigation$/ });
  const button = name => dialog.getByRole('button', { name, exact: typeof name === 'string' });
  const example = dialog.getByLabel('Example package');
  if (!await example.isVisible()) await dialog.getByText('Creator tools', { exact: true }).click();
  await example.selectOption('interface');
  await button('Edit example package').click();
  const draft = dialog.getByRole('region', { name: 'Challenge editor' });
  await draft.getByText('Workload probes', { exact: true }).click();
  await button('Add probe').click();
  await draft.getByLabel('Probe type').selectOption('http');
  await draft.getByLabel('Probe ID', { exact: true }).fill('net-intranet-proof');
  await draft.getByLabel('Probe name').fill('Networking intranet verification');
  await draft.getByLabel('Source device').selectOption('NET-01');
  await draft.getByLabel('Target device').selectOption('INTRANET');
  await draft.getByLabel('First run (seconds)').fill('42');
  await draft.getByLabel('Repeat interval (seconds)').fill('20');
  await draft.getByLabel('Hostname').fill('intranet.enterprise.test');

  await draft.getByText('Scheduled changes', { exact: true }).click();
  await draft.getByText('30s · Interface state · FIN-SVC-SW · fa0/1', { exact: true }).click();
  const scheduledAt = draft.getByLabel('Scheduled at (seconds)');
  await scheduledAt.fill('53');
  await button('Validate package').click();
  await dialog.getByText(/Reference submission failed.*already has/).waitFor();
  await scheduledAt.fill('32');

  await draft.getByText('Editable interfaces', { exact: true }).click();
  await draft.getByText('FIN-SVC-SW · g0/1', { exact: true }).click();
  await button('Remove interface').click();
  await draft.getByText('Assessment evidence', { exact: true }).click();
  await draft.getByLabel('Independent control probe ID').fill('net-intranet-proof');
  await draft.getByText('Recovery checks', { exact: true }).click();
  await button('Add recovery check').click();
  await draft.getByLabel('Recovery probe ID').fill('net-intranet-proof');
  await button('Validate package').click();
  await dialog.getByText('Reference submission passed · 100/100', { exact: true }).waitFor();

  const filename = 'enterprise-investigation.challenge.json';
  const content = await downloadText(page, button('Export challenge package'), filename);
  const packaged = JSON.parse(content);
  assert.equal(packaged.changes[0].offset, 32);
  assert.equal(packaged.rubric.control, 'net-intranet-proof');
  assert.equal(packaged.rubric.recovery_checks['net-intranet-proof'], 'success');
  assert.equal(packaged.editable_interfaces.length, 2);
  assert.equal(packaged.jobs.find(job => job.id === 'net-intranet-proof').interval, 20);
  await dialog.getByLabel('Challenge package').setInputFiles({ name: filename, mimeType: 'application/json', buffer: Buffer.from(content) });
  await button('Start from package').click();
  await dialog.getByRole('heading', { name: 'Enterprise interface investigation' }).waitFor();
  await button(/^Acknowledge A\d+$/).click();
  await dialog.getByText('Acknowledged', { exact: true }).waitFor();
  await button('Traffic').click();
  const operations = dialog.getByRole('table', { name: 'Recent operations' });
  const path = operations.getByRole('row').filter({ hasText: 'Finance application path' });
  const baselineId = await path.filter({ hasText: 'Success' }).first().getByRole('cell').first().innerText();
  const failed = path.filter({ hasText: 'l2_unreachable' }).last();
  const failedId = await failed.getByRole('cell').first().innerText();
  const controlId = await operations.getByRole('row').filter({ hasText: 'Networking intranet verification' })
    .getByRole('cell').first().innerText();
  await failed.getByRole('button', { name: `Packets for #${failedId}` }).click();
  const link = dialog.getByRole('table', { name: 'Observed attachment' });
  await link.getByRole('row').filter({ hasText: 'FIN-SVC-SW' }).getByText('Down', { exact: true }).waitFor();
  await link.getByRole('row').filter({ hasText: 'FIN-APP' }).getByText('Up', { exact: true }).waitFor();
  await button('Service logs').click();
  const journal = dialog.getByRole('table', { name: 'Interface events' });
  await journal.getByRole('row').filter({ hasText: 'fa0/1' }).getByText('32s', { exact: true }).waitFor();
  assert.equal(await button('Interfaces').count(), 0);
  await button('Networking workstation').click();
  await button('Interfaces').click();
  const ports = dialog.getByRole('table', { name: 'Managed interfaces' });
  assert.equal(await ports.getByRole('row').count(), 3);
  await button('Preview enable FIN-SVC-SW fa0/1').click();
  await dialog.getByRole('table', { name: 'Predicted interface impact' }).getByRole('row')
    .filter({ hasText: 'Finance application path' }).getByText('Success', { exact: true }).waitFor();
  await button('Enable FIN-SVC-SW fa0/1').click();
  await button('Disable FIN-SVC-SW fa0/1').waitFor();
  await button('Undo latest interface change').click();
  await button('Enable FIN-SVC-SW fa0/1').click();
  await button('Disable FIN-SVC-SW fa0/1').waitFor();
  await button('SOC workstation').click();
  await button('Incident report').click();
  await button('Verify recovery and policy').click();
  await dialog.getByText('Recovery and policy checks passed.').waitFor();
  await dialog.getByLabel('Affected device').fill('FIN-SVC-SW');
  await dialog.getByLabel('Affected interface').fill('fa0/1');
  await dialog.getByLabel('Healthy baseline').fill(baselineId);
  await dialog.getByLabel('Failed operation').fill(failedId);
  await dialog.getByLabel('Independent healthy control').fill(controlId);
  await dialog.getByLabel('Investigation summary').fill('Restored the Finance access link and verified both application paths.');
  await button('Submit incident report').click();
  await dialog.getByRole('heading', { name: 'Assessment · 100/100' }).waitFor();
  await dialog.getByRole('table', { name: 'Observed attachment' }).getByText('FIN-SVC-SW', { exact: true }).waitFor();
  assert(await dialog.evaluate(node => node.getBoundingClientRect().right <= innerWidth && node.scrollWidth <= node.clientWidth + 1));
  await button('Close investigation').click();
  await button('Start interface investigation').waitFor();
  assert((await fs.readFile(labPath)).equals(saved), 'interface investigation changed the active autosave');
}

(async () => {
  const folder = await fs.mkdtemp(path.join(os.tmpdir(), 'pt-investigation-ui-'));
  const ready = path.join(folder, 'ready.json');
  const state = path.join(folder, 'lab.json');
  const launch = () => spawn('python3', ['desktop.py', '--server', '--port', '0', '--state', state, '--ready-file', ready],
    { cwd: root, stdio: 'ignore' });
  let backend = launch();
  const location = async () => {
    const { port } = await waitFor(async () => {
      try { return JSON.parse(await fs.readFile(ready, 'utf8')); } catch { return false; }
    }, 'isolated server', backend);
    return `http://127.0.0.1:${port}`;
  };
  const restart = async () => {
    const previous = backend.pid;
    await stop(backend, 'SIGKILL');
    await fs.unlink(ready);
    backend = launch();
    const url = await location();
    assert.notEqual(backend.pid, previous);
    return url;
  };
  let desktop;
  let browser;
  try {
    let url = await location();
    let page;
    if (nativePython) {
      const debug = `http://127.0.0.1:${await localPort()}`;
      desktop = spawn(nativePython, ['desktop.py', '--url', url], { cwd: root, stdio: 'ignore',
        env: { ...process.env, QTWEBENGINE_REMOTE_DEBUGGING: debug.replace('http://', '') } });
      await waitFor(async () => {
        try { return (await fetch(debug + '/json/version')).ok; } catch { return false; }
      }, 'Qt WebEngine debug endpoint', desktop);
      browser = await chromium.connectOverCDP(debug, { noDefaults: true });
      page = await waitFor(() => browser.contexts()[0]?.pages()[0], 'native desktop page', desktop);
    } else {
      browser = await chromium.launch({ executablePath: '/usr/bin/chromium', headless: true, args: ['--no-sandbox'] });
      page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    }
    await check(page, url, state);
    await checkRoutingInvestigation(page, url, state);
    await checkInterfaceInvestigation(page, state);
    const run = await checkSessionInvestigation(page, state, async () => {
      url = await restart();
      return url;
    });
    const query = `/api/cyber-range/investigation/report?run_id=${run.run_id}`;
    const request = { headers: { Authorization: `Bearer ${run.tokens.soc}` } };
    const before = await (await fetch(url + query, request)).json();
    assert.equal(before.archive.report.score, 100);
    const restarted = await restart();
    const after = await (await fetch(restarted + query, request)).json();
    assert.deepEqual(after, before, 'restarted simulator did not reopen the exact archive report');
    console.log(`${nativePython ? 'Native Qt' : 'Chromium'} authored and completed the Finance interface case at 100/100. The policy and resumed session cases scored 100/100, and the routing case scored 105/110. The completed session report reopened after a second restart.`);
  } finally {
    if (browser) await browser.close();
    await stop(desktop);
    await stop(backend);
    await fs.rm(folder, { recursive: true, force: true });
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
