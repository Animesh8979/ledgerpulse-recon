import test from 'node:test'
import assert from 'node:assert/strict'
import {priority,restore,snapshot} from './handoff.mjs'
const row = (id,gap)=>({id,gap,flags:['Check'],orders:[],gateway:[],
 bank:[{ref:'a',amount:10,fee:0},{ref:'b',amount:20,fee:0}]})
const rows = [row('A',10),row('B',100),row('C',0),row('D',-200),row('E',20)]
const decisions = new Map([['A',{action:'Explained',note:'Checked'}],['B',{action:'Escalated',note:'Ask finance'}]])
test('smallest 80% set excludes explained, excess and balanced items',()=>{
 const p = priority(rows,decisions)
 assert.deepEqual([p.total,p.covered,p.balanced,p.pending],[120,100,1,4])
 assert.deepEqual(p.top.map(r=>r.id),['B'])
 assert.equal(priority([rows[2]],decisions).top.length,0)
})
test('unchanged transactions resume across a re-sort, edited credits and existing notes are protected',async()=>{
 const file = await snapshot(rows,decisions)
 const copy = structuredClone(rows)
 copy[0].bank.reverse()
 copy[1].bank[0].amount++
 const result = await restore(copy,new Map(),file)
 assert.deepEqual(result.skipped,['B'])
 assert.deepEqual(result.merged.get('A'),decisions.get('A'))
 assert.equal((await restore(rows,decisions,file)).count,0)
})
test('rejects partial imports, duplicate orders and untrusted action strings',async()=>{
 const file = JSON.parse(await snapshot(rows,decisions))
 file.entries.push(file.entries[0])
 await assert.rejects(restore(rows,new Map(),JSON.stringify(file)))
 file.entries.pop()
 file.entries[1].action = '<img>'
 await assert.rejects(restore(rows,new Map(),JSON.stringify(file)))
 assert.equal(decisions.size,2)
})
