/* Measure the regular browser and Qt workspace against disposable enterprise labs. */
const assert = require('node:assert/strict');
const { execFileSync, spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '..');
const fixtures = process.env.PT_FIXTURES;
const output = process.env.PT_UI_OUTPUT;
const nativePython = process.env.PT_QT_PYTHON;
const clockTicks = Number(execFileSync('getconf', ['CLK_TCK'], { encoding: 'utf8' }));
const viewport = { width: 1440, height: 900 };
const environment = { ...process.env, PYTHONDONTWRITEBYTECODE: '1' };
delete environment.PACKETTRACKER_BACKUPS;

async function waitFor(check, child, label) {
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    const value = await check();
    if (value) return value;
    if (child.exitCode !== null) throw Error(label + ' exited');
    await delay(50);
  }
  throw Error('Timed out waiting for ' + label);
}

async function stop(child, signal = 'SIGTERM') {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  const exited = once(child, 'exit');
  child.kill(signal);
  await exited;
}

async function debugAddress() {
  const listener = net.createServer().listen(0, '127.0.0.1');
  await once(listener, 'listening');
  const address = '127.0.0.1:' + listener.address().port;
  await new Promise(resolve => listener.close(resolve));
  return address;
}

function processRows() {
  return execFileSync('ps', ['-eo', 'pid=,ppid=,rss=,comm='], { encoding: 'utf8' })
    .trim().split('\n').map(line => {
      const [pid, parent, rss, name] = line.trim().split(/\s+/, 4);
      return { pid: Number(pid), parent: Number(parent), rss: Number(rss), name };
    });
}

function treeUsage(pid) {
  const rows = processRows();
  const ids = new Set([pid]);
  for (let size = 0; size !== ids.size;) {
    size = ids.size;
    for (const row of rows) if (ids.has(row.parent)) ids.add(row.pid);
  }
  let rss = 0, pss = 0, pssProcesses = 0, cpu = 0;
  const members = rows.filter(row => ids.has(row.pid));
  for (const row of members) {
    rss += row.rss;
    try {
      const stat = fs.readFileSync('/proc/' + row.pid + '/stat', 'utf8');
      const fields = stat.slice(stat.lastIndexOf(')') + 2).split(' ');
      cpu += (Number(fields[11]) + Number(fields[12])) / clockTicks;
      const shared = fs.readFileSync('/proc/' + row.pid + '/smaps_rollup', 'utf8').match(/^Pss:\s+(\d+) kB/m);
      if (shared) {
        pss += Number(shared[1]);
        pssProcesses++;
      }
    } catch (error) {
      if (!['EACCES', 'EPERM', 'ENOENT', 'ESRCH'].includes(error.code)) throw error;
    }
  }
  return { cpu_seconds: cpu, rss_mib: rss / 1024, pss_mib: pss / 1024, pss_processes: pssProcesses,
           processes: members.length };
}

async function moveWithPointer(page, url) {
  const router = page.locator('#nodes .node[data-name="CORE"] .device-icon');
  const box = await router.boundingBox();
  assert(box && box.x > 0 && box.y > 0, 'core router must be visible');
  const before = await page.evaluate(() => state.devices.CORE.x);
  const x = box.x + box.width / 2, y = box.y + box.height / 2;
  const begin = performance.now();
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 42, y + 14, { steps: 8 });
  const preview = performance.now();
  const commit = page.waitForResponse(response => response.url() === url + '/api/command'
    && response.request().method() === 'POST' && /^move/.test(response.request().postDataJSON()?.command));
  await page.mouse.up();
  const data = await (await commit).json();
  assert(data.ok && data.state.devices.CORE.x !== before, 'drag must be committed by the engine');
  await page.waitForFunction(expected => state.devices.CORE.x === expected, data.state.devices.CORE.x);
  return { preview_ms: preview - begin, commit_and_render_ms: performance.now() - begin };
}

async function record(page, url) {
  const name = process.env.PT_UI_RECORD;
  assert(nativePython && process.env.DISPLAY && name);
  await page.evaluate(() => window.PacketTrackerSimulation.act({
    action: 'pdu_fire', id: Object.keys(state.simulation.pdus)[0]
  }));
  const recording = spawn('ffmpeg', ['-nostdin', '-loglevel', 'error', '-n', '-f', 'x11grab',
    '-framerate', '20', '-video_size', '1440x900', '-i', process.env.DISPLAY, '-c:v', 'libx264',
    '-threads', '2', '-preset', 'veryfast', '-crf', '21', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', name],
    { stdio: ['ignore', 'ignore', 'inherit'] });
  try {
    await delay(550);
    await page.evaluate(() => window.PacketTrackerCanvasCamera.fit());
    await delay(1300);
    await page.evaluate(() => {
      setZoom(1);
      window.PacketTrackerCanvasCamera.panTo(0, 0);
    });
    await delay(950);
    await moveWithPointer(page, url);
    await delay(950);
    const sequence = await page.evaluate(() => state.simulation.last_event.seq);
    await page.locator('[data-sim-step="forward"]').click();
    await page.waitForFunction(previous => state.simulation.last_event.seq > previous, sequence);
    await delay(1350);
  } finally {
    await stop(recording, 'SIGINT');
  }
  assert(fs.statSync(name).size > 0, 'recording was not written');
}

async function run(size, saveRecording) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pt-live-canvas-'));
  const ready = path.join(dir, 'ready.json'), state = path.join(dir, 'lab.json');
  fs.copyFileSync(path.join(fixtures, 'lab-' + size + '.json'), state);
  const server = spawn('python3', ['desktop.py', '--server', '--port', '0', '--state', state, '--ready-file', ready],
    { cwd: root, env: environment, stdio: 'ignore' });
  let desktop, browser;
  try {
    const address = await waitFor(() => fs.existsSync(ready) && JSON.parse(fs.readFileSync(ready, 'utf8')),
      server, 'engine');
    const url = 'http://127.0.0.1:' + address.port;
    let page;
    if (nativePython) {
      const debug = await debugAddress();
      desktop = spawn(nativePython, ['desktop.py', '--url', url], { cwd: root, stdio: 'ignore',
        env: { ...environment, QTWEBENGINE_REMOTE_DEBUGGING: debug,
          XDG_CONFIG_HOME: path.join(dir, 'qt-config'), XDG_DATA_HOME: path.join(dir, 'qt-data'),
          XDG_CACHE_HOME: path.join(dir, 'qt-cache') } });
      await waitFor(async () => {
        try { return (await fetch('http://' + debug + '/json/version')).ok; } catch { return false; }
      }, desktop, 'Qt WebEngine');
      browser = await chromium.connectOverCDP('http://' + debug, { noDefaults: true });
      page = await waitFor(() => browser.contexts()[0]?.pages()[0], desktop, 'desktop page');
    } else {
      browser = await chromium.launch({ headless: true, executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] });
      page = await browser.newPage({ viewport });
    }
    const browserPid = desktop?.pid || processRows().find(row => row.parent === process.pid && row.name === 'chromium')?.pid;
    assert(browserPid, 'browser process missing');
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const start = performance.now();
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(count => document.querySelectorAll('#nodes .node').length === count &&
      document.querySelectorAll('#wires .diagram-edge').length === count, size);
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    const readyMs = performance.now() - start;
    await page.locator('#simulationBtn').click();
    await page.waitForFunction(() => state.simulation.mode === 'simulation');
    await page.evaluate(() => window.PacketTrackerSimulation.act({
      action: 'pdu_add', source: 'Annex-2', destination: 'INTRANET', protocol: 'ICMP'
    }));
    const existing = treeUsage(browserPid);
    const serverBefore = treeUsage(server.pid);
    const timedStart = performance.now();
    const samples = await page.evaluate(async () => {
      const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const original = renderTopology;
      let timing;
      renderTopology = function (...args) {
        const start = performance.now();
        const result = original(...args);
        document.getElementById('nodes').getBoundingClientRect();
        if (timing) {
          timing.topology_and_layout_ms += performance.now() - start;
          timing.topology_calls++;
        }
        return result;
      };
      const measure = async action => {
        const node = document.querySelector('[data-name="CORE"].node');
        const edge = document.querySelector('.diagram-edge');
        const start = performance.now();
        timing = { topology_and_layout_ms: 0, topology_calls: 0 };
        await action();
        const rendered = performance.now() - start;
        const measured = timing;
        timing = null;
        await frame();
        return { response_and_render_ms: rendered, until_two_frames_ms: performance.now() - start,
          ...measured, same_node: node.isConnected, same_edge: edge.isConnected };
      };
      try {
        const telemetry = [], snapshots = [], geometry = [];
        for (let index = 0; index < 5; index++) {
          const old = state.simulation.last_event?.seq;
          telemetry.push(await measure(() => window.PacketTrackerSimulation.act({ action: 'step' })));
          if (old === state.simulation.last_event?.seq || !document.querySelector('.pt-captured-row')) {
            throw Error('expected actual packet events after step');
          }
        }
        for (let index = 0; index < 5; index++) snapshots.push(await measure(() => fetchState()));
        for (let index = 0; index < 5; index++) {
          const { x, y } = state.devices.CORE;
          geometry.push(await measure(async () => {
            const result = await command('move CORE ' + (x + 5) + ' ' + y, false);
            if (!result.ok || Number.parseFloat(document.querySelector('.node[data-name="CORE"]').style.left) !== x + 5) {
              throw Error('router move was not rendered');
            }
          }));
        }
        return { telemetry, snapshots, geometry, viewport: { width: innerWidth, height: innerHeight } };
      } finally {
        renderTopology = original;
      }
    });
    const drag = await moveWithPointer(page, url);
    const browserAfter = treeUsage(browserPid), serverAfter = treeUsage(server.pid);
    const seconds = (performance.now() - timedStart) / 1000;
    if (process.env.PT_EXPECT_CANVAS_REUSE) {
      assert([...samples.telemetry, ...samples.snapshots].every(row => row.same_node && row.same_edge),
        'event-only updates and unchanged snapshots must preserve device and cable DOM');
      assert(samples.geometry.every(row => !row.same_node && !row.same_edge),
        'changed coordinates must refresh the drawn diagram');
    }
    assert.deepEqual(errors, []);
    if (saveRecording) await record(page, url);
    return { devices: size, canvas_ready_ms: readyMs, ...samples, drag, workload_seconds: seconds,
      browser: { ...browserAfter, activity_cpu_percent: (browserAfter.cpu_seconds - existing.cpu_seconds) / seconds * 100 },
      engine: { ...serverAfter, activity_cpu_percent: (serverAfter.cpu_seconds - serverBefore.cpu_seconds) / seconds * 100 } };
  } finally {
    if (browser) await browser.close();
    await stop(desktop);
    await stop(server);
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

(async () => {
  assert(fixtures && output, 'Set PT_FIXTURES and PT_UI_OUTPUT to disposable benchmark paths');
  const sizes = (process.env.PT_UI_SIZES || '50,100,200,500,1000').split(',').map(Number);
  const report = { frontend: nativePython ? 'native Qt' : 'Chromium', platform: os.release(), runs: [] };
  fs.writeFileSync(output, JSON.stringify(report, null, 2) + '\n', { flag: 'wx' });
  for (const size of sizes) {
    const row = await run(size, !!process.env.PT_UI_RECORD && size === sizes.at(-1));
    report.runs.push(row);
    fs.writeFileSync(output, JSON.stringify(report, null, 2) + '\n');
    process.stdout.write(JSON.stringify(row) + '\n');
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
