(() => {
  if (document.documentElement.classList.contains('pt-device-only')) return;
  const dialog=document.createElement('dialog');
  dialog.className='cyber-range-dialog ai-connect-dialog';
  dialog.innerHTML='<form method="dialog"><button class="cyber-close" aria-label="Close">×</button></form><h2>Connect AI agent</h2><p>Choose where your AI client runs. The connection exposes only supported simulated network tools, not your computer.</p><label>Connection <select id="aiMode"><option value="local">Local AI client</option><option value="remote">Remote AI client · Tailscale Funnel (preview)</option></select></label><label><input id="aiWrite" type="checkbox">Allow simulated configuration changes and probes</label><p id="aiStatus" role="status"></p><section id="aiLocal"><h3>Local connection</h3><p id="aiLocalPort"></p><label>Client <select id="aiClient"><option value="codex">Codex CLI</option><option value="claude">Claude Code</option><option value="json">Other stdio MCP client</option></select></label><textarea id="aiConfig" readonly rows="5" aria-label="Client setup configuration"></textarea><button id="aiCopyConfig">Copy setup</button><p>Run the command once or add the JSON entry to your client. The client launches the adapter automatically. Existing client settings are not changed by Packet Tracker.</p></section><section id="aiRemote" hidden><h3>Global connection</h3><p id="aiPrerequisites"></p><p><a href="https://tailscale.com/download" target="_blank" rel="noopener noreferrer">Install Tailscale</a> · <a href="https://login.tailscale.com/admin" target="_blank" rel="noopener noreferrer">Tailscale account and settings</a> · <a href="https://tailscale.com/docs/features/tailscale-funnel" target="_blank" rel="noopener noreferrer">Funnel setup</a></p><p>Sign in using the Tailscale application first. This preview uses a dedicated foreground HTTPS route; existing routes are not reset. OAuth approval is required. Closing the simulator server or stopping remote access revokes this session. Do not share your pairing code.</p><button id="aiStart">Start remote connection</button> <button id="aiStop" disabled>Disconnect and revoke</button><p id="aiRemoteStatus"></p><label for="aiURL">MCP server URL</label><textarea id="aiURL" readonly rows="2"></textarea><button id="aiCopyURL" disabled>Copy URL</button> <a href="https://chatgpt.com/plugins" target="_blank" rel="noopener noreferrer">Open ChatGPT Plugins</a><p>In a supported ChatGPT account, add a custom MCP server using this HTTPS URL and OAuth. During authorisation, return here to generate a one-time pairing code and enter it only on the Packet Tracker consent page.</p><button id="aiPair" disabled>Generate pairing code</button><textarea id="aiCode" readonly rows="2" aria-label="One-time pairing code" placeholder="Pairing code is not generated yet"></textarea><button id="aiCopyCode" disabled>Copy pairing code</button><p>Remote sessions are experimental. OAuth credentials are held in memory; restarting the server requires pairing again. Live ChatGPT compatibility is not yet verified.</p></section><button id="aiRefresh">Refresh connection status</button>';
  document.body.append(dialog);
  const el=id=>dialog.querySelector('#'+id);
  let state=null,local=null,busy=false,timer=null,codeTimer=null;
  const investigation=document.createElement('label'),includeInvestigation=document.createElement('input');
  includeInvestigation.id='aiInvestigations';includeInvestigation.type='checkbox';
  investigation.append(includeInvestigation,document.createTextNode('Include SOC investigation tools'));
  el('aiConfig').before(investigation);
  const ids=['aiMode','aiWrite','aiInvestigations','aiClient','aiStart','aiStop','aiPair','aiRefresh'];
  function show(){const remote=el('aiMode').value==='remote';el('aiLocal').hidden=remote;el('aiRemote').hidden=!remote;updateButtons();}
  function renderLocal(){if(!local)return;const type=el('aiClient').value;el('aiConfig').value=type==='json'?JSON.stringify(local.config,null,2):local[type];el('aiLocalPort').textContent='Simulator port '+local.simulator_port+' · '+(local.sdk_available?'MCP SDK detected':'MCP SDK missing; install the Python SDK first.');}
  function clearCode(){clearTimeout(codeTimer);el('aiCode').value='';el('aiCopyCode').disabled=true;}
  function updateButtons(){
    const r=state?.remote,ts=state?.tailscale,active=r&&r.state!=='off';
    for(const id of ids)el(id).disabled=busy;
    el('aiWrite').disabled=busy||(el('aiMode').value==='remote'&&!!active);
    el('aiStart').disabled=busy||!!active||!ts?.signed_in||!ts?.sdk_available;
    el('aiStop').disabled=busy||!active;el('aiPair').disabled=busy||r?.state!=='ready';
    el('aiCopyURL').disabled=!el('aiURL').value;el('aiCopyConfig').disabled=!el('aiConfig').value;
  }
  function render(){
    const ts=state.tailscale,r=state.remote;
    el('aiPrerequisites').textContent=(ts.installed?'Tailscale installed':'Tailscale not installed')+' · '+(ts.signed_in?'Signed in':'Sign-in required')+' · '+(ts.sdk_available?'Remote SDK available':'MCP SDK 2.x and uvicorn required');
    el('aiRemoteStatus').textContent=r.state==='ready'?'Funnel route configured · '+(r.write?'Write enabled':'Read only'):r.state==='starting'?'Starting Funnel; refresh after completing any Tailscale approval.':'Remote access off'+(r.message?' · '+r.message:'');
    el('aiURL').value=r.url||'';
    if(r.state==='off')clearCode();
    if(r.state!=='off'&&el('aiMode').value==='remote')el('aiWrite').checked=r.write;
    updateButtons();
  }
  async function fetchJSON(body){
    const response=await fetch(body?'/api/ai-connection/action':'/api/ai-connection',body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
    const data=await response.json();if(!response.ok||!data.ok)throw Error(data.error||'Connection request failed');return data;
  }
  async function run(fn,quiet=false){
    if(busy)return;busy=true;updateButtons();if(!quiet)el('aiStatus').textContent='Working…';
    try{await fn();if(!quiet)el('aiStatus').textContent='Ready';}
    catch(e){el('aiStatus').textContent=e.message;}
    finally{busy=false;updateButtons();}
  }
  async function refresh(){state=await fetchJSON();render();if(!local)local=state.local;renderLocal();}
  async function configure(){local=await fetchJSON({action:'local_config',write:el('aiWrite').checked,investigations:includeInvestigation.checked});renderLocal();}
  async function copy(id){
    const field=el(id);if(!field.value)return;
    try{await navigator.clipboard.writeText(field.value);el('aiStatus').textContent='Copied';}
    catch(e){field.focus();field.select();el('aiStatus').textContent='Text selected. Press Ctrl+C to copy.';}
  }
  el('aiMode').onchange=()=>{show();if(el('aiMode').value==='remote'&&state)render();else run(configure);};
  el('aiClient').onchange=renderLocal;
  el('aiWrite').onchange=()=>{if(el('aiMode').value==='local')run(configure);};
  includeInvestigation.onchange=()=>run(configure);
  el('aiRefresh').onclick=()=>run(refresh);
  el('aiCopyConfig').onclick=()=>copy('aiConfig');el('aiCopyURL').onclick=()=>copy('aiURL');el('aiCopyCode').onclick=()=>copy('aiCode');
  el('aiStart').onclick=()=>{
    const write=el('aiWrite').checked;
    if(!confirm('Publish an authenticated Packet Tracker MCP endpoint through Tailscale Funnel? The endpoint is internet-accessible while enabled. '+(write?'Paired clients may modify this simulated lab.':'Paired clients may inspect this simulated lab.')))return;
    run(async()=>{await fetchJSON({action:'start_remote',write,confirm_public:true});await refresh();});
  };
  el('aiStop').onclick=()=>run(async()=>{await fetchJSON({action:'stop_remote'});clearCode();await refresh();});
  el('aiPair').onclick=()=>run(async()=>{
    const data=await fetchJSON({action:'pair'});clearCode();el('aiCode').value=data.code;el('aiCopyCode').disabled=false;
    codeTimer=setTimeout(clearCode,data.expires_in*1000);
  });
  document.getElementById('aiConnectBtn').onclick=()=>{dialog.showModal();show();run(async()=>{await refresh();if(el('aiMode').value==='local')await configure();});clearInterval(timer);timer=setInterval(()=>{if(dialog.open&&el('aiMode').value==='remote')run(refresh,true);},4000);};
  dialog.addEventListener('close',()=>{clearInterval(timer);clearCode();});
})();
