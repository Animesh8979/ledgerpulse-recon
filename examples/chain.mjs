// Node.js 20+. Standalone public data example. No credentials required.
import {pathToFileURL} from 'node:url'
// Audit a bounded sample of confirmed non-coinbase transfers, in whole satoshis.
export function audit(txs, block) {
  const ids = new Set()
  const value = n => {
    if (!Number.isSafeInteger(n) || n < 0 || n > 2100000000000000) throw Error('Invalid satoshis.')
    return n
  }
  const rows = []
  if (!Array.isArray(txs) || txs.length > 25) throw Error('Invalid sample.')
  for (const t of txs) {
    if (t.vin?.length === 1 && t.vin[0].is_coinbase) continue
    if (!t.status?.confirmed || t.status.block_hash !== block || !/^[a-f0-9]{64}$/.test(t.txid)
        || ids.has(t.txid) || !t.vin?.length || !t.vout?.length) throw Error('Incomplete or duplicate transfer.')
    ids.add(t.txid)
    const inputs = t.vin.reduce((n,v) => value(n+value(v.prevout?.value)),0)
    const outputs = t.vout.reduce((n,v) => value(n+value(v.value)),0)
    const fee = value(t.fee)
    rows.push({txid:t.txid,inputs,outputs,fee,variance:inputs-outputs-fee})
  }
  if (!rows.length) throw Error('No transfers in sample.')
  return rows
}
export async function chain(get) {
  for (const source of ['mempool.space','blockstream.info']) {
    const root = 'https://'+source+'/api'
    try {
      const [tip] = await get(root+'/blocks')
      if (!/^[a-f0-9]{64}$/.test(tip.id) || !Number.isSafeInteger(tip.height)
          || !Number.isSafeInteger(tip.timestamp) || tip.timestamp*1000 > Date.now()+7200000) continue
      const rows = audit(await get(root+'/block/'+tip.id+'/txs'),tip.id)
      return {rows,block:tip.id,height:tip.height,time:tip.timestamp*1000,source}
    } catch { /* Try the independent public explorer. */ }
  }
  throw Error('No complete block sample available.')
}

async function read(url) {
  const response=await fetch(url,{signal:AbortSignal.timeout(10000),redirect:'error',
    headers:{Accept:'application/json','Cache-Control':'no-cache'}})
  if(!response.ok)throw Error('Public feed returned HTTP '+response.status)
  return response.json()
}
async function main() {
  const result = await chain(read)
  console.log(JSON.stringify({...result,units:'satoshis',exceptions:result.rows.filter(r=>r.variance!==0).length},null,2))
}
if(process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(error=>{console.error(error.message);process.exitCode=1})
}
