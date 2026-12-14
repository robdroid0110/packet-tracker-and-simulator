/* Exercise the real Linux worker with a private enterprise fixture in Chromium or Qt. */
const assert = require('node:assert/strict');
const {spawn, execFileSync} = require('node:child_process');
const {once} = require('node:events');
const fs = require('node:fs/promises');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const {setTimeout: delay} = require('node:timers/promises');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '..');
const executable = process.env.PT_LINUX_APP;
const nativePython = process.env.PT_QT_PYTHON;
const recordingPath = process.env.PT_RECORD_PATH;
const nativeSave = process.env.PT_QT_SAVE_HELPER;
const service = process.env.PT_RUNTIME_SERVICE || 'http';
const alias = 'alias.enterprise.test';
const dns = service === 'dns';
const protocol = service.toUpperCase();
const target = dns ? 'DNS-01' : 'FIN-APP';
assert(['http', 'dns'].includes(service), 'PT_RUNTIME_SERVICE must be http or dns');

async function waitFor(predicate, description) {
  for (let attempt = 0; attempt < 300; attempt++) {
    const result = await predicate();
    if (result) return result;
    await delay(80);
  }
  throw Error(`Timed out waiting for ${description}`);
}

async function port() {
  const socket = net.createServer().listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const ready = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  return ready;
}

async function stop(process, signal = 'SIGTERM') {
  if (!process || process.exitCode !== null || process.signalCode !== null) return;
  const exited = once(process, 'exit');
  process.kill(signal);
  const timeout = setTimeout(() => process.kill('SIGKILL'), 3000);
  try { await exited; } finally { clearTimeout(timeout); }
}

async function benchmark(url, output) {
  const runtime = url + '/api/linux-runtime';
  const descriptor = await (await fetch(`${runtime}?device=${target}&service=${service}`)).json();
  assert(descriptor.available, JSON.stringify(descriptor));
  const cases = dns ? [
    {name: 'denied', source: 'HR-01', hostname: alias},
    {name: 'a', source: 'FIN-01', hostname: 'intranet.enterprise.test', rcode: 'NOERROR'},
    {name: 'alias', source: 'FIN-01', hostname: alias, rcode: 'NOERROR'},
    {name: 'missing', source: 'FIN-01', hostname: 'missing.enterprise.test', rcode: 'NXDOMAIN'},
  ] : [{name: 'denied', source: 'HR-01'}, {name: 'allowed', source: 'FIN-01'}];
  const samples = Object.fromEntries(cases.map(({name}) => [name, []]));
  for (let trial = 0; trial < 5; trial++) {
    for (const {name, source, hostname, rcode} of cases) {
      const payload = {source, target, address: descriptor.addresses[0]};
      if (dns) Object.assign(payload, {service, hostname});
      const start = performance.now();
      const response = await fetch(runtime + '/probe', {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      const result = await response.json();
      const api_ms = Number((performance.now() - start).toFixed(2));
      assert(response.ok, JSON.stringify(result));
      const wire = result.wire;
      if (name === 'denied') {
        assert.equal(result.modeled.reason.code, 'acl_out_denied');
        assert.equal(wire, null);
        samples[name].push({api_ms, capture_bytes: 0});
      } else {
        assert.equal(dns ? wire.rcode : wire.status, dns ? rcode : 200);
        if (dns) assert.equal(wire.answers.length, {a: 1, alias: 2, missing: 0}[name]);
        const {elapsed_ms, cpu_ms, capture_bytes, client_peak_rss_kib, child_peak_rss_kib, provider_version} = wire;
        samples[name].push({api_ms, elapsed_ms, cpu_ms, capture_bytes, client_peak_rss_kib, child_peak_rss_kib, provider_version});
      }
      const status = await (await fetch(runtime)).json();
      assert.equal(status.lifecycle.active, null);
    }
  }
  const report = {service, engine: executable ? 'packaged' : 'source', devices: 46, samples};
  await fs.writeFile(output, JSON.stringify(report, null, 2) + '\n', {flag: 'wx'});
  console.log(`Measured five trials for each ${protocol} outcome.`);
}

(async () => {
  const folder = await fs.mkdtemp(path.join(os.tmpdir(), 'pt-isolated-ui-'));
  const state = path.join(folder, 'enterprise.json');
  const ready = path.join(folder, 'ready.json');
  const env = {...process.env, PACKETTRACKER_LINUX_RUNTIME: '1'};
  delete env.PACKETTRACKER_BACKUPS;
  const launch = (python, args, environment = env) => spawn(executable || python,
    [...(executable ? [] : ['desktop.py']), ...args], {cwd: root, stdio: 'ignore', env: environment});
  let engine, desktop, browser, recording;
  try {
    execFileSync('python3', ['-c', `
import sys
from netsim.device_services import apply
from netsim.enterprise_reference import CORE, DNS, SERVICES_ACL, build

lab, inventory = build()
if sys.argv[2] == 'dns':
    lab.add_acl_rule(CORE, SERVICES_ACL, 'deny', 'udp', inventory['HR-01']['ip'],
                     inventory[DNS]['ip'], 5, destination_port=53)
    apply(lab, {'action': 'dns_record', 'device': DNS, 'name': sys.argv[3], 'type': 'CNAME',
                'value': 'intranet.enterprise.test', 'ttl': 91})
lab.save(sys.argv[1])
`, state, service, alias], {cwd: root});
    const before = await fs.readFile(state);
    // A disposable tcpdump stand-in holds one actual namespace worker open.
    // Removing it makes the next job use real tcpdump again.
    const stub = path.join(folder, 'tcpdump');
    const marker = path.join(folder, 'capture-started');
    if (process.env.PT_TEST_CANCEL === '1') {
      await fs.writeFile(stub, '#!/usr/bin/env python3\nfrom pathlib import Path\nfrom time import sleep\nPath(' + JSON.stringify(marker) + ').touch()\nsleep(20)\n', {mode: 0o700});
      env.PATH = folder + path.delimiter + env.PATH;
    }
    engine = launch('python3', ['--server', '--port', '0', '--state', state, '--ready-file', ready]);
    const server = await waitFor(async () => {
      if (engine.exitCode !== null) throw Error('Simulator exited');
      try { return JSON.parse(await fs.readFile(ready, 'utf8')); } catch { return false; }
    }, 'isolated simulator');
    const url = `http://127.0.0.1:${server.port}`;
    const capabilities = await (await fetch(url + '/api/capabilities')).json();
    assert(capabilities.device_types.server.actions.includes(`runtime.isolated_${service}`));
    if (process.env.PT_BENCHMARK_PATH) {
      await benchmark(url, process.env.PT_BENCHMARK_PATH);
      assert((await fs.readFile(state)).equals(before), 'benchmark changed the active save');
      return;
    }
    let device;
    if (nativePython || executable) {
      const debugPort = await port();
      const debug = `127.0.0.1:${debugPort}`;
      desktop = launch(nativePython, ['--url', `${url}/?device=${target}`], {...env,
        QTWEBENGINE_REMOTE_DEBUGGING: debug,
        XDG_CONFIG_HOME: path.join(folder, 'qt-config'), XDG_DATA_HOME: path.join(folder, 'qt-data'),
        XDG_CACHE_HOME: path.join(folder, 'qt-cache'),
      });
      await waitFor(async () => {
        if (desktop.exitCode !== null) throw Error('Native Qt exited');
        try { return (await fetch(`http://${debug}/json/version`)).ok; } catch { return false; }
      }, 'native Qt WebEngine');
      browser = await chromium.connectOverCDP(`http://${debug}`, {noDefaults: true});
      device = await waitFor(() => browser.contexts()[0]?.pages()[0], 'native server window');
    } else {
      browser = await chromium.launch({headless: true, executablePath: process.env.CHROMIUM || '/usr/bin/chromium',
        args: ['--no-sandbox']});
      const page = await browser.newPage();
      await page.goto(url);
      const popup = page.waitForEvent('popup');
      await page.locator(`#nodes .node[data-name="${target}"]`).click();
      device = await popup;
    }
    const services = device.locator('[data-tab="services"]');
    await services.waitFor();
    const runtime = device.locator('[data-tab="runtime"]');
    await (await runtime.count() ? runtime : services).click();
    await device.getByText(`Isolated ${protocol} check`, {exact: true}).click();
    const source = device.getByLabel(dns ? 'Modeled DNS client' : 'Modeled client', {exact: true});
    const hostname = device.getByLabel('DNS hostname', {exact: true});
    const run = device.getByRole('button', {name: `Run isolated ${protocol} check`, exact: true});
    const probe = async (client, name = alias) => {
      await source.selectOption(client);
      if (dns) await hostname.fill(name);
      const finished = device.waitForResponse(response => response.url().endsWith('/api/linux-runtime/probe'));
      await run.click();
      const reply = await finished;
      const result = await reply.json();
      assert(reply.ok(), JSON.stringify(result));
      return result;
    };
    if (recordingPath) {
      recording = spawn('ffmpeg', ['-nostdin', '-loglevel', 'error', '-n', '-f', 'x11grab', '-draw_mouse', '0',
        '-framerate', '20', '-video_size', '1440x900', '-i', process.env.DISPLAY,
        '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast', '-crf', '21', '-pix_fmt', 'yuv420p',
        '-movflags', '+faststart', recordingPath], {stdio: ['ignore', 'ignore', 'inherit']});
      await delay(650);
    }
    const denied = await probe('HR-01');
    assert.equal(denied.modeled.reason.code, 'acl_out_denied');
    assert.equal(denied.wire, null);
    await device.getByRole('status').filter({hasText: /Blocked by the model.*Worker idle/}).scrollIntoViewIfNeeded();
    if (recording) await delay(1600);
    if (process.env.PT_TEST_CANCEL === '1') {
      await source.selectOption('FIN-01');
      if (dns) await hostname.fill(alias);
      const finished = device.waitForResponse(response => response.url().endsWith('/api/linux-runtime/probe'));
      await run.click();
      await waitFor(async () => { try { await fs.stat(marker); return true; } catch { return false; } }, 'live namespace capture child');
      const cancel = device.getByRole('button', {name: 'Cancel displayed execution job'});
      await cancel.click();
      const reply = await finished;
      assert.equal(reply.status(), 409);
      assert.match((await reply.json()).error, /cancelled/);
      await device.getByText('Execution provider idle · Last job: cancelled', {exact: true}).waitFor();
      assert(await cancel.isDisabled());
      await fs.unlink(stub);
    }
    if (dns) {
      const missing = await probe('FIN-01', 'missing.enterprise.test');
      assert.equal(missing.wire.rcode, 'NXDOMAIN');
      assert.deepEqual(missing.wire.answers, []);
      await device.getByRole('status').filter({hasText: /DNS NXDOMAIN.*Worker stopped/}).scrollIntoViewIfNeeded();
      if (recording) await delay(1600);
    }
    const granted = await probe('FIN-01');
    assert.deepEqual(granted.modeled.paths.forward, ['FIN-01', 'CORE', target]);
    assert.deepEqual(granted.modeled.paths.reply, [target, 'CORE', 'FIN-01']);
    if (dns) {
      assert.equal(granted.wire.provider, 'dnsmasq');
      assert.equal(granted.wire.rcode, 'NOERROR');
      assert.deepEqual(granted.wire.answers.map(({type, value, ttl}) => [type, value, ttl]), [
        ['CNAME', 'intranet.enterprise.test', 91], ['A', '10.77.70.16', 300],
      ]);
      await device.getByRole('status').filter({hasText: /DNS NOERROR.*Worker stopped/}).waitFor();
      await device.getByRole('table', {name: 'DNS answers'}).getByText('10.77.70.16').scrollIntoViewIfNeeded();
    } else {
      assert.equal(granted.wire.status, 200);
      await device.getByRole('status').filter({hasText: /HTTP 200.*Worker stopped/}).waitFor();
    }
    await device.getByRole('table', {name: 'Modeled paths'}).getByText(`FIN-01 → CORE → ${target}`).waitFor();
    if (recording) await delay(2300);

    const pcap = Buffer.from(granted.wire.pcap, 'base64');
    assert.equal(pcap.length, granted.wire.capture_bytes);
    const capture = path.join(folder, `isolated-${service}.pcap`);
    if (nativePython || executable) {
      if (nativeSave) {
        await device.getByRole('button', {name: 'Download Ethernet capture'}).click();
        execFileSync('python3', [nativeSave, capture], {timeout: 12000, stdio: 'inherit'});
        await waitFor(async () => {
          try { return (await fs.readFile(capture)).equals(pcap); }
          catch (error) { if (error.code !== 'ENOENT') throw error; return false; }
        }, 'native capture file');
      } else {
        await fs.writeFile(capture, pcap);
      }
    } else {
      const downloading = device.waitForEvent('download');
      await device.getByRole('button', {name: 'Download Ethernet capture'}).click();
      const download = await downloading;
      await download.saveAs(capture);
      assert((await fs.readFile(capture)).equals(pcap));
    }
    await stop(recording, 'SIGINT');
    const serviceFields = dns ? ['dns.qry.name', 'dns.cname', 'dns.a'] : ['http.request.uri', 'http.response.code'];
    const fields = ['eth.src', 'ip.src', 'ip.dst', ...serviceFields];
    const decoded = execFileSync('tshark', ['-n', '-r', capture, '-Y', service, '-T', 'fields',
      ...fields.flatMap(field => ['-e', field])], {encoding: 'utf8'});
    const rows = decoded.trimEnd().split('\n').map(row => row.split('\t'));
    const request = rows.find(([mac, src, dst]) => mac && src === granted.wire.client && dst === granted.wire.server);
    const reply = rows.find(([mac, src, dst]) => mac && src === granted.wire.server && dst === granted.wire.client);
    assert.equal(request?.[3], dns ? alias : '/health');
    assert.deepEqual(reply?.slice(3), dns ? [alias, 'intranet.enterprise.test', '10.77.70.16'] : ['/health', '200']);
    if (process.env.PT_CAPTURE_PATH) await fs.copyFile(capture, process.env.PT_CAPTURE_PATH, fs.constants.COPYFILE_EXCL);
    assert((await fs.readFile(state)).equals(before), 'isolated checks changed the active save');
    const surface = executable ? 'Packaged Linux Qt' : nativePython ? 'Source Qt' : 'Chromium';
    console.log(`${surface} verified the 46-device ${protocol} fixture. HR was blocked before worker startup.`);
    console.log(dns ? 'Finance received NXDOMAIN and then CNAME/A.' : 'Finance received HTTP 200.');
    console.log(decoded.trim());
  } finally {
    await stop(recording, 'SIGINT');
    if (browser) await browser.close();
    await stop(desktop);
    await stop(engine);
    await fs.rm(folder, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
