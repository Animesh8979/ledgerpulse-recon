import {verifyFX, dayFX, rupees, toPaise} from './forex.mjs'
import {HEADER, MAX_BYTES, fixed, reconcile, exportCsv} from './settlement-fx.mjs'

const el = id => document.getElementById(id)
let rates, report, example = true, loading = false
function showRows() {
  const body = document.createDocumentFragment()
  for (const row of report.rows) {
    if (el('only').checked && row.status === 'Within') continue
    const tr = document.createElement('tr')
    tr.dataset.kind = row.status.toLowerCase().replace(' ','')
    for (const value of [row.id,row.date,row.usd,row.fix?.date,row.fix?.rate,rupees(row.fees),rupees(row.credit),
      row.fix ? rupees(row.gap) : null,row.bps,row.status]) {
      tr.insertCell().textContent = value ?? '—'
    }
    body.append(tr)
  }
  el('rows').replaceChildren(body)
  const {totals:t, rows} = report
  el('message').textContent = rows.length + ' payouts · ' + t.reviews + ' above tolerance · ' +
    t.held + ' without a rate · ' + rupees(t.credit) + ' credited on matched rows · ' +
    rupees(t.short - t.gain) + ' net gap · ' + el('rows').rows.length + ' shown'
}
function clear() {
  report = null
  el('totals').hidden = el('download').disabled = true
  el('rows').replaceChildren()
  el('errors').textContent = el('message').textContent = ''
}
function render() {
  clear()
  el('label').textContent = example ? 'Illustrative payouts · real reference dates' : 'Your payout rows'
  if (!rates) return
  try {
    report = reconcile(el('csv').value, verifyFX(rates), el('threshold').valueAsNumber)
    if (report.rows.length > report.totals.held) {
      for (const k of ['gross','fees','short','gain']) el(k).textContent = rupees(report.totals[k])
      el('totals').hidden = false
    }
    el('download').disabled = false
    showRows()
  } catch (e) { el('errors').textContent = e.message }
}
function sample() {
  if (!rates) return
  const lines = [['1400.00',85000n,173000n],['860.00',43000n,2500n],['950.00',30000n,-63300n],['2200.00',50000n,0n]]
  el('csv').value = [HEADER, ...lines.map(([usd,fee,gap],i)=>{
    const fix = rates.at(-10 + i * 3)
    return ['DEMO-0'+(i+1),fix.date,usd,fixed(toPaise(usd,fix.rate)-fee-gap),fixed(fee)].join(',')
  })].join('\n')
  example = true
  render()
}
function chart() {
  const start = rates[0], end = rates.at(-1)
  const values = rates.map(r=>r.rate), high = Math.max(...values), low = Math.min(...values)
  const points = rates.map(r=> {
    const x = 360*(dayFX(r.date)-dayFX(start.date))/(dayFX(end.date)-dayFX(start.date))
    const y = high===low ? 38 : 5+64*(high-r.rate)/(high-low)
    return x.toFixed(2)+','+y.toFixed(2)
  }).join(' L')
  el('trace').setAttribute('d','M'+points)
  el('fill').setAttribute('d','M'+points+' V76 H0 Z')
  el('rate').textContent = '₹'+end.rate.toFixed(4)
  el('from').textContent = start.date+' · ₹'+start.rate
  el('to').textContent = end.date+' · ₹'+end.rate
  el('chart').hidden = false
}
async function refresh() {
  if (document.hidden || loading) return
  loading = el('refresh').disabled = el('sample').disabled = el('chart').hidden = true
  rates = null
  clear()
  el('state').textContent = 'Checking reference rates…'
  try {
    const response = await fetch('/api/fx',{cache:'no-store', signal:AbortSignal.timeout(12000)})
    if (!response.ok) throw Error()
    const data = await response.json()
    rates = verifyFX(data.rows)
    if (typeof data.source === 'string' && data.source.startsWith('https://api.frankfurter.dev/v2/rates?')) el('source').href = data.source
    el('state').textContent = rates.length + ' daily observations · latest ' + rates.at(-1).date
    chart()
    if (example) sample()
    else render()
  } catch {
    rates = null
    el('state').textContent = 'Reference unavailable or too old. Retry to calculate.'
  } finally {
    el('sample').disabled = !rates
    loading = el('refresh').disabled = false
  }
}
el('csv').oninput = () => { example = false; render() }
el('threshold').oninput = render
el('only').onchange = () => { if (report) showRows() }
el('sample').onclick = sample
el('open').onclick = () => el('file').click()
el('file').onchange = async e => {
  const file = e.target.files[0]
  if (!file) return
  try {
    if (file.size > MAX_BYTES) throw Error('Choose a file up to 250 KB.')
    el('csv').value = await file.text()
    example = false
    render()
  } catch (err) { el('errors').textContent = err.message + ' Previous rows retained.' }
  finally { e.target.value = '' }
}
el('download').onclick = () => {
  if (!report) return
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([exportCsv(report)],{type:'text/csv;charset=utf-8'}))
  a.download = 'payout-audit-'+rates.at(-1).date+'.csv'
  a.click()
  setTimeout(()=> URL.revokeObjectURL(a.href),10000)
}
el('refresh').onclick = refresh
document.addEventListener('visibilitychange',refresh)
setInterval(refresh,900000)
refresh()
