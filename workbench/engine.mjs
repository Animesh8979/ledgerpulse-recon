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
// Positive components reduce the cash received. Never infer a cause from
// ambiguous or missing records, even when their combined gap happens to be zero.
export function variance(row) {
  const {orders, gateway, bank, order, paid, fee, net, received, gap} = row
  if (orders.length !== 1 || gateway.length !== 1 || !bank.length) {
    return {capture: null, fees: null, payout: null, unresolved: gap}
  }
  return {capture: order - paid, fees: fee - orders[0].fee, payout: net - received, unresolved: null}
}

export function closeReport(rows) {
  const buckets = ['capture','fees','payout','unresolved'].map(key =>
    ({key, count: 0, shortfall: 0, excess: 0, net: 0}))
  const report = {due: 0, received: 0, shortfall: 0, excess: 0, net: 0, flagged: 0, balancedFlags: 0, buckets}
  for (const row of rows) {
    const parts = variance(row)
    let total = 0
    for (const bucket of buckets) {
      const amount = parts[bucket.key]
      if (amount === null || (amount === 0 && bucket.key !== 'unresolved')) continue
      bucket.count++
      bucket.shortfall += Math.max(0, amount)
      bucket.excess += Math.max(0, -amount)
      bucket.net += amount
      total += amount
    }
    if (total !== row.gap || total !== row.expected - row.received) {
      throw Error('Unbalanced settlement for ' + row.id)
    }
    report.due += row.expected
    report.received += row.received
    report.shortfall += Math.max(0, row.gap)
    report.excess += Math.max(0, -row.gap)
    report.net += total
    if (row.flags.length) {
      report.flagged++
      if (!row.gap) report.balancedFlags++
    }
  }
  return report
}

export function serializeCsv(records) {
  return records.map(line => line.map(cell =>
    '"' + String(cell).replaceAll('"','""') + '"').join(',')).join('\r\n')
}

function inr(n) {
  return n === null ? '' : (n / 100).toFixed(2)
}

export function templateCsv(name, rows) {
  const extra = name === 'bank' ? [] : ['fee_inr']
  return serializeCsv([
    ['order_id','reference','amount_inr',...extra],
    ...rows.map(r => [r.id,r.ref,inr(r.amount),...extra.map(() => inr(r.fee))])
  ])
}

export function reviewCsv(rows, reviews) {
  const safe = text => /^\s*[=+@-]|^[\t\r\n]/.test(text) ? "'" + text : text
  const refs = items => items.map(item => item.ref).join(' | ')
  return serializeCsv([
    ['order_id','due_inr','gateway_net_inr','bank_inr','gap_inr','flags','decision','note',
      'capture_gap_inr','fee_gap_inr','payout_gap_inr','unresolved_gap_inr',
      'order_refs','gateway_refs','bank_refs'],
    ...rows.map(r => {
      const {capture,fees,payout,unresolved} = variance(r)
      const review = reviews.get(r.id)
      return [r.id,inr(r.expected),inr(r.net),inr(r.received),inr(r.gap),
        r.flags.join(' | '),review?.action || r.status,safe(review?.note || ''),
        inr(capture),inr(fees),inr(payout),inr(unresolved),
        refs(r.orders),refs(r.gateway),refs(r.bank)]
    })
  ])
}

export function parseFile(text,source){
  if (!['orders','gateway','bank'].includes(source)) throw Error('Unknown settlement source.')
  const lines=text.replace(/^\uFEFF/,'').trim().split(/\r?\n/)
  // The templates quote all cells. No field in this fixed schema admits
  // embedded commas, double quotes or newlines, so reject instead of guessing.
  const fields=(line,n)=>line.split(',').map(raw=>{
    const cell=raw.trim()
    if(!cell.includes('"'))return cell
    if(!/^"[^"]*"$/.test(cell))throw Error(source+' line '+n+': malformed quoted field.')
    return cell.slice(1,-1)
  })
  const header='order_id,reference,amount_inr'+(source==='bank'?'':',fee_inr')
  if(fields(lines.shift(),1).join(',')!==header||!lines.length)throw Error(source+': expected '+header+' followed by records.')
  if(lines.length>20000)throw Error(source+': use up to 20,000 rows per file.')
  const money=(v,n)=>{
    if(!/^\d{1,9}(\.\d{1,2})?$/.test(v))throw Error(source+' line '+n+': use a positive amount with at most two decimals.')
    const [whole,fraction='']=v.split('.')
    return Number(whole)*100+Number(fraction.padEnd(2,'0'))
  }
  return lines.map((line,i)=>{
    const parts=fields(line,i+2)
    if(parts.length!==(source==='bank'?3:4))throw Error(source+' line '+(i+2)+': incorrect column count.')
    const [id,ref,amount,fee='0']=parts
    return {id,ref,amount:money(amount,i+2),fee:money(fee,i+2)}
  })
}
// This fragment contains only the simulated gross total. Rebuild all postings
// locally, keeping the fee example separate from an order's payment method.
export function checkoutCase(fragment, mode='split') {
  const m = /^#spice-([1-9]\d{2,4})$/.exec(fragment)
  if (!m || Number(m[1]) < 215 || Number(m[1]) > 47400 ||
      !['split','higher-fee','missing','offset'].includes(mode)) throw Error('Invalid demo settlement.')
  const amount = Number(m[1]) * 100
  const id = 'SR-DEMO-' + m[1]
  const fee = Number(m[1]) * 2
  const added = mode === 'higher-fee' || mode === 'offset' ? 1250 : 0
  const net = amount - fee - added
  const first = Math.floor(net / 2)
  const input = {
    orders:[{id,ref:'ORDER-1',amount,fee}],
    gateway:[{id,ref:'CAPTURE-1',amount,fee:fee+added}],
    bank:[{id,ref:'BANK-1',amount:first,fee:0}]
  }
  if (mode !== 'missing') input.bank.push({id,ref:'BANK-2',amount:net-first+(mode==='offset'?added:0),fee:0})
  return {input,rows:reconcile(input)}
}

// Reconcile rows first so every ref, fee, amount and source has passed validation.
export function controlTotals(rows, expected={}){
 const checks=[]
 for(const name of ['orders','gateway','bank']){
  const entries=rows.flatMap(r=>r[name])
  for(const field of name==='bank'?['count','amount']:['count','amount','fee']){
   const key=name+'_'+field, value=String(expected[key]??'').trim()
   const actual=field==='count'?entries.length:entries.reduce((n,row)=>n+row[field],0)
   const count=field==='count'
   if(value&&!(count?/^\d{1,5}$/:/^\d{1,13}(?:\.\d{1,2})?$/).test(value))throw Error('Invalid '+name+' '+field+'. Enter a non-negative '+(count?'row count.':'INR amount without commas.'))
   const [whole,fraction='']=value.split('.')
   const wanted=!value?null:count?Number(value):Number(whole)*100+Number(fraction.padEnd(2,'0'))
   const delta=wanted===null?null:actual-wanted
   checks.push({name,field,actual,wanted,delta})
  }
 }
 return checks
}

export function reviewState(rows,reviews,checks){
 let open=0,investigating=0,escalated=0,explained=0
 for(const row of rows){
  const action=reviews.get(row.id)?.action
  if(action==='Investigate')investigating++
  else if(action==='Escalated')escalated++
  else if(row.flags.length){
   if(action==='Explained')explained++
   else open++
  }
 }
 const verified=checks.filter(c=>c.delta===0).length
 return {open,investigating,escalated,explained,verified,
  ready:rows.length>0&&verified===8&&checks.length===8&&open+investigating+escalated===0}
}

export default function run(q){
  if(q.has('batch')&&!['month','day'].includes(q.get('batch')))throw Error('Select a daily or monthly batch.')
  const input={orders:[],gateway:[],bank:[]}
  const size=q.get('batch')==='month'?720:48
  for(let i=1;i<=size;i++){
    const id='SR-'+(10000+i),amount=[495,245,375,195,445,225,175,215][i%8]*100*(1+i%4)
    const fee=amount*2/100,k=i%24
    const add=(source,ref,amount,fee=0)=>input[source].push({id,ref:ref+i,amount,fee})
    if(k!==4)add('orders','O',amount,fee)
    if(k===7)continue
    // In every second group, a ₹24 overcapture and excess fee cancel out.
    // Bank cash still ties, but the customer and fee records need review.
    const offset=i%48===26?2400:0
    const charged=offset?fee+offset:k===2?fee+1135:fee
    add('gateway','G',amount+offset,charged)
    if(k===3)add('gateway','X',amount,fee)
    if(k===6)continue
    const due=amount+offset-charged
    if(k===5||k===9){add('bank','A',Math.floor(due/2));add('bank','B',Math.ceil(due/2))}
    else add('bank','P',k===1?due-3500:k===3?due*2:due)
  }
  return {input,rows:reconcile(input)}
}
