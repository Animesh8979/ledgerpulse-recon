import {test} from 'node:test'
import assert from 'node:assert/strict'
import sample, {reconcile, variance, closeReport, parseFile, templateCsv, reviewCsv} from '../workbench/engine.mjs'

const row = (ref, amount, fee=0, id='SR-1') => ({id, ref, amount, fee})
const caseWith = changes => reconcile({
  orders: [row('O',10000,200)], gateway: [row('G',10000,200)], bank: [row('B',9800)], ...changes
})[0]

for (const batch of ['day', 'month']) {
  test(batch+' templates round-trip including quotes, BOM, split legs and paise', () => {
    const {input,rows} = sample(new URLSearchParams({batch}))
    const files = Object.fromEntries(Object.entries(input).map(([name,items]) =>
      [name,parseFile('\uFEFF'+templateCsv(name,items)+'\r\n',name)]))
    assert.deepEqual(files,input)
    assert.deepEqual(reconcile(files),rows)
    const report = closeReport(rows)
    const factor = batch === 'day' ? 1 : 15
    assert.equal(report.flagged,12*factor)
    assert.equal(report.balancedFlags,factor)
    assert.equal(report.net,39495*factor)
    assert.equal(report.shortfall-report.excess,report.net)
    assert.equal(report.due-report.received,report.net)
    assert.equal(report.buckets.reduce((n,b) => n+b.net,0),report.net)
  })
}

test('an overcapture and a higher fee can cancel despite a correct deposit', () => {
  const r = caseWith({gateway:[row('G',10100,300)]})
  assert.deepEqual(r.flags,['Capture mismatch','Fee variance'])
  assert.deepEqual(variance(r),{capture:-100, fees:100, payout:0, unresolved:null})
  const report = closeReport([r])
  assert.equal(report.net,0)
  assert.equal(report.shortfall,0)
  assert.equal(report.buckets[0].excess,100)
  assert.equal(report.buckets[1].shortfall,100)
  assert.equal(report.balancedFlags,1)
})

test('a split payout is compared once at the order level', () => {
  const r = caseWith({gateway:[row('G',9999,198)],bank:[row('A',901),row('B',8899)]})
  assert.deepEqual(variance(r),{capture:1, fees:-2, payout:1, unresolved:null})
  assert.equal(r.gap,0)
  assert.equal(closeReport([r]).buckets[2].count,1)
})

test('unsupported attribution is explicitly unresolved, including zero gaps', () => {
  for (const changes of [{orders:[]},{orders:[row('A',5000,100),row('B',5000,100)]},
    {gateway:[]},{gateway:[row('X',4000,80),row('Y',6000,120)]},{bank:[]}]) {
    const r = caseWith(changes)
    assert.deepEqual(variance(r),{capture:null,fees:null,payout:null,unresolved:r.gap})
    assert.deepEqual(closeReport([r]).buckets.map(b => b.count),[0,0,0,1])
  }
})

test('matching net totals do not hide distinct short and excess deposits', () => {
  const rows = [caseWith({bank:[row('A',9801)]}),caseWith({bank:[row('B',9799)]})]
  const result = closeReport(rows)
  assert.deepEqual(result.buckets[2], {key:'payout',count:2,shortfall:1,excess:1,net:0})
  assert.equal(result.net,0)
  assert.equal(result.balancedFlags,0)
  assert.equal(result.shortfall,1)
  assert.equal(result.excess,1)
})

test('reconciliation refuses inconsistent evidence and invalid inputs', () => {
  assert.throws(() => closeReport([{...caseWith({}),gap:1}]), /Unbalanced/)
  assert.throws(() => caseWith({bank:[row('dup',1),row('dup',2)]}),/Repeated/)
  assert.throws(() => caseWith({orders:[row('=A1',1)]}),/References/)
  assert.throws(() => caseWith({gateway:[row('fee',10,11)]}),/Invalid amount/)
  const header = 'order_id,reference,amount_inr\n'
  assert.throws(() => parseFile(header+'x,y,1','invalid'),/Unknown/)
  for (const line of ['"x",y,"12,000"', 'x,y,"1.23','x,y,1.005','x,y,-1','x,y,1e2']) {
    assert.throws(() => parseFile(header+line,'bank'))
  }
  assert.throws(() => parseFile(header+'x,y,1\n'.repeat(20001),'bank'), /20,000/)
})

test('CSV evidence keeps split references and escapes reviewer text', () => {
  const r = caseWith({bank:[row('P1',800),row('P2',8999)]})
  const reviews = new Map([[r.id,{action:'Escalated',note:'  =HYPERLINK("abc")'}]])
  const lines = reviewCsv([r],reviews).split('\r\n')
  assert.equal(lines.length,2)
  assert.ok(lines[1].includes(`"Escalated","'  =HYPERLINK(""abc"")"`))
  assert.ok(lines[1].endsWith('"0.00","0.00","0.01","","O","G","P1 | P2"'))
  assert.ok(reviewCsv([caseWith({bank:[]})],new Map()).endsWith('"","","","98.00","O","G",""'))
})
