import * as core from '/api/instruments/core.js'
import {Ensemble} from './instruments.mjs'

core.SpessaLog.setLogLevel(false,false,false)
let bank,engine,token
async function handle({data:m}){
  if(m.type==='load'){
    const response=await fetch('/api/instruments/bank')
    if(!response.ok)throw Error('Missing instrument library')
    bank=core.SoundBankLoader.fromArrayBuffer(await response.arrayBuffer())
    const presets=bank.presets.filter(p=>!p.bankMSB&&!p.bankLSB)
      .map(p=>({key:p.program,name:p.name,kit:p.isGMGSDrum}))
    postMessage({type:'ready',name:response.headers.get('X-SoundFont'),presets})
    return
  }
  if(m.type==='start'||m.type==='tap'){
    token=m.token
    engine?.dispose()
    engine=await Ensemble.create(core,bank,m.rate,m.song,m.start,m.speed)
  }
  if(m.token!==token||!engine)return
  const frame=engine.position
  const {mix}=engine.render(m.count)
  postMessage({type:m.type,token,frame,mix},mix.map(a=>a.buffer))
}
// Keep preparation and block requests in order, even on first decoder startup.
let queue=Promise.resolve()
self.onmessage=e=>{
  queue=queue.then(()=>handle(e)).catch(error=>postMessage({type:'error',message:error.message}))
}
