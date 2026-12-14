import test from 'node:test'
import assert from 'node:assert/strict'
import {degree, inferKey, measures, system, paintDigit} from '../static/jianpu.mjs'

const n=(midi,tick,ticks,hand)=>({midi,tick,ticks,hand})

test('known key signatures and relative minor share the same numbering',()=>{
  assert.equal(inferKey({fifths:1}),7)
  assert.equal(inferKey({fifths:-2}),10)
  assert.equal(degree(64,7).digit,6)
  const scale=[62,64,66,67,69,71,73].map((m,i)=>n(m,i*480,480))
  const song={tracks:[{kind:'guitar',notes:scale},{kind:'drums',notes:Array(120).fill(n(38,0,480))}]}
  assert.equal(inferKey(song),2)
  assert.equal(inferKey({notes:[],chords:[{name:'F#m7'}]}),9)
})

test('every written degree and octave reconstructs the sounding pitch',()=>{
  for(let key=0;key<12;key++)for(let midi=21;midi<=108;midi++){
    const {digit,sign,octave}=degree(midi,key)
    const original=60+key+12*octave+[0,2,4,5,7,9,11][digit-1]+({'♭':-1,'♯':1,'':0}[sign])
    assert.equal(original,midi)
  }
  assert.equal(degree(61,0).sign,'♯')
  assert.equal(degree(66,5).sign,'♭')
})

test('rests, a dotted eighth, sixteenth, held beats and ties across bars',()=>{
  const bars=measures({meter:3,notes:[n(60,480,360),n(62,840,120),n(64,960,1200)]},0)
  const cells=bars.flatMap(b=>b.groups.flatMap(g=>g.cells))
  assert.equal(cells[0].tones.length,0)
  assert.equal(cells[1].dotted,true)
  assert.equal(cells[1].lines,1)
  assert.equal(cells[2].lines,2)
  assert.ok(cells[4].tones[0].tie)
  assert.ok(cells[5].tones[0].tie)
  const held=measures({meter:4,notes:[n(60,0,1920)]},0)
  assert.deepEqual(held[0].groups.map(g=>g.cells[0].tones[0].dash),[false,true,true,true])
  assert.equal(cells.reduce((sum,c)=>sum+c.duration,0),2880)
})

test('stacked chord tones retain independent end times and skip removed edits',()=>{
  const notes=[n(60,0,480),n(64,0,120),n(67,120,360),{...n(71,0,480),remove:true}]
  const [a,b]=measures({meter:4,notes},0)[0].groups[0].cells
  assert.deepEqual(a.tones.map(t=>t.digit),[3,1])
  assert.deepEqual(b.tones.map(t=>t.digit),[5,1])
  assert.ok(b.tones[1].tie)
  assert.equal(b.tones[0].tie,false)
})

test('piano hands align at beats while reading triplets against eighths',()=>{
  const notes=[n(72,0,160,0),n(74,160,160,0),n(76,320,160,0),n(48,0,240,1),n(50,240,240,1)]
  const bars=measures({kind:'keys',meter:4,notes},0)
  assert.equal(bars[0].groups[0].tuple,3)
  assert.equal(bars[0].lower[0].tuple,0)
  const {items,anchors}=system(bars,440)
  const atStart=items.filter(i=>i.type==='digit' && i.tick===0)
  assert.equal(atStart.length,2)
  assert.equal(atStart[0].x,atStart[1].x)
  assert.ok(atStart[0].y<atStart[1].y)
  assert.deepEqual(anchors.map(a=>a[0]),[0,480,960,1440,1920])
  assert.equal(items.filter(i=>i.type==='label'&&i.value==='3').length,1)
})

test('engraving stays within bounds on a dense short display',()=>{
  const notes=[]
  for(let i=0;i<16;i++)for(const m of [28,51,60,65,83])notes.push(n(m,120*i,120))
  const row=system(measures({meter:4,notes},0),320)
  const check=(x,y)=>assert.ok(x>=0 && x<=row.width && y>=0 && y<=row.height)
  const pen={text:check,dot:check,line:check,curve:check}
  for(const item of row.items){
    check(item.x,item.y)
    if(item.type==='digit')paintDigit(item,pen)
  }
})

test('human MIDI releases stay readable without changing underlying note lengths',()=>{
  const notes=[n(60,0,210),n(67,240,210),n(72,480,60)]
  const [first,second]=measures({meter:4,notes},0)[0].groups
  assert.equal(first.tuple,0)
  assert.deepEqual(first.cells.map(c=>c.duration),[240,240])
  assert.equal(second.cells[0].lines,3)
  assert.equal(notes[0].ticks,210)
})
