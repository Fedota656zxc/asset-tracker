const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../index.src.html'), 'utf8');
function functionSource(name) {
  const start = source.indexOf('async function ' + name + '(');
  const next = source.indexOf('\n}', start) + 2;
  return source.slice(start, next);
}
async function run(local) {
  let url, payload;
  const sandbox = {LOCAL: local, URLSearchParams, TextEncoder, Date,
    positive: n => Number.isFinite(n) && n > 0,
    fetch: async path => {url = path; return {ok: true, json: async () => structuredClone(payload)}}};
  vm.createContext(sandbox);
  vm.runInContext(functionSource('requestStockHistory') + '\n' + functionSource('purchaseUsdRate'), sandbox);
  payload = {ts: Date.now()/1000, points: [[1704067200,10,9,11],[1704153600,12,11,13]]};
  const result = await sandbox.requestStockHistory({exchange:'nyse',id:'BRK/B'}, '2024-01-01');
  if(local) assert.match(url, /^\/api\/stock-history\?/);
  else {
    assert.equal(url, 'history/nyse/42524b2f42.json');
    assert.equal(new URL(url, 'https://example.github.io/asset-tracker/').pathname, '/asset-tracker/history/nyse/42524b2f42.json');
    assert.equal(result.points.length, 1);
    await assert.rejects(() => sandbox.requestStockHistory({exchange:'nyse',id:'IBM'}, '2020-01-01'), /раньше/);
  }
  payload = {rate: 450, rates: {'2024-01-01': 460}};
  assert.equal(await sandbox.purchaseUsdRate('2024-01-01'), local ? 450 : 460);
  payload = {};
  await assert.rejects(() => sandbox.purchaseUsdRate('2024-01-01'), /недоступен/);
  payload = {unavailable:true, points:[]};
  await assert.rejects(() => sandbox.requestStockHistory({exchange:'nasdaq',id:'AAPL'}), /не предоставил/);
}
(async()=>{await run(false); await run(true); console.log('Web and local market routing: passed');})().catch(error=>{console.error(error);process.exitCode=1;});
