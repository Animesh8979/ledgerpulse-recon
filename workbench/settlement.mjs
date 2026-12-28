// Reconcile three local statements with the same rules as the browser.
import {readFileSync, statSync} from 'node:fs'
import {join} from 'node:path'
import sample, {parseFile, reconcile, closeReport, reviewCsv} from './engine.mjs'

function loadStatements(folder) {
  const statements = {}
  for (const name of ['orders','gateway','bank']) {
    const file = join(folder, name + '.csv')
    const stat = statSync(file)
    if (!stat.isFile() || stat.size > 2 * 1024 * 1024) {
      throw Error('Expected a regular file of at most 2 MiB for ' + name)
    }
    statements[name] = parseFile(readFileSync(file, 'utf8'), name)
  }
  return reconcile(statements)
}

try {
  const [source, format, ...rest] = process.argv.slice(2)
  if (!source || (source.startsWith('-') && source !== '--demo') ||
      (format !== undefined && format !== '--csv') || rest.length) {
    throw Error('Usage: node workbench/settlement.mjs <folder | --demo> [--csv]')
  }
  const demo = source === '--demo'
  const rows = demo ? sample(new URLSearchParams()).rows : loadStatements(source)
  const summary = closeReport(rows)
  const report = {source: demo ? 'simulated' : 'local', unit: 'paise', orderIds: rows.length, ...summary}
  console.log(format === '--csv' ? reviewCsv(rows, new Map()) : JSON.stringify(report, null, 2))
} catch (error) {
  console.error(error.message)
  process.exitCode = 1
}
