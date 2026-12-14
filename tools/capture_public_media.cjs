/* Capture actual public application UI with original synthetic fixtures.
   Local proprietary artwork is explicitly disabled. No production labs used. */
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const {spawn,execFileSync}=require('node:child_process');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),assert=require('node:assert/strict');
const {setTimeout:delay}=require('node:timers/promises');
const root=path.resolve(__dirname,'..');
(async()=>{
 const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'pt-public-media-'));
 const output=process.argv[2];assert(output,'output directory required');
 fs.mkdirSync(output,{recursive:true});fs.mkdirSync(path.join(output,'frames'),{recursive:true});
 const ready=path.join(tmp,'ready.json'),state=path.join(tmp,'lab.json');
 const env={...process.env,PACKETTRACKER_STATE:state,PACKETTRACKER_BACKUPS:path.join(tmp,'backups')};delete env.PACKETTRACKER_CANVAS_ART;
 const engine=spawn('python3',['desktop.py','--server','--port','0','--state',state,'--ready-file',ready],{cwd:root,env,stdio:'ignore'});
 let browser;
 try{
  for(let i=0;i<200&&!fs.existsSync(ready);i++){assert.equal(engine.exitCode,null);await delay(50)}
  const url='http://127.0.0.1:'+JSON.parse(fs.readFileSync(ready)).port;
  const plan=JSON.parse(execFileSync('python3',['-c','import json;from tools.demo_agent_star import topology_plan;print(json.dumps(list(topology_plan())))'],{cwd:root,encoding:'utf8'}));
  const api=async(route,body)=>{const r=await fetch(url+route,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});const v=await r.json();assert(r.ok&&v.ok!==false,JSON.stringify(v).slice(0,800));return v};
  assert.equal(Object.keys((await api('/api/state')).devices).length,0);
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
  const page=await browser.newPage({viewport:{width:1920,height:1200},deviceScaleFactor:1});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(url);await page.evaluate(()=>window.ptInitialReady);
  assert.equal(await page.evaluate(()=>Object.keys(catalog.canvas_art||{}).length),0);
  const settle=async()=>{await page.evaluate(()=>fetchState());await page.locator('#fitBtn').click();await page.mouse.move(5,5);await page.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.querySelectorAll('#nodes img')].map(i=>i.decode().catch(()=>{})));await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))});await delay(120)};
  let frame=0;
  const shot=async()=>page.screenshot({path:path.join(output,'frames',String(frame++).padStart(3,'0')+'.png')});
  await shot();
  let completed=0;
  for(let i=0;i<plan.length;){
   const section=plan[i][0],commands=[];
   while(i<plan.length&&plan[i][0]===section&&commands.length<20)commands.push(plan[i++][1]);
   const result=await api('/api/batch',{commands,stop_on_error:true});
   assert.equal(result.executed,commands.length);assert(result.results.every(r=>r.ok));
   completed+=commands.length;await settle();await shot();
  }
  const final=await api('/api/state');assert.equal(Object.keys(final.devices).length,97);assert.equal(final.links.length,96);
  for(const [source,destination_ip] of [['PC0111','10.11.2.10'],['PC0211','10.12.7.11'],['PC0814','10.12.5.50']]){
   const v=await api('/api/v1/connectivity/ping',{source,destination_ip});assert.equal((v.result||v).reachable,true);
  }
  await settle();await page.screenshot({path:path.join(output,'network-topology.png')});
  for(let i=0;i<6;i++)await shot();
  assert.equal(await page.locator('#nodes .pt-local-canvas-art').count(),0);
  assert.equal(errors.length,0,errors.join('; '));
  console.log(JSON.stringify({commands:completed,devices:97,links:96,frames:frame,verified_pings:3,public_artwork:true}));
  // Render a smaller, independently created networking lab in a second engine.
  await browser.close();browser=null;
 }finally{if(browser)await browser.close();if(engine.exitCode===null){engine.kill('SIGINT');await new Promise(r=>engine.once('exit',r))}fs.rmSync(tmp,{recursive:true,force:true})}
})().catch(e=>{console.error(e);process.exitCode=1});
