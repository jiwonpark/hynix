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

const nodes = {};
function $(id) {return nodes[id] ??= {textContent:'',innerHTML:'',value:''};}
const ctx=vm.createContext({$,put:(id,t)=>{$(id).textContent=t;}});
vm.runInContext(script.slice(script.indexOf('const fmt ='),script.indexOf('const chart ='))+
                script.slice(script.indexOf('function ledger('),script.indexOf('function render(')),ctx);
assert.equal(ctx.forecastSkill({tests:0}),null);
assert.equal(ctx.forecastSkill({tests:2,zero_mae:0,mae:2}),null);
assert.equal(ctx.forecastSkill({tests:10,zero_mae:2,mae:1}),50);
assert.equal(ctx.forecastSkill({tests:10,zero_mae:2,mae:3}),-50);
const wallet={equity:1000,fees:0,qty:0,closed:0,count:0,fills:[],blocked:0,cash:1000,realized:0,open:0};
const wallets={original:{...wallet,equity:995,fees:6},split:wallet,hold:wallet,frozen:wallet};
assert.deepEqual({...ctx.difference(wallets)},{net:5,saved:6,gross:-1});
const forecasts=[1,5,15,30,60].map(seconds=>({seconds,tests:0,trained:0,directions:0,last:null,prediction:null,mae:null,zero_mae:null}));
const payload={reading:{ms:70000},comparison:{wallets,forecasts,started:10000},start_cash:1000,size:.05,fee_bp:10,latency_ms:100};
ctx.comparison(payload);
assert.match($('delta').textContent,/Waiting/);
assert.equal($('paired').innerHTML,'');
assert.doesNotMatch($('forecasts').innerHTML,/NaN|Infinity|0\.0%/);
Object.assign(payload.comparison,{ready_ms:70000,states:5,execution_updates:10,signals:0,original_signals:77});
Object.assign(forecasts[0],{prediction:-1,tests:20,trained:30,mae:.5,zero_mae:1,hits:2,directions:4});
ctx.comparison(payload);
assert.match($('forecasts').innerHTML,/\+50\.0%/);
assert.match($('forecasts').innerHTML,/50\.0% \(2\/4\)/);
assert.match($('attribution').textContent,/Gross difference -1.0000 USDT · Fees saved \+6.0000/);
assert.equal($('paired').innerHTML.match(/<tr /g).length,4);
$('fillsMode').value='split';
ctx.payload=payload;
vm.runInContext('data=payload;ledger()',ctx);
assert.match($('fills').innerHTML,/No simulated fills/);
assert.match(script,/aggregate\(data\.bars,data\.comparison\.entry_signals,seconds\)/);
console.log('Forecast error, flat baselines, matched wallets, warmup and separate fees passed');

const scores={
  gru:{prediction:.3,mae:.5,directions:5,hits:4,previous_skill:-5,recent_skill:18},
  tcn:{prediction:-.17,mae:1.5,directions:0,hits:0,previous_skill:null,recent_skill:0},
  split:{prediction:-.9,mae:1,directions:10,hits:3,previous_skill:4,recent_skill:-7},
};
const sequence=payload.comparison.sequence={
  forecasts:forecasts.map(f=>({...f,scores})),signals:{gru:5,tcn:2,original:3,split:0},
  wallets:{...wallets,gru:{...wallet,equity:1001,fees:1,count:1},tcn:wallet},
  books:1000,prints:2000,steps:32,buffered:32,execution_updates:{gru:90,tcn:90},samples:91
};
ctx.scorecard(payload);
assert.match($('neuralQ').textContent,/wait/);
assert.equal($('contest').innerHTML,'');
sequence.ready_ms=70000;
sequence.readings={gru:{ms:75000,source:'trade',entry:true,exit:false}};
ctx.scorecard(payload);
assert.match($('models').innerHTML,/GRU.+\+50\.0%.+80\.0% \(4\/5\).+-5\.0%.+\+18\.0%/);
assert.match($('models').innerHTML,/TCN.+-50\.0%/);
assert.equal($('contest').innerHTML.match(/<tr /g).length,5);
assert.match($('contest').innerHTML,/GRU.+\+1\.0000.+\+2\.0000/);
assert.match($('balances').innerHTML,/Buy.+Hold/);
assert.match($('neuralSource').textContent,/trade/);
assert.equal($('allErrors').innerHTML.match(/<tr>/g).length,5);
vm.runInContext('ahead=60;scorecard(data)',ctx);
assert.match($('checked').textContent,/60s ahead/);
assert.doesNotMatch($('models').innerHTML,/NaN|Infinity|undefined|[+-]50\.0%/);
$('fillsMode').value='seq-gru';
vm.runInContext('ledger()',ctx);
assert.match($('ledgerInfo').textContent,/of 1 fills/);
assert.match(script,/aggregate\(data\.bars,data\.comparison\.sequence\.entry_signals\[marker\],seconds\)/);
assert.match(script,/Sequence trial unavailable/);
console.log('GRU, TCN and linear matched checks, recent skill, balances, signal sources and ledger passed');

assert.ok(vm.runInContext("tuneMode && splitHeads && !stageMode && !fiveMode && !largeMode",ctx));
vm.runInContext("tuneMode=false;stageMode=false;fiveMode=false;largeMode=true",ctx);
const bigWallets=Object.fromEntries(vm.runInContext('Object.keys(largeNames)',ctx).map(k=>[k,{...wallet}]));
const classes=['gru','tcn','flow','blend','probe','frequency'];
const binaryForecasts=[60,180].map(seconds=>({
  seconds,tests:0,checks:[0,0,0],trained:[0,0,0],dropped:0,pending:3,last:null,
  scores:Object.fromEntries(classes.map(k=>[k,{p:null,brier:null,skill:null,value:null,calls:0,hits:0,buys:0,wins:0}])),
  weights:{gru:.4,tcn:.4,flow:.2},probe:{name:'Depth only',generation:0,tests:0},completed:[],block:20
}));
const large=sequence.large={wallets:bigWallets,exits:{},signals:{},samples:0,forecasts:binaryForecasts};
ctx.largeCard(payload);
assert.match($('largeTraining').textContent,/awaiting/);
assert.equal($('largeWallets').innerHTML,'');
assert.doesNotMatch($('largeForecasts').innerHTML,/NaN|Infinity|undefined/);
large.ready_ms=78000;
large.reading={source:'trade',ms:81000};
large.wallets.gru_60={...wallet,count:1,qty:.05,equity:1001,fees:.1};
large.signals.gru_60=12;
Object.assign(binaryForecasts[0],{tests:2,checks:[1,0,1],trained:[2,1,4]});
Object.assign(binaryForecasts[0].scores.gru,{p:[.03,.02,.95],value:-10,skill:15,brier:.05,calls:1,hits:1,buys:1,wins:1});
ctx.largeCard(payload);
assert.equal($('largeWallets').innerHTML.match(/<tr /g).length,5);
assert.equal($('existingWallets').innerHTML.match(/<tr /g).length,5);
assert.match($('largeWallets').innerHTML,/GRU · 60s.+\+1\.0000.+\+1\.1000.+12/);
assert.match($('largeForecasts').innerHTML,/GRU.+3\.00%.+2\.00%.+95\.00%.+-10\.00.+0\.05000.+\+15\.0%/);
assert.match($('largeCalls').innerHTML,/GRU.+1 \/ 1/);
assert.match($('largeChecks').textContent,/2 checks · 1 up · 0 down · 1 neither/);
assert.match($('largeTraining').textContent,/7 training outcomes/);
assert.match($('blendWeights').textContent,/GRU 40.0%/);
assert.match($('inputInfo').textContent,/trade/);
vm.runInContext('duration=180;largeCard(data)',ctx);
assert.match($('largeWallets').innerHTML,/TCN · 180s/);
assert.doesNotMatch($('largeWallets').innerHTML,/GRU · 60s/);
assert.match($('largeTraining').textContent,/awaiting/);
$('fillsMode').value='big-gru_60';
vm.runInContext('ledger()',ctx);
assert.match($('ledgerInfo').textContent,/of 1 fills/);
assert.match(script,/aggregate\(data\.bars,data\.comparison\.sequence\.large\.entry_signals/);
console.log('Large-move probabilities, matched wallet switches, both horizons and automatic trial scores passed');

const bundle = JSON.parse(fs.readFileSync(path.join(__dirname,'../research/stream_rl/pretrained.json'),'utf8'));
large.history = {...bundle,counts:Object.fromEntries(Object.entries(bundle.stats).map(([h,s])=>[h,s.trained]))};
large.pretraining = {samples:42,ready_ms:80000};
for(const f of binaryForecasts){
  f.match = {tests:2,checks:[0,1,1],updates:12,scores:{}};
  for(const model of ['pregru','livegru','pretcn','livetcn']){
    const key=model+'_'+f.seconds;
    large.signals[key]=3;
    f.match.scores[model]={p:[.01,.02,.97],calls:0,hits:0,brier:.027,value:-20};
  }
}
large.wallets.pregru_180={...wallet,count:2,closed:1,realized:1,equity:1001};
ctx.largeCard(payload);
assert.equal($('preRows').innerHTML.match(/<tr /g).length,4);
assert.equal($('preBalances').innerHTML.match(/<tr /g).length,4);
assert.match($('preRows').innerHTML,/pregru_180.+1\.00%.+0\.027000.+0 \/ 0.+\+1\.0000/);
assert.match($('preSummary').textContent,new RegExp(bundle.heldout['180'].tests+' checks'));
assert.match($('preSplit').textContent,/2026-07-01, 2026-08-01, 2026-09-01/);
assert.equal($('preTest').innerHTML.match(/<tr>/g).length,5);
assert.match($('preTest').innerHTML,new RegExp(bundle.heldout['180'].scores.gru.direction_auc.toFixed(3)));
$('fillsMode').value='big-pregru_180';
vm.runInContext('ledger()',ctx);
assert.match($('ledgerInfo').textContent,/of 2 fills/);
vm.runInContext('duration=60;largeCard(data)',ctx);
assert.match($('preRows').innerHTML,/pretcn_60/);
assert.doesNotMatch($('preRows').innerHTML,/NaN|undefined|pregru_180/);
assert.ok($('preSummary').textContent.includes(bundle.heldout['60'].tests.toLocaleString('en-US')+' checks'));
console.log('Historical split, frozen forecast scores and same-start live model comparisons passed');

const fiveBundle=JSON.parse(fs.readFileSync(path.join(__dirname,'../research/stream_rl/five_models.json'),'utf8'));
const fiveKeys=vm.runInContext('Object.keys(fiveNames)',ctx);
assert.equal(fiveKeys.length,10);
const keyed=fn=>Object.fromEntries(fiveKeys.map(k=>[k,fn(k)]));
const five=payload.horizons={
  ready_ms:1000,decisions:32,quoted:30,issued:3,stride_s:10,
  history:fiveBundle,reading:{ms:10100,coverage:[1,.5,.1]},exits:{},
  wallets:keyed(()=>({...wallet})), entry_signals:keyed(()=>[]),signals:keyed(()=>0),
  forecasts:[60,180,300,600,900].map(seconds=>({
    seconds,tests:0,updates:[0,0,0],interrupted:0,pending:3,dropped:0,continuous:0,
    scores:Object.fromEntries(['gru','tcn','frequency'].map(k=>[k,{p:[.02,.03,.95],value:-18,brier:null,
      calls:0,hits:0,continuous:null}]))
  }))
};
five.forecasts[0].last={settled:90000,outcome:2,interrupted:true};
Object.assign(five.forecasts[0],{updates:[0,0,2],tests:1,pending:1,interrupted:2});
five.forecasts[0].scores.gru.brier=.15;
five.forecasts[0].scores.frequency.brier=.20;
five.signals.tcn_900=7;
Object.assign(five.wallets.tcn_900,{equity:1002,cash:1002,realized:2,count:2,closed:1});
vm.runInContext('largeMode=false;fiveMode=true;fiveCard(data)',ctx);
assert.ok(ctx.fiveValid(five));
assert.equal($('fiveRows').innerHTML.match(/<tr /g).length,10);
assert.equal($('fiveBalances').innerHTML.match(/<tr /g).length,10);
assert.equal($('fiveHistory').innerHTML.match(/<tr>/g).length,5);
assert.equal($('fiveTraining').innerHTML.match(/<tr>/g).length,5);
assert.match($('fiveRows').innerHTML,/GRU · 1m.+0\.150000.+\+25\.0%/);
assert.match($('fiveRows').innerHTML,/TCN · 15m.+7<\/td><td>2<\/td><td>1<\/td>.+\+2\.0000/);
assert.match($('fiveHistory').innerHTML,new RegExp(fiveBundle.heldout['300'].scores.gru.move_auc.toFixed(3)));
assert.match($('fiveDates').textContent,/2026-10-01 · 2026-11-01 · 2026-12-01/);
assert.match($('fiveCoverage').textContent,/10s 100% · 1m 50% · 5m 10%/);
assert.match($('fiveTraining').innerHTML,/Neither · gap/);
assert.doesNotMatch($('fiveRows').innerHTML,/NaN|Infinity|undefined/);
$('fillsMode').value='hor-tcn_900';
vm.runInContext('ledger()',ctx);
assert.match($('ledgerInfo').textContent,/of 2 fills/);
assert.match(script,/aggregate\(data\.bars,data\.horizons\.entry_signals/);
five.wallets.gru_300.equity=null;
assert.ok(!ctx.fiveValid(five));
console.log('Five simultaneous horizons, gap reporting, frozen results, paper wallets and ledger passed');

const stageBundle=JSON.parse(fs.readFileSync(path.join(__dirname,'../research/stream_rl/stage_models.json'),'utf8'));
const stageKeys=vm.runInContext('Object.keys(stageNames)',ctx);
assert.equal(stageKeys.length,20);
const eachStage=fn=>Object.fromEntries(stageKeys.map(k=>[k,fn(k)]));
const staged=five.paired={
  ready_ms:1000,decisions:32,issued:3,history:{...stageBundle,test:fiveBundle.test},
  reading:{ms:10200},exits:{},wallets:eachStage(()=>({...wallet})),
  signals:eachStage(()=>0),entry_signals:eachStage(()=>[]),
  forecasts:[60,180,300,600,900].map(seconds=>({
    seconds,tests:0,checks:[0,0,0],updates:[0,0,0],interrupted:0,continuous:0,pending:3,dropped:0,
    scores:Object.fromEntries(['gru','split_gru','tcn','split_tcn'].map(k=>[k,{
      p:[.06,.04,.90],value:-17,move:.10,up_given_move:.60,direction_correct:0,
      move_auc:null,direction_auc:null,direction_brier:null,move_brier:null
    }]))
  }))
};
assert.ok(ctx.stageValid(staged));
vm.runInContext('fiveMode=false;stageMode=true;stageCard(data)',ctx);
assert.equal($('stageRows').innerHTML.match(/<tr /g).length,4);
assert.equal($('stageHistory').innerHTML.match(/<tr>/g).length,10);
assert.match($('stageRows').innerHTML,/split_gru_300.+10\.00%.+60\.00%.+6\.00%.+-17\.00.+—/);
assert.doesNotMatch($('stageRows').innerHTML,/NaN|undefined|Infinity|0 \/ 0/);
const lastStage=staged.forecasts[4];
Object.assign(lastStage,{checks:[1,1,0],updates:[1,1,1],tests:2,pending:0,continuous:1,interrupted:2});
Object.assign(lastStage.scores.split_tcn,{direction_auc:.75,move_brier:.178,direction_brier:.242,direction_correct:1.5});
Object.assign(staged.wallets.split_tcn_900,{equity:1003,cash:1003,realized:3,count:2,closed:1});
staged.signals.split_tcn_900=6;
$('fillsMode').value='stg-split_tcn_900';
vm.runInContext('stageSeconds=900;stageCard(data);ledger()',ctx);
assert.match($('stageRows').innerHTML,/split_tcn_900.+0\.750.+1\.5 \/ 2.+>6<.+>2<.+\+3\.0000/);
assert.match($('stageBalances').innerHTML,/split_tcn_900.+0\.17800.+0\.24200/);
assert.match($('stageTraining').innerHTML,/15m.+>3<.+>2<.+1 \/ 1/);
assert.match($('ledgerInfo').textContent,/of 2 fills/);
assert.match(script,/aggregate\(data\.bars,data\.horizons\.paired\.entry_signals/);
staged.wallets.split_gru_600.equity=null;
assert.ok(!ctx.stageValid(staged));
assert.ok(!ctx.stageValid(undefined));
console.log('Joint vs two-stage probabilities, direction-only checks, interruption counts, wallets and ledger passed');

const encoderKeys=vm.runInContext('Object.keys(tuneNames)',ctx);
assert.equal(encoderKeys.length,40);
const matchEncoders=fn=>Object.fromEntries(encoderKeys.map(k=>[k,fn()]));
const tuned=five.tuning={
  ...staged,history:null,signals:matchEncoders(()=>0),entry_signals:matchEncoders(()=>[]),
  wallets:matchEncoders(()=>({...wallet})),
  encoders:Object.fromEntries(['gru','tcn','split_gru','split_tcn'].map(k=>[k,{steps:3,distance:.000125}])),
  forecasts:staged.forecasts.map(f=>({...f,scores:Object.fromEntries(Object.entries(f.scores).flatMap(
    ([name,s])=>[[name,{...s}],['adaptive_'+name,{...s}]]))}))
};
assert.ok(ctx.tuningValid(tuned));
const finalScores=tuned.forecasts.at(-1).scores;
Object.assign(finalScores.adaptive_split_tcn,{move_brier:.089,direction_brier:.363,direction_auc:.65});
tuned.signals.adaptive_split_tcn_900=3;
Object.assign(tuned.wallets.adaptive_split_tcn_900,{count:2,closed:1,realized:.25,cash:1000.25,equity:1000.25});
$('fillsMode').value='enc-adaptive_split_tcn_900';
vm.runInContext('stageMode=false;tuneMode=true;stageCard(data);ledger()',ctx);
assert.equal($('stageRows').innerHTML.match(/<tr /g).length,4);
assert.match($('stageRows').innerHTML,/adaptive_split_tcn_900.+TCN · Adaptive.+0\.650.+>3<.+>2<.+\+0\.2500/);
assert.match($('stageRows').innerHTML,/split_gru_900.+GRU · Frozen/);
assert.match($('ledgerInfo').textContent,/of 2 fills/);
assert.match($('tuneStatus').innerHTML,/3 steps · distance 0\.000125/);
assert.equal($('tuneDelta').innerHTML.match(/<tr>/g).length,10);
assert.match($('tuneDelta').innerHTML,/TCN · 15m.+\+50\.0%.+-50\.0%.+\+0\.2500/);
assert.doesNotMatch($('tuneDelta').innerHTML,/undefined|NaN|Infinity/);
assert.equal($('stageHistorical').hidden,true);
assert.equal($('stageHistory').innerHTML,'');
vm.runInContext('splitHeads=false;stageSeconds=300;stageCard(data)',ctx);
assert.match($('stageRows').innerHTML,/adaptive_gru_300.+adaptive_tcn_300/);
assert.doesNotMatch($('stageRows').innerHTML,/split_/);
assert.equal($('dirCountLabel').textContent,'Qualifying moves');
assert.match(script,/aggregate\(data\.bars,data\.horizons\.tuning\.entry_signals/);
tuned.encoders.gru.steps=0;
assert.ok(!ctx.tuningValid(tuned));
tuned.encoders.gru.steps=3;
tuned.wallets.adaptive_gru_900.equity=null;
assert.ok(!ctx.tuningValid(tuned));
assert.ok(!ctx.tuningValid(undefined));
console.log('Live encoder updates, matched adaptive forecasts, horizon errors, wallet and signal isolation passed');
