// US Treasury Daily Treasury Statement. All reported values are in millions of USD.
export const balancesUrl='https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance?sort=-record_date&page%5Bsize%5D=80'
export const flowsUrl='https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/deposits_withdrawals_operating_cash?filter=transaction_catg:eq:null&sort=-record_date&page%5Bsize%5D=40'
export function statementRows(balance,flows) {
 const titles=['Treasury General Account (TGA) Opening Balance','Total TGA Deposits (Table II)',
  'Total TGA Withdrawals (Table II) (-)','Treasury General Account (TGA) Closing Balance',
  'Treasury General Account Total Deposits','Treasury General Account Total Withdrawals']
 const keys=['open','inflow','outflow','close','deposits','withdrawals']
 const byDate=new Map()
 function ingest(rows,table){
   if(!Array.isArray(rows)||!rows.length||rows.length>100) throw Error('Invalid result size.')
   for(const r of rows){
     const date=r.record_date, pos=titles.indexOf(r.account_type), field=keys[pos]
     if(!/^20\d\d-\d\d-\d\d$/.test(date)||new Date(date).toISOString().slice(0,10)!==date)
       throw Error('Invalid date.')
     if(pos<0||(pos<4)!==(table==='I')||r.table_nbr!==table)throw Error('Unexpected Treasury field.')
     if(table==='II'&&r.transaction_type!==(pos===4?'Deposits':'Withdrawals'))throw Error('Unexpected flow.')
     const value=table==='I'?r.open_today_bal:r.transaction_today_amt
     if(!/^-?\d{1,10}$/.test(String(value)))throw Error('Missing amount.')
     if(!byDate.has(date))byDate.set(date,{date})
     const day=byDate.get(date)
     if(Object.hasOwn(day,field))throw Error('Repeated statement row.')
     day[field]=Number(value)
   }
 }
 ingest(balance,'I');ingest(flows,'II')
 const days=[...byDate.values()].sort((a,b)=>a.date.localeCompare(b.date))
 if(!days.length||days.some(d=>keys.some(k=>!Object.hasOwn(d,k))))throw Error('Tables are incomplete or out of sync.')
 return days
}
export function auditCash(days){
 return days.map((d,i)=>{
   const computed=d.open+d.inflow-d.outflow
   const residual=d.close-computed
   const carry=i?d.open-days[i-1].close:null
   const sources=d.inflow===d.deposits&&d.outflow===d.withdrawals
   const flags=[]
   if(!sources)flags.push('Tables disagree')
   if(carry)flags.push('Opening changed')
   if(Math.abs(residual)>2)flags.push('Beyond rounding')
   return {...d,computed,residual,carry,sources,flags,
     status:flags.length?'Review':residual?'Within rounding':'Exact'}
 })
}
export async function treasury(get,now=Date.now()){
 const [a,b]=await Promise.all([get(balancesUrl),get(flowsUrl)])
 const days=statementRows(a.data,b.data)
 const age=now-Date.parse(days.at(-1).date)
 if(days.length!==20||age<0||age>8*86400000)throw Error('Incomplete or stale window.')
 return {source:'US Treasury · Daily Treasury Statement',days}
}
