/* Packaged desktop acceptance with an original synthetic activity. */
const assert=require('node:assert/strict');
const {spawn,execFileSync}=require('node:child_process');
const {once}=require('node:events');
const fs=require('node:fs/promises');
const path=require('node:path');
const os=require('node:os');
const net=require('node:net');
const {setTimeout:delay}=require('node:timers/promises');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'..');
async function wait(fn,label){for(let i=0;i<300;i++){const result=await fn();if(result)return result;await delay(80)}throw Error('Timeout: '+label)}
async function stop(p){if(!p||p.exitCode!==null||p.signalCode!==null)return;const exited=once(p,'exit');p.kill('SIGTERM');const t=setTimeout(()=>p.kill('SIGKILL'),3000);try{await exited}finally{clearTimeout(t)}}
(async()=>{
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),'pt-packaged-activity-'));
 const state=path.join(dir,'lab.json'),ready=path.join(dir,'ready.json');
 const bin=process.env.PT_LINUX_APP;if(!bin)throw Error('PT_LINUX_APP is required');
 let engine,desktop,browser;
 try{
  execFileSync('python3',['-c',"import sys;sys.path.insert(0,'tests');from test_activity_interoperability import ActivityImportTests;from netsim.lab_import import import_pkt;import_pkt(ActivityImportTests().synthetic_activity(),filename='Demo CCNA.pka')[0].save(sys.argv[1])",state],{cwd:root});
  const env={...process.env,XDG_DATA_HOME:path.join(dir,'data'),XDG_CACHE_HOME:path.join(dir,'cache'),XDG_CONFIG_HOME:path.join(dir,'config')};delete env.PACKETTRACKER_BACKUPS;
  engine=spawn(bin,['--server','--port','0','--state',state,'--ready-file',ready],{cwd:root,env,stdio:'ignore'});
  const info=await wait(async()=>{if(engine.exitCode!==null)throw Error('engine exited');try{return JSON.parse(await fs.readFile(ready,'utf8'))}catch{return false}},'engine');
  const socket=net.createServer().listen(0,'127.0.0.1');await once(socket,'listening');const debug='127.0.0.1:'+socket.address().port;await new Promise(r=>socket.close(r));
  desktop=spawn(bin,['--url','http://127.0.0.1:'+info.port],{cwd:root,env:{...env,QTWEBENGINE_REMOTE_DEBUGGING:debug},stdio:'ignore'});
  await wait(async()=>{if(desktop.exitCode!==null)throw Error('desktop exited');try{return (await fetch('http://'+debug+'/json/version')).ok}catch{return false}},'Qt debug');
  browser=await chromium.connectOverCDP('http://'+debug,{noDefaults:true});
  const context=browser.contexts()[0],main=await wait(()=>context.pages().find(p=>p.url().includes(':'+info.port)),'main');
  await main.locator('#activityBtn').waitFor();
  const width=await main.locator('#workspace').evaluate(e=>e.clientWidth);
  await main.locator('#activityBtn').click();
  let activity=await wait(()=>context.pages().find(p=>p.url().includes('/activity.html')),'popup');
  await activity.locator('#ptActivityNext').click();
  await activity.locator('#ptActivityReview').check();
  await activity.getByText('Study progress saved.',{exact:true}).waitFor();
  assert.equal(await main.locator('#workspace').evaluate(e=>e.clientWidth),width);
  assert.equal(await main.locator('#ptActivity').count(),0);
  await activity.locator('#ptActivityCheck').click();
  await activity.locator('#ptActivityStatus').filter({hasText:'Checked current configuration'}).waitFor();
  await main.locator('#activityBtn').click();
  await delay(200);
  assert.equal(context.pages().filter(p=>p.url().includes('/activity.html')).length,1);
  await activity.locator('#ptActivityClose').click();
  await wait(()=>!context.pages().some(p=>p.url().includes('/activity.html')),'close');
  await main.locator('#activityBtn').click();
  activity=await wait(()=>context.pages().find(p=>p.url().includes('/activity.html')),'reopen');
  await activity.getByText('Section 2 of 2',{exact:true}).waitFor();
  assert.equal(await activity.locator('#ptActivityReview').isChecked(),true);
  console.log('PASS: packaged Qt independent activity window, check, close and reopen; workspace unchanged');
 }finally{if(browser)await browser.close().catch(()=>{});await stop(desktop);await stop(engine);await fs.rm(dir,{recursive:true,force:true})}
})().catch(e=>{console.error(e);process.exitCode=1});
