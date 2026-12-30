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
const rows=candles.map((c,i)=>({at:c.at,spot:c.close,action:'OBSERVE',score:i<15?null:.55*Math.cos(i/13)}));
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});
 try{
 const page=await browser.newPage({viewport:{width:1280,height:900}});
 page.setDefaultTimeout(4000);
 const errors=[];
 page.on('pageerror',e=>{errors.push(e.message);console.error(e)});
 await page.route('**/*',route=>{
  const path=new URL(route.request().url()).pathname;
  if(['/','/studio.js','/charts.js'].includes(path))
   return route.fulfill({path:'monitor'+(path==='/'?'/index.html':path)});
  if(path==='/api/session')return route.fulfill({json:{day,days:[day],now:candles.at(-1).at,latest:candles.at(-1).at,
   candles,quotes:[],ticks:2980,samples:0,heartbeat:1,active:true,hours:['09:15','15:30']}});
  if(path==='/api/operations')return route.fulfill({json:{day,days:[day],timeline:{rows,generated_at:rows.at(-1).at}}});
  return route.fulfill({status:503,json:{}});
 });
 await page.goto('http://localhost/');
 const box=page.locator('#plot .minuteChart'),tip=page.locator('#plot .chartTip');
 await box.waitFor();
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
 const bounds=await box.boundingBox();
 await page.mouse.move(bounds.x+6+(bounds.width-82)*30.5/150,bounds.y+80);
 assert.match(await tip.innerText(),/No observation/);
 await page.locator('[data-mode=line]').click();
 await page.locator('#signalsTab').click();
 await page.locator('#forwardPlot canvas').waitFor();
 assert.match(await page.locator('#termMeaning').innerText(),/Exponential Moving Average/);
 await page.selectOption('#explainKey','spread');
 assert.match(await page.locator('#termExample').innerText(),/32.50/);
 await page.locator('#forwardPlot canvas').hover();
 assert.match(await page.locator('#forwardPlot .chartTip').innerText(),/Score/);
 await page.evaluate(rows=>{
  const timeline=rows.map((r,i)=>({...r,signal:{ema20:r.spot,ema50:r.spot-i,rsi:42,adx:26,finbert:{scaled:.12}},
    inputs:{atr:23,macd:3,macd_signal:2}}));
  for(const key of ['ema','rsi','macd','atr','adx','news']){
   document.querySelector('#trailMetric').value=key;
   plotMarket({timeline},20,{decisions:rows},.6,false);
   if(document.querySelectorAll('#priceTrail svg').length!==3)throw Error('Missing replay plot '+key);
  }
 },rows);
 await page.locator('#theme').click();
 for(const width of [1280,1100,768,390,320]){
  await page.setViewportSize({width,height:850});
  for(const tab of ['signalsTab','marketTab']){
   await page.locator('#'+tab).click();
   await page.waitForTimeout(100);
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
   assert(overflow<=1,tab+' viewport overflow '+overflow+' at '+width);
   assert(await page.locator('.tabs').evaluate(t=>t.scrollWidth<=t.clientWidth+1),'tabs overflow at '+width);
   if(process.env.CHART_PREVIEW&&[1280,390].includes(width))
    await page.screenshot({path:process.env.CHART_PREVIEW+'/'+tab+width+'.png'});
  }
 }
 assert.deepEqual(errors,[]);
 console.log('Monitor charts passed');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
