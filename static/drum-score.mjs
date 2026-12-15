// One kit map and rhythm for the editor, playback, printed parts and MusicXML.
// Positions are diatonic steps from the middle line (B4), positive upwards.
import {drums as names} from './sequence.mjs'

const positions = [
  -4,-3,1,1,2,1,-2,5,-1,-5, -2,5,0,2,6,3,4,7,4,3,
  6,2,7,0,3, 3,1,2,1,-1, 2,0,3,1,0,1,3,1,2,0,1,3,1,0,1,5,5
]
const crosses = new Set([37,39,42,44,49,51,52,54,55,57,59,69,70,73,74,78,80])
export function drumKey(midi){
  const step=positions[midi-35]
  const head=crosses.has(midi)?'x':[46,79,81].includes(midi)?'circle-x':
    [53,56,75,76,77].includes(midi)?'diamond':'normal'
  return {name:names[midi-35],step,head,voice:[35,36,44].includes(midi)?2:1,
    pitch:'CDEFGAB'[(step+34)%7]+Math.floor((step+34)/7)}
}

const quarter=480
const flags=b=>b.notes.length?Math.max(0,Math.log2(b.value/4)):0

// Only beam within a pulse. Mixed eighths and sixteenths need partial beams.
function beam(voice,pulse){
  for(const [i,b] of voice.entries()){
    const near=j=>voice[j] && Math.floor(voice[j].tick/pulse)===Math.floor(b.tick/pulse)?flags(voice[j]):0
    const prev=near(i-1), next=near(i+1)
    b.beams=[]
    if(!prev&&!next)continue
    for(let level=1;level<=flags(b);level++){
      b.beams.push(prev>=level ? (next>=level?'continue':'end') :
        next>=level?'begin':next&&(!prev || b.tick%(quarter/2)===0)?'forward hook':'backward hook')
    }
  }
  return voice
}

// Drum hits are attacks, never tied playback tails. Hands and feet have
// independent spacing so the backbeat doesn't cut a kick or split a cymbal.
function rhythm(hits,start,end,pulse){
  const voice=[]
  const ticks=[...hits.keys()].sort((a,b)=>a-b)
  let next=0
  for(let t=start;t<end;){
    const group=Math.floor(t/quarter)*quarter
    const stop=Math.min(group+quarter,end)
    const triple=t===group && [160,320].some(d=>hits.has(group+d)) &&
      !ticks.some(k=>k>group&&k<stop&&(k-group)%160)
    if(triple){
      for(let j=0;j<3;j++,t+=160){
        const notes=hits.get(t)||[]
        if(notes.length)next++
        voice.push({tick:t,ticks:160,value:8,triplet:true,notes})
      }
      continue
    }
    const notes=hits.get(t)||[]
    if(notes.length)next++
    const room=Math.min(ticks[next]??end,stop)-t
    const length=[480,360,240,180,120,90,60,30].find(v=>v<=room)
    const value=2**Math.ceil(Math.log2(1920/length))
    voice.push({tick:t,ticks:length,value,dots:Number(length>1920/value),notes})
    t+=length
  }
  return beam(voice,pulse)
}

export function drumBars(notes,meter,count,first=0,signature=[meter,4],offset=0){
  const span=quarter*meter, pulse=signature[1]===8 && signature[0]%3===0?720:quarter
  const bars=Array.from({length:count},()=>[new Map(),new Map()])
  // Preserve complete ternary grids. Mixed grids use the nearest 64th.
  const straight=new Set()
  if(first%480)straight.add(Math.floor(first/480))
  for(const n of notes)if(n.tick%160){
    straight.add(Math.floor(n.tick/480))
  }
  for(const [index,n] of notes.entries()){
    if(n.tick<offset || n.tick>=offset+span*count)continue
    const j=Math.floor((n.tick-offset)/span)
    const t=n.tick%160||straight.has(Math.floor(n.tick/480))?
       Math.min(offset+(j+1)*span-30,Math.round(n.tick/30)*30):n.tick
    const bucket=bars[j][drumKey(n.midi).voice-1]
    if(!bucket.has(t))bucket.set(t,[])
    bucket.get(t).push(index)
  }
  return bars.map(([hands,feet],j)=>{
    const start=Math.max(first,offset+j*span),end=offset+(j+1)*span
    if(!hands.size&&!feet.size && start%span===0)
      return [[{tick:start,ticks:span,value:1,measure:true,notes:[],beams:[]}]]
    const voices=[rhythm(hands,start,end,pulse)]
    if(feet.size)voices.push(rhythm(feet,start,end,pulse))
    return voices
  })
}

export const height=156
const path=(x,y,r,b,ink,w=1)=>`<path d="M${x} ${y}L${r} ${b}" stroke="${ink}" stroke-width="${w}"/>`
const glyph=(x,y,code,color,size=40)=>`<text x="${x}" y="${y}" font-family="Bravura" font-size="${size}" fill="${color}">&#${code};</text>`
const headGlyph={normal:0xe0a4,x:0xe0a9,'circle-x':0xe0b3,diamond:0xe0db}
const rests={1:0xe4e3,2:0xe4e4,4:0xe4e5,8:0xe4e6,16:0xe4e7,32:0xe4e8,64:0xe4e9}

// x maps the source tick to the column in the roll. The small inset keeps
// downbeats clear of the bar line, including on a narrow screen.
export function drumStaff({bars,notes,x,start,span,signature,print=false,final=false}){
  const ink=print?'#202831':'#e8e9ea', grey=print?'#7d858d':'#62676c'
  const muted=print?'#46505a':'#b8bec4'
  const mid=78, left=x(start), right=x((Math.floor(start/span)+bars.length)*span)
  let g=''
  for(let j=-2;j<=2;j++)g+=path(left-64,mid+j*10,right,mid+j*10,grey)
  g+=glyph(left-60,mid,0xe069,ink)
  for(const [i,v] of signature.entries()){
    const s=String(v)
    for(let j=0;j<s.length;j++)g+=glyph(left-24-s.length*6+j*12,mid-10+20*i,0xe080+Number(s[j]),ink)
  }
  for(const [i,bar] of bars.entries()){
    const a=i?x((Math.floor(start/span)+i)*span):left
    const b=x((Math.floor(start/span)+i+1)*span)
    g+=path(a,mid-20,a,mid+20,muted,1.2)
    for(const [v,beats] of bar.entries()){
      const sign=v?1:-1
      const columns=beats.map(beat=>{
        const heads=beat.notes.map(index=>({n:notes[index],...drumKey(notes[index].midi)}))
          .sort((a,b)=>sign*(b.step-a.step))
        const cy=heads.map(h=>mid-5*h.step)
        const center=beat.measure?(a+b)/2:x(beat.tick)+10
        const stem=center-sign*5.3
        const tip=v?Math.max(121,...cy.map(y=>y+31)):Math.min(38,...cy.map(y=>y-31))
        return {beat,heads,center,stem,tip}
      })
      for(let j=0;j<columns.length;j++){
        const first=columns[j]
        if(first.beat.beams[0]!=='begin')continue
        let k=j
        while(k<columns.length-1 && columns[k].beat.beams[0]!=='end')k++
        const group=columns.slice(j,k+1)
        const tip=sign*Math.max(...group.map(c=>sign*c.tip))
        for(const c of group)c.tip=tip
        j=k
      }
      for(const [j,{beat,heads,center,stem,tip}] of columns.entries()){
        if(beat.triplet && beat.tick%480===0){
          const m=(center+columns[j+2].center)/2
          g+=glyph(m-4,v?149:12,0xe883,muted,32)
        }
        if(!heads.length){
          const y=bar.length===1?mid:mid+sign*25
          g+=glyph(center-5,beat.measure?y-10:y,rests[beat.value],muted)
          if(beat.dots)g+=glyph(center+9,y-4,0xe1e7,muted)
          continue
        }
        const base=mid-5*heads[0].step
        g+=path(stem,base,stem,tip,ink,1.35)
        if(!beat.beams.length && flags(beat))g+=glyph(stem-.7,tip,0xe240+2*(flags(beat)-1)+v,ink,37)
        for(const [l,mode] of beat.beams.entries()){
          const r=mode==='begin'||mode==='continue'?columns[j+1].stem:
            mode==='forward hook'?stem+7:mode==='backward hook'?stem-7:null
          const y=tip-sign*(2+l*6)
          if(r!==null)g+=path(stem,y,r,y,ink,4)
        }
        let last=Infinity,shift=false
        for(const {n,head,step,name} of heads){
          const y=mid-step*5
          shift=Math.abs(step-last)<2&&!shift
          last=step
          const cx=center+(shift?-sign*11:0)
          let mark=''
          for(let k=6;k<=Math.abs(step);k+=2){
            const yy=mid-Math.sign(step)*k*5
            mark+=path(cx-9,yy,cx+9,yy,grey)
          }
          mark+=glyph(cx-5.8,y,headGlyph[head],print?ink:'currentColor')
          if(beat.dots)mark+=glyph(cx+8,y-(step%2?0:5),0xe1e7,ink)
          if(!print)mark=`<g class="edGlyph drumHit" data-n="${n.id}"><title>${name}</title>${mark}<rect x="${cx-7}" y="${y-5}" width="14" height="10" fill="transparent"/></g>`
          g+=mark
        }
      }
    }
  }
  if(final)g+=path(right-5,58,right-5,98,ink,1.2)
  return g+path(right,58,right,98,ink,final?3.5:1.2)
}
