// Pure logic shared by the local CSV importer and the server's synthetic batch.
export function reconcile(input) {
  const groups = new Map()
  function collect(id) {
    if (!groups.has(id)) groups.set(id,{id,orders:[],gateway:[],bank:[]})
    return groups.get(id)
  }
  for(const source of ['orders','gateway','bank']){
    const entries=input[source]
    if(!Array.isArray(entries)||entries.length>20000) throw Error('Use up to 20,000 rows per file.')
    const seen=new Set()
    for(const row of entries){
      if(![row.id,row.ref].every(id=>typeof id==='string'&&/^[a-z0-9][a-z0-9._-]{0,47}$/i.test(id))) throw Error('References must start with a letter or digit. Use letters, digits, dots, dashes and underscores only.')
      if(seen.has(row.ref)) throw Error('Repeated '+source+' reference '+row.ref+'. Give each transaction a separate reference.')
      seen.add(row.ref)
      if(![row.amount,row.fee].every(v=>Number.isSafeInteger(v)&&v>=0&&v<=10000000000)||!row.amount||row.fee>row.amount)throw Error('Invalid amount or fee on '+row.ref)
      collect(row.id)[source].push(row)
    }
  }
  const sum=(rows,k)=>rows.reduce((a,r)=>a+r[k],0)
  return [...groups.values()].map(g=>{
    const order=sum(g.orders,'amount'),paid=sum(g.gateway,'amount'),fee=sum(g.gateway,'fee'),bank=sum(g.bank,'amount')
    const expected=order-sum(g.orders,'fee'),gap=expected-bank,flags=[]
    if(!order)flags.push('Missing order')
    if(g.orders.length>1) flags.push('Order conflict')
    if(!paid)flags.push('Missing capture')
    if(g.gateway.length>1) flags.push('Multiple captures')
    if(order&&paid&&paid!==order)flags.push('Capture mismatch')
    if(order&&paid&&fee!==sum(g.orders,'fee'))flags.push('Fee variance')
    if(!bank)flags.push('Missing deposit')
    else if(bank!==paid-fee)flags.push(bank<paid-fee?'Short deposit':'Excess deposit')
    return {...g,order,paid,fee,net:paid-fee,received:bank,expected,gap,flags,
      status:flags[0]||(g.bank.length>1?'Matched split':'Matched')}
  }).sort((a,b)=>Number(!!b.flags.length)-Number(!!a.flags.length)||Math.abs(b.gap)-Math.abs(a.gap)||a.id.localeCompare(b.id))
}
export function parseFile(text,source){
  const lines=text.replace(/^\uFEFF/,'').trim().split(/\r?\n/)
  const header='order_id,reference,amount_inr'+(source==='bank'?'':',fee_inr')
  if(lines.shift().trim()!==header||!lines.length)throw Error(source+': expected '+header+' followed by records.')
  const money=(v,n)=>{
    if(!/^\d{1,9}(\.\d{1,2})?$/.test(v))throw Error(source+' line '+n+': use a positive amount with at most two decimals.')
    const [whole,fraction='']=v.split('.')
    return Number(whole)*100+Number(fraction.padEnd(2,'0'))
  }
  return lines.map((line,i)=>{
    const parts=line.split(',').map(x=>x.trim())
    if(parts.length!==(source==='bank'?3:4))throw Error(source+' line '+(i+2)+': incorrect column count.')
    const [id,ref,amount,fee='0']=parts
    return {id,ref,amount:money(amount,i+2),fee:money(fee,i+2)}
  })
}
export default function run(q){
  const input={orders:[],gateway:[],bank:[]}
  const size=q.get('batch')==='month'?720:48
  for(let i=1;i<=size;i++){
    const id='SR-'+(10000+i),amount=[495,245,375,195,445,225,175,215][i%8]*100*(1+i%4)
    const fee=amount*2/100,k=i%24
    const add=(source,ref,amount,fee=0)=>input[source].push({id,ref:ref+i,amount,fee})
    if(k!==4)add('orders','O',amount,fee)
    if(k===7)continue
    const charged=k===2?fee+1135:fee
    add('gateway','G',amount,charged)
    if(k===3)add('gateway','X',amount,fee)
    if(k===6)continue
    const due=amount-charged
    if(k===5||k===9){add('bank','A',Math.floor(due/2));add('bank','B',Math.ceil(due/2))}
    else add('bank','P',k===1?due-3500:k===3?due*2:due)
  }
  return {input,rows:reconcile(input)}
}
