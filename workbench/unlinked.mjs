import {reconcile,serializeCsv} from './engine.mjs'

// A single candidate is a lead, never authority to post money. Count competing
// partial, conflicting or unpaired records even when they cannot be suggested.
export function investigate(files){
  const loose=files.bank.filter(b=>b.id==='')
  if(!loose.length)throw Error('No blank bank order IDs. Use the settlement desk for linked payouts.')
  // Validate all references, duplicate checks and per-file bounds in the normal engine.
  // The temporary ID is discarded before building the actual candidate index.
  reconcile({...files,bank:files.bank.map(b=>b.id===''?{...b,id:'VALIDATION'}:b)})
  const rows=reconcile({...files,bank:files.bank.filter(b=>b.id!=='')})
  const index=new Map(), demand=new Map()
  for(const row of rows){
    const clean=row.orders.length===1 && row.gateway.length===1 && !row.bank.length &&
      row.paid===row.order && row.net===row.expected
    const amounts=new Set([row.expected-row.received,row.net-row.received])
    // A partial posting can be a correction. Keep its face value in the
    // ambiguity index as well as its balance until the remainder is clear.
    if(row.received>0 && (row.received<row.net || row.received<row.expected)){
      amounts.add(row.net);amounts.add(row.expected)
    }
    // Include individual ambiguous postings as blockers without combining subsets.
    if(row.orders.length>1||row.gateway.length>1){
      for(const tx of [...row.orders,...row.gateway]) amounts.add(tx.amount-tx.fee)
    }
    for(const amount of amounts){
      if(amount<=0)continue
      if(!index.has(amount))index.set(amount,[])
      index.get(amount).push({id:row.id,clean})
    }
  }
  for(const b of loose)demand.set(b.amount,(demand.get(b.amount)||0)+1)
  const results=loose.map(b=>{
    const options=index.get(b.amount)||[]
    const reason=!options.length?'No open amount':options.length>1?'Multiple orders':
      demand.get(b.amount)>1?'Repeated credit':!options[0].clean?'Incomplete or conflicting records':'Verify reference'
    return {ref:b.ref,amount:b.amount,reason,count:options.length,credits:demand.get(b.amount),
      candidate:reason==='Verify reference'?options[0].id:null,
      examples:options.slice(0,4).map(r=>r.id)}
  })
  const sum=entries=>entries.reduce((s,r)=>s+r.amount,0)
  const total=sum(loose), proposed=sum(results.filter(r=>r.candidate))
  return {results,total,proposed,held:total-proposed,bankTotal:sum(files.bank),linked:sum(files.bank)-total}
}

export function evidence(report){
  return serializeCsv([['bank_reference','amount_inr','open_orders','same_value_credits','finding','candidate_only','possible_ids_first_four'],
    ...report.results.map(r=>[r.ref,(r.amount/100).toFixed(2),r.count,r.credits,r.reason,r.candidate||'',r.examples.join(' | ')])])
}

export function example(){
  const amounts=[22000,49500,49500,17500,37500,13000,35000]
  const ledger=prefix=>amounts.map((amount,i)=>({id:'SR-'+(3101+i),ref:prefix+(i+1),amount,fee:amount*2/100}))
  const bank=[21560,48510,17150,17150,36750,12740,34300,25000].map((amount,i)=>({
    ref:'NEFT-'+(9501+i),id:i===6?'SR-3107':'',amount,fee:0
  }))
  const gateway=ledger('G')
  gateway.splice(4,1)
  return {orders:ledger('O'),gateway,bank}
}
