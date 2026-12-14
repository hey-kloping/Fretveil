// One streaming pass for the stereo mix and isolated, dry instrument stems.
import fs from 'node:fs'
import path from 'node:path'
import * as core from 'spessasynth_core'
import {Ensemble} from '../static/instruments.mjs'

const [bankPath,folder]=process.argv.slice(2)
const song=JSON.parse(fs.readFileSync(0,'utf8'))
const rate=44100, frames=Math.ceil(song.duration*rate)
core.SpessaLog.setLogLevel(false,false,false)
const bank=core.SoundBankLoader.fromArrayBuffer(fs.readFileSync(bankPath).buffer)
const engine=await Ensemble.create(core,bank,rate,song)

function wav(name){
  const out=fs.openSync(path.join(folder,name+'.wav'),'w')
  const h=Buffer.alloc(44)
  h.write('RIFF')
  h.writeUInt32LE(36+frames*4,4)
  h.write('WAVEfmt ',8)
  h.writeUInt32LE(16,16)
  h.writeUInt16LE(1,20)
  h.writeUInt16LE(2,22)
  h.writeUInt32LE(rate,24)
  h.writeUInt32LE(rate*4,28)
  h.writeUInt16LE(4,32)
  h.writeUInt16LE(16,34)
  h.write('data',36)
  h.writeUInt32LE(frames*4,40)
  fs.writeSync(out,h)
  return out
}
const ids=song.tracks.map(p=>p.id)
if(ids.some(id=>!/^midi([1-9]|1[0-6])$/.test(id)))throw Error('Invalid MIDI part')
const files=['input',...ids].map(wav)
const pcm=Buffer.alloc(16384*4)
try{
  for(let i=0;i<frames;i+=16384){
    const size=Math.min(frames-i,16384)
    const {mix,stems}=engine.render(size,ids.length)
    for(const [j,[left,right]] of [mix,...stems].entries()){
      for(let n=0;n<size;n++){
        // A held pedal at EOF should not leave a discontinuity.
        const scale=32767*Math.min(1,(frames-1-i-n)/352)
        pcm.writeInt16LE(Math.round(left[n]*scale),n*4)
        pcm.writeInt16LE(Math.round(right[n]*scale),n*4+2)
      }
      fs.writeSync(files[j],pcm,0,size*4)
    }
  }
}finally{
  for(const file of files)fs.closeSync(file)
  engine.dispose()
}
