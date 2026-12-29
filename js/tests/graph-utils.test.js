'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const U = require('../graph-utils.js');
const DAY = '2026-11-16';
function item(group, suffix='1000') {
  const ids = {both:['ETF:009816','TW50'],tw50_only:['TW50'],etf_009816_only:['ETF:009816']}[group];
  return {label:suffix+' 示例',stock_id:'TW:'+suffix,ticker:suffix,path:'data/stocks/'+suffix+'/graph.json',
    ...(ids ? {universe_ids:ids,universe_group:group,universe_as_of:DAY} : {})};
}
const stocks=[item('tw50_only','1000'),item('etf_009816_only','1001'),item('both','1002'),item('unknown','1003')];

test('legacy remains unknown, not inferred from stock ticker',()=>assert.equal(U.groupOf({stock_id:'TW:2330'}),'unknown'));
test('membership types remain distinct',()=>assert.deepEqual(stocks.map(U.groupOf),['tw50_only','etf_009816_only','both','unknown']));
test('partial metadata rejected',()=>assert.throws(()=>U.groupOf({universe_group:'both'})));
test('contradictory group rejected',()=>assert.throws(()=>U.groupOf({...item('both'),universe_group:'tw50_only'})));
test('duplicate source IDs rejected',()=>assert.throws(()=>U.groupOf({...item('both'),universe_ids:['TW50','TW50']})));
test('invalid calendar day rejected',()=>assert.throws(()=>U.groupOf({...item('both'),universe_as_of:'2026-02-30'})));
test('inclusive filters count overlap once',()=>{
  assert.equal(U.select(stocks,'tw50').length,2);assert.equal(U.select(stocks,'etf_009816').length,2);
  assert.equal(U.select(stocks,'both').length,1);assert.equal(U.select(stocks,'all').length,4);
  assert.equal(U.select(stocks,'unknown').length,1);
});
test('search combines with group filter',()=>{
  assert.equal(U.select(stocks,'tw50',' 1002 ').length,1);
  assert.equal(U.select(stocks,'tw50','1001').length,0);
  assert.equal(U.select(stocks,'all','示例').length,4);
});
test('unknown mode rejected',()=>assert.throws(()=>U.select(stocks,'other')));
test('counts distinguish union and unknown',()=>assert.deepEqual(U.counts(stocks),{
  all:4,tw50:2,etf_009816:2,both:1,tw50_only:1,etf_009816_only:1,unknown:1
}));
test('safe paths only',()=>{
  assert.equal(U.graphPath(stocks[0].path),stocks[0].path);
  for(const p of ['../private.json','https://example.org/a','/data/stocks/1/graph.json','data/stocks/../graph.json','data/stocks/%2e%2e/graph.json','data/stocks/1/graph.json?x=1']) assert.throws(()=>U.graphPath(p));
});
test('source links reject credentials and executable schemes',()=>{
  assert.equal(U.externalURL('https://example.org/source'),'https://example.org/source');
  for(const value of ['javascript:alert(1)','data:text/html,hi','https://u:p@example.org','//example.org','https://a.example/b c',{},null]) assert.equal(U.externalURL(value),null);
});
test('empty manifest is valid UI empty state',()=>assert.deepEqual(U.manifest({stocks:[]}),{stocks:[]}));
test('duplicate manifest path rejected',()=>assert.throws(()=>U.manifest({stocks:[stocks[0],stocks[0]]})));
test('unsafe manifest checksum rejected',()=>assert.throws(()=>U.manifest({stocks:[{...stocks[0],sha256:'invalid'}]})));
test('graph rejects node-edge ID collision and bad scores',()=>{
  const graph={nodes:[{id:'a'},{id:'b'}],edges:[{id:'e',source:'a',target:'b',relation:'contains',score:.8}]};
  assert.equal(U.graph(graph),graph);
  for(const delta of [{id:'a'},{target:'missing'},{score:NaN},{score:true},{score:1.1},{target:'a'}]) assert.throws(()=>U.graph({...graph,edges:[{...graph.edges[0],...delta}]}));
});
test('manifest/graph membership must agree',()=>{
  const stock=item('both');
  const graph={stock_id:stock.stock_id,nodes:[{id:'stock:'+stock.stock_id,...stock}],edges:[]};
  assert.equal(U.graph(graph,stock),graph);
  assert.throws(()=>U.graph({...graph,stock_id:'TW:9999'},stock));
  assert.throws(()=>U.graph({...graph,nodes:[{id:'stock:'+stock.stock_id,...stock,universe_as_of:'2026-11-15'}]},stock));
});
test('SHA256 verifies exact bytes, rejects mixed release',async()=>{
  const bytes=new TextEncoder().encode('{"test":1}');
  const sha=createHash('sha256').update(bytes).digest('hex');
  await U.verifyBytes(bytes,sha);
  await assert.rejects(()=>U.verifyBytes(new TextEncoder().encode('{"test":2}'),sha));
});

test('related stock membership must also be valid before rendering', () => {
  const malformed = {nodes:[{id:'a',type:'stock',universe_group:'both'}],edges:[]};
  assert.throws(() => U.graph(malformed), /歸屬資料不完整/);
});


test('numeric relations are facts, not cosine or trading signals', () => {
  assert.equal(U.RELATIONS.has_market_price, '盤後行情');
  assert.equal(U.RELATIONS.has_financial_metric, '財務數值');
});

function alertFixture() {
  const categories={price_volume:[],monthly_revenue:[]};
  for(const [rule,group] of Object.entries({price_change:'price_volume',volume_ratio:'price_volume',
      revenue_yoy:'monthly_revenue',revenue_mom:'monthly_revenue',revenue_yoy_change:'monthly_revenue',revenue_yoy_trend:'monthly_revenue'})) {
    categories[group].push({rule_id:rule,category:group,title:rule,status:'insufficient_data',reason:'missing_history',
      value:null,unit:'percent',threshold:5,formula:'synthetic',target_period:'2020-07-31',baseline:{},evidence:[],id:'a'.repeat(64)});
  }
  return {schema_version:'research-alerts-1.0',stock_id:'TW:1000',known_at:'2020-08-15T20:00:00+08:00',config:{},warnings:[],categories};
}
test('independent alert groups retain missing-data states',()=>{
  const a=alertFixture();assert.equal(U.alerts(a,'TW:1000'),a);
  assert.equal(U.ALERT_STATUS.insufficient_data,'資料不足，無法評估');assert.equal(a.score,undefined);
});
test('old graph without alerts remains supported',()=>assert.doesNotThrow(()=>U.graph({nodes:[{id:'a'}],edges:[]})));
test('alert stock and category mismatch fail closed',()=>{
  assert.throws(()=>U.alerts(alertFixture(),'TW:9999'));
  const a=alertFixture();a.categories.price_volume[0].category='monthly_revenue';assert.throws(()=>U.alerts(a,'TW:1000'));
});
test('evaluated alert requires finite textual value',()=>{
  for(const value of [null,true,'NaN','Infinity','']) {
    const a=alertFixture();Object.assign(a.categories.price_volume[0],{status:'triggered',value});
    assert.throws(()=>U.alerts(a,'TW:1000'));
  }
  const a=alertFixture();Object.assign(a.categories.price_volume[0],{status:'triggered',value:'-5.000000'});
  assert.doesNotThrow(()=>U.alerts(a,'TW:1000'));
});
test('alert checks cannot disappear or use unknown recommendation status',()=>{
  const a=alertFixture();a.categories.monthly_revenue.pop();assert.throws(()=>U.alerts(a,'TW:1000'));
  const b=alertFixture();b.categories.price_volume[0].status='buy';assert.throws(()=>U.alerts(b,'TW:1000'));
});
test('alert evidence future timestamps are rejected',()=>{
  const a=alertFixture();a.categories.price_volume[0].evidence=[{observed_at:'2021-01-01T00:00:00Z'}];
  assert.throws(()=>U.alerts(a,'TW:1000'));
});
test('malformed graph alert extension cannot silently render',()=>{
  assert.throws(()=>U.graph({stock_id:'TW:1000',nodes:[{id:'a'}],edges:[],research_alerts:{}}));
});

test('daily analysis accepts only a valid day and two bounded, comparable distributions', () => {
  const counts = {higher: 3, equal: 1, lower: 2, missing: 2};
  const summary = {trade_date: '2020-01-02', twse: counts, tpex: counts};
  const read = daily_analysis => U.manifest({stocks, daily_analysis});
  assert.deepEqual(read(summary).daily_analysis, summary);
  for (const value of [null, {...summary, path: 'secret'}, {...summary, trade_date: '2999-01-01'}, {...summary, trade_date: '2020-02-30'},
    {...summary, trade_date: '0000-01-01'}, {...summary, twse: null}, {twse: counts},
    ...[{higher: 0, equal: 0, lower: 0}, {extra: 2}, {higher: true}, {lower: 0.5},
      {equal: -1}, {missing: 10000}].map(change => ({...summary, tpex: {...counts, ...change}}))]) {
    assert.throws(() => read(value), /盤後分析/);
  }
});

test('daily percentages round half up without including missing quotes', () => {
  const counts = {higher: 7, equal: 0, lower: 1993, missing: 1};
  assert.deepEqual(U.dailyDistribution(counts),
    {total: 2000, higher: '0.4%', equal: '0.0%', lower: '99.7%'});
});

test('company graph supports search, separate peer metrics and paired source evidence',()=>{
  const company = {market:'twse',sector:'電子',eps:0,yoy:null,source:91998,price:[],industry:[],semantic:[]};
  const net = {as_of:'2026-12-22',quarter:'2026-09-30',month:'2026-11-30',days:['2026-12-14','2026-12-15',
    '2026-12-16','2026-12-17','2026-12-18'],companies:{
    '1101':{...company,name:'甲',semantic:[['1102',.95,0,1,'法說會']],price:[['1102',-.9]],industry:['1102']},
    '1102':{...company,name:'乙'}}, documents:['1101','1102'].map((code,i)=>({
      code,title:'法說會 '+code,row:2+i,at:'2026-12-21T08:30:00+08:00'}))};
  const entries=U.companyEntries(net,'2026-12-18');
  assert.equal(U.select(entries,'all','乙')[0].ticker,'1102');
  assert.equal(U.networkCoverage(net),1);
  assert.equal(U.companyHeadlines(net,'1102')[0].row,3);
  assert.match(U.announcementLocator(net.documents[0]),/1101.*第 2 列/);
  const result=U.companyGraph(net,entries[0]);
  assert.deepEqual(result.edges.map(e=>e.relation),['semantic_similarity','industry','price_correlation']);
  assert.equal(result.nodes.length,2);
  assert.equal(result.edges[2].correlation,-.9);
  assert.match(result.edges[0].description,/法說會 1101.*法說會 1102/s);
  net.documents.reverse();
  assert.throws(()=>U.companyGraph(net,entries[0]));
});

test('company selection checks date consistency and leads with a full ranking',()=>{
  const net={days:['2026-12-21'], companies:{'1001':{name:'甲',semantic:[]},'1002':{name:'乙',semantic:[1,2,3]}}};
  assert.throws(()=>U.companyEntries({...net,days:Array(5).fill('2026-12-21')},'2026-12-21'));
  net.days=['2026-12-15','2026-12-16','2026-12-17','2026-12-18','2026-12-21'];
  assert.throws(()=>U.companyEntries(net,'2026-12-20'));
  assert.equal(U.companyEntries(net,'2026-12-21')[0].ticker,'1002');
  net.companies['1002'].semantic.pop();
  assert.equal(U.companyEntries(net,'2026-12-21')[0].ticker,'1002');
  assert.match(U.announcementLocator({code:'1002',row:2,at:'2026-12-12T12:34:00+08:00',captured_on:'2026-12-15'}),/擷取 2026-12-15/);
});

test('announcement dates identify only represented captures in date order',()=>{
  const net={as_of:'2026-01-08',documents:[{},{}]};
  assert.equal(U.announcementSample(net),'2026-01-08 擷取');
  net.documents=['2026-01-07','2026-01-05','2026-01-07'].map(captured_on=>({captured_on}));
  assert.equal(U.announcementSample(net),'主旨擷取日 2026-01-05、2026-01-07。歷史主旨僅供對照，公告可能已更正或撤回。');
});
