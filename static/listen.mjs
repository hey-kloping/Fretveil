// The media element remains the transport. A worker renders short blocks
// ahead of it so the UI never has to synthesize sound or load samples.
export class Listen {
  constructor(seq,media,notify,status){
    this.seq=seq
    this.media=media
    this.nodes=new Map()
    this.mode='solo'
    this.token=0
    this.reset()
    this.worker=new Worker('/sampler-worker.mjs',{type:'module'})
    this.ready=new Promise(resolve=>{
      this.resolve=resolve
      this.worker.onerror=()=>this.fail()
      this.fail=()=>{
        if(this.failed||this.closed)return
        this.failed=true
        this.reset()
        if(this.mode!=='original')media.pause()
        status('Audio unavailable')
        notify('Instrument playback unavailable. Run the installer again to restore the sound library.')
        resolve(false)
      }
      this.worker.onmessage=({data})=>{
        if(data.type==='error'){console.error(data.message);this.fail()}
        else if(data.type==='ready'){this.presets=data.presets;status(data.name);resolve(true)}
        else if(data.token===this.token)this.playBlock(data)
      }
    })
    this.worker.postMessage({type:'load'})
  }
  enable(){
    if(!this.ctx){
      const ctx=this.ctx=new AudioContext()
      this.bus=ctx.createDynamicsCompressor()
      this.bus.threshold.value=-4
      this.bus.knee.value=6
      this.bus.ratio.value=4
      this.bus.connect(ctx.destination)
      this.count=Math.round(ctx.sampleRate*.18)
    }
    if(this.ctx.state==='suspended')this.ctx.resume()
  }
  playBlock({type,mix,frame}){
    const c=this.ctx,tap=type==='tap',rate=c.sampleRate
    if(!tap){
      this.pending=false
      if(this.media.paused||this.media.seeking)return
    }
    const buffer=c.createBuffer(2,mix[0].length,rate)
    for(let ch=0;ch<2;ch++){
      if(tap)for(let i=1;i<=rate*.05;i++)mix[ch][mix[ch].length-i]*=i/(rate*.05)
      buffer.copyToChannel(mix[ch],ch)
    }
    const due=tap?c.currentTime:c.currentTime+(this.start-this.media.currentTime)/this.speed+frame/rate
    // Keep adjacent blocks sample-contiguous. On a stall, drop stale PCM.
    const at=this.next!=null&&Math.abs(due-this.next)<.065?this.next:due
    const offset=frame===0?0:Math.max(0,c.currentTime-at)
    if(offset>=buffer.duration)return
    const when=Math.max(c.currentTime,at)
    if(!tap)this.next=when+buffer.duration-offset
    const source=c.createBufferSource(),gain=c.createGain()
    source.buffer=buffer
    source.connect(gain).connect(this.bus)
    this.nodes.set(source,gain)
    source.onended=()=>{this.nodes.delete(source);source.disconnect();gain.disconnect()}
    source.start(when,offset)
  }
  async tap(notes){
    if(!this.media.paused||!notes.length)return
    this.enable()
    this.reset()
    const token=this.token
    if(!await this.ready||token!==this.token||!this.media.paused)return
    const rate=this.ctx.sampleRate
    const {id,kind,program}=this.seq.part
    const part={id,kind,program,notes:notes.slice(0,8).map(n=>({...n,tick:0,ticks:365,letRing:false}))}
    this.worker.postMessage({type:'tap',token,rate,start:0,speed:1,count:Math.round(rate*.72),
      song:{anchors:[[0,0]],bpm:120,tracks:[part]}})
  }
  reset(){
    this.token++
    for(const [source,gain] of this.nodes){
      const now=this.ctx.currentTime
      gain.gain.setValueAtTime(1,now)
      gain.gain.linearRampToValueAtTime(0,now+.008)
      source.stop(now+.009)
    }
    this.nodes.clear()
    this.until=this.next=null
    this.pending=false
    this.media.muted=this.mode!=='original'
  }
  step(){
    const m=this.media
    if(!this.ctx||m.paused||m.seeking||m.readyState<3||this.mode==='original'||this.failed)return
    const now=m.currentTime
    if(this.until!==null&&(now>this.until+.08||now<this.until-.75*this.speed||this.speed!==m.playbackRate))this.reset()
    if(this.pending||(this.until!==null&&this.until>now+.35*this.speed))return
    const request={type:'render',token:this.token,count:this.count}
    if(this.until===null){
      this.speed=m.playbackRate
      this.start=this.until=now
      const parts=this.mode==='solo'?[this.seq.part]:this.seq.parts
      const tracks=parts.map(({id,kind,program,notes,controllers,pedals})=>({id,kind,program,notes,controllers,pedals}))
      Object.assign(request,{type:'start',rate:this.ctx.sampleRate,start:now,speed:this.speed,
        song:{...this.seq.timing,tracks}})
    }
    this.pending=true
    this.until+=this.count/this.ctx.sampleRate*this.speed
    this.worker.postMessage(request)
  }
  destroy(){
    this.closed=true
    this.reset()
    this.resolve(false)
    this.worker.terminate()
    this.ctx?.close()
  }
}
