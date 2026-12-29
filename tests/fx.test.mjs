import {test} from 'node:test'
import assert from 'node:assert/strict'
import {ecbSeries, verifyFX, rupees, toPaise} from '../workbench/forex.mjs'
import {fxService} from '../workbench/fx-service.mjs'

const now = Date.parse('2026-12-29T08:00:00Z')
const rows = Array.from({length:15},(_,i) => ({date:'2026-12-'+(12+i),base:'USD',quote:'INR',rate:90 + i / 10}))
test('reject invalid dates, gaps, old data, duplicate dates and different pairs',async ()=>{
  assert.deepEqual(verifyFX([...rows].reverse(), now),rows)
  for (const patch of [{date:'2026-12-40'},{date:'2026-12-30'},{base:'EUR'},{quote:'CAD'},
    {rate:NaN},{rate:0},{rate:'91.00'},{date:'2026-12-12'}])
    assert.throws(()=>verifyFX([...rows,{...rows.at(-1),...patch}], now))
  assert.throws(()=>verifyFX(rows, now+3*86400000))
  assert.throws(()=>verifyFX([...rows.slice(0,4),...rows.slice(10)],now))
  const data = await ecbSeries(async url=>{
    const u = new URL(url)
    assert.equal(u.origin, 'https://api.frankfurter.dev')
    assert.equal(u.searchParams.get('from'),'2026-11-24')
    assert.equal(u.searchParams.get('providers'),'ECB')
    return rows
  },now)
  assert.equal(data.rows.length,15)
})
test('round exactly once, even on a half paise and sub-cent token prices',()=>{
  assert.equal(toPaise('0.01',93.5),94n)
  assert.equal(toPaise('0.000000000001',93.5),0n)
  assert.equal(toPaise('123456789.27',93.5),1154320979675n)
  assert.equal(rupees(-123456789n),'−₹12,34,567.89')
})
test('concurrent readers share a fetch and errors are retried', async()=>{
  let hits=0
  const fx=fxService(async()=>{
    if (++hits === 1) throw Error('offline')
    return rows.map((r,i)=>({...r,date:new Date(Date.now()-(14-i)*86400000).toISOString().slice(0,10)}))
  })
  const mock=()=>({status:200,setHeader(){},writeHead(n){this.status=n;return this},end(text){return [this.status,JSON.parse(text)]}})
  assert.equal((await fx(mock()))[0],503)
  const results=await Promise.all([fx(mock()),fx(mock()),fx(mock())])
  assert.deepEqual(results.map(r=>r[0]),[200,200,200])
  assert.equal((await fx(mock()))[1].rows.length,15)
  assert.equal(hits,2)
})
import {reconcile, exportCsv, HEADER} from '../workbench/settlement-fx.mjs'
import {checkoutCase,variance,parseFile,templateCsv,reconcile as reconcileSale} from '../workbench/engine.mjs'
test('a checkout crosses into three auditable statements and reproduces all four outcomes',()=>{
  for(const mode of ['split','higher-fee','missing','offset']){
    const {input,rows}=checkoutCase('#spice-390',mode)
    const rebuilt=Object.fromEntries(Object.entries(input).map(([key,items])=>[key,parseFile(templateCsv(key,items),key)]))
    const [r]=reconcileSale(rebuilt)
    assert.equal(r.order,39000)
    assert.equal(r.gap,rows[0].gap)
    if(mode==='split') assert.equal(r.status,'Matched split')
    if(mode==='higher-fee') assert.equal(r.gap,1250)
    if(mode==='missing') assert.equal(r.gap,19110)
    if(mode==='offset'){
      assert.deepEqual(r.flags,['Fee variance','Excess deposit'])
      assert.equal(r.gap,0)
      assert.equal(variance(r).fees,1250)
      assert.equal(variance(r).payout,-1250)
    }
  }
  for(const bad of ['#spice-0','#spice-214','#spice-47401','#spice-390username','#spice-390.5','#spice-390?user=123'])
    assert.throws(()=>checkoutCase(bad))
})
const compute = (lines,limit=50)=>reconcile([HEADER,...lines].join('\n'),rows,limit,now)
test('shortfalls and surpluses cannot hide behind a balanced total',()=>{
  const result=compute(['A,2026-12-12,100,8910,10','B,2026-12-12,100,9070,10'])
  assert.deepEqual(result.totals,{gross:1800000n,credit:1798000n,fees:2000n,short:8000n,gain:8000n,reviews:2,held:0})
  assert.equal(result.rows[1].bps,'-88.89')
  assert.match(exportCsv(result),/9070\.00,10\.00,2026-12-12,90,9000\.00,-80\.00,-88\.89,50,Surplus/)
})
test('no future fill, no silent omissions, threshold on exact unrounded gap',()=>{
  const {rows:r,totals:t}=compute(['EARLY,2026-12-01,1,90,0','PREV,2026-12-28,1,91.40,0',
    'AT,2026-12-12,1,89.55,0','OVER,2026-12-12,1,89.54,0'])
  assert.equal(r[0].status,'No rate')
  assert.equal(r[1].fix.date,'2026-12-26')
  assert.equal(t.held,1)
  assert.equal(t.gross,27140n)
  assert.equal(t.reviews,1)
  assert.equal(r[2].status,'Within')
  assert.equal(r[3].status,'Short')
})
test('reject duplicate IDs, spreadsheet formulas, bad dates and invalid precision',()=>{
  const row='A,2026-12-14,100,9010,10'
  for (const invalid of [row,'a,2026-12-15,1,0,0','=SUM(1),2026-12-12,100,9000,0','B,2026-12-31,2,180,0',
                       'B,2026-12-12,1,10,0.001','B,2026-12-12,0,0,0','B,2026-12-12,1,90,-1'])
    assert.throws(()=>compute([row,invalid]),/Line 3/)
  assert.throws(()=>compute([row],1.5))
})
