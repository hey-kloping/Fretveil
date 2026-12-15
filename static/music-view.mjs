// The writable staff and roll share bar coordinates and stable note IDs.
// The print renderer uses the full GP engraving, including rests and ties.
import {drumBars,drumStaff,height as drumHeight} from './drum-score.mjs'
import {label,limits} from './sequence.mjs'
import {measures,system,paintDigit} from './jianpu.mjs'
const sharp=m=>[1,3,6,8,10].includes(m%12)
const line=(x,y,r,b,c='#515357',w=1)=>`<path d="M${x} ${y}L${r} ${b}" stroke="${c}" stroke-width="${w}"/>`
const text=(x,y,v,c='#c7c9cc',size=12,anchor='middle')=>`<text x="${x}" y="${y}" text-anchor="${anchor}" dominant-baseline="central" fill="${c}" font-size="${size}">${v}</text>`
const svg=(w,h,inside)=>`<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${inside}</svg>`
const cut=(s,n)=>String(s).slice(0,n).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
const wrap=(n,g)=>`<g data-n="${n.id}" class="edGlyph">${g}</g>`
const music=(x,y,glyph,h=34)=>`<text x="${x}" y="${y}" font-family="Bravura" font-size="${h}" fill="currentColor">&#${glyph};</text>`

export function page(seq,record,start,bars,width,format,key){
  const p=seq.part, end=Math.min(start+seq.bar*bars,seq.bar*seq.bars)
  const notes=p.notes.filter(n=>n.tick<end&&n.tick+n.ticks>start)
  const [lo,hi]=limits(p), drum=p.kind==='drums'
  const smallest=drum?notes.reduce((d,n,i)=>Math.min(d,n.tick>notes[i-1]?.tick?n.tick-notes[i-1].tick:d),120):120
  const left=drum?96:64, unit=Math.max(drum?Math.min(320,480*20/smallest):70,(width-left-6)/((end-start)/480))
  const size=Math.round(left+unit*(end-start)/480+5)
  const x=t=>left+(t-start)*unit/480, tick=x=>(x-left)*480/unit+start
  const row=drum?27:21, top=m=>(hi-m)*row, height=(hi-lo+1)*row
  const fret=p.tuning.length, tab=format==='Tab', numbers=format==='简谱'
  const sheet=(!drum && !tab && !numbers), grand=sheet&&p.kind==='keys'
  const h=tab?fret*21+25:grand?206:drum?drumHeight:130
  let grid='', roll='', ruler='', score=''
  for(let m=hi;m>=lo;m--){
    const y=top(m)
    const black=!drum&&sharp(m)
    grid+=`<rect x="0" y="${y}" width="${size}" height="${row}" fill="${black?'#17191c':'#1e2023'}"/>`
    grid+=line(0,y+row,size,y+row,m%12||drum?'#282b2e':'#44464a')
    grid+=`<g class="edKey" data-pitch="${m}"><rect x="0" y="${y}" width="${left-1}" height="${row-1}" fill="${black?'#202226':'#303338'}"/>`+
      text(left-9,y+row/2,label(p,m),m%12||drum?'#b6bac1':'#fafaf9',11,'end')+'</g>'
  }
  for(let t=start;t<=end;t+=120){
    const a=x(t), bar=t%seq.bar===0, beat=t%480===0
    grid+=line(a,0,a,height,bar?'#53555a':beat?'#373a3f':'#292c30')
    ruler+=line(a,beat?26:31,a,35,beat?'#898d93':'#4a4c51')
    if(bar&&t!==end)ruler+=text(a+5,14,Math.floor(t/seq.bar)+1,'#f0f1f1',13,'start')
    if(bar&&!drum)score+=line(a,tab?22:24,a,h-22,'#505256')
  }
  const signature=record.midiMeter||[seq.meter,4]
  ruler+=text(left/2,16,signature.join('/'),'#aeb2b9')
  for(const c of record.chords||[]){
    if(c.tick>=start&&c.tick<end)ruler+=text(x(c.tick)+(c.tick%seq.bar?4:30),14,cut(c.name,12),'#edbb90',12,'start')
  }
  const centers=grand?[55,151]:[h/2]
  if(drum){
    const bars=drumBars(notes,seq.meter,(end-start)/seq.bar,start,signature,start)
    score=drumStaff({bars,notes,x,start,span:seq.bar,signature,final:end===seq.bars*seq.bar})
  }else if(tab){
    for(let i=0;i<fret;i++){
      score+=text(left-23,22+21*i,label(p,p.tuning[i]+p.capo),'#a8aeb7',11)
      score+=line(left,22+21*i,x(end),22+21*i)
    }
  }else if(!numbers){
    for(const [i,y] of centers.entries()){
      for(let j=-2;j<=2;j++)score+=line(left-53,y+10*j,x(end),y+10*j)
      score+=music(left-48,y+(i||p.kind==='bass'?-10:10),i||p.kind==='bass'?0xe062:0xe050,40)
    }
  }
  const boxes=[]
  // A chord shares a stem. Draw the flag only once at the outermost head.
  const stacks=new Map()
  for(const n of notes){
    const group=n.tick+'-'+(grand?(n.hand??Number(n.midi<60)):0)
    if(!stacks.has(group))stacks.set(group,[])
    stacks.get(group).push(n)
  }
  const at=(t)=>Math.max(left,x(t))
  for(const n of notes){
    const a=at(n.tick)+1, y=top(n.midi)+1
    const w=Math.max(4,Math.min(x(end),x(n.tick+n.ticks))-a-1)
    const name=label(p,n.midi)
    boxes.push({x:a,y,w,h:row-2,id:n.id})
    const word=w>35?text(a+6,y+row/2-1,name,'#112825',11,'start'):''
    roll+=`<g class="edBlock" data-n="${n.id}"><title>${name} · ${+(n.ticks/480).toFixed(3)} beats · ${n.velocity}</title>
      <rect x="${a}" y="${y}" width="${w}" height="${row-2}" rx="3" fill="currentColor" fill-opacity="${.56+n.velocity/310}"/>
      ${word}<rect class="edEdge" x="${a+w-Math.min(w*.38,9)}" y="${y}" width="${Math.min(w*.38,9)}" height="${row-2}" fill="transparent"/>
      ${w>16?line(a+w-4,y+5,a+w-4,y+row-7,'#10262b77',1.5):''}</g>`
    if(drum)continue
    const xx=a+9
    if(tab){
      const yy=22+(n.string-1)*21
      const mark={slide:'S',hammer:'H',pull:'P',bend:'↗',palmMute:'PM',vibrato:'~'}[n.technique]
      score+=wrap(n,`<rect x="${xx-10}" y="${yy-10}" width="20" height="19" rx="4" fill="#1a1c1e"/>`+
        text(xx,yy,n.fret,'currentColor',15)+(mark?text(xx+8,yy-11,mark,'#7cd9c7',11):''))
    }else if(!numbers){
      const hand=grand?(n.hand??Number(n.midi<60)):0
      const clef=hand||p.kind==='bass'
      const m=n.midi+(['guitar','bass'].includes(p.kind)?12:0)
      const dy=(clef?29:41)-(Math.floor(m/12)*7+[0,0,1,1,2,3,3,4,4,5,5,6][m%12])
      const center=centers[hand],yy=center+5*dy
      let mark=''
      for(let i=6;i<=Math.abs(dy);i+=2)mark+=line(xx-9,center+Math.sign(dy)*i*5,xx+9,center+Math.sign(dy)*i*5,'#a6aaaf')
      if(sharp(m))mark+=music(xx-17,yy,0xe262,30)
      const group=stacks.get(n.tick+'-'+hand)
      const bottom=group[0].midi, top=group.at(-1).midi
      const down=dy+(n.midi-(bottom+top)/2)*7/12<0
      const outside=down?n.midi===bottom:n.midi===top
      const stem=down?xx-5:xx+5, tip=yy+(down?29:-29)
      mark+=music(xx-5,yy,n.ticks>=1920?0xe0a2:n.ticks>=960?0xe0a3:0xe0a4,36)
      if(n.ticks<1920){
        mark+=line(stem,yy,stem,tip,'currentColor',1.3)
        if(outside&&n.ticks<480)mark+=music(stem-(down?.6:0),tip,(n.ticks<=120?0xe242:0xe240)+Number(down),33)
      }
      if([360,720,1440].includes(n.ticks))mark+=text(xx+10,yy-3,'·','currentColor',20)
      score+=wrap(n,mark+`<rect x="${xx-7}" y="${yy-5}" width="14" height="10" fill="transparent"/>`)
    }
  }
  let paper
  if(numbers){
    const local=notes.map(n=>({...n,tick:Math.max(0,n.tick-start),ticks:Math.min(n.tick+n.ticks,end)-Math.max(start,n.tick)}))
    const bars=measures({kind:p.kind,bars:(end-start)/seq.bar,notes:local,meter:seq.meter},key)
    for(const b of bars)b.index+=start/seq.bar
    const row=system(bars,size-8,120)
    let html=''
    for(const n of row.items){
      if(n.type==='line')html+=line(n.x,n.y,n.end,n.bottom,n.ink==='note'?'#dededa':'#525358',n.weight)
      else if(n.type==='label')html+=text(n.x,n.y,cut(n.value,16),'#aaaaaf',n.size,n.align)
      else {
        let s=`<rect x="${n.x-9}" y="${n.y-14}" width="18" height="28" fill="transparent"/>`
        paintDigit(n,{text:(a,b,v,size)=>s+=text(a,b,v,'currentColor',size),line:(a,b,r,d,w)=>s+=line(a,b,r,d,'currentColor',w),
          dot:(a,b,r)=>s+=`<circle cx="${a}" cy="${b}" r="${r}" fill="currentColor"/>`,
          curve:(a,b,c,d,e,f,g,h,w)=>s+=`<path d="M${a} ${b}C${c} ${d} ${e} ${f} ${g} ${h}" fill="none" stroke="currentColor" stroke-width="${w}"/>`})
        html+=n.id==null?`<g color="#787b81">${s}</g>`:wrap(notes[n.id],s)
      }
    }
    paper=svg(row.width,row.height,html)
  }else paper=svg(size,h,score)
  return {size,start,end,left,paperHeight:h,boxes,top,row,hi,x,tick,unit,roll:svg(size,height,grid+roll),paper,ruler:svg(size,36,ruler)}
}
