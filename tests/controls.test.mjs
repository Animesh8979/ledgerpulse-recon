import test from 'node:test'
import assert from 'node:assert/strict'
import {controlTotals,reconcile,reviewState} from '../workbench/engine.mjs'

const event={ref:'R1',id:'A',amount:10001,fee:1}
const data={orders:[event],gateway:[event],bank:[{...event,amount:10000,fee:0}]}
const totals={orders_count:'1',orders_amount:'100.01',orders_fee:'0.01',gateway_count:'1',gateway_amount:'100.01',gateway_fee:'0.01',bank_count:'1',bank_amount:'100'}
test('three balanced files may still be incomplete',()=>{
 const rows=reconcile(data)
 assert.equal(rows[0].flags.length,0)
 const state=expected=>reviewState(rows,new Map(),controlTotals(rows,expected))
 assert.equal(state({}).ready,false)
 assert.equal(state(totals).ready,true)
 assert.equal(state({...totals,orders_count:2}).ready,false)
 assert.equal(state({...totals,bank_amount:'100.01'}).verified,7)
 for(const value of ['-1','1e2','1.001','NaN','1,00'])assert.throws(()=>state({...totals,orders_amount:value}))
})
test('a reviewed item can still block sign-off',()=>{
 const rows=reconcile(data), checks=controlTotals(rows,totals)
 for(const action of ['Escalated','Investigate'])assert.equal(reviewState(rows,new Map([['A',{action}]]),checks).ready,false)
 assert.equal(reviewState([],new Map(),checks).ready,false)
})
