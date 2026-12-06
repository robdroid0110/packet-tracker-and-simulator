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
    execFileSync('python3', ['-c',
      'import sys; from netsim.enterprise_reference import build; build()[0].save(sys.argv[1])', state], {cwd: root});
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
    let device;
    if (nativePython || executable) {
      const debugPort = await port();
      const debug = `127.0.0.1:${debugPort}`;
      desktop = launch(nativePython, ['--url', url + '/?device=FIN-APP'], {...env, QTWEBENGINE_REMOTE_DEBUGGING: debug});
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
      await page.locator('#nodes .node[data-name="FIN-APP"]').click();
      device = await popup;
    }
    await device.locator('[data-tab="runtime"]').click();
    await device.getByText('Isolated HTTP check', {exact: true}).click();
    const source = device.getByLabel('Modeled client');
    const run = device.getByRole('button', {name: 'Run isolated HTTP check'});
    const probe = async client => {
      await source.selectOption(client);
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
    await device.getByRole('status').filter({hasText: /Blocked by the model.*Worker idle/}).waitFor();
    if (recording) await delay(1600);
    if (process.env.PT_TEST_CANCEL === '1') {
      await source.selectOption('FIN-01');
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
    const granted = await probe('FIN-01');
    assert.deepEqual(granted.modeled.paths.forward, ['FIN-01', 'CORE', 'FIN-APP']);
    assert.deepEqual(granted.modeled.paths.reply, ['FIN-APP', 'CORE', 'FIN-01']);
    assert.equal(granted.wire.status, 200);
    await device.getByRole('status').filter({hasText: /HTTP 200.*Worker stopped/}).waitFor();
    await device.getByRole('table', {name: 'Modeled paths'}).getByText('FIN-01 → CORE → FIN-APP').waitFor();
    if (recording) await delay(2300);
    await stop(recording, 'SIGINT');

    const pcap = Buffer.from(granted.wire.pcap, 'base64');
    assert.equal(pcap.length, granted.wire.capture_bytes);
    const capture = path.join(folder, 'isolated-http.pcap');
    if (nativePython || executable) {
      await fs.writeFile(capture, pcap);
    } else {
      const downloading = device.waitForEvent('download');
      await device.getByRole('button', {name: 'Download Ethernet capture'}).click();
      const download = await downloading;
      await download.saveAs(capture);
      assert((await fs.readFile(capture)).equals(pcap));
    }
    const decoded = execFileSync('tshark', ['-n', '-r', capture, '-Y', 'http', '-T', 'fields', '-e', 'eth.src',
      '-e', 'ip.src', '-e', 'ip.dst', '-e', 'http.request.uri', '-e', 'http.response.code'], {encoding: 'utf8'});
    assert.match(decoded, /\b192\.0\.2\.2\t192\.0\.2\.3\t\/health/);
    assert.match(decoded, /\b192\.0\.2\.3\t192\.0\.2\.2\t\/health\t200/);
    assert((await fs.readFile(state)).equals(before), 'isolated checks changed the active save');
    console.log(`${nativePython || executable ? 'Qt' : 'Chromium'} verified the 46-device Finance path, blocked HR before execution, and decoded HTTP 200 on the private Ethernet link.`);
  } finally {
    await stop(recording, 'SIGINT');
    if (browser) await browser.close();
    await stop(desktop);
    await stop(engine);
    await fs.rm(folder, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
