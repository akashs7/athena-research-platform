// Execute the same aggregation function the private monitor uses.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('monitor/index.html', 'utf8');
const code = html.slice(html.indexOf('function aggregateSessions('), html.indexOf('function sessionAnalysis('));
const aggregate = vm.runInNewContext(code+'\naggregateSessions');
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
console.log('Multi-session metrics passed');
