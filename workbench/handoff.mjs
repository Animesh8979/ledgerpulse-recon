// Review files contain notes and a fingerprint of each reviewed order, never the raw statements.
const actions = new Set(['Investigate','Escalated','Explained'])
const valid = x => actions.has(x?.action) && typeof x.note === 'string' &&
  x.note.trim().length > 0 && x.note.length <= 240
async function fingerprint(row) {
  const values = ['orders','gateway','bank'].map(k =>
    row[k].map(({ref,amount,fee})=>JSON.stringify([ref,amount,fee])).sort())
  const data = new TextEncoder().encode(JSON.stringify([row.id,values]))
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),
    x=>x.toString(16).padStart(2,'0')).join('')
}
export async function snapshot(rows, reviews) {
  const entries = []
  for (const row of rows) {
    const item = reviews.get(row.id)
    if (!item) continue
    if (!valid(item) || !row.flags.length) throw Error('Invalid review.')
    entries.push({id:row.id,action:item.action,note:item.note,version:await fingerprint(row)})
  }
  if (entries.length !== reviews.size || !entries.length) throw Error('Save a review first.')
  return JSON.stringify({format:'LedgerPulse/1', entries})
}
export async function restore(rows, reviews, text) {
  const file = JSON.parse(text)
  if (file?.format !== 'LedgerPulse/1' || !Array.isArray(file.entries) ||
      !file.entries.length || file.entries.length > 60000) throw Error('Invalid review file.')
  const index = new Map(rows.map(row=>[row.id,row]))
  const seen = new Set(), merged = new Map(reviews)
  const skipped = []
  for (const item of file.entries) {
    if (!valid(item) || typeof item.id !== 'string' || seen.has(item.id) ||
        !/^[a-f0-9]{64}$/.test(item.version)) throw Error('Invalid or repeated review.')
    const {id,action,note,version} = item
    seen.add(id)
    const row = index.get(id)
    if (!row?.flags.length || merged.has(id) || version !== await fingerprint(row)) {
      skipped.push(id)
      continue
    }
    merged.set(id,{action,note})
  }
  return {merged, skipped, count: merged.size-reviews.size}
}
// Reviewed does not mean resolved. Only an explicit explanation closes an item.
export function priority(rows, reviews) {
  const pending = rows.filter(r=>r.flags.length && reviews.get(r.id)?.action !== 'Explained')
  const short = pending.filter(r=>r.gap>0).sort((a,b)=>b.gap-a.gap || a.id.localeCompare(b.id))
  const total = short.reduce((n,r)=>n+r.gap,0)
  let covered = 0, count = 0
  while (covered*5 < total*4) covered += short[count++].gap
  return {pending:pending.length, balanced:pending.filter(r=>!r.gap).length,
    total, covered, top:short.slice(0,count)}
}
