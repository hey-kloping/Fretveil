import {test} from 'node:test'
import assert from 'node:assert/strict'
import {drumBars,drumKey,drumStaff} from '../static/drum-score.mjs'

test('General MIDI keys have names, positions and heads',()=>{
  for(let m=35;m<=81;m++){
    const {name,pitch,head}=drumKey(m)
    assert.ok(name && head)
    assert.match(pitch,/^[A-G][45]$/)
  }
})

test('simultaneous hands share a stem, feet play independently with no ties',()=>{
  const notes=[36,38,42,46].map((midi,id)=>({midi,id,tick:id===3?240:0,ticks:1000}))
  const bars=drumBars(notes,4,2)
  const [hands,feet]=bars[0]
  assert.deepEqual(hands[0].notes,[1,2])
  assert.deepEqual(hands[0].beams,['begin'])
  assert.deepEqual(hands[1].beams,['end'])
  assert.equal(feet[0].ticks,480)
  assert.deepEqual(feet[0].notes,[0])
  assert.equal(bars[1][0][0].measure,true)
  const svg=drumStaff({notes,bars,x:t=>90+t/5,span:1920,start:0,signature:[4,4]})
  assert.equal(svg.match(/data-n=/g).length,4)
  assert.doesNotMatch(svg,/NaN|undefined/)
})

test('ternary hits and irregular subdivisions sum to complete measures',()=>{
  const notes=[0,160,320,480,816,870,1190,1399,1439,2880,3855].map((tick,id)=>({tick,id,midi:id%2?42:36}))
  const bars=drumBars(notes,3,3,0,[6,8])
  assert.equal(bars[0][0].filter(b=>b.triplet).length,3)
  assert.equal(bars[0][1].filter(b=>b.triplet).length,3)
  for(const bar of bars)for(const voice of bar){
    assert.equal(voice.reduce((t,b)=>t+b.ticks,0),1440)
    assert.ok(voice.every(b=>b.ticks>0))
  }
  assert.equal(bars.flat(2).flatMap(b=>b.notes).length,notes.length)
})
