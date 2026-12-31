// Use calendar dates directly so another browser timezone cannot shift a session.
function sessionDates(id,dates,selected,shortcut){
 const trigger=el(id);
 trigger.value=selected||'';
 trigger.textContent=selected||shortcut;
 trigger.disabled=!dates.length;
 trigger.onclick=()=>{
  const allowed=new Set(dates),months=[...new Set(dates.map(d=>d.slice(0,7)))].sort();
  const active=selected||[...dates].sort().at(-1);
  let index=months.indexOf(active.slice(0,7));
  const dialog=document.createElement('dialog');
  dialog.className='sessionCalendar';
  dialog.setAttribute('aria-label',trigger.getAttribute('aria-label'));
  dialog.innerHTML='<div class="row"><button aria-label="Previous month">‹</button><strong aria-live="polite"></strong><button aria-label="Next month">›</button></div><div class="dates"></div><div class="row"><button></button><button>Cancel</button></div>';
  const [prev,next,reset,cancel]=dialog.querySelectorAll('button'),grid=dialog.querySelector('.dates');
  function choose(value){
   dialog.close();
   trigger.value=value;trigger.textContent=value||shortcut;
   trigger.dispatchEvent(new Event('change'));
  }
  function render(){
   const month=months[index],first=new Date(month+'-01T00:00:00Z');
   dialog.querySelector('strong').textContent=first.toLocaleDateString('en-GB',{month:'long',year:'numeric',timeZone:'UTC'});
   prev.disabled=index===0;next.disabled=index===months.length-1;
   grid.replaceChildren();
   for(const name of ['Mo','Tu','We','Th','Fr','Sa','Su']){
    const label=document.createElement('small');label.textContent=name;grid.append(label);
   }
   const count=new Date(Date.UTC(first.getUTCFullYear(),first.getUTCMonth()+1,0)).getUTCDate();
   for(let n=1;n<=count;n++){
    const date=month+'-'+String(n).padStart(2,'0'),button=document.createElement('button');
    button.textContent=n;button.disabled=!allowed.has(date);
    button.setAttribute('aria-label',date);button.setAttribute('aria-pressed',date===active);
    if(n===1)button.style.gridColumn=first.getUTCDay()||7;
    button.onclick=()=>choose(date);grid.append(button);
   }
  }
  prev.onclick=()=>{index--;render()};next.onclick=()=>{index++;render()};
  reset.textContent=shortcut;reset.onclick=()=>choose('');
  cancel.onclick=()=>dialog.close();dialog.onclick=e=>{if(e.target===dialog)dialog.close()};
  dialog.onclose=()=>{dialog.remove();trigger.focus()};
  document.body.append(dialog);render();dialog.showModal();
  grid.querySelector('[aria-pressed=true]')?.focus();
 };
}

// Both panels share a real minute axis. Never interpolate across a missing minute.
function minuteChart(id, forward=false){
 const root=el(id);
 root.innerHTML='<div class="chartTools"><div>'+(forward?'<strong>Recorded · IST</strong>':
   '<button data-mode="line">Line</button><button data-mode="candles">Candles</button>')+
   '</div><div><button data-zoom="out" aria-label="Zoom out">−</button><button data-zoom="in" aria-label="Zoom in">+</button><button data-zoom="all">Full session</button></div></div>'+
   '<div class="chartValue"></div><div class="minuteChart" tabindex="0" role="group"><canvas></canvas><div class="chartTip" role="tooltip" hidden></div></div>'+
   '<small class="chartHelp">Hover or tap to inspect · Drag to pan · Use + / − to zoom and arrow keys to move</small><p class="empty"></p>';
 const get=s=>root.querySelector(s),box=get('.minuteChart'),tip=get('.chartTip'),readout=get('.chartValue'),
       canvas=get('canvas'),ctx=canvas.getContext('2d');
 box.setAttribute('aria-label',forward?'NIFTY and worker signal history':'NIFTY one-minute price chart');
 readout.setAttribute('aria-live','polite');
 canvas.style.height=(forward?330:248)+'px';
 let day,rows=[],start=0,span=0,focus=null,drag=null,mode='line',step=1,first=0;
 if(!forward&&chartOnly&&chartQuery.get('view')==='candles')mode='candles';
 if(!forward&&!chartOnly){
  const dialog=el('chartDialog'),tools=get('.chartTools');
  tools.insertAdjacentHTML('beforeend','<div><button data-expand aria-haspopup="dialog">⛶ Expand</button><button data-popout title="Open chart in a separate window">↗ Pop out</button></div>');
  get('[data-expand]').onclick=()=>{
   put('expandedTitle','NIFTY 50 · '+day);
   dialog.append(root);dialog.showModal();box.focus();draw();
  };
  el('closeChart').onclick=()=>dialog.close();
  dialog.onclose=()=>{el('chartHome').append(root);get('[data-expand]').focus();draw()};
  get('[data-popout]').onclick=()=>{
   const url=new URL(location.pathname,location.origin);
   url.searchParams.set('chart',day);url.searchParams.set('view',mode);
   window.open(url,'_blank','popup,noopener,width=1160,height=780');
  };
 }
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
 const price=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2}):'—';
 const score=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(3):'—';
 const time=i=>clock(first+60000*i).slice(0,5);
 const x=i=>6+(i-start+.5)*step;
 const index=e=>clamp(start+Math.floor((e.clientX-box.getBoundingClientRect().left-6)/step),start,start+span-1);
 function describe(i){
  const r=rows[i],items=[[time(i)+' IST','']];
  if(!r)items.push(['No observation','']);
  else if(forward)items.push(['NIFTY',price(r.spot)],['Score',score(r.score)],[r.action||'','']);
  else items.push(['Open',price(r.open)],['High',price(r.high)],['Low',price(r.low)],['Close',price(r.close)],
                  [r.samples+' samples'+(r.forming?' · In progress':''),'']);
  return items;
 }
 function draw(){
  const w=box.clientWidth,height=canvas.clientHeight;
  if(!w||!rows.length)return;
  const scale=window.devicePixelRatio||1,style=getComputedStyle(root),color=k=>style.getPropertyValue('--'+k).trim();
  canvas.width=Math.round(w*scale);canvas.height=Math.round(height*scale);
  ctx.scale(scale,scale);ctx.font='12px system-ui';ctx.textBaseline='middle';
  const right=w-76,visible=rows.slice(start,start+span);
  step=(right-6)/span;
  function line(a,b,c,d,ink,width=1,dash=[]){
   ctx.beginPath();ctx.setLineDash(dash);ctx.strokeStyle=color(ink);ctx.lineWidth=width;
   ctx.moveTo(a,b);ctx.lineTo(c,d);ctx.stroke();
  }
  function label(value,a,b,ink='muted',align='left'){
   ctx.textAlign=align;ctx.fillStyle=color(ink);ctx.fillText(value,a,b);
  }
  function panel(top,bottom,isScore){
   const key=isScore?'score':forward?'spot':'close';
   const vals=visible.flatMap(r=>!r?[]:forward?[r[key]]:[r.low,r.high]).filter(Number.isFinite);
   if(!vals.length){label(isScore?'No recorded scores':'No observations',w/2,(top+bottom)/2,'muted','center');return}
   const min=Math.min(...vals),max=Math.max(...vals),pad=Math.max(.01,(max-min)*.07);
   const bound=Math.max(.1,...vals.map(Math.abs))*1.08;
   const lo=isScore?-bound:min-pad,hi=isScore?bound:max+pad;
   const y=v=>bottom-(v-lo)*(bottom-top)/(hi-lo);
   for(let j=0;j<=4;j++){
    const v=lo+(hi-lo)*j/4,pos=y(v);
    line(6,pos,right,pos,isScore&&j===2?'muted':'line',1,[3,4]);
    label(isScore?v.toFixed(2):price(v),w-2,pos,'muted','right');
   }
   let prev=null;
   for(let i=start;i<start+span;i++){
    const r=rows[i],v=r?.[key];
    if(!Number.isFinite(v)){prev=null;continue}
    const px=x(i),py=y(v),tone=isScore?(v>=0?'blue':'purple'):'mint';
    if(mode==='candles'){
     const ink=r.close>=r.open?'mint':'accent',size=Math.max(1,step*.7);
     line(px,y(r.high),px,y(r.low),ink);
     ctx.fillStyle=color(ink);ctx.fillRect(px-size/2,Math.min(y(r.close),y(r.open)),size,Math.max(1,Math.abs(y(r.close)-y(r.open))));
    }else{
     if(prev)line(...prev,px,py,tone,1.8);
     if(!prev||i===focus||i===start+span-1||step>14){
      ctx.fillStyle=color(tone);ctx.beginPath();ctx.arc(px,py,i===focus?4:2,0,Math.PI*2);ctx.fill();
     }
     prev=[px,py];
    }
   }
  }
  if(forward){
   label('NIFTY 50',6,11,'mint');panel(30,145,false);
   label('Worker score',6,172,'blue');panel(192,295,true);
  }else panel(12,height-35,false);
  const ticks=Math.min(span,Math.max(2,Math.floor(right/78)));
  for(let j=0;j<ticks;j++){
   const i=start+Math.round(j*(span-1)/Math.max(1,ticks-1));
   label(time(i),x(i),height-11,'muted',j===0?'left':j===ticks-1?'right':'center');
  }
  const i=focus??start+span-1,items=describe(i);
  readout.replaceChildren(...items.map(([name,value])=>{
   const s=document.createElement('span'),b=document.createElement('b');s.textContent=name+' ';b.textContent=value;s.append(b);return s;
  }));
  tip.hidden=focus===null;
  if(focus!==null){
   line(x(i),4,x(i),height-29,'amber',1,[4,3]);
   tip.textContent=items.map(pair=>pair.join(' ')).join('\n');
   tip.style.left=clamp(x(i)>right/2?x(i)-tip.offsetWidth-12:x(i)+12,0,Math.max(0,w-tip.offsetWidth))+'px';
   tip.style.top='10px';
  }
  get('[data-zoom=in]').disabled=span<=5;
  get('[data-zoom=out]').disabled=get('[data-zoom=all]').disabled=span===rows.length;
  for(const button of root.querySelectorAll('[data-mode]'))button.setAttribute('aria-pressed',button.dataset.mode===mode);
 }
 function zoom(action,anchor=focus??start+Math.floor(span/2)){
  if(!rows.length)return;
  const size=action==='all'?rows.length:Math.min(rows.length,Math.max(5,Math.round(span*(action==='in' ? .6 : 1.67))));
  start=clamp(Math.round(anchor-(anchor-start)*size/span),0,rows.length-size);
  span=size;focus=null;draw();
 }
 for(const button of root.querySelectorAll('[data-zoom]'))button.onclick=()=>zoom(button.dataset.zoom);
 for(const button of root.querySelectorAll('[data-mode]'))button.onclick=()=>{mode=button.dataset.mode;draw()};
 box.onwheel=e=>{
  if(!e.deltaY||e.ctrlKey)return;
  const action=e.deltaY<0?'in':'out';
  if(get('[data-zoom='+action+']').disabled)return;
  e.preventDefault();zoom(action,index(e));
 };
 box.onpointerdown=e=>{
  if(!rows.length)return;
  box.setPointerCapture(e.pointerId);drag={at:e.clientX,start};focus=index(e);draw();
 };
 box.onpointermove=e=>{
  if(drag&&Math.abs(e.clientX-drag.at)>4&&span<rows.length){
   start=clamp(drag.start+Math.round((drag.at-e.clientX)/step),0,rows.length-span);focus=null;
  }else focus=index(e);
  draw();
 };
 box.onlostpointercapture=()=>{drag=null};
 box.onpointerleave=e=>{if(!drag&&e.pointerType==='mouse'){focus=null;draw()}};
 box.onblur=()=>{focus=null;draw()};
 box.onkeydown=e=>{
  if(['+','=','-'].includes(e.key))zoom(e.key==='-'?'out':'in');
  else if(e.key==='Escape'){focus=null;draw()}
  else if(['ArrowLeft','ArrowRight'].includes(e.key)){
   focus=clamp((focus??start+span-1)+(e.key==='ArrowLeft'?-1:1),0,rows.length-1);
   start=clamp(start,focus-span+1,focus);draw();
  }else return;
  e.preventDefault();
 };
 new ResizeObserver(draw).observe(box);
 new MutationObserver(draw).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
 return {update(date,data){
  const minutes=new Map(data.map(r=>[Math.floor(Date.parse(r.at)/60000),r]));
  const from=Math.min(...minutes.keys()),to=Math.max(...minutes.keys());
  const next=minutes.size?Array.from({length:to-from+1},(_,i)=>minutes.get(from+i)):[];
  if(day!==date||first!==from*60000||span===rows.length||!next.length){
   start=0;span=next.length;focus=null;
  }else{
   span=Math.min(span,next.length);start=Math.min(start,next.length-span);
   if(focus>=next.length)focus=null;
  }
  day=date;first=from*60000;rows=next;
  for(const child of root.children)child.hidden=child.matches('.empty')?!!rows.length:!rows.length;
  get('.empty').textContent=rows.length?'':forward?'No worker decisions recorded for this session.':'No index observations yet.';
  draw();
 }};
}

let forwardRequest=0;
async function loadForward(){
 if(location.hash!=='#signals')return;
 const version=++forwardRequest,select=el('forwardDay'),day=select.value;
 try{
  const response=await api('/api/operations'+(day?'?day='+encodeURIComponent(day):''),{cache:'no-store',signal:AbortSignal.timeout(10000)});
  if(!response.ok)throw Error();
  const data=await response.json();
  if(version!==forwardRequest)return;
  sessionDates('forwardDay',data.days,day,'Latest session');
  const rows=(data.timeline?.rows||[]).filter(r=>r.decision??(r.action==='OBSERVE'||r.score!=null));
  forwardChart.update(data.day,rows);
  put('forwardStatus',data.timeline?data.day+' · '+rows.filter(r=>Number.isFinite(r.score)).length+' scored decisions · Updated '+clock(data.timeline.generated_at)+' IST':'');
 }catch{
  if(version===forwardRequest){forwardChart.update('',[]);put('forwardStatus','Worker history unavailable.')}
 }
}
function initForward(){
 el('forwardDay').onchange=()=>{forwardChart.update('',[]);loadForward()};
 setInterval(loadForward,60000);
}

function renderBrokerCharts(report){
 const rows=report?.series||[];
 el('brokerCharts').hidden=!rows.length;
 put('brokerStamp',rows.length?'5-minute intervals · Updated '+clock(report.generated_at)+' IST':'No timing report for this session.');
 if(!rows.length)return;
 const total=k=>rows.reduce((sum,r)=>sum+(r[k]||0),0), count=total('matched');
 put('brokerCount',count?fmt(total('either'))+' of '+fmt(count)+' matched books exceeded tolerance on either side ('+fmt(100*total('either')/count)+'%).':'No matched books.');
 const first=Date.parse(rows[0].at),last=Date.parse(rows.at(-1).at);
 const x=r=>first===last?250:49+412*(Date.parse(r.at)-first)/(last-first);
 function plot(id,keys,labels,percent){
  const value=(r,k)=>!Number.isFinite(r[k])?null:!percent?r[k]:r.matched?100*r[k]/r.matched:null;
  const values=rows.flatMap(r=>keys.map(k=>value(r,k))).filter(Number.isFinite);
  if(!values.length){put(id,'No measurements');return}
  const ceiling=Math.max(1,Math.ceil(Math.max(...values))), y=v=>148-132*v/ceiling;
  const colors=['mint','blue','amber','purple'];
  let svg='<svg viewBox="0 0 500 182" width="100%" role="img" aria-label="'+labels.join(', ')+'" fill="var(--muted)" font-size="13">';
  for(const v of [0,ceiling/2,ceiling])
   svg+='<text x="43" y="'+(y(v)+4)+'" text-anchor="end">'+fmt(v)+(percent?'%':'')+'</text><path stroke="var(--line)" d="M49 '+y(v)+'h412"/>';
  for(const r of first===last?[rows[0]]:[rows[0],rows.at(-1)])
   svg+='<text x="'+x(r)+'" y="173" text-anchor="middle">'+clock(r.at).slice(0,5)+'</text>';
  keys.forEach((k,i)=>{
   let prev=null;
   svg+='<g stroke="var(--'+colors[i]+')" stroke-width="2">';
   for(const r of rows){
    const v=value(r,k);
    if(v===null){prev=null;continue}
    if(prev&&Date.parse(r.at)-Date.parse(prev.at)<=300000)
     svg+='<path d="M'+x(prev)+' '+y(value(prev,k))+'L'+x(r)+' '+y(v)+'"/>';
    svg+='<circle cx="'+x(r)+'" cy="'+y(v)+'" r="1.4"/>';
    prev=r;
   }
   svg+='</g>';
  });
  const width=Math.min(40,412*300000/Math.max(300000,last-first));
  for(const r of rows){
   const tip=keys.map((k,i)=>labels[i]+' '+fmt(value(r,k))+(percent?'%':' ms')).join(' · ');
   svg+='<rect x="'+(x(r)-width/2)+'" width="'+width+'" height="155" fill="transparent"><title>'+clock(r.at)+' IST · '+tip+' · '+fmt(r.matched)+' matched</title></rect>';
  }
  el(id).innerHTML=svg+'</svg>'+labels.map((label,i)=>'<small style="color:var(--'+colors[i]+')">● '+label+'</small>').join(' &nbsp; ');
 }
 plot('brokerTiming',['age_ms','request_ms','skew_ms'],['Groww age','INDmoney request','Receipt gap'],false);
 plot('brokerPrices',['bid','ask','mid','either'],['Bid','Ask','Midpoint','Either side'],true);
}
