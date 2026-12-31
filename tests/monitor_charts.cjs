// Optional browser regression test. All routes are fulfilled locally.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const day='2026-12-30';
const candles=Array.from({length:150},(_,i)=>{
 const open=25000+10*Math.sin(i/10)+i*.2;
 return {at:new Date(Date.parse(day+'T03:45:00Z')+60000*i).toISOString(),
         open,high:open+3,low:open-3,close:open+2*Math.sin(i),samples:20};
}).filter((_,i)=>i!==30);
const rows=candles.map((c,i)=>({at:c.at,spot:c.close,action:'OBSERVE',failed:[],score:i<15?null:.55*Math.cos(i/13)}));
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});
 try{
 const page=await browser.newPage({viewport:{width:1280,height:900}});
 page.setDefaultTimeout(4000);
 const errors=[];
 page.on('pageerror',e=>{errors.push(e.message);console.error(e)});
 await page.context().route('**/*',route=>{
  const path=new URL(route.request().url()).pathname;
  if(['/','/studio.js','/charts.js'].includes(path))
   return route.fulfill({path:'monitor'+(path==='/'?'/index.html':path)});
  if(path==='/api/session')return route.fulfill({json:{day:new URL(route.request().url()).searchParams.get('day')||day,
   days:['2026-11-30','2026-12-29',day,'2026-12-31'],now:candles.at(-1).at,latest:candles.at(-1).at,
   candles,quotes:[],ticks:2980,samples:0,heartbeat:1,active:true,hours:['09:15','15:30']}});
  if(path==='/api/operations')return route.fulfill({json:{day,days:[day],timeline:{rows,generated_at:rows.at(-1).at},
   brokers:{generated_at:rows.at(-1).at,series:rows.filter((_,i)=>i%5===0).map(({at},i)=>({
    at,matched:100,bid:i,ask:i+2,mid:i+1,either:i+4,age_ms:900+i*20,request_ms:100,skew_ms:120+i}))}}});
  return route.fulfill({status:503,json:{}});
 });
 await page.goto('http://localhost/');
 const box=page.locator('#plot .minuteChart'),tip=page.locator('#plot .chartTip');
 await box.waitFor();
 await page.evaluate(()=>{
  const source={grade:'B',reasons:['low_event_coverage']};
  renderEventQuality(source,{matched:12,groww:24,matched_minutes:2,paired_minutes:1,
   either_outside:3,bid_size_diff:2,ask_size_diff:3,spread_diff:7,mean_spread_gap_paise:5,liquid_agreement:8});
 });
 assert.match(await page.locator('#sessionGrade').textContent(),/quality B/);
 assert.match(await page.locator('#streamDetail').textContent(),/12 of 24/);
 await page.evaluate(()=>renderEventQuality());
 assert.match(await page.locator('#sessionGrade').textContent(),/unavailable/);
 await page.click('#day');
 const calendar=page.locator('dialog.sessionCalendar');
 if(process.env.CHART_PREVIEW)await calendar.screenshot({path:process.env.CHART_PREVIEW+'/session-picker.png'});
 assert(await calendar.locator('[aria-label="2026-12-27"]').isDisabled());
 assert(await calendar.locator('[aria-label="2026-12-31"]').isDisabled());
 await calendar.locator('[aria-label="Previous month"]').click();
 assert.equal(await calendar.locator('strong').innerText(),'November 2026');
 await Promise.all([page.waitForResponse(r=>r.url().endsWith('day=2026-11-30')),
  calendar.locator('[aria-label="2026-11-30"]').click()]);
 await page.click('#day');
 await calendar.getByText('Today').click();
 await page.waitForFunction(()=>document.getElementById('day').value==='2026-12-30');
 await page.locator('[data-mode=candles]').click();
 assert.equal(await page.locator('[data-mode=candles]').getAttribute('aria-pressed'),'true');
 await box.focus();await page.keyboard.press('ArrowLeft');
 assert.match(await tip.innerText(),/11:43 IST[\s\S]*Open[\s\S]*High[\s\S]*Low[\s\S]*Close/);
 await page.locator('#plot [data-zoom=in]').click();
 assert(await page.locator('#plot [data-zoom=out]').isEnabled());
 const before=await page.locator('#plot .chartValue').innerText();
 await box.hover();await page.mouse.down();await page.mouse.move(210,605,{steps:4});await page.mouse.up();
 await page.locator('#price').hover();
 assert.notEqual(await page.locator('#plot .chartValue').innerText(),before);
 await page.locator('#plot [data-zoom=out]').click();
 assert(await page.locator('#plot [data-zoom=all]').isDisabled());
 await page.locator('#plot [data-zoom=in]').click();
 await page.locator('#plot [data-zoom=all]').click();
 await page.click('[data-expand]');
 assert((await box.boundingBox()).height>400);
 await page.click('#plot [data-zoom=in]');
 await page.keyboard.press('Escape');
 await page.locator('#chartHome canvas').waitFor();
 assert(await page.locator('#plot [data-zoom=out]').isEnabled());
 await page.click('#plot [data-zoom=all]');
 const popupPromise=page.context().waitForEvent('page',{timeout:5000});
 await page.click('[data-popout]');
 const popup=await popupPromise;
 await popup.locator('#plot canvas').waitFor({timeout:5000});
 assert.equal(await popup.locator('[data-mode=candles]').getAttribute('aria-pressed'),'true');
 assert(await popup.locator('#niftyPanel').isVisible());
 if(process.env.CHART_PREVIEW)await popup.screenshot({path:process.env.CHART_PREVIEW+'/chart-window.png'});
 assert(!await popup.locator('#marketPage .grid').first().isVisible());
 await popup.click('#plot [data-zoom=in]');
 await popup.click('#refresh');
 assert(await popup.locator('#plot [data-zoom=out]').isEnabled());
 await popup.close();
 const bounds=await box.boundingBox();
 await page.mouse.move(bounds.x+6+(bounds.width-82)*30.5/150,bounds.y+80);
 assert.match(await tip.innerText(),/No observation/);
 await page.locator('[data-mode=line]').click();
 await page.locator('#signalsTab').click();
 await page.locator('#forwardPlot canvas').waitFor();
 assert.match(await page.locator('#termMeaning').innerText(),/Exponential Moving Average/);
 await page.selectOption('#explainKey','spread');
 assert.match(await page.locator('#termExample').innerText(),/32.50/);
 await page.selectOption('#explainKey','orb_15');
 assert.match(await page.locator('#termMeaning').innerText(),/Opening Range Breakout/);
 assert.match(await page.locator('#termExample').innerText(),/Research indicator/);
 await page.evaluate(()=>workerExplanation({mode:'pause',age:2,
  signal:{technical:Object.fromEntries(Object.keys(researchSignals).map(k=>[k,.12]))}},{}));
 await page.locator('#researchReadings summary').click();
 assert.equal(await page.locator('#technicalValues .valueRow').count(),8);
 await page.locator('#researchReadings summary').click();
 await page.locator('#forwardPlot canvas').hover();
 assert.match(await page.locator('#forwardPlot .chartTip').innerText(),/Score/);
 await page.evaluate(rows=>{
  const timeline=rows.map((r,i)=>({...r,signal:{ema20:r.spot,ema50:r.spot-i,rsi:42,adx:26,finbert:{scaled:.12}},
    inputs:{atr:23,macd:3,macd_signal:2,raw:Object.fromEntries(Object.keys(researchSignals).map(k=>[k,i*.01]))}}));
  if(Object.keys(researchSignals).length!==8)throw Error('Expected eight research indicators');
  for(const key of ['ema','rsi','macd','atr','adx','news',...Object.keys(researchSignals)]){
   document.querySelector('#trailMetric').value=key;
   if(document.querySelector('#trailMetric').value!==key)throw Error('Missing selector '+key);
   plotMarket({timeline},20,{decisions:rows},.6,false);
   if(document.querySelectorAll('#priceTrail svg').length!==3)throw Error('Missing replay plot '+key);
  }
 },rows);
 await page.locator('#theme').click();
 for(const width of [1280,1100,768,390,320]){
  await page.setViewportSize({width,height:850});
  for(const tab of ['signalsTab','opsTab','marketTab']){
   await page.locator('#'+tab).click();
   await page.waitForTimeout(100);
   if(tab==='opsTab'){
    await page.locator('#brokerPrices svg').waitFor();
    assert.equal(await page.locator('#brokerCharts svg').count(),2);
    assert.match(await page.locator('#brokerCount').innerText(),/3,000 matched/);
    if(process.env.CHART_PREVIEW&&width===1280)
     await page.locator('#brokerCharts').screenshot({path:process.env.CHART_PREVIEW+'/broker-charts.png'});
    await page.evaluate(()=>renderBrokerCharts(null));
    assert(await page.locator('#brokerCharts').isHidden());
   }
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
   assert(overflow<=1,tab+' viewport overflow '+overflow+' at '+width);
   assert(await page.locator('.tabs').evaluate(t=>t.scrollWidth<=t.clientWidth+1),'tabs overflow at '+width);
   if(tab==='marketTab'&&width===390){
    await page.click('#day');
    assert(await calendar.evaluate(d=>d.scrollWidth<=d.clientWidth+1));
    await page.keyboard.press('Escape');
    await page.click('[data-expand]');
    assert(await page.locator('#chartDialog').evaluate(d=>d.scrollWidth<=d.clientWidth+1));
    await page.click('#closeChart');
   }
   if(process.env.CHART_PREVIEW&&[1280,390].includes(width))
    await page.screenshot({path:process.env.CHART_PREVIEW+'/'+tab+width+'.png'});
  }
 }
 assert.deepEqual(errors,[]);
 console.log('Monitor charts passed');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
