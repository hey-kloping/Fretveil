// Shared by the editor worker and the offline MIDI renderer. GM program
// numbers are zero-based. A file's explicit program (including 0) wins.
import {timeMap} from './sequence.mjs'

const defaults={guitar1:27,guitar2:25,guitar3:25,bass:33,keys:0,keys2:4,drums:0,female:53,male:53,harmony:52}
export function programFor(p){
  return p.program??defaults[p.id]??0
}
export const sounds={
  guitar:[[24,'Nylon guitar'],[25,'Steel guitar'],[26,'Jazz guitar'],[27,'Clean electric'],[28,'Muted electric'],[29,'Overdrive'],[30,'Distortion'],[31,'Harmonics']],
  bass:[[32,'Acoustic bass'],[33,'Finger bass'],[34,'Pick bass'],[35,'Fretless bass'],[36,'Slap bass'],[38,'Synth bass']],
  keys:[[0,'Grand piano'],[1,'Bright piano'],[2,'Electric grand'],[4,'Electric piano'],[5,'FM piano'],[7,'Clavinet'],[16,'Drawbar organ'],[19,'Church organ'],[48,'Strings'],[89,'Warm pad']],
  vocal:[[52,'Choir Aahs'],[53,'Voice Oohs'],[54,'Synth voice']],
  drums:[[0,'Standard kit'],[8,'Room kit'],[16,'Power kit'],[24,'Electronic kit'],[25,'TR-808 kit'],[32,'Jazz kit'],[40,'Brush kit']]
}

// Show the part's usual instruments first, then the other available
// patches in the loaded bank. Never advertise kits missing from a lite bank.
export function soundChoices(part,bank){
  const available=bank?.filter(item=>!!item.kit===(part.kind==='drums'))
  const choices=(sounds[part.kind]||sounds.keys).filter(([key])=>!available||available.some(p=>p.key===key))
  const seen=new Set(choices.map(([key])=>key))
  for(const {key,name} of available||[])if(!seen.has(key)){
    choices.push([key,name])
    seen.add(key)
  }
  for(const key of [programFor({...part,program:part.initial}),programFor(part)]){
    if(!seen.has(key)){
      choices.unshift([key,'GM '+(key+1)+(available?' · Fallback':'')])
      seen.add(key)
    }
  }
  return choices
}

const clamp=(v,a,b)=>Math.min(b,Math.max(a,v))
const stereo=n=>[new Float32Array(n),new Float32Array(n)]
function bendHeight(points,f){
  const x=f*60
  for(let i=1;i<points.length;i++){
    const [a,b]=points[i-1],[c,d]=points[i]
    if(x<=c)return b+(d-b)*(x-a)/(c-a)
  }
  return points.at(-1)[1]
}

// Pitch envelopes run at the audio block rate instead of filling a long
// song with thousands of controller events for every sustained note.
function displacement(n,elapsed,length,next){
  const f=clamp(elapsed/length,0,1)
  let semis=n.bend?.length?bendHeight(n.bend,f):0
  if(n.technique==='vibrato'||n.vibrato)
    semis+=.19*Math.min(1,elapsed*7)*Math.sin(2*Math.PI*5.4*elapsed)
  if(n.technique==='slide'&&next){
    const t=clamp(1-(length-elapsed)/Math.min(.16,length*.45),0,1)
    semis+=(next.midi-n.midi)*t*t*(3-2*t)
  }
  return semis
}

function control(s,c,type,v){
  if(type==='control_change')s.controllerChange(c,v.control,v.value)
  if(type==='pitchwheel')s.pitchWheel(c,8192+v.pitch)
  if(type==='aftertouch')s.channelPressure(c,v.value)
  if(type==='polytouch')s.polyPressure(c,v.note,v.value)
}

export class Ensemble {
  constructor(core,bank,rate){
    this.rate=rate
    this.synth=new core.SpessaSynthProcessor(rate,{eventsEnabled:false})
    this.synth.soundBankManager.addSoundBank(bank,'main')
    this.events=[]
    this.position=0
    this.index=0
    this.channels=[]
    this.bends=new Map()
  }
  static async create(core,bank,rate,song,start=0,speed=1){
    const engine=new Ensemble(core,bank,rate)
    await engine.synth.ready
    const clock=timeMap(song)
    const guitars=song.tracks.filter(p=>p.kind==='guitar')
    for(const [i,p] of song.tracks.entries()){
      const pan=guitars.length<2||p.kind!=='guitar'?64:[43,85,64][guitars.indexOf(p)]??64
      engine.part(p,i,clock,start,speed,pan)
    }
    engine.events.sort((a,b)=>a.frame-b.frame||a.order-b.order)
    return engine
  }
  part(p,id,clock,start,speed,pan){
    const s=this.synth,drum=p.kind==='drums',tracks=new Map()
    const event=(time,order,run)=>this.events.push({frame:Math.round((time-start)*this.rate/speed),order,run})
    const program=programFor(p)
    const channel=(key,patch,range=0)=>{
      if(tracks.has(key))return tracks.get(key)
      const c=this.channels.length
      this.channels.push(id)
      while(s.midiChannels.length<=c)s.createMIDIChannel()
      s.midiChannels[c].setDrums(drum)
      s.programChange(c,patch)
      s.controllerChange(c,10,pan)
      s.controllerChange(c,91,drum||p.kind==='bass'?12:p.kind==='vocal'?42:28)
      if(range){
        for(const [cc,v] of [[101,0],[100,0],[6,range],[38,0],[101,127],[100,127]])s.controllerChange(c,cc,v)
      }
      tracks.set(key,c)
      return c
    }
    // Chase the most recent state before a seek. Pedal-held notes whose
    // keys have already lifted are re-triggered under the pedal.
    const pedal=[],controls=p.controllers||[]
    for(const [tick,type,v] of controls){
      const t=clock.time(tick)
      if(type==='control_change'&&v.control===64)pedal.push([t,v.value])
      event(t,0,()=>{for(const c of tracks.values())control(s,c,type,v)})
    }
    for(const x of p.pedals||[]){
      for(const [tick,value] of [[x.tick,127],[x.tick+x.ticks,0]]){
        const t=clock.time(tick)
        pedal.push([t,value])
        event(t,0,()=>{for(const c of tracks.values())s.controllerChange(c,64,value)})
      }
    }
    let heldFrom=Infinity
    for(const [t,value] of pedal.sort((a,b)=>a[0]-b[0])){
      if(t>start)break
      heldFrom=value>=64?Math.min(heldFrom,t):Infinity
    }
    const nextOnString=new Map(),links=new Map()
    for(let i=p.notes.length-1;i>=0;i--){
      const n=p.notes[i]
      if(n.string){
        links.set(n,nextOnString.get(n.string))
        nextOnString.set(n.string,n)
      }
    }
    const legato=new Set()
    for(const n of p.notes){
      const on=clock.time(n.tick),next=links.get(n)
      let off=clock.time(n.tick+n.ticks)
      if(['hammer','pull','slide'].includes(n.technique)&&next)legato.add(next)
      if(n.letRing&&n.string)off=Math.min(off+.75,next?clock.time(next.tick):Infinity)
      const mute=n.technique==='palmMute'
      if(mute)off=Math.min(off,on+.155)
      if((drum&&on<start-.045)||off<=Math.min(start,heldFrom)||off<=on)continue
      const expressive=!!(n.bend?.length||n.vibrato||n.technique==='vibrato'||n.technique==='slide')
      const range=n.technique==='slide'?24:4
      // A separate pitch wheel per expressive string keeps the chord in tune.
      const key=expressive?'fx'+(n.string??n.midi)+'/'+range:mute?'mute':'main'
      const c=channel(key,mute&&program>=24&&program<=31?28:program,expressive?range:0)
      const velocity=clamp(Math.round((n.velocity??88)*(legato.has(n) ? .76 : 1)),1,127)
      const begin=Math.max(start,on)
      const end=Math.max(begin+.003,off)
      event(begin,2,()=>{
        if(expressive){
          const bend=frame=>{
            const t=frame/this.rate
            const y=displacement(n,t+(begin-on)/speed,(off-on)/speed,next)
            s.pitchWheel(c,clamp(8192+Math.round(y*8192/range),0,16383))
          }
          bend(0)
          this.bends.set(c,{bend,frame:this.position})
        }
        s.noteOn(c,n.midi,velocity)
      })
      event(end,1,()=>{
        s.noteOff(c,n.midi)
        // Let the release sample decay at the final pitch. The next attack
        // on this dedicated channel sets its own wheel before noteOn.
        if(expressive)this.bends.delete(c)
      })
    }
  }
  render(count,stemCount=0){
    const mix=stereo(count),stems=Array.from({length:stemCount},()=>stereo(count))
    const outputs=stemCount?this.channels.map(i=>stems[i]):undefined
    for(let i=0;i<count;){
      while(this.events[this.index]?.frame<=this.position)this.events[this.index++].run()
      for(const {bend,frame} of this.bends.values())bend(this.position-frame)
      const size=Math.min(128,count-i,(this.events[this.index]?.frame??Infinity)-this.position)
      this.synth.process(mix[0],mix[1],i,size,outputs)
      i+=size
      this.position+=size
    }
    // Preserve dynamics below the knee and leave headroom for AAC encoding.
    for(const channels of [mix,...stems])for(const a of channels)for(let i=0;i<count;i++){
      const v=a[i]*2.15
      a[i]=Math.abs(v)<=.68?v:Math.sign(v)*(.68+.25*Math.tanh((Math.abs(v)-.68)/.25))
    }
    return {mix,stems}
  }
  dispose(){
    // Detach the shared, decoded bank before destroying the old synth.
    this.synth.soundBankManager.deleteSoundBank('main',false)
    this.synth.destroy()
  }
}
