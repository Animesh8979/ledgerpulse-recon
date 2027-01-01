import {balancesUrl,flowsUrl,statementRows,auditCash} from '../workbench/treasury.mjs'
import {writeFile} from 'node:fs/promises'
import {createHash} from 'node:crypto'
import snapshot from '../workbench/statement.mjs'
const get=async url=>{
 const r=await fetch(url,{signal:AbortSignal.timeout(20000)})
 if(!r.ok)throw Error('Treasury HTTP '+r.status)
 return (await r.json()).data
}
const dated=url=>url.replace('?sort=','?filter=record_date:lte:2026-12-30&sort=')
 .replace('filter=transaction_catg:eq:null','filter=transaction_catg:eq:null,record_date:lte:2026-12-30')
const data=await Promise.all([balancesUrl,flowsUrl].map(u=>get(dated(u))))
const days=statementRows(...data)
if(days.length!==20||days.at(-1).date!=='2026-12-30')throw Error('Incomplete window.')
const snapshotText=JSON.stringify(days)
if(process.argv.includes('--write')){
 await writeFile(new URL('../workbench/statement.mjs',import.meta.url),'export default '+snapshotText+'\n')
}else if(JSON.stringify(snapshot)!==snapshotText)throw Error('Source revision detected. Review differences before updating.')
console.log('SHA256',createHash('sha256').update(snapshotText).digest('hex'))
console.table(auditCash(days).map(({date,residual,carry,status})=>({date,residual,carry,status})))
