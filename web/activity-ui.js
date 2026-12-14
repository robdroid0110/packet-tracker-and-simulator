/* Open the activity in a real browser/desktop window, sharing the local engine. */
(() => {
 'use strict';
 const button=document.getElementById('activityBtn');
 const exportButton=document.getElementById('savePktBtn');
 let popup=null;
 async function endpoint(path,body){
  const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const result=await response.json();
  if(!response.ok||result.ok===false)throw Error(result.error||'Activity operation failed');
  return result;
 }
 function refresh(){
  const active=!!state?.activity;
  button.hidden=!active;button.disabled=!active;
  if(!active&&popup&&!popup.closed){popup.close();popup=null}
  button.setAttribute('aria-expanded',String(!!(popup&&!popup.closed)));
  exportButton.title=active?'Export network only; activity study progress requires native JSON':'Export network-only PKT';
  return active;
 }
 async function open({reset=false}={}){
  if(!refresh())return;
  if(popup&&!popup.closed){
   popup.postMessage({type:'pt-activity-refresh',reset},location.origin);
   popup.focus();
  }else{
   popup=window.open('/activity.html'+(reset?'?reset=1':''),'packet-tracker-activity',
     'popup=yes,width=920,height=720,resizable=yes,scrollbars=yes');
   if(!popup){status('Activity window was blocked. Click Activity in the toolbar to open it.');return}
   popup.focus();
  }
  refresh();
 }
 function close(){if(popup&&!popup.closed)popup.close();popup=null;refresh()}
 button.onclick=()=>open().catch(err=>status(err.message));
 window.addEventListener('pagehide',()=>{if(popup&&!popup.closed)popup.close()});
 exportButton.onclick=async()=>{
  try{
   const message=state?.activity
    ?'Exports network only. Your instructions and study progress will NOT be included in .pkt. Save native JSON to preserve them. Exported .pkt compatibility with official Cisco Packet Tracer is NOT verified. Continue?'
    :'Export the network as an experimental legacy .pkt file? Official Cisco Packet Tracer compatibility is NOT verified; it may refuse to open this file. Keep a native JSON copy.';
   if(!confirm(message))return;
   const result=await endpoint('/api/lab/export',{format:'pkt'});
   const decoded=atob(result.data);
   const bytes=new Uint8Array(decoded.length);
   for(let i=0;i<decoded.length;i++)bytes[i]=decoded.charCodeAt(i);
   const blob=new Blob([bytes],{type:'application/octet-stream'});
   const url=URL.createObjectURL(blob);
   const anchor=document.createElement('a');
   anchor.href=url;anchor.download='packet-tracker-export.pkt';
   document.body.append(anchor);anchor.click();anchor.remove();
   setTimeout(()=>URL.revokeObjectURL(url),60000);
   status('Experimental network-only PKT exported; retain native JSON.');
   if(result.warnings?.length)alert(result.warnings.slice(0,8).join('\n'));
  }catch(error){alert('PKT export failed: '+error.message)}
 };
 if(window.ptInitialReady)window.ptInitialReady.then(refresh).catch(()=>{});
 setInterval(refresh,1500);
 window.PacketTrackerActivity={open,refresh,close};
})();
