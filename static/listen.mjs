// The source media is the master clock, including during seeks, loops and A/B.
// Schedule note attacks a little ahead of playback; stop stale voices on edits.
export class Listen {
  constructor(seq,media){
    this.seq=seq
    this.media=media
    this.nodes=new Set()
    this.mode='solo'
    this.reset()
  }
  enable(){
    if(!this.ctx){
      const ctx=this.ctx=new AudioContext()
      this.bus=ctx.createDynamicsCompressor()
      this.bus.connect(ctx.destination)
      this.noise=ctx.createBuffer(1,Math.floor(.5*ctx.sampleRate),ctx.sampleRate)
      const channel=this.noise.getChannelData(0)
      for(let i=0;i<channel.length;i++)channel[i]=Math.random()*2-1
    }
    if(this.ctx.state==='suspended')this.ctx.resume()
  }
  voice(n,p,delay,duration,offset=0){
    const c=this.ctx, at=c.currentTime+Math.max(0,delay), drum=p.kind==='drums', kick=drum&&n.midi<=36
    const volume=c.createGain(), end=at+Math.max(.035,drum?(kick?.25:n.midi===46?.32:.13):duration)
    const hz=440*2**((n.midi-69)/12), level=.135*(n.velocity||88)/100
    const source=drum&&!kick?c.createBufferSource():c.createOscillator()
    if(drum&&!kick){
      source.buffer=this.noise
      const filter=c.createBiquadFilter()
      filter.type='highpass'
      filter.frequency.value=[42,46,44,49,51].includes(n.midi)?5200:850
      source.connect(filter).connect(volume)
    }else{
      source.type=kick||p.kind==='vocal'?'sine':'triangle'
      source.frequency.setValueAtTime(kick?145:hz,at)
      if(kick)source.frequency.exponentialRampToValueAtTime(42,at+.14)
      if(n.bend)for(const [x,y] of n.bend)
        source.frequency.linearRampToValueAtTime(hz*2**(y/12),at+Math.max(0,x/60*(duration+offset)-offset))
    }
    if(!drum||kick)source.connect(volume)
    const env=volume.gain
    env.setValueAtTime(0,at)
    env.linearRampToValueAtTime(kick?level*1.7:level,at+.007)
    if(!drum)env.exponentialRampToValueAtTime(level*(p.kind==='vocal'?.84:n.technique==='palmMute'?.02:.31),end-.015)
    env.exponentialRampToValueAtTime(.0001,end+.015)
    volume.connect(this.bus)
    this.nodes.add(source)
    source.onended=()=>{this.nodes.delete(source);volume.disconnect()}
    source.start(at)
    source.stop(end+.02)
  }
  tap(notes){
    if(!this.media.paused)return
    this.enable()
    for(const n of notes.slice(0,8))this.voice(n,this.seq.part,0,.26)
  }
  reset(){
    for(const s of this.nodes)s.stop()
    this.nodes.clear()
    this.until=null
    this.media.muted=this.mode!=='original'
  }
  step(){
    if(!this.ctx||this.media.paused||this.media.seeking||this.media.readyState<3||this.mode==='original')return
    const now=this.media.currentTime, rate=this.media.playbackRate, clock=this.seq.clock
    if(this.until!==null&&(now<this.until-.17||now>this.until+.03))this.reset()
    const until=now+.105*rate, from=this.until??now
    for(const p of this.mode==='solo'?[this.seq.part]:this.seq.parts){
      if(this.until===null)p.cursor=0
      while(p.cursor<p.notes.length){
        const n=p.notes[p.cursor], t=clock.time(n.tick)
        if(t>=until)break
        p.cursor++
        const end=clock.time(n.tick+n.ticks)
        if(end<=now || (t<from&&this.until!==null) || (p.kind==='drums'&&now-t>.05))continue
        this.voice(n,p,(t-now)/rate,(end-Math.max(t,now))/rate,Math.max(0,now-t)/rate)
      }
    }
    this.until=until
  }
  destroy(){this.reset();this.ctx?.close()}
}
