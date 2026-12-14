import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import * as core from 'spessasynth_core'
import {Ensemble,soundChoices,programFor} from '../static/instruments.mjs'
import {Sequence} from '../static/sequence.mjs'

core.SpessaLog.setLogLevel(false,false,false)
const rate=44100
const song=tracks=>({bpm:120,anchors:[[0,0]],meter:4,duration:2,tracks})
const note=(midi,extra={})=>({tick:0,ticks:880,midi,...extra})
const energy=a=>a.reduce((sum,x)=>sum+x*x,0)
function amplitude(a,hz){
  let x=0,y=0
  for(let i=0;i<a.length;i++){
    const phase=2*Math.PI*hz*i/rate
    x+=a[i]*Math.sin(phase)
    y+=a[i]*Math.cos(phase)
  }
  return Math.hypot(x,y)/a.length
}

test('sound-only edits survive undo, redo and draft restore without touching notes',()=>{
  const s=song([{id:'guitar1',kind:'guitar',notes:[note(60)]}])
  const seq=new Sequence(s)
  assert.equal(programFor(seq.part),27)
  seq.sound(0)
  assert.deepEqual(seq.programs(),{guitar1:0})
  assert.deepEqual(seq.changes(),{})
  assert.equal(programFor(new Sequence(s,{programs:seq.programs()}).part),0)
  seq.undo()
  assert.deepEqual(seq.programs(),{})
  seq.undo(true)
  assert.equal(seq.part.program,0)
  assert.equal(s.tracks[0].program,undefined)
})

for(const path of ['node_modules/@coderline/alphatab/dist/soundfont/sonivox.sf2','models/GeneralUser-GS.sf2']){
  if(!fs.existsSync(path)&&path.startsWith('models/'))continue
  const bank=core.SoundBankLoader.fromArrayBuffer(fs.readFileSync(path).buffer)
  async function render(tracks,from=0,speed=1){
    const e=await Ensemble.create(core,bank,rate,song(tracks),from,speed)
    const result=e.render(40000,tracks.length)
    e.dispose()
    return result
  }
  test(path+' · choose patches and route independent stereo stems',async()=>{
    const presets=bank.presets.filter(p=>!p.bankMSB&&!p.bankLSB).map(p=>({key:p.program,name:p.name,kit:p.isGMGSDrum}))
    assert.equal(soundChoices({kind:'keys'},presets).length,128)
    assert.equal(soundChoices({kind:'drums'},presets).length,presets.filter(p=>p.kit).length)
    const parts=['keys','guitar1','guitar2','bass','male','harmony','drums'].map((id,i)=>({
      id,kind:id.startsWith('guitar')?'guitar':id,notes:[note([64,64,64,40,60,64,36][i])]
    }))
    parts.splice(2,0,{id:'empty',notes:[]})
    const {mix,stems}=await render(parts)
    assert.ok(mix.every(a=>a.every(v=>Math.abs(v)<.94)))
    assert.equal(energy(stems[2][0]),0)
    for(const [i,[l,r]] of stems.entries())if(i!==2)assert.ok(energy(l)+energy(r)>.001)
    assert.ok(energy(stems[1][0])>energy(stems[1][1]))
    assert.ok(energy(stems[3][0])<energy(stems[3][1]))
    assert.notDeepEqual(stems[0][0],stems[1][0])
  })
  test(path+' · a two-semitone bend moves A4 to B4 while E4 stays fixed',async()=>{
    const guitar={kind:'guitar',id:'guitar1',notes:[
      note(69,{string:1,bend:[[0,0],[20,2],[60,2]]}),note(64,{string:2})
    ]}
    const {stems}=await render([guitar])
    const chord=stems[0][0].slice(20500,35000)
    assert.ok(amplitude(chord,493.88)>5*amplitude(chord,440))
    assert.ok(amplitude(chord,329.63)>5*amplitude(chord,370))
  })
  test(path+' · half speed preserves pitch, velocity and pedal state on seek',async()=>{
    const key={kind:'keys',program:0,notes:[note(69,{ticks:220})]}
    const held={...key,controllers:[[0,'control_change',{control:64,value:127}],[800,'control_change',{control:64,value:0}]]}
    const {stems}=await render([key,held],.35)
    assert.equal(energy(stems[0][0]),0)
    assert.ok(energy(stems[1][0])>.01)
    const at=velocity=>({...key,notes:[note(69,{velocity,tick:240})]})
    const slow=await render([at(35),at(112)],0,.5)
    const a=slow.stems[1][0]
    assert.equal(energy(a.slice(0,22050)),0)
    assert.ok(energy(a)>energy(slow.stems[0][0])*2)
    assert.ok(amplitude(a.slice(24000),440)>4*amplitude(a.slice(24000),220))
  })
  test(path+' · the drum kit separates kicks from hi-hats',async()=>{
    const drum=midi=>({kind:'drums',notes:[note(midi)]})
    const {stems}=await render([drum(36),drum(42)])
    function brightness([a]){
      let sum=0
      for(let i=1;i<a.length;i++)sum+=(a[i]-a[i-1])**2
      return sum/energy(a)
    }
    assert.ok(brightness(stems[1])>brightness(stems[0])*3)
  })
}
