import test from 'node:test'
import assert from 'node:assert/strict'
import days from '../workbench/statement.mjs'
import {statementRows,auditCash,treasury} from '../workbench/treasury.mjs'
test('20 dated statements balance and the published rounding residual stays visible',()=>{
 const report=auditCash(days)
 assert.equal(report.length,20)
 assert.ok(report.every(d=>d.sources&&!d.flags.length))
 assert.equal(report.at(-1).residual,-1)
 assert.equal(report.at(-1).status,'Within rounding')
 assert.equal(report[0].carry,null)
})
test('equal offsetting source errors and carry changes need review even at zero net residual',()=>{
 const d={...days.at(-1)}
 d.deposits++;d.withdrawals++;d.open++;d.close+=2
 const r=auditCash([days.at(-2),d]).at(-1)
 assert.equal(r.residual,0)
 assert.deepEqual(r.flags,['Tables disagree','Opening changed'])
 d.close+=3
 assert.equal(auditCash([d])[0].status,'Review')
})
test('fail closed on missing, duplicate and stale source data',async()=>{
 const titles=['Treasury General Account (TGA) Opening Balance','Total TGA Deposits (Table II)','Total TGA Withdrawals (Table II) (-)','Treasury General Account (TGA) Closing Balance']
 const a=days.flatMap(d=>titles.map((account_type,k)=>({record_date:d.date,table_nbr:'I',account_type,open_today_bal:[d.open,d.inflow,d.outflow,d.close][k]})))
 const b=days.flatMap(d=>['Withdrawals','Deposits'].map(transaction_type=>({record_date:d.date,table_nbr:'II',account_type:'Treasury General Account Total '+transaction_type,transaction_type,transaction_today_amt:d[transaction_type.toLowerCase()]})))
 assert.deepEqual(statementRows(a,b),days)
 assert.throws(()=>statementRows(a.slice(1),b))
 assert.throws(()=>statementRows(a,b.concat(b[0])))
 const get=async url=>({data:url.includes('deposits_withdrawals')?b:a})
 await assert.rejects(treasury(get,Date.parse('2027-01-20')),/stale/)
})
