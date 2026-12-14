// One immutable note list per part. Undo entries share unaffected notes.
// Original indices stay stable even after sorting, deleting or switching views.
export const drums=['Kick 2','Kick','Stick','Snare','Clap','Snare 2','Floor tom','Closed hat','High floor','Pedal hat','Low tom','Open hat','Mid tom','Hi-mid tom','Crash','High tom','Ride','China','Ride bell','Tambourine','Splash','Cowbell','Crash 2','Vibraslap','Ride 2','Hi bongo','Lo bongo','Mute conga','Hi conga','Lo conga','Hi timbale','Lo timbale','Hi agogo','Lo agogo','Cabasa','Maracas','Short whistle','Long whistle','Short guiro','Long guiro','Claves','Hi block','Lo block','Mute cuica','Open cuica','Mute triangle','Open triangle']
export const label=(p,m)=>p.kind==='drums'?drums[m-35]:'C C♯ D D♯ E F F♯ G G♯ A A♯ B'.split(' ')[m%12]+(Math.floor(m/12)-1)
export const sortNotes=(a,b)=>a.tick-b.tick||a.midi-b.midi
export function limits(part){
  return part.kind==='drums'?[35,81]:part.tuning.length?
    [Math.min(...part.tuning)+part.capo,Math.max(...part.tuning)+(part.maxFret??24)]:[21,108]
}
export function timeMap(song){
  const list=song.anchors, rate=song.bpm*8
  function convert(x,k){
    let a=0,b=list.length
    while(a<b){const i=(a+b)>>1;if(list[i][k]<=x)a=i+1;else b=i}
    const l=list[Math.max(0,a-1)],r=list[a],j=1-k
    const slope=r&&a?(r[j]-l[j])/(r[k]-l[k]):k?1/rate:rate
    return l[j]+(x-l[k])*slope
  }
  return {time:t=>Math.max(0,convert(t,1)),tick:t=>Math.max(0,Math.round(convert(t,0)))}
}
const fields=['index','tick','ticks','midi','hand','velocity','string','fret','technique','bend','letRing','vibrato']
const serialize=n=>Object.fromEntries(fields.filter(k=>n[k]!=null).map(k=>[k,n[k]]))
function makeNote(n,index,id){
  return {...serialize(n),index,id,velocity:n.velocity??88}
}
function playable(p,n,timing,used){
  const nut=p.neckZones?.find(([a,b])=>timing.time(n.tick)>=a&&timing.time(n.tick)<b)?.[2]??p.capo
  const options=p.tuning.map((v,i)=>({string:i+1,fret:n.midi-v-p.capo}))
    .filter(x=>x.fret+p.capo>=nut && x.fret+p.capo<=(p.maxFret??24))
    .sort((a,b)=>Number(b.string===n.string)-Number(a.string===n.string)||Math.abs(a.fret-(n.fret||0))-Math.abs(b.fret-(n.fret||0)))
  const f=options.find(x=>!(used.get(x.string)||[]).some(a=>n.tick<a.tick+a.ticks && n.tick+n.ticks>a.tick))
  if(!f)throw Error('No free string for this note. Shorten a hold or move the note.')
  if(n.technique==='bend' && f.fret+p.capo===nut)throw Error('Choose a fretted note for a bend.')
  return {...n,...f}
}
function checkLinks(notes){
  const next=new Map(),result=notes.slice()
  for(let i=result.length-1;i>=0;i--){
    const n=result[i],a=next.get(n.string),d=a?.fret-n.fret
    const valid={slide:d!==0 && n.fret>0 && a?.fret>0,hammer:d>0&&(d<=5||!n.fret),pull:d<0&&(d>=-5||!a?.fret)}
    if(Object.hasOwn(valid,n.technique)&&(!valid[n.technique]||n.tick+n.ticks!==a?.tick)){
      result[i]={...n,technique:''}
    }
    next.set(n.string,n)
  }
  return result
}

export class Sequence {
  constructor(song,draft={}){
    this.timing={bpm:song.bpm,anchors:song.anchors}
    this.clock=timeMap(song)
    this.meter=song.meter
    this.bar=song.meter*480
    this.last=this.clock.tick(song.duration)
    this.end=Math.max(this.last,(song.bars||1)*this.bar)
    this.bars=Math.ceil(this.end/this.bar)
    this.duration=song.duration
    this.uid=0
    this.past=[]
    this.future=[]
    this.clip=[]
    this.parts=(song.tracks||[{...song,name:'Guitar',id:'guitar1',kind:'guitar'}]).map(part=>{
      const original=part.notes.map((n,i)=>makeNote(n,i,this.uid++))
      const notes=original.slice()
      for(const delta of draft.parts?.[part.id]||[]){
        if(delta.index==null)notes.push(makeNote(delta,null,this.uid++))
        else notes[delta.index]=delta.remove?null:makeNote(delta,delta.index,original[delta.index].id)
      }
      const initial=part.program??(!song.tracks?25:undefined)
      return {...part,initial,program:draft.programs?.[part.id]??initial,original,notes:notes.filter(Boolean).sort(sortNotes)}
    })
    this.focus(draft.part)
  }
  focus(id){
    this.part=this.parts.find(p=>p.id===id)||this.parts[0]
    this.selected=new Set()
  }
  get picked(){return this.part.notes.filter(n=>this.selected.has(n.id))}
  changes(){
    const parts={}
    for(const p of this.parts){
      const found=new Set(p.notes.map(n=>n.index))
      const edits=p.notes.filter(n=>n.index===null||n!==p.original[n.index]).map(serialize)
      p.original.forEach((n,index)=>{if(!found.has(index))edits.push({index,remove:true})})
      if(edits.length)parts[p.id]=edits
    }
    return parts
  }
  programs(){
    return Object.fromEntries(this.parts.filter(p=>p.program!==p.initial).map(p=>[p.id,p.program]))
  }
  sound(program){
    if(this.part.program===program)return false
    this.remember()
    this.part.program=program
  }
  snapshot(){return {part:this.part.id,program:this.part.program,notes:this.part.notes,ids:[...this.selected]}}
  undo(redo=false){
    const [from,to]=redo?[this.future,this.past]:[this.past,this.future]
    if(!from.length)return false
    const old=from.pop()
    const p=this.parts.find(p=>p.id===old.part)
    to.push({part:p.id,program:p.program,notes:p.notes,ids:this.part===p?[...this.selected]:[]})
    this.focus(p.id)
    this.part.notes=old.notes
    this.part.program=old.program
    this.selected=new Set(old.ids)
    return true
  }
  change(fn){
    if(!this.selected.size)throw Error('Select a note first.')
    this.replace(this.picked.map(n=>fn({...n})).filter(Boolean),this.selected)
  }
  remember(){
    this.past.push(this.snapshot())
    if(this.past.length>100)this.past.shift()
    this.future=[]
  }
  replace(added,removed=new Set()){
    const p=this.part,fretted=p.tuning.length
    const keep=p.notes.filter(n=>!removed.has(n.id))
    const used=new Map(), occupied=new Set()
    const register=n=>{
      if(!used.has(n.string))used.set(n.string,[])
      used.get(n.string).push(n)
      occupied.add(n.tick+'-'+n.midi)
    }
    keep.forEach(register)
    const [low,high]=limits(p)
    const chosen=[]
    for(let n of added){
      if(!Number.isInteger(n.tick)||!Number.isInteger(n.ticks)||n.tick<0||n.ticks<=0||
          n.tick>=this.last || n.tick+n.ticks>Math.max(this.end,this.last+120) || this.clock.time(n.tick+n.ticks)<=0)
        throw Error('Keep the note inside the recording.')
      if(!Number.isInteger(n.velocity)||n.velocity<1||n.velocity>127)throw Error('Use a velocity from 1 to 127.')
      if(!Number.isInteger(n.midi)||n.midi<low||n.midi>high)throw Error('Outside this instrument’s range.')
      if(fretted)n=playable(p,n,this.clock,used)
      else if(occupied.has(n.tick+'-'+n.midi))throw Error('There is already a note at that position.')
      if(p.kind==='keys')n.hand??=Number(n.midi<60)
      register(n)
      chosen.push(n)
    }
    const next=[...keep,...chosen].sort(sortNotes)
    this.remember()
    p.notes=fretted?checkLinks(next):next
    this.selected=new Set(chosen.map(n=>n.id))
  }
  add(tick,midi,ticks,opts={}){
    this.replace([{id:this.uid++,index:null,velocity:88,tick,midi,ticks,...opts}])
  }
  copy(){
    if(!this.selected.size)throw Error('Select notes to copy.')
    this.clip=this.picked
  }
  paste(tick){
    if(!this.clip.length)throw Error('Copy some notes first.')
    const shift=tick-this.clip[0].tick
    this.replace(this.clip.map(n=>{
      const base={tick:n.tick+shift,midi:n.midi,velocity:n.velocity,ticks:n.ticks}
      return {...(this.part.tuning.length?n:{}),...base,index:null,id:this.uid++}
    }))
  }
}
