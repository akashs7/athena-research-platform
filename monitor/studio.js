// The studio reads replay responses only. Saved experiments never change worker rules.
const researchSignals = {
 atr_pct:['ATR %','Average True Range as a percentage of the latest close measures typical movement over 14 minutes. Rising values mean larger swings in either direction.','A 30-point range at 25,000 gives 0.12%. Compare it with earlier readings to judge whether the market is getting more volatile.'],
 bb_width:['Bollinger width %','Bollinger Band Width measures the distance between bands two standard deviations above and below the 20-minute average, as a percentage of that average.','Narrow bands indicate recent compression. Expansion shows larger moves but cannot tell you their direction.'],
 bb_percent_b:['Bollinger %B','Bollinger percent B locates the close between the lower band (0) and the upper band (1). The midpoint is 0.5.','A value of 1.1 places the close above the upper band by 10% of the band width. The value is unavailable when both bands coincide.'],
 roc_10:['10 min ROC %','Rate of Change (ROC) measures the percentage move from the close ten minutes ago. The sign gives direction.','A move from 25,000 to 25,050 is +0.20%. A falling positive reading means the ten-minute gain is shrinking.'],
 di_spread:['DI spread','Directional Indicator (DI) spread subtracts the negative directional indicator from the positive one over 14 periods. It compares upward and downward changes in the price range.','If +DI is 30 and −DI is 18, the spread is +12. Compare it with ADX to distinguish direction from trend strength.'],
 efficiency_ratio:['Efficiency ratio','The Kaufman Efficiency Ratio compares the absolute net move with the total distance travelled over ten minutes. It ranges from 0 to 1.','A 20-point net move over 100 points of travel gives 0.20. A steady trend in either direction approaches 1. A completely flat window is undefined.'],
 orb_15:['Opening breakout %','Opening Range Breakout (ORB) measures how far the close sits outside the first 15 complete minutes of the trading session. Inside the range it reads zero.','A close of 25,050 above an opening high of 25,000 gives +0.20%. A break below the opening low is negative. A missing opening minute leaves a gap.'],
 realized_vol_30:['30 min volatility %','Realized volatility measures the size of recent moves using the square root of the sum of 30 squared one-minute log returns, expressed as a percentage.','A sharp rally and a sharp sell-off can both raise this reading. It measures the past 30 minutes without annualizing the result.']
};
const signalGuide = {
 ema_cross:['EMA spread','An Exponential Moving Average (EMA) gives recent prices more weight. The 20-minute EMA reacts faster than the 50-minute EMA. Their spread is the fast average minus the slow one. A positive gap suggests upward momentum, while a narrowing gap means the two trends are converging.','If EMA 20 is 25,050 and EMA 50 is 25,000, the spread is +50 points. At a close of 25,000 the model input is 50 ÷ 25,000 = 0.002, or 0.20%.'],
 rsi_centered:['RSI momentum','The Relative Strength Index (RSI) compares smoothed gains with losses over 14 periods. It ranges from 0 to 100. Above 50, gains dominate. Below 50, losses dominate.','The input is (RSI − 50) ÷ 50. A reading of 70 gives +0.40. Strong momentum can persist, so 70 alone does not predict a reversal.'],
 macd_hist:['MACD histogram','Moving Average Convergence Divergence (MACD) subtracts the 26-period EMA from the 12-period EMA. Its signal line is a 9-period EMA of that difference. The histogram shows how far MACD is above or below its signal line.','A positive but shrinking histogram suggests upward momentum is weakening. The model divides the histogram by the 14-period Average True Range to account for volatility.'],
 adx_strength:['ADX strength','The Average Directional Index (ADX) measures trend strength over 14 periods. A rising reading can accompany either a rally or a sell-off.','The model divides ADX by 100. At 30, its input is 0.30. Check the EMA spread for direction. A positive ADX weight can lift the score even in a falling market.'],
 ...researchSignals,
 price_vs_vwap:['VWAP distance','Volume-Weighted Average Price (VWAP) weights each price by traded volume. Positive distance means the current price is above the volume-weighted benchmark.','Input = (price − VWAP) ÷ VWAP. NIFTY index samples lack traded volume.'],
 pcr:['Put/call ratio','Put/Call Ratio (PCR) divides put open interest by call open interest. A ratio above one means more outstanding puts than calls.','Requires the option chain. Open positions can be hedges, so this alone cannot establish direction.'],
 oi_change:['Open interest change','Open Interest (OI) counts outstanding contracts. An increase means more positions remain open.','The input is the change in aggregate open interest divided by one million. It does not identify buyers or sellers.'],
 atm_iv:['ATM implied volatility','At-the-Money (ATM) refers to strikes near the index price. Implied Volatility (IV) is the volatility implied by option premiums.','Higher IV suggests a larger expected move in either direction. Requires option volatility data.'],
 india_vix:['India VIX','India Volatility Index (VIX) measures expected volatility implied by NIFTY options.','A higher reading indicates greater expected variability. It requires a separate index feed.'],
 us_vix:['US VIX','The United States Volatility Index (VIX) reflects expected volatility in the S&P 500. The previous completed US session provides this input.','The experimental input applies the hyperbolic tangent to the negative percentage change divided by 10. A rise reduces the score at a positive weight.'],
 sp500_change_pct:['S&P 500','Standard & Poor’s 500 tracks large US companies. The last completed session provides a broad overnight market reference.','The experimental input applies the hyperbolic tangent to the previous percentage change.'],
 news_sentiment:['News sentiment','FinBERT is a financial language model based on Bidirectional Encoder Representations from Transformers (BERT). Its headline score is positive probability minus negative probability.','Recent headlines carry more weight over a 24-hour window. A nonzero external multiplier in the Lab replaces this score with Valence Aware Dictionary and sEntiment Reasoner (VADER) for comparison.']
};
const glossary={
 ...signalGuide,
 spread:['Bid–ask spread','The bid is the highest displayed buying price. The ask is the lowest selling price. Their difference is the bid–ask spread, a measure of the immediate cost of crossing the market.','At a ₹100 bid and ₹100.50 ask, the spread is ₹0.50 per unit. Buying and immediately selling 65 units costs ₹32.50 before fees and slippage. This differs from the EMA spread, which compares two averages.'],
 atr:['ATR','Average True Range (ATR) measures typical movement over 14 periods, including gaps from the previous close. It measures movement in points, without a direction.','If ATR is 30 at 25,000, typical movement is 0.12% of the index level.'],
 options:['CE and PE','Call European (CE) and Put European (PE) are exchange labels for European-style call and put options. Calls benefit from a rise and puts from a fall, all else equal.','Bid and ask sizes are quantities at the best prices. A wide spread or insufficient size may block a paper trade even when a score crosses its threshold.'],
 score:['Model score','The model adds weighted indicator contributions and a bias, then uses the hyperbolic tangent to keep the score between −1 and +1. The sign indicates direction. Magnitude is signal strength, not a probability.','At a threshold of 0.60, +0.65 favours a call and −0.65 favours a put. Positions, risk limits and feed checks still determine whether an order is possible.'],
 time:['OHLC and IST','Open, High, Low and Close (OHLC) describe the first, highest, lowest and last captured prices in each minute. Indian Standard Time (IST) is used across the monitor.','A green candle closes at or above its open. A red candle closes below it. The thin wick spans the sampled high and low.']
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
function node(tag,text,style){
 const n=document.createElement(tag);
 if(text!=null)n.textContent=text;
 if(style)n.className=style;
 return n;
}
function readings(id,items){
 const elRoot=el(id);elRoot.replaceChildren();
 for(const [name,value,style] of items){
  const row=node('div',null,'valueRow');
  row.append(node('span',name),node('strong',value??'—',style));
  elRoot.append(row);
 }
}
function signed(x,format=precise){return x==null?'—':(x>0?'+':'')+format(x)}
function directionColor(x){return x>0?'positive':x<0?'negativeValue':''}
function driverInsight(score,threshold,bias,drivers){
 if(score==null||!drivers.length||drivers[0][1]===0)return '';
 const [key,effect]=drivers[0],label=signalGuide[key]?.[0]||key;
 const without=Math.tanh(drivers.slice(1).reduce((sum,[,value])=>sum+value,bias??0));
 const side=v=>Math.abs(v)<threshold?0:Math.sign(v);
 if(side(score)!==side(without)){
  const status=side(without)===0?'below threshold':side(without)>0?'a call bias':'a put bias';
  return 'Without '+label+', the score would be '+signed(without)+' ('+status+').';
 }
 return label+' had the largest effect, pushing the score '+(effect>0?'up':'down')+'.';
}
function contributionBars(id,values,indicators=true){
 const box=el(id);box.replaceChildren();
 if(!values.length)return put(id,'No observations available.');
 const max=Math.max(...values.map(([,v])=>Math.abs(v??0)))||1;
 for(const [key,value] of values){
  const row=node('div',null,'barRow'),track=node('div',null,'barTrack'),tone=directionColor(value);
  const bar=node('i',null,tone);
  bar.style.width=50*Math.abs(value??0)/max+'%';
  bar.style[value<0?'right':'left']='50%';
  track.setAttribute('aria-hidden','true');track.append(bar);
  row.append(indicators?indicatorHint(key):node('span',key),track,node('strong',signed(value,indicators?precise:fmt),tone));
  box.append(row);
 }
}
function gauge(id,score,threshold){
 const box=el(id);box.replaceChildren();
 if(score==null)return put(id,'No score available for this minute.');
 const qualifies=Math.abs(score)>=threshold;
 const title=qualifies?(score>0?'Call bias':'Put bias'):'Below threshold';
 const head=node('div',null,'row'),track=node('div',null,'meter'),axis=node('div',null,'axis');
 head.append(node('strong',signed(score),'gaugeNumber '+directionColor(score)),node('strong',title));
 track.setAttribute('aria-hidden','true');
 const pct=x=>50*(1+x)+'%';
 track.style.setProperty('--low',pct(-threshold));track.style.setProperty('--high',pct(threshold));
 for(const value of [-threshold,0,threshold,score]){
  const mark=node(track.children.length===3?'b':'i');
  mark.style.left=pct(value);track.append(mark);
 }
 axis.append(node('span','−1 Put'),node('span','0 Neutral'),node('span','Call +1'));
 const gap=Math.abs(Math.abs(score)-threshold);
 box.append(head,track,axis,node('small','Entry at ±'+fmt(threshold)+' · '+(gap<1e-10?'At threshold':precise(gap)+(qualifies?' beyond':' short'))));
}
function workerExplanation(w,r){
 const s=w.signal,online=w.age>=0&&w.age<30;
 put('workerSignal',[online?w.mode:'Stale telemetry',s?.at?local(s.at)+' IST':'',
  s?.score==null?(s?.unavailable||'Waiting for 50 complete bars'):'',
  s?.finbert?'FinBERT '+precise(s.finbert.scaled)+' · '+s.finbert.count+' headlines · '+local(s.finbert.observed)+' IST':'',
  w.mode==='pause'?'Orders paused':''].filter(Boolean).join(' · '));
 el('livePlots').hidden=s?.score==null;
 el('researchReadings').hidden=!s?.technical;
 if(s?.technical)readings('technicalValues',Object.entries(researchSignals).map(([k,[label]])=>[label,precise(s.technical[k])]));
 if(s?.score==null)return;
 gauge('liveGauge',s.score,r.threshold);
 contributionBars('workerDrivers',Object.entries(s.contributions||{}).sort((a,b)=>Math.abs(b[1])-Math.abs(a[1])));
}
function renderFeed(w,r,online){
 const f=w.feed,c=w.coverage,s=w.signal;
 put('feedStamp',f?'Last worker check · '+local(f.at)+' IST':'Waiting for a feed check');
 readings('checks',Object.entries(f?.checks||{}).sort((a,b)=>Number(a[1])-Number(b[1]))
  .map(([k,v])=>[k,v?'✓ Pass':'× Fail',v?'positive':'negativeValue']));
 const box=el('coverage');box.replaceChildren();
 if(c){
  for(const [k,v] of [['Session checks passed',fmt(c.passed)+' / '+fmt(c.samples)],['Interruptions',fmt(c.incidents)],['Liquid pairs',fmt(f?.pairs)],['Max index lag',f?.max_lag==null?'—':fmt(f.max_lag)+' s']]){
   const tile=node('div');tile.append(node('small',k),node('strong',v));box.append(tile);
  }
 }
 put('incident',!online?'Worker heartbeat is stale':w.alert||'');
 gauge('signal',s?.score,r.threshold);
 if(s?.score==null)put('signal',s?.unavailable||(s?'Warm-up · '+(s.bars??0)+' of 50 completed minutes':'Waiting for the first signal.'));
 el('signal').append(node('div',s?.at?local(s.at)+' IST · '+(online?w.mode:'Stale telemetry'):'','studyBlock'));
 contributionBars('drivers',Object.entries(s?.contributions||{}).sort((a,b)=>Math.abs(b[1])-Math.abs(a[1])));
 readings('inputs',[['Model',s?.score==null?'—':s.model??'Equal weights'],['RSI',fmt(s?.rsi)],['EMA 20',fmt(s?.ema20)],['EMA 50',fmt(s?.ema50)],['ADX',fmt(s?.adx)]]);
}
function renderDiagnostics(q,data){
 const gaps=list=>list.length?list.slice(0,8).join(', ')+(list.length>8?' …':''):'None';
 const seconds=v=>v==null?'—':fmt(v)+' s';
 readings('reportGaps',[['Index',gaps(q.missing_index_ist)],['Depth',gaps(q.missing_depth_ist)],['No liquid pair',gaps(q.no_liquid_pair_ist)]]);
 readings('reportLatency',[['First index after open',seconds(q.opening_delay_seconds)],['Index lag · p95',seconds(q.index_lag_seconds?.p95)],
  ['Depth lag · p95',seconds(q.depth_lag_seconds?.p95)],['Longest index gap',seconds(q.max_index_gap_seconds)],['Longest after first tick',seconds(q.max_runtime_gap_seconds)]]);
 readings('reportDepth',[['Records',fmt(q.depth_samples)],...Object.entries(q.issues).map(([k,v])=>[k.replaceAll('_',' '),fmt(v),'warn']),
  ['Missing before first quote',fmt(q.depth_startup_missing)],['Missing after first quote',fmt(q.depth_runtime_missing)],['Awaiting first quote',fmt(q.depth_pending_contracts)]]);
 readings('reportReplay',[['Eligible minutes',fmt(data.eligible_minutes)],['Worker coverage',data.coverage_matches?'Matched':'Unconfirmed'],
  ['Mismatches with cutoffs',fmt(data.visibility_differences)],['Before cutoffs',fmt(data.legacy_differences)],['Longest worker gap',seconds(data.longest_worker_gap_seconds)]]);
 const probe=q.index_probe;
 readings('reportProbe',probe?['regular','combined'].map(k=>{
  const v=probe[k];return [k==='regular'?'Regular sampling':'With extra observations',fmt(v.unique_events)+' distinct events · High '+fmt(v.high)+' · Low '+fmt(v.low)+' · Longest gap '+seconds(v.max_gap)];
 }):[]);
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
function plotMarket(day,index,result,threshold,ema){
 const root=el('priceTrail');root.replaceChildren();
 const decisions=new Map(result.decisions.map(d=>[Date.parse(d.at),d.score]));
 const scores=day.timeline.map(m=>decisions.get(Date.parse(m.at)));
 const prices=day.timeline.map(m=>m.spot);
 const x=i=>1000*i/Math.max(1,day.timeline.length-1);
 function draw(label,values,isScore){
  const box=node('div',null,'trail'),top=node('div',null,'row');
  const finite=values.filter(Number.isFinite);
  if(!finite.length){box.append(node('small',label+' unavailable'));root.append(box);return}
  const extent=Math.max(threshold,...finite.map(Math.abs));
  const lo=isScore?-extent:Math.min(...finite),hi=isScore?extent:Math.max(...finite);
  const y=v=>hi===lo?60:109-98*(v-lo)/(hi-lo);
  const current=values[index],tone=isScore?'var(--blue)':label==='NIFTY 50'?'var(--mint)':'var(--purple)';
  top.append(node('strong',label+'  '+(isScore?signed(current):fmt(current))),
   node('small',isScore?'Dashed lines · ±'+threshold:'Range '+fmt(lo)+' – '+fmt(hi)));
  let path='',previous=false;
  values.forEach((v,i)=>{
   if(Number.isFinite(v)){
    const point=x(i).toFixed(2)+' '+y(v).toFixed(2);
    path+=previous?(ema&&isScore?'H'+x(i).toFixed(2)+'V'+y(v).toFixed(2):'L'+point):'M'+point+'h0.1';
   }
   previous=Number.isFinite(v);
  });
  const line=(value,color,dashed)=>'<path d="M0 '+y(value)+'h1000" stroke="'+color+'" '+(dashed?'stroke-dasharray="7 5"':'')+'/>';
  const reference=label==='RSI'?50:label==='Bollinger %B'?0.5:0;
  const guides=isScore?line(threshold,'var(--mint)',true)+line(0,'var(--muted)',false)+line(-threshold,'var(--accent)',true):
   lo<reference&&hi>reference?line(reference,'var(--muted)',true):'';
  const cursor='<path stroke="var(--amber)" stroke-width="2" d="M'+x(index)+' 0v120"/>';
  const dot=current==null?'':'<path stroke="var(--amber)" stroke-linecap="round" stroke-width="7" vector-effect="non-scaling-stroke" d="M'+x(index)+' '+y(current)+'h.01"/>';
  const chart=node('div');
  chart.innerHTML='<svg viewBox="0 0 1000 120" preserveAspectRatio="none" role="img">'+guides+
   '<path vector-effect="non-scaling-stroke" stroke="'+tone+'" fill="none" stroke-width="1.8" d="'+path+'"/>'+cursor+dot+'</svg>';
  chart.firstChild.setAttribute('aria-label',top.textContent+' at '+clock(day.timeline[index].at)+' IST');
  chart.onclick=e=>{
   const rect=chart.getBoundingClientRect(),target=(e.clientX-rect.left)/rect.width*(values.length-1);
   showMinute(studyMinutes.reduce((best,m,i)=>Math.abs(m.i-target)<Math.abs(studyMinutes[best].i-target)?i:best,0));
  };
  box.append(top,chart);root.append(box);
 }
 draw('NIFTY 50',prices,false);
 draw(ema?'EMA direction':'Model score',scores,true);
 const metric=el('trailMetric');
 const readings=day.timeline.map(({signal:s,inputs:a})=>{
  if(!s)return null;
  switch(metric.value){
   case 'ema':return s.ema20!=null&&s.ema50!=null?s.ema20-s.ema50:null;
   case 'macd':return a?.macd!=null&&a.macd_signal!=null?a.macd-a.macd_signal:null;
   case 'atr':return a?.atr;
   case 'news':return s.finbert?.scaled;
   default:return researchSignals[metric.value]?a?.raw?.[metric.value]??s.technical?.[metric.value]:s[metric.value];
  }
 });
 draw(metric.selectedOptions[0].textContent,readings,false);
 const axis=node('div',null,'axis');
 for(const m of [day.timeline[0],day.timeline[index],day.timeline.at(-1)])axis.append(node('span',clock(m.at).slice(0,5)));
 axis.children[1].textContent='Selected · '+axis.children[1].textContent;axis.children[1].className='warn';
 root.append(axis);
}
function showMinute(i){
 const m=studyMinutes[i];if(!m)return;
 const {day,index,result}=selectedStudy(),s=m.signal,a=m.inputs,d=m.d;
 el('minuteSlider').value=i;el('studyMinute').value=i;
 el('previousMinute').disabled=i===0;el('nextMinute').disabled=i===studyMinutes.length-1;

 const ema=index===1,threshold=result.parameters?.threshold??day.rules.threshold,factors=result.parameters?.factors||{};
 const score=d?.score,qualified=score!=null&&Math.abs(score)>=threshold;
 const change=m.i>0&&m.spot!=null&&day.timeline[m.i-1].spot!=null?m.spot-day.timeline[m.i-1].spot:null;
 plotMarket(day,m.i,result,threshold,ema);
 gauge('scoreGauge',score,threshold);
 put('minuteRegime',clock(m.at)+' IST · '+m.regime);
 put('scoreMeaning',score==null?'':ema?'The faster EMA determines direction.':'Positive scores favour calls. Negative scores favour puts.');
 readings('marketEvidence',[['NIFTY 50',fmt(m.spot)],['1-minute change',signed(change,fmt),directionColor(change)],['EMA 20 / 50',fmt(s.ema20)+' / '+fmt(s.ema50)],
  ['RSI',fmt(s.rsi)],['MACD / signal',fmt(a.macd)+' / '+fmt(a.macd_signal)],['ADX',fmt(s.adx)],['ATR',fmt(a.atr)]]);
 const depth=[['Feed checks',m.failed.length?m.failed.join(', '):'Passed',m.failed.length?'negativeValue':'positive']];
 for(const b of Object.values(m.books))depth.push(['Contract',b.symbol],['Bid / ask size',fmt(b.bid_size)+' / '+fmt(b.ask_size)],['Spread / age',money(b.spread)+' / '+fmt(b.age)+' s']);
 if(!Object.keys(m.books).length)depth.push(['Paired depth','Unavailable']);
 readings('bookEvidence',depth);
 const requested=externalKeys.filter(k=>factors[k]),missing=requested.filter(k=>!m.context?.[k]);
 const contributions={...s.contributions};
 for(const k of requested)if(m.context?.[k])contributions[k]=m.context[k].scaled/12;
 const drivers=Object.entries(contributions).map(([k,v])=>[k,v*(k==='news_sentiment'&&!factors[k]?1:(factors[k]??1))]).sort((a,b)=>Math.abs(b[1])-Math.abs(a[1]));
 put('driverHeading',ema?'EMA 20 versus EMA 50':'Score drivers · before scaling');
 const gap=s.ema20==null||s.ema50==null?null:s.ema20-s.ema50;
 if(score==null)put('driverPlot','Waiting for a complete signal.');
 else if(ema)readings('driverPlot',[['Fast · 20',fmt(s.ema20)],['Slow · 50',fmt(s.ema50)],['Difference',signed(gap,fmt),directionColor(gap)]]);
 else contributionBars('driverPlot',drivers);
 const direction=score>0?'Bullish':score<0?'Bearish':'Flat';
 if(!ema&&score!=null)put('scoreMeaning',driverInsight(score,threshold,a.bias,drivers));
 let inference=score==null?(missing.length&&s.score!=null?'Missing '+missing.map(k=>signalGuide[k][0]).join(', ')+'.':
  s.unavailable||'No signal yet. '+m.bars+' of 50 continuous bars available.'):
  ema?'EMA 20 is '+(score>0?'above':score<0?'below':'equal to')+' EMA 50.':
  direction+' score '+(qualified?'meets':'falls short of')+' the entry threshold.';
 if(score&&change)inference+=' NIFTY '+(change>0?'rose ':'fell ')+fmt(Math.abs(change))+' points in the last minute, '+(change*score>0?'in line with':'against')+' the signal.';
 if(d?.reason==='feed gap')inference+=' Failed checks include '+(m.failed.join(', ')||'paired liquidity')+'.';
 put('inference',inference);
 const reason=d?.reason==='neutral or unavailable'?(score==null?'Signal unavailable':'Below threshold'):d?.reason;
 const actions={ENTRY_ORDER:'Entry pending',EXIT_ORDER:'Exit pending',HOLD:'Holding',BUY:'Bought',SELL:'Sold',WAIT:'Wait',BLOCK:'Blocked',CANCEL:'Cancelled'};
 put('orderReason',d?[actions[d.action]||d.action,reason,d.symbol].filter(Boolean).join(' · '):'No ledger decision');
 const moves=day.research?.signals.find(r=>Date.parse(r.at)===Date.parse(m.at))?.moves;
 if(moves)contributionBars('later',Object.entries(moves).map(([h,v])=>[h+' min',v]),false);
 else put('later','Forward moves unavailable for this minute.');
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
 for(const k of [...editable,...Object.keys(researchSignals).filter(k=>a.weights?.[k])]){
  const w=a.weights?.[k],raw=a.raw?.[k],multiplier=factors[k]??1;
  const effect=s.contributions?.[k];
  addRow('breakdown',['',precise(raw),precise(w?.std&&raw!=null?(raw-w.mean)/w.std:null),ema?'—':precise(w?.weight),ema?'—':multiplier,
    ema||effect==null?'—':precise(effect*multiplier)]);
  el('breakdown').lastChild.cells[0].append(indicatorHint(k));
 }
 if(s.finbert&&!factors.news_sentiment&&!ema){
  const w=a.weights.news_sentiment,x=s.finbert;
  addRow('breakdown',['FinBERT · '+x.count+' headlines',precise(x.scaled),precise((x.scaled-w.mean)/w.std),precise(w.weight),1,precise(s.contributions.news_sentiment)]);
 }
 for(const k of requested){
  const x=m.context?.[k];
  const raw=!x?'Unavailable':k==='news_sentiment'?'VADER · '+x.count+' headlines'+(x.reused?' · prior snapshot after refresh failure':''):x.day+' · '+fmt(x.close)+' ('+fmt(x.change_pct)+'%)';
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
 const picker=el('explainKey');
 for(const [k,[label]] of Object.entries(researchSignals))el('trailMetric').add(new Option(label,k));
 for(const [k,[label]] of Object.entries(glossary))picker.add(new Option(label,k));
 picker.onchange=()=>{
  const [title,meaning,example]=glossary[picker.value];
  put('termTitle',title);put('termMeaning',meaning);put('termExample',example+
   (researchSignals[picker.value]?' Research indicator. The equal-weight score excludes it.':''));
 };
 picker.onchange();
 el('trailMetric').onchange=()=>showMinute(+el('minuteSlider').value);
 for(const [k,[label,description]] of Object.entries(signalGuide)){
  const external=externalKeys.includes(k);
  const row=document.createElement('p');row.append(indicatorHint(k),' · '+description+(researchSignals[k]?' Available in replay charts.':k==='news_sentiment'?'':external?' Optional external input.':editable.includes(k)?'':' Unavailable in index replay.'));
  el('guide').append(row);
  if(!editable.includes(k)&&!external)continue;
  const field=document.createElement('div'),input=document.createElement('input');
  input.type='number';input.min=-5;input.max=5;input.step=.01;input.value=1;input.id='factor_'+k;input.required=true;
  if(external)input.value=0;
  input.setAttribute('aria-label',label+' multiplier');field.append(indicatorHint(k),k==='news_sentiment'?' · VADER override ×':' ×',input);el(external?'externalFields':'factorFields').append(field);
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
