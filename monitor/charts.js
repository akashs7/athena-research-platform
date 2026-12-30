// Both panels share a real minute axis. Never interpolate across a missing minute.
function minuteChart(id, forward=false){
 const root=el(id);
 root.innerHTML='<div class="chartTools"><div>'+(forward?'<strong>Recorded · IST</strong>':
   '<button data-mode="line">Line</button><button data-mode="candles">Candles</button>')+
   '</div><div><button data-zoom="out" aria-label="Zoom out">−</button><button data-zoom="in" aria-label="Zoom in">+</button><button data-zoom="all">Full session</button></div></div>'+
   '<div class="chartValue"></div><div class="minuteChart" tabindex="0" role="group"><canvas></canvas><div class="chartTip" role="tooltip" hidden></div></div>'+
   '<small class="chartHelp">Hover or tap to inspect · Drag to pan · Use + / − to zoom and arrow keys to move</small><p class="empty"></p>';
 const get=s=>root.querySelector(s),box=get('.minuteChart'),tip=get('.chartTip'),readout=get('.chartValue'),
       canvas=get('canvas'),ctx=canvas.getContext('2d'),height=forward?330:248;
 box.setAttribute('aria-label',forward?'NIFTY and worker signal history':'NIFTY one-minute price chart');
 readout.setAttribute('aria-live','polite');
 canvas.style.height=height+'px';
 let day,rows=[],start=0,span=0,focus=null,drag=null,mode='line',step=1,first=0;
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
  const w=box.clientWidth;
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
  select.replaceChildren(new Option('Latest session',''),...data.days.map(d=>new Option(d,d)));
  select.value=day;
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
