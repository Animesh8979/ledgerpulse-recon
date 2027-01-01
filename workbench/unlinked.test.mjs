import test from 'node:test'
import assert from 'node:assert/strict'
import {investigate,evidence,example} from './unlinked.mjs'
test('all money is conserved and no ambiguous credit is assigned',()=>{
 const input=example(), backup=structuredClone(input)
 const r=investigate(input)
 assert.deepEqual(input,backup)
 assert.deepEqual(r.results.filter(x=>x.candidate).map(x=>x.candidate),['SR-3101','SR-3106'])
 assert.deepEqual(r.results.map(x=>x.reason),['Verify reference','Multiple orders','Repeated credit','Repeated credit','Incomplete or conflicting records','Verify reference','No open amount'])
 assert.equal(r.held+r.proposed+r.linked,r.bankTotal)
 assert.equal(evidence(r).split('\r\n').length,8)
})
test('reused bank reference, blank source ID and unsafe references stop the batch',()=>{
 const files=example()
 files.bank[6].ref=files.bank[0].ref
 assert.throws(()=>investigate(files),/Repeated/)
 for(const name of ['orders','gateway']){
  const f=example();f[name][0].id=''
  assert.throws(()=>investigate(f),/References/)
 }
 const f=example();f.bank[0].ref='=sum(A1)'
 assert.throws(()=>investigate(f),/References/)
})
test('partial, previously settled and conflicting rows cannot create false unique suggestions',()=>{
 const f=example()
 f.bank.push({ref:'EXTRA',amount:26950,id:'SR-3102',fee:0})
 f.bank.push({ref:'REPEAT',amount:34300,id:'',fee:0})
 f.gateway.find(g=>g.id==='SR-3106').fee++
 const r=investigate(f)
 assert.equal(r.results[0].reason,'Multiple orders')
 assert.equal(r.results.at(-1).reason,'No open amount')
 assert.equal(r.proposed,0)
})
test('large tie group keeps output bounded',()=>{
 const n=20000
 const make=prefix=>Array.from({length:n},(_,i)=>({id:prefix==='B'?'':'S'+i,amount:123,ref:prefix+i,fee:0}))
 const r=investigate({orders:make('O'),gateway:make('G'),bank:make('B')})
 assert.equal(r.proposed,0)
 assert.equal(r.results[0].count,n)
 assert.equal(r.results.at(-1).examples.length,4)
})
