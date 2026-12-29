// Execute the same aggregation function the private monitor uses.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('monitor/index.html', 'utf8');
const code = html.slice(html.indexOf('function aggregateSessions('), html.indexOf('function sessionAnalysis('));
const aggregate = vm.runInNewContext(code+'\naggregateSessions');
const explorer = html.slice(html.indexOf('function average('), html.indexOf('function renderExplorer('));
const forward = vm.runInNewContext(explorer+'\nforwardStats', {fmt: x=>x==null?'missing':x});
const sample = (score, points)=>({score, moves:{5:points}});
assert.deepEqual([...forward([sample(.8,4),sample(-.7,-8),sample(.1,0),sample(-.6,null)],5)],
    ['5 min','3 / 4',4,(100*2/3)+'%','1 / 2','1 / 1']);
assert.deepEqual([...forward([sample(.6,null)],5)],['5 min','0 / 1','missing','—','0 / 0','0 / 0']);
function session(net, date) {
    return {day: date, coverage: {eligible: 10, minutes: 60},
        results: ['weighted','ema'].map(strategy=>({
            strategy, net, trades: net == null ? 0 : 1, wins: net > 0 ? 1 : 0,
            fees: 0, unresolved: false
        }))};
}
const runs = [session(10000, 'a'), session(-4000, 'b'), session(null, 'c')];
const result = aggregate(runs)[0];
assert.equal(result.expectancy, 3000);
assert.equal(result.closeDrawdown, 4000);
assert.equal(result.active, 2);
assert.equal(result.positive, 1);
assert.equal(result.series[2].cumulative, 6000);
assert.equal(aggregate([runs[2]])[0].expectancy, null);
runs[1].results[1].unresolved = true;
assert.equal(aggregate(runs)[0].expectancy, null);
assert.equal(aggregate(runs)[1].series[1].net, null);
runs[1].results[1].unresolved = false;
runs[0].coverage.eligible = 0;
assert.equal(aggregate(runs)[1].series[2].cumulative, null);
const studio = fs.readFileSync('monitor/studio.js','utf8');
const insight = vm.runInNewContext(studio+'\ndriverInsight');
assert.match(insight(Math.tanh(.12),.1,.01,[['macd_hist',.08],['ema_cross',.03]]),/Without MACD histogram.*0.03998.*below threshold/);
assert.match(insight(-.03,.1,0,[['rsi_centered',-.03]]),/pushing the score down/);
assert.equal(insight(null,.1,0,[]),'');
const summaries = vm.runInNewContext(studio+'\nsummaryRows',{fmt:String});
const study = [session(500,'one'),session(-100,'two')];
for(const d of study){
    d.rules = {threshold:.6,hold_minutes:90,stop:25000};
    d.variants = [{...d.results[0],strategy:'alternative',parameters:{threshold:.25,hold:15,stop:50},
        decisions:[{score:-.25},{score:null},{score:.2}],drawdown:100}];
}
assert.equal(summaries(study)[2].triggers,2);
assert.equal(summaries(study)[2].net,400);
assert.equal(summaries(study)[2].win,'50%');
study[1].variants[0].unresolved=true;
assert.equal(summaries(study)[2].net,null);
assert.equal(summaries(study)[0].net,400);
console.log('Multi-session metrics passed');
