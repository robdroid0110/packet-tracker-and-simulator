/* Independent activity window. Imported instructions remain inert plain text. */
(() => {
 'use strict';
 const get=id=>document.getElementById(id);
 const key='packet-tracker.activity.view.v1';
 let report=null,index=0,busy=false,resetPending=new URLSearchParams(location.search).has('reset');
 const reading=get('ptActivityText');
 function remember(){
  if(!report)return;
  try{localStorage.setItem(key,JSON.stringify({id:report.activity_id,index,scroll:reading.scrollTop}))}catch{}
 }
 function saved(){
  try{return JSON.parse(localStorage.getItem(key)||'null')}catch{return null}
 }
 function message(text,error=false){
  const el=get('ptActivityStatus');el.textContent=text;el.classList.toggle('error',error);
 }
 async function endpoint(body){
  const response=await fetch(body?'/api/activity/action':'/api/activity',body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:undefined);
  const result=await response.json();
  if(!response.ok||result.ok===false)throw Error(result.error||'Activity operation failed');
  return result.activity;
 }
 function controls(){
  const page=report?.pages[index];
  get('ptActivityReview').disabled=busy||!page;
  get('ptActivityPrevious').disabled=!page||index===0;
  get('ptActivityNext').disabled=!page||index>=report.pages.length-1;
  get('ptActivityCheck').disabled=busy||!report;
 }
 function render(scroll=reading.scrollTop){
  if(!report){
   get('ptActivityTitle').textContent='No learning activity loaded';
   get('ptActivityVersion').textContent='';
   for(const id of ['ptActivityPageCount','ptActivityReviewed','ptActivityCheckCount'])get(id).textContent='—';
   get('ptActivityMeter').value=0;get('ptActivityPosition').textContent='';
   get('ptActivityHeading').textContent='Open a .pka activity';
   reading.textContent='Open an activity in the main Packet Tracker window, then click Activity.';
   get('ptActivityPages').replaceChildren();get('ptActivityReview').checked=false;controls();return;
  }
  index=Math.max(0,Math.min(index,report.pages.length-1));
  get('ptActivityTitle').textContent=report.title;
  document.title=report.title+' — Learning activity';
  get('ptActivityVersion').textContent=report.source_version?'Source format '+report.source_version:'';
  get('ptActivityPageCount').textContent=report.total_pages+' sections';
  get('ptActivityReviewed').textContent=report.reviewed_pages+' / '+report.total_pages+' reviewed';
  get('ptActivityCheckCount').textContent=report.supported_passed+' / '+report.supported_checks+' matched';
  const meter=get('ptActivityMeter');meter.max=Math.max(1,report.supported_checks);meter.value=report.supported_passed;
  const nav=get('ptActivityPages'),top=nav.scrollTop,left=nav.scrollLeft;
  nav.replaceChildren();
  report.pages.forEach((page,i)=>{
   const item=document.createElement('button');item.type='button';
   const label=document.createElement('span');label.textContent=(i+1)+'. '+page.title;
   const mark=document.createElement('span');mark.className='pt-section-mark';mark.textContent=report.completed_pages.includes(i)?'✓':'';
   item.append(label,mark);item.classList.toggle('active',i===index);
   if(i===index)item.setAttribute('aria-current','step');
   item.onclick=()=>{index=i;render(0);remember()};
   nav.append(item);
  });
  nav.scrollTop=top;nav.scrollLeft=left;
  nav.querySelector('.active')?.scrollIntoView({block:'nearest',inline:'nearest'});
  const page=report.pages[index];
  get('ptActivityPosition').textContent=page?'Section '+(index+1)+' of '+report.total_pages:'';
  get('ptActivityHeading').textContent=page?.title||'No instruction pages';
  reading.textContent=page?.text||'This activity has no readable instruction pages.';
  reading.scrollTop=scroll;
  get('ptActivityReview').checked=report.completed_pages.includes(index);
  controls();
 }
 function update(next,reset=false){
  const changed=next?.activity_id!==report?.activity_id;
  const scroll=reading.scrollTop;
  if(!next){remember();report=null;render();return}
  if(changed||reset||!report){
   message('');remember();report=next;
   const view=reset?null:saved();
   index=view?.id===report.activity_id&&Number.isInteger(view.index)?view.index:0;
   render(view?.id===report.activity_id&&Number.isFinite(view.scroll)?Math.max(0,view.scroll):0);
   remember();return;
  }
  // Avoid replacing reading text or focused navigation controls on idle refresh.
  const same=next.supported_passed===report.supported_passed&&next.supported_unavailable===report.supported_unavailable&&
   JSON.stringify(next.completed_pages)===JSON.stringify(report.completed_pages);
  report=next;if(!same)render(scroll);
 }
 async function refresh(){
  if(busy)return;
  busy=true;controls();
  let loaded=false;
  try{
   const next=await endpoint();loaded=true;
   const reset=resetPending;resetPending=false;update(next,reset);
   if(!next)message('No activity is currently loaded.');
   else if(get('ptActivityStatus').classList.contains('error'))message('');
  }catch(err){message(err.message,true)}
  finally{busy=false;controls();if(loaded&&resetPending)queueMicrotask(refresh)}
 }
 async function action(body){
  if(busy||!report)return;
  busy=true;controls();
  try{
   const next=await endpoint({...body,activity_id:report.activity_id});
   update(next);
   if(body.action==='check_work'){
    message('Checked current configuration · '+next.supported_passed+' matched, '+(next.supported_checks-next.supported_passed-next.supported_unavailable)+' not matched, '+next.supported_unavailable+' unavailable.');
   }else message('Study progress saved.');
  }catch(err){message(err.message,true);if(report)get('ptActivityReview').checked=report.completed_pages.includes(index)}
  finally{busy=false;controls();if(resetPending)refresh()}
 }
 get('ptActivityPrevious').onclick=()=>{index--;render(0);remember()};
 get('ptActivityNext').onclick=()=>{index++;render(0);remember()};
 get('ptActivityReview').onchange=()=>action({action:'mark_page',page:index,reviewed:get('ptActivityReview').checked});
 get('ptActivityCheck').onclick=()=>action({action:'check_work'});
 get('ptActivityClose').onclick=()=>{remember();window.close()};
 reading.addEventListener('scroll',remember,{passive:true});
 window.addEventListener('pagehide',remember);
 window.addEventListener('focus',refresh);
 window.addEventListener('message',event=>{
  if(event.origin!==location.origin||event.source!==window.opener||event.data?.type!=='pt-activity-refresh')return;
  resetPending=resetPending||event.data.reset===true;refresh();
 });
 setInterval(()=>{if(!document.hidden)refresh()},5000);
 refresh();
})();
