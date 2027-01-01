import test from 'node:test'
import assert from 'node:assert/strict'
import checkpoint from '../workbench/checkpoint.mjs'
import {snapshot,restore} from '../workbench/handoff.mjs'
import run from '../workbench/engine.mjs'
test('restore matches the order and declines a changed statement',async()=>{
 const row=run(new URLSearchParams()).rows[0]
 const map=new Map([[row.id,{action:'Investigate',note:'Check the fee'}]])
 const raw=JSON.parse(await snapshot([row],map))
 const safe=checkpoint({...raw,bank:row.bank,owner:'not persisted'})
 assert.deepEqual(safe,raw)
 assert.equal((await restore([row],new Map(),JSON.stringify(safe))).count,1)
 const changed={...row,bank:[{ref:'NEW',fee:0,amount:100}]}
 assert.equal((await restore([changed],new Map(),JSON.stringify(safe))).count,0)
})
test('reject repeated IDs and malformed outcomes',()=>{
 const row={id:'A',version:'0'.repeat(64),action:'Escalated',note:'Recheck'}
 for(const entries of [[row,row],[{...row,note:' '}],[{...row,action:'Approved'}],[{...row,version:'short'}],[]])assert.throws(()=>checkpoint({entries}))
})
