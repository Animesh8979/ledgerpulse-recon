import http from 'node:http'
import {readFileSync} from 'node:fs'
import run from './engine.mjs'
import {treasury} from './treasury.mjs'

const dir = new URL('./', import.meta.url)
const catalog = null
import {fxService} from './fx-service.mjs'
const fx = fxService()
const pages = new Set(['index.html','handoff.mjs','statement.mjs','treasury.mjs','treasury.html','unlinked.mjs','unlinked.html','engine.mjs','benchmark.html','fx.html','forex.mjs','settlement-fx.mjs','desk.mjs'])
http.createServer((req,res)=>{
  const url = new URL(req.url, 'http://localhost')
  res.setHeader('X-Content-Type-Options','nosniff')
  if(req.method !== 'GET')return res.writeHead(405).end()
  if(url.pathname==='/api/cash'){
    res.setHeader('Content-Type','application/json')
    return treasury(async url=>{
      const r=await fetch(url,{signal:AbortSignal.timeout(10000),redirect:'error'})
      if(!r.ok)throw Error('Treasury data unavailable')
      return r.json()
    }).then(data=>res.end(JSON.stringify({...data,checked:Date.now()})))
      .catch(()=>res.writeHead(503).end('{}'))
  }
  if(url.pathname==='/api/fx') return fx(res)
  if(url.pathname==='/api/ledgerpulse'){
    res.setHeader('Content-Type','application/json')
    try{
      if(req.url.length>1024)throw Error('Request too long')
      return res.end(JSON.stringify(run(url.searchParams,catalog)))
    }catch(err){return res.writeHead(400).end(JSON.stringify({error:err.message}))}
  }
  const file=url.pathname.slice(1)||'index.html'
  if(!pages.has(file))return res.writeHead(404).end()
  try{
    const body=readFileSync(new URL(file,dir))
    res.setHeader('Content-Type',file.endsWith('.mjs')?'text/javascript':'text/html;charset=utf-8')
    res.end(body)
  }catch{return res.writeHead(404).end()}
}).listen(8080,'127.0.0.1',()=>console.log('Open http://127.0.0.1:8080'))
