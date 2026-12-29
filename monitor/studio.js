// The studio reads replay responses only. Saved experiments never change worker rules.
const signalGuide = {
 ema_cross:['EMA spread','(EMA 20 − EMA 50) / last close. Positive when the fast average leads, negative when it trails.'],
 rsi_centered:['RSI momentum','(RSI 14 − 50) / 50. Positive when smoothed gains exceed losses and negative when losses dominate.'],
 macd_hist:['MACD histogram','Subtract the 9-period signal EMA from the 12/26 MACD line and divide by ATR 14. Positive means momentum is above its smoothed baseline.'],
 adx_strength:['ADX strength','ADX 14 / 100. Higher readings indicate a stronger trend in either direction. A positive fallback weight can raise the score even in a falling market.'],
 price_vs_vwap:['VWAP distance','(Price − volume-weighted average price) / VWAP. Index samples have no traded volume.'],
 pcr:['Put/call ratio','Put open interest divided by call open interest. Requires the full option chain.'],
 oi_change:['Open interest change','Change in aggregate open interest since the last snapshot, divided by one million. Requires open interest data.'],
 atm_iv:['ATM implied volatility','Implied volatility at the money in percent. Requires an options volatility source.'],
 india_vix:['India VIX','Indian implied volatility index level. Requires an additional index feed.'],
 us_vix:['US VIX','Previous US close-to-close percentage change. A rise reduces the experimental score. Input = tanh(−change in percent / 10).'],
 sp500_change_pct:['S&P 500','Previous completed US session return. Input = tanh(change in percent).'],
 news_sentiment:['News sentiment','VADER sentiment of NIFTY headlines over the preceding 24 hours, weighted by recency with a 12-hour decay time.']
};
const externalKeys=['us_vix','sp500_change_pct','news_sentiment'];
const editable=['ema_cross','rsi_centered','macd_hist','adx_strength'];
const studyKey='athena.studies.v1';
let alternatives=[],historyItems=[],studyMinutes=[],tipAnchor=null;
const precise=v=>v==null?'—':v.toFixed(5);
const strategies=d=>[...d.results,...(d.variants||[])];
function indicatorHint(key){
 const [label,description]=signalGuide[key]||[key,'Model input'];
 const b=document.createElement('button');b.type='button';b.className='hint';b.textContent=label;
 b.setAttribute('aria-label',label+'. '+description);
 function open(){
  const tip=el('tip'),rect=b.getBoundingClientRect();tip.textContent=description;tip.hidden=false;
  tipAnchor={b,top:rect.top,left:rect.left};
  tip.style.left=Math.max(6,Math.min(rect.left,innerWidth-tip.offsetWidth-6))+'px';
  tip.style.top=(rect.bottom+tip.offsetHeight+10>innerHeight?Math.max(5,rect.top-tip.offsetHeight-5):rect.bottom+5)+'px';
 }
 b.onfocus=b.onmouseenter=b.onclick=open;
 b.onblur=b.onmouseleave=()=>el('tip').hidden=true;
 return b;
}
function workerExplanation(w,r){
 const s=w.signal;
 put('workerSignal',[w.age>=0&&w.age<30?w.mode:'Stale telemetry',s?.at?local(s.at)+' IST':'',
  s?.score==null?'Waiting for 50 complete bars':(Math.abs(s.score)<r.threshold?'Below threshold':s.score>0?'Call bias':'Put bias')+' · '+precise(s.score)+' vs ±'+r.threshold,
  w.mode==='pause'?'New orders are paused':'Check the portfolio for executed orders'].filter(Boolean).join(' · '));
 put('workerDrivers',Object.entries(s?.contributions||{}).map(([k,v])=>(signalGuide[k]?.[0]||k)+' '+precise(v)).join('  ·  '));
}
function describeVariant(v){
 return [v.name,'±'+v.threshold,v.hold+' min','₹'+v.stop,...Object.entries(v.factors).filter(([k,x])=>x!==(externalKeys.includes(k)?0:1)).map(([k,x])=>signalGuide[k][0]+' × '+x)].join(' · ');
}
function displayVariants(){
 el('variantList').replaceChildren();
 alternatives.forEach((v,i)=>{
  const row=document.createElement('p'),remove=document.createElement('button');
  remove.type='button';remove.textContent='Remove';
  remove.onclick=()=>{alternatives.splice(i,1);displayVariants()};
  row.className='row';row.append(describeVariant(v),remove);el('variantList').append(row);
 });
 put('variantMessage',alternatives.length+' / 6 alternatives added');
}
function enqueue(items){
 const names=new Set(['weighted v1','ema 20/50 v1',...alternatives.map(v=>v.name.toLowerCase())]);
 const fresh=items.filter(v=>!names.has(v.name.toLowerCase()));
 if(!fresh.length)return put('variantMessage','Already added. Use another configuration name.');
 if(alternatives.length+fresh.length>6)return put('variantMessage','Remove an alternative first. This set needs '+fresh.length+' slots.');
 alternatives.push(...fresh);displayVariants();el('variantName').value='';
}
function summaryRows(days){
 const rows=strategies(days[0]).map((r,i)=>{
  const entries=days.map(d=>strategies(d)[i]),p=r.parameters||{threshold:days[0].rules.threshold,hold:days[0].rules.hold_minutes,stop:days[0].rules.stop/100};
  const sum=k=>entries.reduce((a,e)=>a+(e[k]||0),0);
  const trades=sum('trades'),complete=entries.every((e,j)=>!e.unresolved&&!e.missing_context&&days[j].coverage.eligible>0);
  const triggers=entries.reduce((s,e)=>s+(e.decisions||[]).filter(t=>t.score!=null&&Math.abs(t.score)>=p.threshold).length,0);
  return {name:r.strategy,threshold:p.threshold,hold:p.hold,stop:p.stop,triggers,trades,missing:sum('missing_context'),
   win:trades?fmt(100*sum('wins')/trades)+'%':'—',net:complete&&trades?sum('net'):null,
   drawdown:complete&&trades?Math.max(...entries.map(e=>e.drawdown)):null};
 });
 return rows;
}
function drawHistory(){
 const items=historyItems,select=el('savedSelect'),i=+select.value||0;
 select.replaceChildren(...items.map((h,j)=>new Option(local(h.at)+' · '+h.days[0]+' · '+h.days.length+' session(s)',j)));
 select.value=String(Math.min(i,items.length-1));
 const entry=items[+select.value];
 for(const id of ['restoreRun','forgetRun','savedSelect'])el(id).disabled=!entry||el('threshold').disabled;
 const box=el('savedStats');box.replaceChildren();
 if(!entry)return;
 const text=document.createElement('p');
 text.textContent=entry.days.join(', ')+' · Baseline ±'+entry.params.threshold+' · '+entry.params.hold+' min · ₹'+entry.params.stop+' stop · '+money(entry.params.spread)+' spread';
 if(entry.params.reconstruct)text.textContent+=' · Historical reconstruction';
 box.append(text);
 for(const r of entry.rows){
  const line=document.createElement('p'),variant=entry.params.variants.find(v=>v.name===r.name);
  line.textContent=(variant?describeVariant(variant):r.name)+' · '+r.triggers+' signals · '+r.trades+' trades · '+r.win+' wins · '+money(r.net)+' net';
  if(r.missing)line.textContent+=' · '+r.missing+' scores skipped for missing inputs';
  box.append(line);
 }
}
function persistHistory(){
 try{localStorage.setItem(studyKey,JSON.stringify(historyItems))}
 catch{put('saveStatus','Browser storage unavailable. History will last only until refresh.')}
 drawHistory();
}
function saveStudy(days,params){
 historyItems.unshift({days,params,at:new Date().toISOString(),rows:summaryRows(runs)});
 historyItems.length=Math.min(historyItems.length,20);el('savedSelect').selectedIndex=0;persistHistory();
}
function restoreStudy(){
 const {days,params}=historyItems[+el('savedSelect').value],demo=days[0]==='demo';
 if(!demo&&JSON.stringify(recordings.filter(d=>d>=days[0]&&d<=days.at(-1)).reverse())!==JSON.stringify(days))
  return put('saveStatus','The recorded dates have changed. Select a new range before replaying.');
 el('dataset').value=demo?'demo':'recorded';
 if(!demo){el('fromDay').value=days[0];el('toDay').value=days.at(-1)}
 for(const [id,v] of Object.entries({threshold:params.threshold,hold:params.hold,spread:params.spread/100,stopLoss:params.stop}))el(id).value=v;
 el('contextMode').value=params.reconstruct?'reconstructed':'captured';
 alternatives=structuredClone(params.variants);displayVariants();configureLab();el('playground').open=true;
 el('experiment').scrollIntoView();put('labStatus','Settings restored. Run comparison to refresh results.');
}
function renderStudy(){
 const available=!!runs[0]?.timeline?.length;
 el('study').hidden=!available;el('startStudy').hidden=available;
 el('studyResults').replaceChildren();
 if(!available)return;
 const rows=summaryRows(runs);
 put('studyNote',(runs[0].demo?'Synthetic exercise':'Recorded replay')+' · '+runs.length+' session(s). Signals count qualifying scores before execution checks. A dash indicates no closed trades or incomplete results. Changes use closed net after fees.');
 if(runs[0].context_source){
  el('studyNote').append(' External data · '+runs[0].context_source+'. '+runs.map(d=>d.day+' · '+Object.entries(d.context_coverage).map(([k,n])=>signalGuide[k][0]+' '+n+'/'+d.timeline.length).join(', ')).join(' | '));
 }
 for(const [i,r] of rows.entries()){
  addRow('studyResults',['',i===1?'EMA sign':'±'+r.threshold,r.hold+' min','₹'+r.stop,r.triggers,r.trades,r.win,money(r.net),
   money(i&&r.net!=null&&rows[0].net!=null?r.net-rows[0].net:null),money(r.drawdown)]);
  const b=document.createElement('button');b.textContent=r.name;
  b.onclick=()=>{el('studyStrategy').value=i;selectMinutes();location.hash='signals'};
  el('studyResults').lastChild.cells[0].append(b);
  if(r.missing)el('studyResults').lastChild.cells[0].append(' · '+r.missing+' missing');
 }
 el('studyDay').replaceChildren(...runs.map((d,i)=>new Option(d.day,i)));
 el('studyStrategy').replaceChildren(...rows.map((r,i)=>new Option(r.name,i)));
 el('studyRegime').value='';selectMinutes();
}
function selectedStudy(){
 const day=runs[+el('studyDay').value],index=+el('studyStrategy').value;
 return {day,index,result:strategies(day)[index]};
}
function selectMinutes(){
 const {day,result}=selectedStudy(),regime=el('studyRegime').value;
 put('decisionSource',day.demo?'Synthetic demo · simulated':'Recorded session · simulated'+(day.context_source?' · Context '+day.context_source:''));
 const options=el('studyMinute'),slider=el('minuteSlider');
 const decisions=new Map(result.decisions.map(d=>[Date.parse(d.at),d]));
 studyMinutes=day.timeline.map((m,i)=>({...m,i,d:decisions.get(Date.parse(m.at))})).filter(m=>!regime||regime===m.regime);
 options.replaceChildren(...studyMinutes.map((m,i)=>new Option(clock(m.at)+' IST · '+(m.d?.action||'—'),i)));
 slider.max=Math.max(0,studyMinutes.length-1);
 for(const id of ['studyMinute','minuteSlider','nextMinute','previousMinute'])el(id).disabled=!studyMinutes.length;
 el('decisionPanel').hidden=!studyMinutes.length;
 el('priceTrail').replaceChildren();
 put('regimeStatus',studyMinutes.length+' of '+day.timeline.length+' minutes · '+(regime||'All regimes'));
 if(studyMinutes.length)showMinute(Math.max(0,studyMinutes.findIndex(m=>m.d?.score!=null)));
}
function plotMarket(day,index){
 const values=day.timeline.map(m=>m.spot).filter(v=>v!=null);
 if(!values.length)return put('priceTrail','No fresh index observations.');
 const lo=Math.min(...values),hi=Math.max(...values),x=i=>10+960*i/Math.max(1,day.timeline.length-1);
 const y=v=>115-100*(v-lo)/(hi-lo||1);
 let path='',previous=false;
 day.timeline.forEach((m,i)=>{
  if(m.spot!=null)path+=(previous?'L':'M')+x(i)+' '+y(m.spot);
  previous=m.spot!=null;
 });
 el('priceTrail').innerHTML='<svg viewBox="0 0 980 130" preserveAspectRatio="none" role="img" aria-label="Full-session NIFTY with selected minute marked"><path stroke="var(--mint)" fill="none" stroke-width="2.5" d="'+path+'"/><path stroke="var(--amber)" stroke-width="3" d="M'+x(index)+' 0v130"/></svg>';
 const note=document.createElement('small');note.textContent='Full session · '+clock(day.start)+' – '+clock(day.end)+' IST · NIFTY '+fmt(lo)+' to '+fmt(hi)+' · Amber marks the selected minute';
 el('priceTrail').append(note);
}
function showMinute(i){
 const m=studyMinutes[i];if(!m)return;
 const {day,index,result}=selectedStudy(),s=m.signal,a=m.inputs,d=m.d;
 el('minuteSlider').value=i;el('studyMinute').value=i;
 el('previousMinute').disabled=i===0;el('nextMinute').disabled=i===studyMinutes.length-1;
 plotMarket(day,m.i);
 const ema=index===1,threshold=result.parameters?.threshold??day.rules.threshold,factors=result.parameters?.factors||{};
 const score=d?.score,qualified=score!=null&&Math.abs(score)>=threshold;
 const change=m.i>0&&m.spot!=null&&day.timeline[m.i-1].spot!=null?m.spot-day.timeline[m.i-1].spot:null;
 el('minuteCards').replaceChildren();
 for(const [title,value] of [['NIFTY',fmt(m.spot)],['Regime',m.regime],['Score',precise(score)],['Decision',d?.action||'Unavailable']]){
  const card=document.createElement('article'),label=document.createElement('small'),b=document.createElement('b');
  label.textContent=title;b.textContent=value;card.append(label,b);el('minuteCards').append(card);
 }
 put('marketEvidence','One-minute change '+fmt(change)+' pts · EMA 20 / 50 '+fmt(s.ema20)+' / '+fmt(s.ema50)+' · RSI '+fmt(s.rsi)+' · MACD / signal '+fmt(a.macd)+' / '+fmt(a.macd_signal)+' · ADX '+fmt(s.adx)+' · ATR '+fmt(a.atr));
 put('bookEvidence',(m.failed.length?'Failed checks — '+m.failed.join(', '):'Feed checks passed')+' · '+
  (Object.values(m.books).map(b=>b.symbol+' spread '+money(b.spread)+' · '+b.bid_size+' bid / '+b.ask_size+' ask · '+fmt(b.age)+' s old').join(' | ')||'No eligible paired depth'));
 const requested=externalKeys.filter(k=>factors[k]),missing=requested.filter(k=>!m.context?.[k]);
 const contributions={...s.contributions};
 for(const k of requested)if(m.context?.[k])contributions[k]=m.context[k].scaled/12;
 const drivers=Object.entries(contributions).map(([k,v])=>[k,v*(factors[k]??1)]).sort((a,b)=>Math.abs(b[1])-Math.abs(a[1]));
 const strongest=sign=>drivers.find(([,v])=>sign*v>0);
 const explain=sign=>{const item=strongest(sign);return item?(signalGuide[item[0]]?.[0]||item[0])+' ('+precise(item[1])+')':'none'};
 const direction=score>0?'bullish':score<0?'bearish':'flat';
 let inference=score==null?'No signal available. '+m.bars+' of 50 uninterrupted completed bars available.':
  ema?'The 20-period EMA is '+(score>0?'above':score<0?'below':'equal to')+' the 50-period EMA. Only their ordering sets this signal.':
  'Strongest upward contribution — '+explain(1)+'. Strongest downward contribution — '+explain(-1)+'.';
 if(score!=null){
  inference+=' The '+direction+' score '+(qualified?'meets':'falls below')+' the ±'+threshold+' entry threshold.';
  if(change&&score)inference+=' The latest one-minute move '+(change*score>0?'agrees with':'opposes')+' that direction. This comparison is descriptive.';
 }
 if(missing.length&&s.score!=null)inference='No score. Missing '+missing.map(k=>signalGuide[k][0]).join(', ')+'.';
 put('inference',inference);
 const reason=d?.reason==='neutral or unavailable'?(score==null?'signal unavailable':'score below threshold'):d?.reason;
 put('orderReason',d?d.action+' · '+reason+(d.symbol?' · '+d.symbol:'')+(d.action==='ENTRY_ORDER'?' · Waiting for a subsequent executable ask.':''):'No ledger decision.');
 const moves=day.research?.signals.find(r=>Date.parse(r.at)===Date.parse(m.at))?.moves;
 put('later',moves?'NIFTY change in points · '+Object.entries(moves).map(([h,v])=>h+'m '+fmt(v)).join(' · '):'Forward labels unavailable for this minute.');
 const at=Date.parse(m.at);
 const fills=result.fills.filter(f=>Date.parse(f.at)>=at&&Date.parse(f.at)<at+60000);
 const fillText=f=>clock(f.at)+' '+f.action+' '+f.symbol+' × '+f.quantity+' at '+money(f.price)+' · Fees '+money(f.fee)+(f.pnl==null?'':' · Net '+money(f.pnl))+' · '+f.reason;
 let outcome=fills.map(fillText).join(' | ')||'No simulated fills in this minute.';
 const buy=fills.find(f=>f.action==='BUY');
 if(buy){
  const exit=result.fills[result.fills.indexOf(buy)+1];
  if(!exit)outcome+=' Position unresolved at session end.';
  else if(!fills.includes(exit))outcome+=' | Later exit · '+fillText(exit);
 }
 put('relatedFills',outcome);
 put('formula',ema?'EMA uses the sign of EMA 20 minus EMA 50. The other indicators below are shown for context.':score==null?'No completed signal.':
  'Model '+(s.model??'equal weights')+' · Score = tanh(bias '+precise(a.bias)+' + sum of contributions). Each contribution is the standardised input × base weight × multiplier. Standardisation subtracts the training mean and divides by the training standard deviation.');
 el('breakdown').replaceChildren();
 for(const k of editable){
  const w=a.weights?.[k],raw=a.raw?.[k],multiplier=factors[k]??1;
  const effect=s.contributions?.[k];
  addRow('breakdown',['',precise(raw),precise(w?.std&&raw!=null?(raw-w.mean)/w.std:null),ema?'—':precise(w?.weight),ema?'—':multiplier,
    ema||effect==null?'—':precise(effect*multiplier)]);
  el('breakdown').lastChild.cells[0].append(indicatorHint(k));
 }
 for(const k of requested){
  const x=m.context?.[k];
  const raw=!x?'Unavailable':k==='news_sentiment'?x.count+' headlines':x.day+' · '+fmt(x.close)+' ('+fmt(x.change_pct)+'%)';
  addRow('breakdown',['',raw,precise(x?.scaled),precise(1/12),factors[k],x&&score!=null?precise(x.scaled*factors[k]/12):'—']);
  el('breakdown').lastChild.cells[0].append(indicatorHint(k));
 }
 if(requested.length)el('formula').append(' External inputs use the transformations in their tooltips, with a fixed 1/12 weight.');
}
function initStudio(){
 el('signalsTab').onclick=()=>location.hash='signals';
 document.addEventListener('keydown',e=>{if(e.key==='Escape')el('tip').hidden=true});
 document.addEventListener('pointerdown',e=>{if(!e.target.closest('.hint'))el('tip').hidden=true});
 window.addEventListener('scroll',()=>{
  if(!tipAnchor||el('tip').hidden)return;
  const box=tipAnchor.b.getBoundingClientRect();
  if(Math.abs(box.top-tipAnchor.top)>2||Math.abs(box.left-tipAnchor.left)>2)el('tip').hidden=true;
 },true);
 for(const [k,[label,description]] of Object.entries(signalGuide)){
  const external=externalKeys.includes(k);
  const row=document.createElement('p');row.append(indicatorHint(k),' · '+description+(external?' Optional external input.':editable.includes(k)?'':' Unavailable in index replay.'));
  el('guide').append(row);
  if(!editable.includes(k)&&!external)continue;
  const field=document.createElement('div'),input=document.createElement('input');
  input.type='number';input.min=-5;input.max=5;input.step=.01;input.value=1;input.id='factor_'+k;input.required=true;
  if(external)input.value=0;
  input.setAttribute('aria-label',label+' multiplier');field.append(indicatorHint(k),' ×',input);el(external?'externalFields':'factorFields').append(field);
 }
 const baseline=()=>({threshold:+el('threshold').value,hold:+el('hold').value,stop:+el('stopLoss').value});
 el('addVariant').onclick=()=>{
  if(!el('experiment').reportValidity())return;
  enqueue([{name:el('variantName').value.trim()||'Alternative '+(alternatives.length+1),threshold:+el('vThreshold').value,
   hold:+el('vHold').value,stop:+el('vStop').value,factors:Object.fromEntries([...editable,...externalKeys].map(k=>[k,+el('factor_'+k).value]))}]);
 };
 el('compareContext').onclick=()=>{
  if(el('dataset').value==='demo')return put('variantMessage','Select Recorded NIFTY to compare external indicators.');
  if(!el('experiment').reportValidity())return;
  const sets=[...externalKeys.map(k=>[k]),externalKeys.slice(0,2),externalKeys];
  enqueue(sets.map(keys=>({...baseline(),name:keys.length===1?signalGuide[keys[0]][0]:keys.length===2?'US markets':'US markets + news',factors:Object.fromEntries(keys.map(k=>[k,1]))})));
 };
 el('ablate').onclick=()=>{if(el('experiment').reportValidity())enqueue(editable.map(k=>({...baseline(),name:'Without '+signalGuide[k][0],factors:{[k]:0}})))};
 el('sweep').onclick=()=>{if(el('experiment').reportValidity())enqueue([.10,.25,.40,.60].map(threshold=>({...baseline(),threshold,name:'Threshold '+threshold.toFixed(2),factors:{}})))};
 for(const id of ['studyDay','studyStrategy','studyRegime'])el(id).onchange=selectMinutes;
 el('studyMinute').onchange=()=>showMinute(+el('studyMinute').value);
 el('minuteSlider').oninput=()=>showMinute(+el('minuteSlider').value);
 el('previousMinute').onclick=()=>showMinute(+el('minuteSlider').value-1);
 el('nextMinute').onclick=()=>showMinute(+el('minuteSlider').value+1);
 try{historyItems=JSON.parse(localStorage.getItem(studyKey)||'[]')}catch{historyItems=[]}
 if(!Array.isArray(historyItems))historyItems=[];
 el('savedSelect').onchange=drawHistory;
 el('restoreRun').onclick=restoreStudy;
 el('forgetRun').onclick=()=>{historyItems.splice(+el('savedSelect').value,1);persistHistory()};
 displayVariants();drawHistory();
}
