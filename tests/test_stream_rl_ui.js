const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '..', 'stream-rl.html'), 'utf8');
const script = html.split('<script>')[1].split('</script>')[0];
new vm.Script(script);
const {aggregate, moving} = vm.runInNewContext(
  script.slice(script.indexOf('function aggregate('), script.indexOf('function latest(')) +
  '\n({aggregate, moving})'
);
const rows = Array.from({length: 31}, (_,i) => [1000*i, 100+i, 102+i, 99+i, 101+i]);
const signals = [[2000,5,12,1], [4000,2,0,0], [9000,0,0,2], [30000,1,1,1]];
const bars = aggregate(rows, signals, 5);
assert.equal(bars.length, 6, 'omit a forming group');
assert.deepEqual({...bars[0]}, {time:0,open:100,high:106,low:99,close:105,n:5,hits:20});
assert.equal(bars[1].hits, 2);
assert.equal(aggregate(rows,signals,1).length, 31);
assert.equal(aggregate(rows,signals,10).length, 3);
assert.equal(moving(bars,3,5)[3].value,115);
const missing = aggregate(rows.filter(r=>r[0]!==13000),signals,5);
assert.equal(missing.length,5);
assert.equal(moving(missing,2,5)[2].value,undefined,'never average across a gap');
assert.equal(moving(missing,2,5)[3].value,122.5);
assert.match(script,/aggregate\(data\.bars,data\.entry_signals,seconds\)/);
assert.match(script,/cache:'no-store',credentials:'omit'/);
assert.doesNotMatch(script,/\/api\/|localStorage|method:\s*['"]POST/);
assert.match(html,/PAPER ONLY/);
console.log('Real-time RL chart intervals, gaps, markers and isolation passed');
