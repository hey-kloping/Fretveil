// Shared by the playback view and the printable score. One beat = 480 ticks.
export const keys = ['C','D♭','D','E♭','E','F','F♯','G','A♭','A','B♭','B']
const mod = n => ((n%12)+12)%12
const scale = [0,2,4,5,7,9,11]
const flatKeys = new Set([1,3,5,8,10])
const beat = 480

// Jianpu uses relative-major numbering for minor keys (the minor tonic is 6).
// Use one signature across the ensemble, including bass and individual voices.
export function inferKey(record){
  if(Number.isInteger(record.fifths))return mod(record.fifths*7)
  const bins=Array(12).fill(0), roots=Array(12).fill(0)
  for(const part of record.tracks||[record]){
    if(part.kind==='drums')continue
    const weights=Array(12).fill(0)
    for(const n of part.notes)if(!n.remove)weights[mod(n.midi)]+=Math.min(beat*2,n.ticks)
    const sum=weights.reduce((a,b)=>a+b,0)||1
    weights.forEach((v,i)=>bins[i]+=v/sum)
  }
  for(const c of record.chords||[]){
    const match=/^([A-G])([♯#♭b]?)(m(?!aj))?/.exec(c.name)
    if(!match)continue
    const pc='C D EF G A B'.indexOf(match[1])+({'#':1,'♯':1,b:-1,'♭':-1}[match[2]]||0)
    roots[mod(pc+(match[3]?3:0))]++
  }
  const sum=bins.reduce((a,b)=>a+b,0)||1
  const profile=[1.25,0,.96,0,1.05,1,0,1.12,0,1.16,0,.94]
  const scores=keys.map((_,k)=>bins.reduce((v,b,i)=>v+profile[mod(i-k)]*b/sum,0)
    +.12*roots[k]/(record.chords?.length||1))
  return scores.indexOf(Math.max(...scores))
}

export function degree(midi,key){
  const relative=midi-60-key
  const pc=mod(relative)
  let digit=scale.indexOf(pc)+1, sign=''
  if(!digit){
    sign=flatKeys.has(key)?'♭':'♯'
    digit=scale.indexOf(pc+(sign==='♭'?1:-1))+1
  }
  return {digit,sign,octave:Math.floor(relative/12)}
}

// Divide a beat only at changes in the sounding notes. Chords share rhythm
// lines. A held tone keeps its note ID even as new voices enter or leave.
function splitBeat(start,notes,key,barLength){
  const stops=new Set([start,start+beat])
  for(const n of notes){
    if(n.tick>start)stops.add(n.tick)
    if(n.tick+n.ticks<start+beat)stops.add(n.tick+n.ticks)
  }
  let grid=[...stops].sort((a,b)=>a-b)
  const tuple=grid.some(t=>t%60!==0)
  const mixed=tuple && grid.some(t=>t%160!==0)
  // Coexisting straight and triplet voices share a twelfth-beat grid.
  if(mixed)grid=Array.from({length:13},(_,i)=>start+i*40)
  const cells=[]
  for(let i=0;i<grid.length-1;i++){
    const tick=grid[i], duration=grid[i+1]-tick
    const sounds=notes.filter(n=>n.tick<=tick && n.tick+n.ticks>tick)
      .sort((a,b)=>b.midi-a.midi)
    const tones=sounds.map(n=>{
      const carried=n.tick<tick
      const dash=carried && duration===beat && start%barLength!==0
      return {...degree(n.midi,key),id:n.i,midi:n.midi,dash,tie:carried&&!dash}
    })
    const lines=mixed?3:tuple?(duration===160?1:0):duration===60?3:duration<=180?2:duration<beat?1:0
    cells.push({tick,duration,tones,lines,dotted:duration===360||duration===180})
  }
  const unit=mixed?12:tuple?3:grid.some(t=>t%120!==0)?8:grid.some(t=>t%240!==0)?4:2
  return {start,cells,tuple:mixed?12:tuple?3:0,width:Math.max(57,unit*27)}
}

export function measures(song,key){
  const meter=song.meter
  const length=meter*beat
  const count=Math.max(song.bars||1,Math.ceil(song.notes.reduce((v,n)=>Math.max(v,n.tick+n.ticks),0)/length))
  const beats=Array.from({length:count*meter},()=>[])
  song.notes.forEach((n,i)=>{
    if(n.remove||n.ticks<=0)return
    // MIDI performances often release a key a few ticks early. Keep these
    // exact in the roll and MIDI, but avoid printing a tuplet for every gap.
    const written=t=>t%60===0 || t%160===0 ? t : Math.round(t/120)*120
    const tick=Math.min(count*length-60,written(n.tick))
    const end=Math.min(count*length,Math.max(tick+60,written(n.tick+n.ticks)))
    const value={...n,i,tick,ticks:end-tick}
    const stop=Math.ceil(end/beat)
    for(let j=Math.max(0,Math.floor(tick/beat));j<stop;j++)beats[j].push(value)
  })
  const hands=song.kind==='keys' && song.notes.some(n=>n.hand===1)
  const result=Array.from({length:count},(_,i)=>{
    const start=i*length
    const groups=[],lower=[]
    for(let j=0;j<meter;j++){
      const ns=beats[i*meter+j], time=start+j*beat
      const upper=splitBeat(time,hands?ns.filter(n=>n.hand!==1):ns,key,length)
      if(hands){
        const bass=splitBeat(time,ns.filter(n=>n.hand===1),key,length)
        upper.width=bass.width=Math.max(upper.width,bass.width)
        lower.push(bass)
      }
      groups.push(upper)
    }
    return {index:i,start,groups,lower,chords:[],width:groups.reduce((v,g)=>v+g.width,0)+16}
  })
  for(const c of song.chords||[]){
    const bar=result[Math.floor(c.tick/length)]
    if(bar)bar.chords.push(c)
  }
  return result
}

// Positions, beams, octave dots and ties have a single geometry in SVG and PDF.
// Beat widths adapt to the density of each beat. Anchors preserve seeking.
export function system(bars,viewport,minimum=128){
  if(!bars[0].lower.length)return rowLayout(bars,viewport,minimum)
  // Both hands keep their own subdivisions, aligned to the same beat positions.
  const top=rowLayout(bars,viewport-24,92)
  const bottom=rowLayout(bars.map(b=>({...b,groups:b.lower,chords:[]})),viewport-24,92,true)
  const labels=[]
  for(const [row,y,hand] of [[top,0,'R'],[bottom,top.height,'L']]){
    for(const n of row.items){
      n.x+=24
      n.y+=y
      if(n.type==='line'){n.end+=24;n.bottom+=y}
    }
    labels.push({type:'label',value:hand,x:9,y:y+row.height/2+7,size:13,ink:'muted'})
  }
  return {width:top.width+24,height:top.height+bottom.height,
    anchors:top.anchors.map(([t,x])=>[t,x+24]),
    ranges:top.ranges.map(r=>({...r,left:r.left+24,right:r.right+24})),
    items:[...top.items,...bottom.items,...labels]}
}

function rowLayout(bars,viewport,minimum,lower=false){
  const natural=bars.reduce((n,b)=>n+b.width,0)
  const width=Math.max(viewport,natural+4)
  const ratio=(width-4)/natural
  const groups=bars.flatMap(b=>b.groups)
  const cells=groups.flatMap(g=>g.cells)
  const top=(groups.some(g=>g.tuple)?58:42)-(lower?24:0)
  const levels=Math.max(1,...cells.map(c=>c.tones.length))
  const step=39
  const below=Math.max(0,...cells.map(c=>-(c.tones.at(-1)?.octave||0)))
  const height=Math.max(minimum,top+step*levels+below*4+23)
  const baseline=top+17+(step*(levels-1))+(height-top-step*levels-below*4-23)/2
  const items=[],anchors=[],ranges=[]
  const line=(x,y,end,bottom,weight,ink)=>items.push({type:'line',x,y,end,bottom,weight,ink})
  const label=(x,y,value,size,ink,align='middle')=>items.push({type:'label',x,y,value,size,ink,align})
  const center=baseline-(levels-1)*step/2
  const extent=Math.min((height-38)/2,levels*16+21)
  let left=2
  for(const bar of bars){
    const right=left+bar.width*ratio
    ranges.push({left,right,bar:bar.index})
    line(left,Math.max(lower?3:27,center-extent),left,Math.min(height-4,center+extent),1.2,'rule')
    if(!lower)label(left+9,13,String(bar.index+1).padStart(2,'0'),12,'muted','start')
    let next=left+40
    const chords=bar.chords
    let offset=left+8*ratio
    for(const [j,g] of bar.groups.entries()){
      const span=g.width*ratio
      const pos=tick=>offset+span*(tick-g.start)/beat
      anchors.push([g.start,offset])
      if(j)line(offset,center-4,offset,center+4,1,'guide')
      for(const chord of chords){
        if(chord.tick<g.start||chord.tick>=g.start+beat)continue
        const name=String(chord.name)
        const x=Math.max(next,Math.min(pos(chord.tick)+3,right-name.length*8-8))
        if(x+name.length*7<=right){
          label(x,13,name,13,'chord','start')
          next=x+name.length*8+12
        }
      }
      if(g.tuple){
        const x=offset+span/2
        const gap=g.tuple===3?9:19
        const y=lower?12:36
        label(x,y,g.tuple===3?'3':'12:8',12,'muted')
        line(offset+6,y,x-gap,y,1,'rule')
        line(x+gap,y,offset+span-6,y,1,'rule')
      }
      for(const c of g.cells){
        const a=pos(c.tick), b=pos(c.tick+c.duration)
        const x=a+Math.min(span*14/g.width,22)
        const tones=c.tones.length?c.tones:[{digit:0,octave:0}]
        const consecutive=tones.length-1
        for(const [i,t] of tones.entries()){
          const y=baseline-step*(consecutive-i)
          const ink=t.digit?'note':'rest'
          items.push({type:'digit',x,y,tick:c.tick,until:c.tick+c.duration,...t,ink,
            lines:i===consecutive?c.lines:0,dotted:c.dotted})
        }
        for(let z=0;z<c.lines;z++){
          const y=baseline+14+z*4
          const l=a+(a===offset?3:0), r=b-(c===g.cells.at(-1)?3:0)
          line(l,y,r,y,1.7,'note')
        }
      }
      offset+=span
    }
    left=right
  }
  line(left-1,Math.max(lower?3:27,center-extent),left-1,Math.min(height-4,center+extent),1.2,'rule')
  anchors.push([groups.at(-1).start+beat,width-2])
  return {width,height,items,anchors,ranges}
}

// A tie entering from the left distinguishes a continued fragment from an attack.
// Draw accidentals as paths so the PDF does not require music fonts.
export function paintDigit(n,pen){
  const {x,y,octave,digit,sign}=n
  if(n.dash){
    pen.line(x-7,y,x+7,y,2.1)
    return
  }
  pen.text(x,y,String(digit),22)
  if(sign==='♯'){
    for(const dx of [-1.6,1.6])pen.line(x-11+dx,y-13,x-12+dx,y-1,1.15)
    for(const dy of [-9,-5])pen.line(x-15,y+dy+1,x-8,y+dy-1,1.6)
  }else if(sign==='♭'){
    pen.line(x-12.5,y-14,x-12.5,y-2,1.4)
    pen.curve(x-12.5,y-7,x-7,y-11,x-7,y-5,x-12.5,y-2,1.5)
  }
  if(n.dotted)pen.dot(x+11.5,y+2,1.7)
  for(let i=0;i<Math.abs(octave);i++){
    const dy=octave>0?-(13+i*4.6):14+(n.lines?n.lines*4+1:0)+i*4.6
    pen.dot(x,y+dy,1.65)
  }
  if(n.tie){
    const h=y-11-5*Math.max(octave,0)
    pen.curve(x-11,h-3,x-8,h-7,x-3,h-7,x,h-3,1.35)
  }
}
