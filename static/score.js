import {page as editPage} from './music-view.mjs'
import {drums as drumNames} from './sequence.mjs'
import {measures, system, paintDigit} from './jianpu.mjs'
const names = 'C C♯ D D♯ E F F♯ G G♯ A A♯ B'.split(' ')
export const pitch = n => names[n % 12]
export const octave = n => Math.floor(n / 12) - 1
const $ = id => document.getElementById(id)
const clamp = (x,a,b) => Math.max(a,Math.min(x,b))
const line = (x,y,x2,y2,color,w=1) => `<line x1="${x}" y1="${y}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-width="${w}"/>`
const escape = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
const text = (x,y,t,c,size=13,weight=550,align='middle') => `<text x="${x}" y="${y}" text-anchor="${align}" dominant-baseline="central" fill="${c}" font-size="${size}" font-weight="${weight}">${escape(t)}</text>`
const rect = (x,y,w,h,r,c) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${c}"/>`
const svg = (w,h,body) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}">${body}</svg>`
const dot = (x,y,r,fill) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}"/>`
const accent = '#ff8851'
const bendColor = '#80e7d1'
// TAB bend labels are measured in whole tones. The transcription uses semitones.
const interval = semitones => ['0','¼','½','¾','full','1¼','1½','1¾','2'][Math.round(2*semitones)]
export const bendAmount = points => interval(Math.max(...points.map(p=>p[1])))
const vibrates = n => n.vibrato || n.technique==='vibrato'

// Ignore extra samples along the same movement. A sustained intermediate pitch
// or change of direction starts a separate arrow, including a partial release.
function gestures(points){
  const moves=[]
  if(points[0][1]) moves.push({from:0,to:points[0][1],at:0,end:0,pre:true})
  for(let i=1;i<points.length;i++){
    const [at,from]=points[i-1],[end,to]=points[i], last=moves.at(-1)
    if(from===to) continue
    if(last && !last.pre && last.end===at && (to-from)*(last.to-last.from)>0){
      last.end=end
      last.to=to
    } else moves.push({from,to,at,end})
  }
  return moves
}
export function bendLabel(n){
  if(!n.bend?.length) return 'Vibrato'
  const moves=gestures(n.bend)
  const first=moves[0], last=moves.at(-1)
  const name=first?.pre?'Pre-bend':'Bend'
  const again=moves.some((m,i)=>m.from>m.to && i<moves.length-1)
  const peak=Math.max(...n.bend.map(p=>p[1]))
  const rise=first?.to<peak?' → '+interval(peak):''
  const drop=last && last.from>last.to?(last.to?' → '+interval(last.to):' + release'):''
  return name+' '+interval(first?.to||0)+rise+(again?' + re-bend':'')+drop+(vibrates(n)?' + vibrato':'')
}

// Only the note editor needs a time-accurate pitch preview.
export function bendPreview(points){
  const peak=Math.max(.5,...points.map(p=>p[1]))
  const coords=points.map(([t,v])=>[4+82*t/60,23-18*v/peak])
  return svg(90,28,line(4,23,86,23,'#42615e')+
    '<polyline points="'+coords.join(' ')+'" fill="none" stroke="'+bendColor+'" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'+
    coords.map(([x,y])=>dot(x,y,1.9,bendColor)).join(''))
}
function waveMark(x,y,width){
  const cycles=Math.max(2,Math.round(width/7)), half=width/(cycles*2)
  let d='M'+x+' '+y
  for(let j=0;j<cycles;j++) d+='q'+half/2+' -4 '+half+' 0t'+half+' 0'
  return '<path d="'+d+'" stroke-width="1.9" fill="none" stroke-linecap="round" stroke="currentColor"/>'
}
function hold(x,y,width,vibrato){
  if(width<3)return ''
  if(vibrato && width>=8) return waveMark(x,y,width)
  return `<path d="M${x} ${y}h${width}" stroke="currentColor" stroke-width="1.4" stroke-dasharray="4 3"/>`
}
function arrow(x,y,xx,yy){
  const up=yy<y, sign=up?1:-1
  const tip=yy+sign*6
  const mid=x+(xx-x)*.9
  const path=x===xx?'V'+tip:`C${mid} ${y} ${xx} ${y+(tip-y)*.35} ${xx} ${tip}`
  return `<path d="M${x} ${y}${path}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"/>
    <path d="M${xx} ${yy}l-3.9 ${sign*8}h7.8Z" fill="currentColor"/>`
}

// Page breaks split held pitches into a dashed continuation and the later
// gestures. Each change of pitch has just one arrow, on the page it starts.
function tabGesture(n,start=0,stop=60){
  if(!n.bend?.length) return {n,wave:true,levels:[],width:19}
  const all=gestures(n.bend)
  const carry=all.filter(m=>m.at<start).at(-1)?.to||0
  const moves=all.filter(m=>m.at>=start && m.at<stop)
  if(!moves.length && !carry)return
  const levels=[...new Set([carry,...moves.map(m=>m.to)].filter(Boolean))].sort((a,b)=>b-a)
  const segments=[]
  if(carry)segments.push({sustain:true,level:carry,min:11})
  for(const [i,m] of moves.entries()){
    const next=moves[i+1]
    const gap=(next?.at??Math.min(stop,60))-m.end
    segments.push({...m,min:m.pre?0:m.to>m.from?(m.from?25:18):15})
    if(m.to && (gap>=4 || vibrates(n) && m.to>m.from))
      segments.push({sustain:true,level:m.to,min:vibrates(n)?15:6})
  }
  return {n,carry,levels,segments,width:segments.reduce((a,m)=>a+m.min,0)}
}
function drawGesture(plan,x,end,top,base){
  const {n,levels,segments}=plan
  if(plan.wave)return waveMark(x,top+7,end-x)
  const height=v=>v?top+levels.indexOf(v)*19:base
  const stretch=Math.max(0,end-x-plan.width)
  const scale=Math.min(1,(end-x)/Math.max(1,plan.width))
  const holds=segments.filter(s=>s.sustain).length
  const steps=segments.filter(s=>!s.sustain&&!s.pre).length
  const extra=steps?(holds?Math.min(13,stretch*.55/steps):stretch/steps):0
  const dash=holds?(stretch-steps*extra)/holds:0
  let paths='',labels=''
  for(const s of segments){
    if(s.sustain){
      const width=s.min*scale+dash
      paths+=hold(x,height(s.level),width,vibrates(n))
      x+=width
      continue
    }
    const xx=x+(s.pre?0:s.min*scale+extra)
    const up=s.to>s.from, yy=height(s.to)
    paths+=arrow(x,height(s.from),xx,yy)
    if(s.to) labels+=text(xx,yy+(up?-10:9),interval(s.to),'currentColor',13,730)
    x=xx
  }
  return paths+'<g class="bendAmounts">'+labels+'</g>'
}
export function techniqueGlyph(n){
  const plan=tabGesture(n)
  if(!plan)return ''
  const w=Math.max(plan.width+21,62), h=38+Math.max(0,plan.levels.length-1)*19
  return svg(w,h,drawGesture(plan,11,w-10,17,h-3))
}

// Give overlapping gestures separate rows. Leave room at the right edge when
// a short bend starts on the last sixteenth, without losing the fret anchor.
function gestureRows(notes,start,per,left,right){
  const plans=[]
  for(const n of notes){
    if(!n.bend?.length && !vibrates(n))continue
    const plan=tabGesture(n,60*(start-n.tick)/n.ticks,60*(start+per-n.tick)/n.ticks)
    if(plan)plans.push(plan)
  }
  let reserve=0
  for(const {n,width,wave} of plans){
    const remaining=(start+per-n.tick-60)/per
    if(remaining>0 && remaining<.5)
      reserve=Math.max(reserve,(width+(wave?1:18)-(right-left)*remaining)/(1-remaining))
  }
  reserve=Math.min(reserve,(right-left)*.35)
  right-=reserve
  // Separate stacked arrowheads in a double stop. The lower string travels
  // farther to the right and its release returns just after the upper one.
  plans.sort((a,b)=>a.n.tick-b.n.tick || a.n.string-b.n.string)
  const step=(right-left)/per, rows=[]
  for(const [i,p] of plans.entries()){
    const n=p.n, at=left+(n.tick-start+60)*step
    const simultaneous=plans.slice(0,i).filter(q=>q.n.tick===n.tick && !q.wave).length
    const pre=p.segments?.[0]?.pre
    if(simultaneous && !p.wave && !pre && !p.carry){
      p.segments[0].min+=18*simultaneous
      p.width+=18*simultaneous
    }
    p.x=clamp(at+(p.wave?-3:pre?simultaneous*12:4),left,right+reserve-18)
    const release=n.tick+n.ticks-start
    const stacked=plans.filter(q=>!q.wave && q.n.string>n.string && q.n.tick+q.n.ticks===n.tick+n.ticks).length
    const target=release>=per ? Math.min(right+reserve-4,Math.max(right-4,p.x+p.width)) : left+(release+60)*step-12
    // A short bend may need tighter arrow spacing to land the release in
    // front of the next fret. Preserve the spacing of multi-stage labels.
    const compact=p.segments?.length>3 ? .82 : .57
    p.end=Math.min(right+reserve-4,Math.max(p.x+p.width*compact,target-10*stacked))
    const row=rows.find(r=>r.end+1<p.x) || {depth:0}
    if(!row.depth) rows.push(row)
    row.depth=Math.max(row.depth,Math.max(1,p.levels.length)*19)
    row.end=p.end+(p.wave?0:4)
    p.row=row
  }
  let y=39
  for(const row of rows){row.top=y;y+=row.depth+4}
  return {plans,right,extra:Math.max(0,y-62)}
}
export const voiceColors = {female:'#f393ac',male:'#64d7c7',harmony:'#c3a7ff'}
const hollow = (x,y,r,stroke) => `<circle cx="${x}" cy="${y}" r="${r}" fill="#1b1c1e" stroke="${accent}" stroke-width="${stroke}"/>`
const duration = n => `${n.ticks/480} ${n.ticks===480?'beat':'beats'}`
const darkKey = midi => [1,3,6,8,10].includes(midi%12)
const tone = midi => pitch(midi)+octave(midi)
// Low to high in the pad bank, bottom to top on the sequencer.
const kit = [
  [36,'Kick','Kick','M28 18a12 12 0 1 1-24 0 12 12 0 1 1 24 0M25 18a9 9 0 1 1-18 0 9 9 0 1 1 18 0M16 30V20M14 18a2 2 0 1 1 4 0 2 2 0 1 1-4 0M7 26l-3 4M25 26l3 4'],
  [38,'Snare','Snare','M3 14q13 6 26 0v10q-13 6-26 0zM3 14q13-6 26 0M7 16v9M25 16v9M16 17v10M2 2l14 9M30 2l-13 9'],
  [45,'Low tom','Low','M3 8q13 6 26 0v15q-13 6-26 0zM3 8q13-6 26 0M8 10v14M24 10v14M5 24v6M27 24v6'],
  [47,'Mid tom','Mid','M4 10q12 6 24 0v12q-12 6-24 0zM4 10q12-6 24 0M9 12v11M23 12v11M16 25v5'],
  [50,'High tom','High','M6 10q10 6 20 0v10q-10 6-20 0zM6 10q10-6 20 0M10 12v10M22 12v10M16 23v7'],
  [42,'Closed hat','Closed','M16 4v6M2 15q14-8 28 0zM2 18q14 5 28 0zM16 21v8M10 30l6-5 6 5'],
  [46,'Open hat','Open','M16 2v5M2 11q14-8 28 0zM2 19q14 7 28 0zM16 11v18M10 30l6-5 6 5'],
  [49,'Crash','Crash','M3 17l25-9q-15-1-25 9zM15 10l-1-3M16 13v16M10 30l6-5 6 5M3 7l4 2M8 2l2 3M25 15l4 2M23 19l2 3']
]
const drum = midi => kit.find(row=>row[0]===midi)
function upper(items, x, field) {
  let a = 0, b = items.length
  while (a < b) {
    const j = (a+b) >> 1
    if (items[j][field] <= x) a = j+1
    else b = j
  }
  return a
}

// Follow engraved note columns in either direction. Visual spacing varies
// with accidentals, clefs, rhythms and the amount of ink in each bar.
function pagePosition(anchors,value,from,to){
  const i=upper(anchors,value,from)
  if(!i)return anchors[0][to]
  if(i===anchors.length)return anchors.at(-1)[to]
  const a=anchors[i-1], b=anchors[i]
  return a[to]+(value-a[from])*(b[to]-a[to])/(b[from]-a[from])
}

export class Score {
  constructor(song, numbered=false, key=0) {
    this.numbered=numbered && song.kind!=='drums'
    this.key=key
    this.song = song
    this.isVocal = song.kind==='vocal'
    this.staffPages=song.kind==='keys' && song.pianoPages?.length?song.pianoPages:null
    this.reading=null
    this.isPiano = song.kind==='keys' || this.isVocal
    this.voices = this.isVocal ? (song.tracks||[song]).filter(t=>t.kind==='vocal') : []
    this.isDrums = song.kind==='drums'
    this.kit = this.isDrums ? kit.filter(([m])=>![45,47,50].includes(m)||song.notes.some(n=>n.midi===m)) : []
    if(this.isDrums){
      for(const n of song.notes)if(!this.kit.some(k=>k[0]===n.midi)){
        const title=drumNames[n.midi-35]||String(n.midi)
        this.kit.push([n.midi,title,title.slice(0,7),kit[1][3]])
      }
    }
    this.strings = song.tuning.length
    this.notes = song.notes.map((n,i) => ({...n, i}))
    this.speed = song.bpm * 8
    this.barTicks = song.meter * 480
    this.bars = Math.max(song.bars || 1,Math.ceil(this.notes.reduce((v,n) => Math.max(v,n.tick+n.ticks),0)/this.barTicks))
    if(this.isDrums || (song.kind==='keys' && !this.staffPages && song.editorVersion)){
      this.staffPages=Array.from({length:Math.ceil(this.bars/2)},(_,i)=>({
        first:2*i+1,last:Math.min(2*i+2,this.bars),dynamic:true
      }))
    }
    this.delta = 0
    this.frets = true
    this.position = 0
    this.invalidate()
  }
  invalidate(){
    this.lastLive = null
    this.lastBar = null
    this.page = null
    this.numberPages=null
    this.waveWidth = 0
    this.maxLength = this.notes.reduce((v,n) => Math.max(v,n.end-n.time),.13)
    this.maxTicks = this.notes.reduce((v,n) => Math.max(v,n.ticks),120)
    this.byTime = [...this.notes].sort((a,b)=>a.time-b.time)
    this.byTick = [...this.notes].sort((a,b) => a.tick-b.tick)
    this.hasBends=this.strings>0 && this.notes.some(n=>!n.remove && (n.bend?.length || vibrates(n)))
    $('staff').classList.toggle('hasBends',this.hasBends && !this.numbered)
    this.readingStaff=Boolean(!this.numbered && this.staffPages && (this.reading??(this.isDrums || $('staff').clientWidth>=680)))
    $('staff').classList.toggle('grandStaff',this.readingStaff)
    $('staff').classList.toggle('numbered',this.numbered)
    $('pianoView').hidden=false
    $('showNumbers').hidden=this.isDrums
    $('showSheet').textContent=this.isDrums?'鼓谱':'Sheet'
    $('showSheet').title=this.isDrums?'Drum score · Hands up, feet down · Circled × for open hi-hat':'Read the piano grand staff'
    $('showRoll').textContent=this.isDrums?'Grid':'Roll'
    $('showRoll').title=this.isDrums?'View the drum grid':'View the piano roll'
    $('showTab').hidden=!this.strings
    $('showTab').setAttribute('aria-pressed',!this.numbered && !!this.strings)
    $('showSheet').hidden=!this.staffPages
    $('showRoll').hidden=!this.isPiano && !this.isDrums
    $('showNumbers').setAttribute('aria-pressed',this.numbered)
    $('jianpuTools').hidden=!this.numbered
    $('edit').hidden=this.numbered || !this.strings || !!this.song.midiSource
    $('singleTitle').textContent=this.numbered?'简谱':'Tablature'
    if(this.numbered && !this.measures)this.measures=measures(this.song,this.key)
    $('staff').setAttribute('aria-label',(this.song.name||'Guitar')+
      (this.numbered?' · 简谱 · Numbered score':' score')+'. Select a note to seek.')
    $('showSheet').setAttribute('aria-pressed',this.readingStaff)
    $('showRoll').setAttribute('aria-pressed',!this.numbered && !this.readingStaff)
    $('scoreZoom').hidden=this.readingStaff
  }
  convert(value, input, output, rate) {
    const points = this.song.anchors
    const i = upper(points, value, input)
    const p = points[Math.max(i-1,0)], q = points[i]
    const slope = i>0 && q ? (q[output]-p[output])/(q[input]-p[input]) : rate
    return p[output]+(value-p[input])*slope
  }
  at(time) { return clamp(this.convert(time,0,1,this.speed),0,this.bars*this.barTicks-1) }
  seconds(tick) { return clamp(this.convert(tick,1,0,1/this.speed),0,this.song.duration) }
  live(time) {
    const start = upper(this.byTime,time-this.maxLength,'time'), end = upper(this.byTime,time,'time')
    const strings = new Map()
    for(let i=start; i<end; i++) {
      const n = this.byTime[i]
      if(!n.remove && time<(this.isDrums?Math.max(n.end,n.time+.13):n.end)) strings.set(n.string ?? n.midi,n)
    }
    return [...strings.values()].sort((a,b)=>a.midi-b.midi)
  }
  draw(time){
    if(!$('staff').clientWidth || !$('neck').clientWidth) return
    const tick = this.at(time)
    const bar = Math.floor(tick / this.barTicks)
    const live = this.live(time)
    const voices=this.voices.map(v=>({id:v.id,name:v.name,now:v.notes.filter(n=>n.time<=time && n.end>time)}))
    const state = live.map(n => n.i).join('-')+voices.map(v=>'|'+v.now.map(n=>n.midi).join(',')).join('')
    const width = $('staff').clientWidth
    const defaultBars = Math.max(1,Math.round((width-48) / (this.song.meter*82)))
    const limit = Math.max(defaultBars,Math.floor((width-48) / (this.song.meter*64)))
    const maxBars = clamp(defaultBars + this.delta,1,limit)
    if(!this.readingStaff)this.delta = maxBars-defaultBars
    if(this.page === null && !this.readingStaff) {
      $('zoom').textContent=Math.round(100*defaultBars/maxBars)+'%'
      $('out').disabled=maxBars>=limit
      $('in').disabled=maxBars<=1
    }
    if(this.numbered && !this.numberPages){
      this.numberPages=[]
      const available=width*1.13-(this.measures[0].lower.length?28:4)
      let used=0,group
      for(const bar of this.measures){
        if(!group || group.count>=maxBars || used+bar.width>available){
          group={first:bar.index,count:0}
          used=0
        }
        group.count++
        used+=bar.width
        this.numberPages.push(group)
      }
    }
    const page = this.numbered?this.numberPages[bar].first:this.readingStaff?Math.max(0,upper(this.staffPages,bar+1,'first')-1):Math.floor(bar/maxBars)
    const barChanged=bar!==this.lastBar
    if (barChanged) {
      $('bar').innerHTML = `<b>Bar ${bar+1}</b><span> of ${this.bars}</span>`
      this.lastBar = bar
    }
    if(this.page !== page) {
      this.page = page
      if(this.numbered)this.numberSheet(width,this.numberPages[bar].count)
      else if(this.readingStaff)this.staffSheet(width,this.staffPages[page])
      else this.sheet(width,maxBars)
      this.lastLive = null
    }
    if(this.numbered)this.highlightNumbers(bar,tick)
    if(this.readingStaff && barChanged)this.highlightMeasure(this.staffPages[page],bar+1)
    if(this.lastLive !== state) {
      this.lastLive = state
      this.board(live,voices)
      if(this.readingStaff)for(const glyph of $('staff').querySelectorAll('.edGlyph')){
        glyph.classList.toggle('picked',live.some(n=>n.i===+glyph.dataset.id))
      }
      for (const note of $('staff').querySelectorAll('.note')) {
        const active = live.some(n => n.i === Number(note.dataset.id))
        const fill = note.querySelector('rect')
        fill.setAttribute('fill',active ? accent : fill.dataset.rest || '#1b1c1e')
        note.querySelector('text')?.setAttribute('fill',active ? '#241409' : this.isPiano ? '#15252b' : '#f6f5f3')
      }
    }
    const x = Math.min(this.x(tick),this.numbered?this.numberWidth-2:this.readingStaff?this.paperWidth-2:width-9)
    if((this.readingStaff||this.numbered) && this.paperWidth>width){
      const staff=$('staff')
      const cursor=this.numbered?x*this.numberScale:x
      if(cursor<staff.scrollLeft || cursor>staff.scrollLeft+width-3)staff.scrollLeft=Math.max(0,cursor-width*.25)
    }
    $('cursor').setAttribute('transform',`translate(${x} 0)`)
    this.wave(time)
  }
  numberSheet(viewport,count){
    const staff=$('staff'), expanded=$('notation').classList.contains('expanded')
    const bars=this.measures.slice(this.page,this.page+count)
    const row=system(bars,viewport)
    const scale=expanded?1.35:Math.max(.76,viewport/row.width)
    this.numberScale=scale
    this.paperWidth=row.width*scale
    this.numberWidth=row.width
    staff.scrollLeft=0
    const h=row.height
    staff.style.setProperty('--paper-width',this.paperWidth+'px')
    staff.style.setProperty('--paper-height',(h*scale)+'px')
    this.x=tick=>pagePosition(row.anchors,tick,0,1)
    this.atX=x=>pagePosition(row.anchors,(x+staff.scrollLeft)/scale,1,0)
    const midis=row.items.filter(n=>n.midi).map(n=>n.midi)
    this.rollLow=midis.length?Math.min(...midis):48
    this.rollHigh=midis.length?Math.max(...midis):72
    let g=row.ranges.map(b=>`<g class="jpBar" data-bar="${b.bar}">`+
      rect(b.left,0,b.right-b.left,h,8,'transparent')+'</g>').join('')
    const inks={note:'#ece9e3',rest:'#888e95',chord:'#88dfce',muted:'#a8abb2',guide:'#414344',rule:'#66686b'}
    for(const n of row.items){
      const color=inks[n.ink]
      if(n.type==='line')g+=line(n.x,n.y,n.end,n.bottom,color,n.weight)
      else if(n.type==='label')g+=text(n.x,n.y,n.value,color,n.size,650,n.align)
      else {
        const seek=n.id===undefined?'':` data-id="${n.id}"`
        const name=n.id===undefined?'Rest':(n.dash?'Hold ':n.tie?'Continue ':'')+tone(n.midi)
        g+=`<g class="jpSymbol" data-from="${n.tick}" data-until="${n.until}"${seek} color="${color}"><title>${name}</title>`
        g+=rect(n.x-9,n.y-12,18,24,5,'transparent')
        paintDigit(n,{
          line:(x,y,r,b,w)=>{g+=line(x,y,r,b,'currentColor',w)},
          dot:(x,y,r)=>{g+=dot(x,y,r,'currentColor')},
          text:(x,y,label,size)=>{g+=text(x,y,label,'currentColor',size,690)},
          curve:(x,y,x1,y1,x2,y2,r,b,w)=>{g+=`<path d="M${x} ${y}C${x1} ${y1} ${x2} ${y2} ${r} ${b}" fill="none" stroke="currentColor" stroke-width="${w}"/>`}
        })
        g+='</g>'
      }
    }
    g+='<g id="cursor" pointer-events="none">'+line(0,29,0,h-4,'#ff88518a',1.4)+
      '<path d="M-4 24h8l-4 6Z" fill="'+accent+'"/></g>'
    staff.innerHTML=svg(row.width,h,g)
    this.symbols=[...staff.querySelectorAll('.jpSymbol')]
    this.jpTick=null
  }
  highlightNumbers(bar,tick){
    const cell=Math.floor(tick/40)
    if(this.jpTick===cell)return
    this.jpTick=cell
    for(const el of this.symbols){
      el.classList.toggle('now',+el.dataset.from<=tick && tick<+el.dataset.until)
    }
    for(const el of $('staff').querySelectorAll('.jpBar'))el.classList.toggle('now',+el.dataset.bar===bar)
  }
  wave(time) {
    const canvas = $('waveform'), w = canvas.clientWidth, h = canvas.clientHeight
    if(!w || !h) return
    const ctx=canvas.getContext('2d')
    if (this.waveWidth !== w) {
      const ratio = Math.min(3,window.devicePixelRatio || 1)
      this.waveWidth = w
      canvas.width = w*ratio
      canvas.height = h*ratio
      ctx.scale(ratio,ratio)
      const levels = this.song.waveform
      const bars = Math.floor(w/3.5)
      this.waveBars = Array.from({length:bars},(_,i)=>{
        const a = Math.floor(i*levels.length/bars)
        return Math.max(...levels.slice(a,Math.max(a+1,Math.ceil((i+1)*levels.length/bars))))
      })
    }
    const pos = time/this.song.duration*w
    ctx.clearRect(0,0,w,h)
    this.waveBars.forEach((v,i) => {
      const x=i*w/this.waveBars.length, ht = Math.max(2,v*.35)
      ctx.fillStyle = x < pos ? accent : '#66696e'
      ctx.beginPath()
      ctx.roundRect(x,(h-ht)/2,2.1,ht,1)
      ctx.fill()
    })
    ctx.fillStyle=accent
    ctx.fillRect(pos-1,3,2,h-6)
    ctx.beginPath()
    ctx.arc(clamp(pos,3, w-3),4,3.2,0,2*Math.PI)
    ctx.fill()
  }
  board(live,voices){
    const w = $('neck').clientWidth, h = $('neck').clientHeight
    const action=this.hasBends && (live.find(n=>n.bend?.length) || live.find(vibrates))
    $('bendLive').hidden=!action
    $('bendLive').innerHTML=action?techniqueGlyph(action)+'<span>'+bendLabel(action)+'</span>':''
    $('bendLive').title=action?.bend?.length?'Browse bends':'Browse techniques'
    $('pitches').innerHTML = live.length ? live.map(n=>`<span class="pitch">${this.isDrums ? drum(n.midi)?.[2] || n.midi : pitch(n.midi)+'<sub>'+octave(n.midi)+'</sub>'}</span>`).join('') : '—'
    if(this.isVocal){
      const active=voices.flatMap(v=>v.now.map(n=>({...n,color:voiceColors[v.id]})))
      $('pitches').innerHTML=voices.map(v=>`<span class="voice" style="--part:${voiceColors[v.id]}" data-current="${this.song.id===v.id}">${escape(v.name)} <b>${v.now.map(n=>tone(n.midi)).join(' ')||'–'}</b></span>`).join('')
      $('neck').innerHTML=svg(w,h,this.keyboard(w,h,active.map(n=>n.midi),active))
      $('neck').setAttribute('aria-label',voices.map(v=>v.name+' '+(v.now.map(n=>tone(n.midi)).join(', ')||'rest')).join('. '))
      return
    }
    if(this.isPiano || this.isDrums){
      const playing = live.map(n=>n.midi)
      $('neck').innerHTML = svg(w,h,this.isPiano ? this.keyboard(w,h,playing) : this.pads(w,h,playing))
      $('neck').setAttribute('aria-label',playing.map(m=>this.isPiano ? tone(m) : drum(m)?.[1]).join(', ') || 'Rest')
      return
    }
    const pressed = live.filter(n => n.fret).map(n => n.fret)
    const count = w<395 ? 8 : 12
    const high = Math.max(0,...pressed)
    const low = Math.min(24,...pressed)
    if (high>this.position+count || low<=this.position) {
      this.position = Math.max(0,Math.min(low-1,4*Math.ceil((high-count)/4)))
    }
    const start = this.position
    const total = Math.max(count, high-start)
    const left=w<395?46:54, right=w-(w<395?42:51), top=12, gap=(h-54)/(this.strings-1)
    const beatsX=(right+w)/2+2
    const y = s => top+(s-1)*gap
    const x = f => left+(right-left)*(1-Math.pow(.976,f))/(1-Math.pow(.976,total))
    const center = i => (x(i)+x(i-1))/2
    const bottom = y(this.strings)
    let g = `<defs>
      <linearGradient id="wood" x2="0" y2="1"><stop stop-color="#382d28"/><stop offset=".5" stop-color="#30251f"/><stop offset="1" stop-color="#392d27"/></linearGradient>

      <pattern id="grain" patternUnits="userSpaceOnUse" width="97" height="19"><path d="M0 1 Q35 0 97 1M0 4H97 M0 7Q50 8 97 7M0 12H97M0 16Q21 14 97 16" fill="none" stroke="#bd9064" stroke-opacity=".08" stroke-width=".8"/></pattern>
      </defs>
      <rect x="${left}" width="${right-left}" height="${bottom+12}" rx="3" fill="url(#wood)"/>
      <rect x="${left}" width="${right-left}" height="${bottom+12}" rx="3" fill="url(#grain)"/>`
    // Keep the highlighted pitch range separate from the scrolling neck window.
    if(pressed.length) {
      const a=x(low-start-1), b=x(high-start)
      g+=rect(a,0,b-a,bottom+12,2,'#ff985322')
    }
    const section=pressed.length ? (low===high ? 'Fret '+low : low+'–'+high) : live.length?'Open':'Rest'
    g+=text(0,h-9,section,live.length?accent:'#a9aaae',w<395?11:12,650,'start')
    g+=text(beatsX,h-9,'Beats','#b6b8bb',w<395?11:12,610)
    for(let i=0;i<=total;i++){
      const fret=i+start
      const active=pressed.includes(fret)
      if (!i && !start) g+=line(x(i),0,x(i),bottom+12,'#d5c9b6',5)
      else g+=line(x(i),0,x(i),bottom+12,'#7e746a',2)+line(x(i)-.5,0,x(i)-.5,bottom+12,'#aca399',.5)
      if (!i) continue
      if([3,5,7,9,0].includes(fret%12)){
        const mid=(this.strings+1)/2
        for (const j of (fret%12?[mid]:[mid-1,mid+1])) g+=dot(center(i),y(j),Math.min(gap*.23,4.6),'#99836a')
      }
      g+=text(center(i),h-9,fret,active?accent:'#a9aaae',w<400?11:13,active?700:520)
    }
    for(let i=1;i<=this.strings;i++){
      const size=this.strings===4 ? 1+.45*i : .7+.27*i
      g+=line(left,y(i)+1,right,y(i)+1,'#1a1614',size+.7)
      g+=line(left,y(i),right,y(i),i<4?'#beb8ae':'#bfa789',size)
      if(i>=4)g+=line(left,y(i)-.45,right,y(i)-.45,'#e1cfb0',.5)
      g+=text(8,y(i),pitch(this.song.tuning[i-1]),'#c7c8cb',13,600)
    }
    const radius=Math.min(14, gap*.53, (right-left)/total*.44)
    for(const n of live){
      const x0=n.fret?center(n.fret-start):left-(w<395?16:21)
      const y0=y(n.string)
      const inferred=n.assignment==='inferred'
      const label=this.frets?n.fret:pitch(n.midi)
      g+=dot(x0,y0,radius+2,'#ff885137')
      g+=inferred?hollow(x0,y0,radius-1,2):dot(x0,y0,radius,accent)
      g+=text(x0,y0,label,inferred?accent:'#251508',Math.min(14,radius*(inferred?1:1.17)),780)
      if(n.bend?.length){
        const x=x0+radius+5
        g+=`<circle cx="${x0}" cy="${y0}" r="${radius+2}" stroke="${bendColor}" stroke-width="2" fill="none"/>`
        g+='<g color="'+bendColor+'">'+arrow(x,y0+4,x+(n.bend[0][1]?0:8),y0-10)+'</g>'
      } else if(vibrates(n)) {
        g+='<g color="'+bendColor+'">'+waveMark(x0+radius+4,y0,15)+'</g>'
      }
      const badgeHeight=Math.min(23,gap-1.5), badgeWidth=w<395?36:42
      g+=rect(beatsX-badgeWidth/2,y0-badgeHeight/2,badgeWidth,badgeHeight,4,'#233837')
      g+=text(beatsX,y0,n.ticks/480,'#91e6d4',Math.min(13,badgeHeight*.88),680)
    }
    $('neck').innerHTML=svg(w,h,g)
    $('neck').setAttribute('aria-label',live.map(n=>
      `String ${n.string}, fret ${n.fret}, ${duration(n)}`+(n.bend?.length?', '+bendLabel(n):'')+(n.assignment==='inferred'?', inferred player':'')
    ).join('. ') || 'Rest')
  }
  keyboard(w,h,playing,active=[]) {
    // Keep the same octave window for the page, including sustained notes.
    const lo=Math.min(this.rollLow,...playing,this.isVocal?45:Infinity), hi=Math.max(this.rollHigh,...playing,this.isVocal?75:0)
    const octaves=Math.max(clamp(Math.round(w/155),3,5),Math.ceil(hi/12)-Math.floor(lo/12))
    const first=12*clamp(Math.round((lo+hi)/24-octaves/2),Math.ceil(hi/12)-octaves,Math.floor(lo/12))
    const keys=octaves*7+1, unit=(w-4)/keys, depth=h-31
    let body=`<defs>
      <linearGradient id="ivory" x2="0" y2="1"><stop stop-color="#a6a5a4"/><stop offset=".16" stop-color="#e8e6e2"/><stop offset="1" stop-color="#faf8f4"/></linearGradient>
      <linearGradient id="ebony" x2="0" y2="1"><stop stop-color="#101012"/><stop offset=".92" stop-color="#343538"/><stop offset="1" stop-color="#575859"/></linearGradient>
      <linearGradient id="struck" x2="0" y2="1"><stop stop-color="#ca5225"/><stop offset="1" stop-color="#ff9a60"/></linearGradient>
    </defs>`
    body+=rect(0,0,w,depth+8,5,'#0e0f11')+rect(3,1,w-6,4,1,'#86503c')
    let black='', i=0
    for(let m=first;m<=first+12*octaves;m++) {
      const down=playing.includes(m), sharp=darkKey(m)
      const width=sharp ? unit*.67 : unit-1.25
      const left=2+i*unit-(sharp?width/2:0), cx=left+width/2, length=sharp?depth*.62:depth
      const front=length+(down?4:2), r=Math.min(width*.16,3.6)
      let key=rect(left,3,width,length+3,r,sharp?'#0a0a0c':down?'#99461c':'#9c9995')
      const colors=active.filter(n=>n.midi===m).map(n=>n.color)
      key+=rect(left,3,width,front-3,r,down?colors[0]||'url(#struck)':sharp?'url(#ebony)':'url(#ivory)')
      if(colors.length>1) colors.forEach((c,j)=>{key+=rect(left+j*width/colors.length,3,width/colors.length,front-4,0,c)})
      if(down){
        const label=width>=13 ? pitch(m) : ''
        key+=label ? text(cx,front-11,label,'#311907',Math.min(12,width*.56),780) : dot(cx,front-8,2.4,'#381a08')
      }
      if(sharp) black+=key
      else {
        body+=key
        if(m%12===0) body+=text(clamp(cx,9,w-9),h-8,tone(m),down?accent:'#a9aaae',11,600)
        i++
      }
    }
    return body+black
  }
  pads(w,h,playing) {
    const kit=this.kit, rows=kit.length>5 ? 2 : 1, cols=Math.ceil(kit.length/rows)
    const gap=w<420?6:10, width=(w-gap*(cols-1))/cols
    const height=Math.min((h-gap*(rows-1)-4)/rows,width*1.62), radius=Math.min(11,width*.13)
    let g=`<defs>
      <linearGradient id="pad" x2="0" y2="1"><stop stop-color="#35363b"/><stop offset="1" stop-color="#232427"/></linearGradient>
      <linearGradient id="strike" x2="0" y2="1"><stop stop-color="#ffac76"/><stop offset="1" stop-color="#fc7d46"/></linearGradient>
    </defs>`
    kit.forEach(([m,name,short,path],i)=>{
      const top=(h-height*rows-gap*(rows-1))/2+Math.floor(i/cols)*(height+gap)
      const down=playing.includes(m), x=(i%cols)*(width+gap), cx=x+width/2, y=top+(down?3:0)
      const size=Math.min(width*.61,height*.38,62)
      g+=rect(x,top+4,width,height,radius,'#0e0e10')
      g+=rect(x,y,width,height,radius,down?'#ffbb8f':'#4d4e53')
      g+=rect(x+1,y+1,width-2,height-2,radius-1,down?'url(#strike)':'url(#pad)')
      g+=rect(cx-width*.14,y+height*.1,width*.28,3,1.5,down?'#713619':'#62636a')
      g+=`<path transform="translate(${cx-size/2} ${y+height*.46-size/2}) scale(${size/32})" d="${path}" fill="none" stroke="${down?'#3e1e0c':'#ccccd0'}" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.55"/>`
      g+=text(cx,y+height*.8,width>=84?name:short,down?'#301606':'#eeeeef',clamp(width*.16,10,13),670)
    })
    return g
  }
  staffSheet(viewport,page){
    const staff=$('staff'), expanded=$('notation').classList.contains('expanded')
    const width=this.paperWidth=Math.max(760,Math.round(viewport*(expanded?1.6:1)))
    if(page.dynamic){
      const part={...this.song,notes:this.notes.map(n=>({...n,id:n.i}))}
      const start=(page.first-1)*this.barTicks, count=page.last-page.first+1
      const view=editPage({part,bar:this.barTicks,bars:this.bars,meter:this.song.meter},this.song,start,count,width,'Sheet',this.key)
      this.paperWidth=view.size
      page.bars=Array.from({length:count+1},(_,i)=>view.x(start+i*this.barTicks)/view.size)
      this.x=view.x
      this.atX=x=>view.tick(x+staff.scrollLeft)
      this.rollLow=42
      this.rollHigh=79
      staff.style.setProperty('--paper-width',view.size+'px')
      const h=view.paperHeight+36
      staff.style.setProperty('--paper-height',h+'px')
      const content=view.paper.slice(view.paper.indexOf('>')+1,-6).replaceAll('data-n=','data-id=')
      staff.innerHTML=svg(view.size,h,'<rect id="activeMeasure" height="'+(h-1)+'" rx="6" fill="#ff885111"/>'+
        view.ruler.slice(view.ruler.indexOf('>')+1,-6)+'<g transform="translate(0 36)">'+content+'</g>'+
        '<g id="cursor" pointer-events="none">'+line(0,25,0,h,accent,1.5)+'</g>')
      return
    }
    const height=Math.round(page.ratio*width)
    const h=height+35
    staff.style.setProperty('--paper-width',width+'px')
    staff.style.setProperty('--paper-height',h+'px')
    this.x=tick=>pagePosition(page.anchors,tick,0,1)*width
    this.atX=x=>pagePosition(page.anchors,(x+staff.scrollLeft)/width,1,0)
    const lo=upper(this.byTick,(page.first-1)*this.barTicks-this.maxTicks,'tick')
    const hi=upper(this.byTick,page.last*this.barTicks-1,'tick')
    const pitches=this.byTick.slice(lo,hi).map(n=>n.midi)
    this.rollLow=pitches.length?Math.min(...pitches):48
    this.rollHigh=pitches.length?Math.max(...pitches):72
    let g='<rect id="activeMeasure" y="1" height="'+(h-2)+'" rx="6" fill="#ff885111"/>'
    for(let i=0;i<page.bars.length-1;i++){
      const left=page.bars[i]*width, right=page.bars[i+1]*width, bar=page.first+i
      const label=String(bar).padStart(2,'0')
      const chords=page.chords.filter(([x])=>x>=page.bars[i] && x<page.bars[i+1])
      g+='<g class="measure" data-measure="'+bar+'"><title>Jump to bar '+bar+'</title>'+
         rect(left,1,right-left,22,5,'transparent')+text(left+4,12,label,'#b5b7bc',12,650,'start')
      let next=left+label.length*8+14
      for(const [j,[x,name]] of chords.entries()){
        const limit=(chords[j+1]?.[0]??page.bars[i+1])*width-4
        const size=clamp((limit-next)/(.65*name.length),10,14)
        const at=Math.max(next,Math.min(x*width,limit-size*.61*name.length))
        g+=text(at,12,name,'#ffad80',size,700,'start')
        next=at+size*.61*name.length+6
      }
      g+='</g>'
    }
    g+=`<image href="/piano/${encodeURIComponent(page.file)}" x="0" y="28" width="${width}" height="${height}" preserveAspectRatio="none"/>
        <g id="cursor" pointer-events="none">
          <rect x="-9" y="28" width="18" height="${height}" rx="5" fill="#ff88512e"/>
          <path d="M-5 23h10l-5 7Z" fill="${accent}"/>${line(0,28,0,h-6,accent,1.6)}
        </g>`
    staff.innerHTML=svg(width,h,g)
  }
  highlightMeasure(page,bar){
    const i=bar-page.first, left=page.bars[i]*this.paperWidth, right=page.bars[i+1]*this.paperWidth
    const staff=$('staff'), highlight=$('activeMeasure')
    highlight.setAttribute('x',left)
    highlight.setAttribute('width',right-left)
    if(left<staff.scrollLeft || right>staff.scrollLeft+staff.clientWidth)
      staff.scrollLeft=Math.max(0,Math.min(left-10,(left+right-staff.clientWidth)/2))
  }
  sheet(w, count){
    const grid=this.isPiano || this.isDrums
    const left=this.isDrums?54:w<500?31:48
    const per=this.barTicks*count, start=this.page*per
    const lo=upper(this.byTick,start-(this.isDrums ? 1 : this.maxTicks),'tick')
    const hi=upper(this.byTick,start+per-1,'tick')
    const visible=this.byTick.slice(lo,hi).filter(n=>!n.remove && n.tick+n.ticks>start)
    const {plans,right,extra}=gestureRows(this.hasBends?visible:[],start,per,left,w-9)
    $('staff').style.setProperty('--bend-space',extra+'px')
    const h=$('staff').clientHeight
    const top=grid?33:this.hasBends?62+extra:39, bottom=h-(grid?7:35)
    const step = (right-left)/per
    const shift=this.isPiano?0:60
    this.x = tick => left + (tick-start+shift)*step
    this.atX = x => clamp((x-left)/step+start-shift,start,Math.min(start+per-1,this.bars*this.barTicks-1))
    this.snap = x => clamp(120*Math.round(this.atX(x)/120),start,Math.min(start+per,this.bars*this.barTicks)-120)
    const gap = (bottom-top)/Math.max(1,this.strings-1)
    this.stringAt = y => clamp(Math.round((y-top)/gap)+1,1,this.strings)
    const y = s => top+(s-1)*gap
    let g='', blocks=''
    if(this.isPiano) {
      const pitches=visible.map(n=>n.midi)
      const low=pitches.length ? Math.min(...pitches) : 48
      const high=pitches.length ? Math.max(...pitches) : 72
      const padding=Math.max(2,Math.ceil(((this.isVocal?8:14)-high+low)/2))
      this.rollLow=low
      this.rollHigh=high
      const dy=(bottom-top)/(high-low+1+padding*2), row=m=>top+(high+padding-m)*dy
      for(let m=low-padding;m<=high+padding;m++){
        const cy=row(m)
        if(darkKey(m)) g+=rect(left,cy,right-left,dy,0,'#141518')
        if(m%12===0) {
          g+=line(left,cy+dy,right,cy+dy,'#4a4b4f')
          g+=text(left-9,cy+dy/2,tone(m),'#b4b6ba',11,640,'end')
        } else if(this.isVocal && !darkKey(m) && dy>=11){
          g+=text(left-9,cy+dy/2,pitch(m),'#959ba2',10,560,'end')
        }
      }
      for(const n of visible) {
        const from=Math.max(left,this.x(n.tick)), to=Math.min(right,this.x(n.tick+n.ticks))
        const length=Math.max(2,to-from-1.5), ht=Math.max(2,dy*.9)
        const color=this.isVocal?(voiceColors[this.song.id]||'#f393ac'):darkKey(n.midi)?'#96b6c6':'#cee0e5', cy=row(n.midi)+dy/2
        blocks+=`<g class="note" data-id="${n.i}"><title>${tone(n.midi)}</title><rect x="${from+.75}" y="${cy-ht/2}" width="${length}" height="${ht}" rx="${Math.min(3,ht*.28)}" data-rest="${color}" fill="${color}"/>`
        if(length>=27 && ht>=10) blocks+=text(from+4,cy,tone(n.midi),'#15252b',Math.min(ht*.84,12),700,'start')
        blocks+='</g>'
      }
    } else if(this.isDrums) {
      const kit=this.kit
      const dy=(bottom-top)/kit.length
      const row=i=>bottom-(i+.5)*dy
      kit.forEach(([,,short],i)=>{
        g+=text(left-9,row(i),short,'#b4b6ba',11,600,'end')
        g+=line(left,row(i),right,row(i),'#404145')
      })
      const width=Math.min(step*120*.79,dy*.84,22)
      for(const n of visible) {
        const i=kit.findIndex(row=>row[0]===n.midi)
        if(i<0) continue
        const cx=this.x(n.tick), cy=row(i), color=i<2?'#d4dfe5':'#a3bdc8'
        blocks+=`<g class="note" data-id="${n.i}"><title>${kit[i][1]}</title><rect x="${cx-width/2}" y="${cy-width/2}" width="${width}" height="${width}" rx="${i===0 ? width/2 : width*.24}" data-rest="${color}" fill="${color}"/>`
        if([42,46,49].includes(n.midi)) {
          const r=width*.19
          blocks+=`<path d="M${cx-r} ${cy-r}l${2*r} ${2*r}m0 ${-2*r}l${-2*r} ${2*r}" stroke="#1f2e35" stroke-width="1.5" stroke-linecap="round"/>`
        }
        blocks+='</g>'
      }
    }
    for(let j=0;j<count;j++){
      const x=left+j*this.barTicks*step
      const tick=start+j*this.barTicks
      if (tick/this.barTicks < this.bars) {
        const number=String(tick/this.barTicks+1).padStart(2,'0')
        g+=text(x,11,number,'#a0a1a6',12,580,'start')
        g+=this.chordLabels(tick,x,step,number.length,j===0)
      }
      for(let k=1;k<this.song.meter;k++) {
        const xx=x+step*k*480
        g+=line(xx,top-8,xx,bottom+7,grid?'#404145':'#323336')
        g+=line(xx,top-12,xx,top-8,'#636468')
      }
      if(grid) for(let k=1;k<this.song.meter*4;k++) {
        if(k%4===0) continue
        const xx=x+step*k*120
        g+=line(xx,top,xx,bottom,k%2?'#242528':'#303134')
      }
    }
    for (let s=1;s<=this.strings;s++){
      g+=text(9,y(s),pitch(this.song.tuning[s-1]),'#b4b6ba',13,600)
      g+=line(left,y(s),right,y(s),'#595a5d')
    }
    for(let j=0;j<=count;j++) g+=line(left+j*this.barTicks*step,top,left+j*this.barTicks*step,bottom,'#828386',1.3)
    const tip=grid?18:top-21
    g+=`<g id="cursor" pointer-events="none"><rect x="-11" y="${tip+9}" width="22" height="${bottom-tip+1}" rx="5" fill="#ff885126"/>
        <path d="M-6 ${tip}h12l-6 7Z" fill="${accent}"/>${line(0,tip+6,0,bottom+8,accent,1.6)}</g>`
    if(grid) {
      $('staff').innerHTML=svg(w,h,g+blocks)
      return
    }
    const size = Math.min(18,Math.max(12,step*120*.81),gap*.86)
    const stems=new Map()
    const teal='#79dcca'
    const icons={hammer:'H',pull:'P',slide:'S',palmMute:'PM'}
    const names={hammer:'Hammer-on',pull:'Pull-off',slide:'Slide',vibrato:'Vibrato',palmMute:'Palm mute'}
    let marks=''
    for (const n of visible) {
      const cx=this.x(n.tick), cy=y(n.string)
      const xx=Math.min(right,this.x(n.tick+n.ticks))
      const finish=Math.min(right,this.x(n.tick+n.ticks)-Math.min(9,step*55))
      if((n.ticks>=240 || n.letRing) && finish>Math.max(left,cx)){
        const color=n.letRing?teal:'#899eb2'
        g+=line(Math.max(left,cx),cy,finish,cy,color,2.1)+line(finish,cy-2.8,finish,cy+2.8,color,1.5)
      }
      if(n.tick<start) continue
      const symbol=icons[n.technique] || (n.letRing?'LR':'')
      if(symbol){
        const link=['hammer','pull','slide'].includes(n.technique)
        const mid=Math.min(right-7,link ? (cx+xx)/2 : cx+Math.min(14,step*66))
        const arcY=cy-Math.min(11,gap*.54)
        if(link && xx-cx>=22){
          marks+='<path d="M'+(cx+3)+' '+(cy-4)+' Q'+mid+' '+(arcY-6)+' '+(xx-3)+' '+(cy-4)+'" stroke="'+teal+'" stroke-width="1.4" fill="none"/>'
        }
        const width=symbol.length>1?16:11
        marks+=rect(mid-width/2,arcY-5.8,width,11.6,3,'#193939')+text(mid,arcY,symbol,teal,10,750)
      }
      const dim=n.fret>=10 ? size*1.36 : size*1.05
      const inferred=n.assignment==='inferred'
      const label=['String '+n.string,'Fret '+n.fret,duration(n),n.bend?.length?bendLabel(n):names[n.technique],n.letRing?'Let ring':'',inferred?'Inferred player':''].filter(Boolean).join(' · ')
      const marker=(inferred ? hollow(cx-dim/2+1,cy-size*.48,2.45,1.35) : '')+
        (n.bend?.length?line(cx-dim/2,cy+size*.58,cx+dim/2,cy+size*.58,bendColor,2):'')
      blocks+='<g class="note" data-id="'+n.i+'"><title>'+escape(label)+'</title>'+rect(cx-dim/2,cy-size*.56,dim,size*1.12,4,'#1b1c1e')+text(cx,cy,n.fret,'#f6f5f3',size,680)+marker+'</g>'
      stems.set(n.tick,Math.min(stems.get(n.tick)||Infinity,n.ticks))
    }
    for(const plan of plans){
      const {n,x,end,row}=plan
      g+='<g class="bendMark" data-id="'+n.i+'"><title>'+bendLabel(n)+'</title>'+
        drawGesture(plan,x,end,row.top,y(n.string)-3)+'</g>'
    }
    g+=blocks+'<g pointer-events="none">'+marks+'</g>'
    // Short beams make the sixteenth-note grid legible on fast passages.
    const keys=[...stems.keys()]
    keys.forEach((tick,i)=>{
      const next=keys[i+1], prev=keys[i-1], x=this.x(tick)
      const end=Math.min(stems.get(tick), (next??Infinity)-tick)
      if(end>=1920) return
      g+=line(x,bottom+16,x,bottom+30,'#96979b',1.3)
      for(let j=0;j<2;j++){
        const length = j?120:360, yy=bottom+29-j*4
        if(end>length) continue
        const linked=t=>Math.floor(t/480)===Math.floor(tick/480)
        if (linked(next) && next-tick<=length && Math.min(stems.get(next), (keys[i+2]??Infinity)-next)<=length)
          g+=line(x,yy,this.x(next),yy,'#96979b',2.4)
        else if(!linked(prev)||tick-prev>length)
          g+=`<path d="M${x} ${yy}q8 -3 6 -9q1 3 -6 6Z" fill="#a8a9ad"/>`
      }
    })
    $('staff').innerHTML=svg(w,h,g)
  }
  chordLabels(tick,x,step,digits,pageStart) {
    const chords=this.song.chords
    if(!chords?.length) return ''
    const first=upper(chords,tick-1,'tick'), last=upper(chords,tick+this.barTicks-1,'tick')
    const held=pageStart && first>0 && chords[first-1].end>this.seconds(tick)+.05
    const from=held && chords[first]?.tick!==tick ? first-1 : first
    let result='', next=x+digits*8+10
    const right=x+this.barTicks*step-9
    for(let i=from;i<last;i++) {
      const chord=chords[i], label=chord.name
      const width=label.length*8+5, anchor=x+(chord.tick-tick)*step
      const start=Math.max(next,Math.min(anchor,right-width))
      // A carried chord should never hide the actual change that follows.
      if(start+width>right || (i<first && i+1<last && start+width>x+(chords[i+1].tick-tick)*step)) continue
      result+=text(start,11,label,i<first?'#dca585':'#ffab79',13,670,'start')
      next=start+width+8
    }
    return result
  }
}
