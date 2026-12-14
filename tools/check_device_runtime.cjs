const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const {spawn}=require('child_process');
const fs=require('fs'),os=require('os'),path=require('path');
(async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'pt-runtime-')),ready=path.join(dir,'ready');
 const server=spawn('python3',['desktop.py','--server','--port','0','--state',path.join(dir,'lab.json'),'--ready-file',ready],{stdio:'ignore'});
 let browser;
 try {
  for(let i=0;i<200&&!fs.existsSync(ready);i++)await new Promise(r=>setTimeout(r,50));
  const url='http://127.0.0.1:'+JSON.parse(fs.readFileSync(ready)).port;
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM||'/usr/bin/chromium',args:['--no-sandbox']});
  const page=await browser.newPage();
  page.setDefaultTimeout(5000);
  await page.goto(url);
  await page.evaluate(()=>PacketTrackerSamples.open());
  await page.locator('#ptSampleSelect').selectOption('skill-http-acl');
  await page.getByRole('button',{name:'Load sample',exact:true}).click();
  await page.locator('#ptSampleResult').getByText('Loaded sample',{exact:false}).waitFor();
  await page.locator('#ptSamples').getByRole('button',{name:'Close'}).click();
  for(const [device,command,expected] of [['Client','curl http://198.51.100.2/lesson','Packet Tracker runtime lesson'],['Web','http-service log','"status": 200']]){
   const popup=page.waitForEvent('popup');
   await page.locator('.node[data-name="'+device+'"]').click();
   const child=await popup;
   await child.locator('#dialogTabs').getByText('Desktop',{exact:true}).click();
   await child.getByText('Command Prompt',{exact:true}).click();
   const partial = device === 'Client' ? 'cur' : 'http-service lo';
   const expectedCompletion = device === 'Client' ? 'curl' : 'http-service log';
   await child.locator('#pcCmdIn').fill(partial);
   await child.locator('#pcCmdIn').press('Tab');
   await child.waitForFunction(expected => document.querySelector('#pcCmdIn').value.trim() === expected, expectedCompletion);
   await child.locator('#pcCmdIn').fill(command);
   await child.locator('#pcCmdIn').press('Enter');
   await child.locator('#pcCmdOut').getByText(expected,{exact:false}).waitFor();
   await child.close();
  }
  const webPopup = page.waitForEvent('popup');
  await page.locator('.node[data-name="Web"]').click();
  const web = await webPopup;
  await web.locator('[data-tab="services"]').click();
  await web.locator('[data-pt-service="HTTP"]').click();
  await web.getByText('HTTP access log',{exact:true}).click();
  await web.getByRole('button',{name:'Refresh access log',exact:true}).click();
  await web.getByRole('row').filter({hasText:'Client'}).filter({hasText:'/lesson'})
   .filter({hasText:'200'}).waitFor();
  await web.getByRole('combobox',{name:'HTTP page path'}).selectOption('/lesson');
  await web.waitForFunction(()=>document.querySelector('#ptHtmlEditor').value==='Packet Tracker runtime lesson');
  await web.locator('#ptHtmlEditor').fill('<h1>Edited runtime page</h1><p id="marker">Script blocked</p>'
    +'<script>document.querySelector("#marker").textContent="Script ran"</script>');
  const saved = web.waitForResponse(response=>response.url().endsWith('/api/device-config/action') &&
    response.request().method()==='POST');
  await web.locator('.pt-http-form').getByRole('button',{name:'Save',exact:true}).click();
  if (!(await (await saved).json()).ok) throw Error('Could not save published server file');
  await web.close();
  const clientPopup = page.waitForEvent('popup');
  await page.locator('.node[data-name="Client"]').click();
  const client = await clientPopup;
  await client.locator('[data-tab="desktop"]').click();
  await client.locator('[data-desk="browser"]').click();
  await client.locator('#ptWebAddress').fill('http://198.51.100.2/lesson');
  await client.locator('#ptWebAddress').press('Enter');
  const frame = client.frameLocator('#ptWebFrame');
  await frame.getByRole('heading',{name:'Edited runtime page'}).waitFor();
  await frame.getByText('Script blocked',{exact:true}).waitFor();
  await client.close();
  const routerCommands = [
   'enable', 'configure terminal', 'ip access-list extended WEB',
   '10 deny tcp host 192.0.2.2 host 198.51.100.2 eq www', '20 permit ip any any', 'exit',
   'interface g0/0', 'ip access-group WEB in', 'end',
  ];
  for (const command of routerCommands) {
   const response = await fetch(url+'/api/command', {
    method:'POST', headers:{'content-type':'application/json'},
    body:JSON.stringify({command:'ios R1 '+command}),
   });
   const result = await response.json();
   if (!response.ok || !result.ok || result.output.startsWith('%')) throw Error(result.output);
  }
  const blockedPopup = page.waitForEvent('popup');
  await page.locator('.node[data-name="Client"]').click();
  const blocked = await blockedPopup;
  await blocked.locator('[data-tab="desktop"]').click();
  await blocked.locator('[data-desk="browser"]').click();
  await blocked.locator('#ptWebAddress').fill('http://198.51.100.2/lesson');
  await blocked.locator('#ptWebAddress').press('Enter');
  await blocked.locator('.pt-web-status').filter({hasText:'acl_in_denied · R1 · g0/0'}).waitFor();
  const setMode = async mode => {
   const response = await fetch(url+'/api/simulation/action', {
    method:'POST',headers:{'content-type':'application/json'},
    body:JSON.stringify({action:'mode',mode}),
   });
   if (!response.ok || !(await response.json()).ok) throw Error('Could not change simulation mode');
  };
  await setMode('simulation');
  await blocked.locator('#ptWebAddress').press('Enter');
  await blocked.locator('.pt-web-status').filter({hasText:'Waiting for captured HTTP request'}).waitFor();
  for (let index=0; index<10; index++) {
   const progress = blocked.waitForResponse(response=>response.url().endsWith('/api/simulation/action') &&
    response.request().method()==='POST');
   await blocked.evaluate(()=>document.querySelector('#stepForwardBtn').click());
   const snapshot = await (await progress).json();
   if (snapshot.state.simulation.last_event?.result) break;
  }
  await blocked.locator('.pt-web-status').filter({hasText:'Failed · Web Server Unreachable · acl_in_denied · R1 · g0/0'}).waitFor();
  await setMode('realtime');
  await blocked.close();
  await page.evaluate(()=>PacketTrackerSamples.open());
  await page.getByRole('button',{name:'Check current lab',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#ptSampleResult').textContent.startsWith('Passed'));
  await page.locator('#ptSamples').getByRole('button',{name:'Close'}).click();
  if (process.env.PT_CHECK_SOC === '1') {
   const response = await fetch(url+'/api/device-config/action', {
    method:'POST', headers:{'content-type':'application/json'},
    body:JSON.stringify({device:'Client',action:'host_command',
                         command:'curl http://198.51.100.2/lesson'}),
   });
   const result = await response.json();
   if (!response.ok || JSON.parse(result.output).ok !== false) throw Error('Expected HTTP denial');
   await page.locator('#defensiveSocBtn').click();
   await page.locator('#socKind').selectOption('packet');
   await page.locator('#socOutcome').selectOption('failure');
   await page.locator('#socRows tr').filter({hasText:'acl_in_denied'})
    .filter({hasText:'R1'}).filter({hasText:'retained'}).first().waitFor();
   console.log('PASS: SOC panel displays the router ACL denial');
  }
  const snapshot = await (await fetch(url+'/api/state')).json();
  const log = snapshot.devices.Web.config.http_access_log;
  if (log.length !== 2 || log.some(entry=>entry.status!==200 || entry.path!=='/lesson'))
   throw Error('Server log must contain only the two requests that reached Web');
  const drops = snapshot.packet_events.filter(event=>event.source==='R1' && !event.ok &&
   event.detail.includes('ACL-in-deny(g0/0)'));
  if (!drops.some(event=>event.pdu) || !drops.some(event=>!event.pdu)) throw Error('Missing Realtime and Simulation router drops');
  console.log('PASS: Sample Labs load and check, Client curl and Web access log through desktop console popups');
 }finally{if(browser)await browser.close();server.kill();fs.rmSync(dir,{force:true,recursive:true});}
})().catch(e=>{console.error(e);process.exitCode=1});
