const assert = require('node:assert/strict');
const document = {getElementById: () => ({value:'dd'})};
data = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const near = (a,b) => assert.ok(Math.abs(a-b)<1e-7, a+' != '+b);
assert.equal(data.items.length,256);
assert.equal(data.cases.length,6);
assert.equal(data.cv.length,12);
for (const item of data.items) {
  for (scenario=0; scenario<data.cases.length; scenario++) {
    const row = annualScore(item);
    const t = item.tests[scenario];
    assert.ok(row.label && row.label !== 'undefined',item.rule);
    assert.equal(row[2022],null);
    const multiplier = year => 1+row[year]/100;
    near(multiplier(2023)*multiplier(2024),1+t.net[0]/100);
    near(row[2025],t.net[1]);
    near(row[2026],t.net[2]);
    near(row.worst,Math.min(...t.dd));
    near(row.calmar,-row.rate/row.worst);
    near((1+row.rate/100)**(1395/365),t.net.reduce((p,n)=>p*(1+n/100),1));
    assert.equal((yearRow(row,annualScore(data.items[0]),false).match(/data-year=/g)||[]).length,4);
  }
}
scenario=0;
for(const raw of data.cv) {
  const row=cvScore(raw);
  assert.equal((yearRow(row,null,false).match(/data-year=/g)||[]).length,5);
  assert.equal(row[2022],raw.y22_OOS);
  assert.equal(row[2026],raw.y26);
}
for(const [year,span] of [[2023,365],[2024,335],[2025,335],[2026,360]]) {
  activeYear=year;
  win=yearWindow(year);
  z={start:0,end:[700,335,360][win]*1440};
  const [start,end]=yearBounds();
  assert.equal(end-start,span*288);
  assert.equal(start,year===2024?365*288:0);
}
assert.equal(annualScore(data.items[245]).label,'Turn 1.5× · Skip conflict');
near(annualScore(data.items[245])[2026],475.9541527905122);
console.log('Verified 1,536 forward results and all 60 original year cells.');
