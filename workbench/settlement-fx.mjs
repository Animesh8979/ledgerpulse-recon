import {dayFX, toPaise} from './forex.mjs'

export const HEADER = 'reference,date,usd,credited_inr,fee_inr'
export const MAX_BYTES = 250000
export function amount(token) {
  if (!/^\d{1,12}(?:\.\d{1,2})?$/.test(token)) throw Error('Use non-negative amounts with at most two decimals.')
  const [integer, cents = ''] = token.split('.')
  return BigInt(integer + cents.padEnd(2,'0'))
}
export function fixed(n) {
  const value = n < 0n ? -n : n
  return (n < 0n ? '-' : '') + value / 100n + '.' + String(value % 100n).padStart(2,'0')
}
export function reconcile(text, rates, tolerance, now = Date.now()) {
  if (!Number.isInteger(tolerance) || tolerance < 0 || tolerance > 10000)
    throw Error('Use a whole tolerance from 0 to 10,000 basis points.')
  if (typeof text !== 'string' || new TextEncoder().encode(text).length > MAX_BYTES)
    throw Error('Use a CSV under 250 KB.')
  const [header, ...lines] = text.trim().split(/\r?\n/)
  if (header !== HEADER || !lines.length || lines.length > 2000)
    throw Error('Keep the five column names and add 1 to 2,000 rows.')
  const totals = {gross:0n, credit:0n, fees:0n, short:0n, gain:0n, reviews:0, held:0}
  const ids = new Set()
  const rows = lines.map((line, i) => {
    try {
      const cells = line.split(',').map(x=>x.trim())
      const [id,date,usd,paid,fee] = cells
      if (cells.length !== 5 || !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}$/.test(id))
        throw Error('Use five columns and a short alphanumeric reference.')
      if (ids.has(id.toUpperCase())) throw Error('Duplicate reference ' + id + '.')
      ids.add(id.toUpperCase())
      const day = dayFX(date)
      if (day > Math.floor(now/86400000)) throw Error('The settlement date is in the future.')
      if (!amount(usd)) throw Error('USD must be positive.')
      const credit = amount(paid), fees = amount(fee)
      // Use the last published observation on or before settlement. Never look ahead.
      const fix = rates.findLast(r => r.date <= date)
      const base = {id, date, usd, credit, fees}
      if (!fix || day - dayFX(fix.date) > 4) { totals.held++; return {...base, status:'No rate'} }
      const gross = toPaise(usd,fix.rate)
      const gap = gross - fees - credit
      const mag = gap < 0n ? -gap : gap
      const review = mag * 10000n > gross * BigInt(tolerance)
      const bps = (gap < 0n ? '-' : '') + fixed((mag * 1000000n + gross/2n) / gross)
      totals.gross += gross
      totals.fees += fees
      totals.credit += credit
      if (gap > 0n) totals.short += gap
      if (gap < 0n) totals.gain -= gap
      if (review) totals.reviews++
      return {...base, fix, gross, gap, bps, status:review ? (gap > 0n ? 'Short' : 'Surplus') : 'Within'}
    } catch (e) { throw Error('Line ' + (i + 2) + ' · ' + e.message) }
  })
  return {rows, totals, tolerance}
}
export function exportCsv({rows,tolerance}) {
  return [HEADER + ',rate_date,usd_inr,reference_inr,gap_inr,gap_bps,tolerance_bps,status,source',
    ...rows.map(r=>[r.id,r.date,r.usd,fixed(r.credit),fixed(r.fees),r.fix?.date,r.fix?.rate,
      r.fix ? fixed(r.gross) : '',r.fix ? fixed(r.gap) : '',r.bps,tolerance,r.status,r.fix ? 'ECB via Frankfurter' : ''].join(','))
  ].join('\r\n')
}
