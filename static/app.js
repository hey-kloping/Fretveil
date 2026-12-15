import {openEditor} from './editor.mjs'
import {keys as jpKeys, inferKey} from './jianpu.mjs'
import {Score, pitch, octave, voiceColors, bendAmount, bendLabel, bendPreview, techniqueGlyph} from './score.js'

const $ = id => document.getElementById(id)
const video=$('video'), modal=$('modal'), body=$('body')
const icon = (name,classes='') => `<svg class="ic ${classes}" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg>`
const escapeText = s => String(s).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')
const timecode = t => [Math.floor(t/60),Math.floor(t%60)].map(v=>('0'+v).slice(-2)).join(':')
const bind = (id, fn) => $(id).onclick = fn
function icons(where) {
  where.querySelectorAll('[data-icon]').forEach(el => el.outerHTML = icon(el.dataset.icon,el.className))
}
icons(document)
let projects, song, project, score, file, pending, toastTimer, loop, editing=false, history=[], uploading
function notify(message){
  clearTimeout(toastTimer)
  $('toast').textContent=message
  $('toast').hidden=false
  toastTimer=setTimeout(()=>$('toast').hidden=true,3600)
}
async function api(path, method='GET', data) {
  const res=await fetch('/api/'+path,{method,body:data?JSON.stringify(data):undefined,
    headers:data?{'Content-Type':'application/json'}:{}})
  const json=await res.json()
  if(!res.ok) throw Error(typeof json.detail==='string'?json.detail:'Check the fields and try again.')
  return json
}
function popup(title,html,locked=false) {
  video.pause()
  $('heading').textContent=title
  $('close').hidden=locked
  body.innerHTML=html
  $('exports').hidden=true
  $('export').setAttribute('aria-expanded','false')
  if(!modal.open)modal.showModal()
  modal.scrollTop=0
}
function error(message, retry=null){
  popup('Unable to finish',`<p role="alert">${escapeText(message)}</p><div class="actions"><button class="primary" id="again">${retry?'Try again':'Close'}</button></div>`)
  bind('again',retry||(()=>modal.close()))
}
bind('close',()=>modal.close())
modal.oncancel=e=>{if($('close').hidden)e.preventDefault()}
modal.onclick=e=>{
  const r=modal.getBoundingClientRect()
  if(!$('close').hidden && e.target===modal && (e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))modal.close()
}
const stem=$('stem')
let record, selected, solo=false, userMuted=false, lastChange='', lastCheck=0
const colors={...voiceColors,guitar1:'#ff8952',guitar2:'#58c5b0',guitar3:'#dca8ed',bass:'#83b5f8',drums:'#ebbc60',keys:'#d59adf',keys2:'#b1d686'}
function soloSync(force=false) {
  if(!solo || !stem.readyState) return
  if(force || Math.abs(stem.currentTime-video.currentTime)>.08)stem.currentTime=video.currentTime
  if(video.paused || video.seeking)stem.pause()
  else if(stem.paused)stem.play().catch(e=>{
    if(e.name!=='AbortError' && solo){setSolo(false);notify('Solo playback is unavailable. Playing the mix.')}
  })
}
function setSolo(value){
  solo=value && Boolean(record?.tracks)
  $('solo').setAttribute('aria-pressed',solo)
  $('sourceLabel').innerHTML=solo
    ? icon('volume-2')+escapeText(song.name)+(song.kind==='vocal'?' · Synthesized guide':' · Solo')
    : icon(record.audioOnly?'audio-waveform':'video')+(record.audioOnly?'Audio spectrum':'Source video')
  stem.pause()
  if(solo){
    const url='/api/projects/'+project+'/'+selected+'.wav'
    if(stem.getAttribute('src')!==url){
      stem.src=url
      stem.load()
    }
    stem.playbackRate=video.playbackRate
  }
  volume()
  soloSync(true)
}
stem.oncanplay=()=>soloSync()
video.onseeking=()=>stem.pause()
video.onwaiting=()=>stem.pause()
video.onplaying=()=>soloSync(true)
video.ontimeupdate=()=>{
  if(performance.now()-lastCheck>450){lastCheck=performance.now();soloSync()}
}
bind('solo',()=>setSolo(!solo))

function progression(t){
  const chords=record?.chords||[]
  let a=0,b=chords.length
  while(a<b){const mid=(a+b)>>1;if(chords[mid].time<=t)a=mid+1;else b=mid}
  const active=a>0 && chords[a-1].end>t ? a-1 : -1
  if(lastChange===a+'/'+active)return
  lastChange=a+'/'+active
  $('chartView').disabled=!chords.length
  const label=(chord,i,now=false)=>chord? `<button class="symbol ${now?'now':''}" data-index="${i}" title="Jump to ${timecode(chord.time)}">${escapeText(chord.name)}</button>`:'<span class="symbol now">—</span>'
  $('progression').innerHTML=chords.length?
      label(chords[active],active,true)+chords.slice(a,a+3).map((c,i)=>icon('chevron-right','tiny')+label(c,a+i)).join(''):
      '<span class="muted">No clear harmony</span>'
}
$('progression').onclick=e=>{
  const b=e.target.closest('[data-index]')
  if(b)seek(record.chords[Number(b.dataset.index)].time+.001)
}
bind('chartView',()=>{
  const chords=record.chords
  const t=video.currentTime
  const index=Math.max(0,chords.findLastIndex(c=>c.time<=t))
  popup('Chord progression',`<p>${chords.length} estimated changes · Select a chord to jump to it.</p>
    <div class="chartList">${chords.map((c,i)=>`<button data-change="${i}" aria-pressed="${i===index}">
    <strong>${escapeText(c.name)}</strong><small>${timecode(c.time)} · Bar ${1+Math.floor(c.tick/score.barTicks)}</small></button>`).join('')}</div>`)
  const current=body.querySelector('[aria-pressed=true]')
  current?.scrollIntoView({block:'center'})
  for(const el of body.querySelectorAll('[data-change]'))el.onclick=()=>{
    modal.close()
    seek(chords[Number(el.dataset.change)].time+.001)
  }
})
const marks = {hammer:'Hammer-on',pull:'Pull-off',slide:'Slide',vibrato:'Vibrato',palmMute:'Palm mute',bend:'Bend'}
function techniques(){
  return score.byTick.filter(n=>!n.remove && (n.technique || n.letRing || n.vibrato || n.bend?.length))
}
function showTechniques(onlyBends=false){
  const all=techniques(), bends=all.filter(n=>n.bend?.length)
  const list=onlyBends?bends:all
  const current=Math.max(0,list.findLastIndex(n=>n.time<=video.currentTime))
  const rows=list.map((n,i)=>{
    const what=[n.bend?.length?bendLabel(n):marks[n.technique]||(n.vibrato?'Vibrato':''),n.letRing?'Let ring':''].filter(Boolean).join(' · ')
    const symbol=n.bend?.length || n.vibrato || n.technique==='vibrato'?techniqueGlyph(n):''
    return `<button data-note="${n.i}" aria-pressed="${i===current}"><strong>${symbol}${what}</strong>
      <small>Bar ${1+Math.floor(n.tick/score.barTicks)} · String ${n.string} · Fret ${n.fret}</small></button>`
  }).join('')
  popup('Guitar techniques',`<p>Follow the arrows up to bend and down to release. A straight arrow means pre-bend. A full bend raises the note two semitones, a ½ bend raises it one. Hold through dashes and add vibrato on a wavy line.</p>
    ${onlyBends?'':'<p>H and P connect hammer-ons and pull-offs. S marks a slide, LR means let ring and PM means palm mute.</p>'}
    <p>${list.length?'Select a marking to jump to the transition.':'No techniques marked on this part.'} Use Edit tab to correct a marking on its first note.</p>
    ${bends.length?`<div class="switch"><button id="allMarks" aria-pressed="${!onlyBends}">All · ${all.length}</button><button id="bendMarks" aria-pressed="${onlyBends}">Bends · ${bends.length}</button></div>`:''}
    <div class="chartList techniqueList">${rows}</div>`)
  if(bends.length){
    bind('allMarks',()=>showTechniques())
    bind('bendMarks',()=>showTechniques(true))
  }
  body.querySelector('[data-note][aria-pressed=true]')?.scrollIntoView({block:'center'})
  for(const el of body.querySelectorAll('[data-note]'))el.onclick=()=>{
    const n=score.notes[Number(el.dataset.note)]
    modal.close()
    seek(n.time+.003)
  }
}
bind('marks',()=>showTechniques())
bind('bendLive',()=>showTechniques(score.live(video.currentTime).some(n=>n.bend?.length)))
let numberView=false, detectedKey=0
function notationKey(){
  return $('jpKey').value==='auto'?detectedKey:Number($('jpKey').value)
}
function numberLinks(){
  const allowed=!score.isDrums && score.notes.length>0
  $('jpExport').hidden=$('jpSave').hidden=!allowed
  if(!allowed)return
  const url='/api/projects/'+project+'/jianpu/'+encodeURIComponent(selected)+'/'+notationKey()+'.pdf?save=true'
  $('jpSave').href=$('jpExport').href=url
}
function selectPart(id) {
  selected=id
  const part=record.tracks?.find(t=>t.id===id)
  song=part?{...record,...part}:record
  const old=score
  score=new Score(song,numberView,notationKey())
  numberLinks()
  if(old) score.frets=old.frets
  const fretted=song.tuning.length>0
  const vocal=song.kind==='vocal'
  $('studio').classList.toggle('vocal',vocal)
  $('solo').innerHTML=icon('volume-2')+(vocal?'Solo guide':'Solo')
  $('tuning').parentElement.hidden=$('capo').parentElement.hidden=!fretted
  $('capo').textContent=song.capo?'Capo '+song.capo:'No capo'
  if(record.secondVideo || record.videos?.guitar3){
    const videos=record.videos||{guitar1:'practice.mp4',guitar2:'practice2.mp4'}
    const key=videos[id]?id:'guitar1'
    $('film').href='/api/projects/'+project+'/'+videos[key]+'?save=true'
    $('film').innerHTML=icon('film')+escapeText(record.tracks.find(t=>t.id===key).name)+' video <small>.mp4</small>'
  }else $('film').innerHTML=icon('film')+'Practice video <small>.mp4</small>'
  $('parts').hidden=$('solo').hidden=!part
  $('singleTitle').hidden=!!part
  $('marks').hidden=$('frets').parentElement.hidden=!fretted
  $('boardName').textContent=vocal?'Vocal lines':part?part.name+(fretted?' · Fretboard':''):'Fretboard'
  $('film').hidden=!!record.midiSource
  if(record.editorVersion&&!record.midiSource){
    $('film').title='The first download renders the video and may take several minutes.'
    $('film').onclick=()=>notify('Preparing your practice video. Long recordings may take several minutes.')
  }else{$('film').title='';$('film').onclick=null}
  $('partXml').hidden=$('xmlZip').hidden=!part
  $('partMidi').hidden=$('partPdf').hidden=$('partScore').hidden=$('partStem').hidden=$('bundle').hidden=!part
  if(part){
    $('parts').style.setProperty('--part-count',record.tracks.length)
    $('parts').innerHTML=record.tracks.map(t=>`<button style="--part:${colors[t.id]||'#78d6c1'}" data-part="${t.id}" aria-pressed="${t.id===id}"><i></i>${escapeText(t.name)}</button>`).join('')
    for(const button of $('parts').children)button.onclick=()=>{
      if(button.dataset.part===selected)return
      confirmLeave(()=>selectPart(button.dataset.part))
    }
    const base='/api/projects/'+project+'/'
    for(const [key,ext] of [['partMidi','mid'],['partPdf','pdf']]){
      $(key).href=base+'score/'+id+'.'+ext+'?save=true'
      $(key).innerHTML=icon(ext==='mid'?'music-2':'file-music')+escapeText(part.name)+' · '+(ext==='mid'?'MIDI':'PDF')+' <small>.'+ext+'</small>'
    }
    $('partXml').href=base+'score/'+id+'.musicxml?save=true'
    $('partXml').innerHTML=icon('file-music')+'<span>'+escapeText(part.name)+'</span><small>.musicxml</small>'
    $('partXml').title=part.name+' · Open this part in Sibelius'
    if(part.kind==='drums')$('partPdf').innerHTML=icon('file-music')+'Drum sheet <small>.pdf</small>'
    $('partScore').href=base+id+'.gp?save=true'
    $('partScore').innerHTML=icon('file-music')+escapeText(part.name)+' part <small>.gp</small>'
    $('partStem').href=base+id+'.wav?save=true'
    $('partStem').innerHTML=icon('audio-waveform')+escapeText(part.name)+(vocal?' synth guide':' audio')+' <small>.wav</small>'
    $('bundle').href=base+'parts.zip?save=true'
    $('solo').title=vocal?'Play the synthesized melody for '+part.name:'Isolate '+part.name
    $('solo').setAttribute('aria-label',$('solo').title)
  }
  setEditing(false)
  setSolo(solo)
  displayFrets(score.frets)
}

function draw() {
  if(!score) return
  const t=video.currentTime || 0
  if(song.neckZones){
    const capo=song.neckZones.find(([a,b])=>t>=a && t<b)?.[2]
    const label=capo?'Upper · capo '+capo:'Lower · no capo'
    if($('capo').textContent!==label)$('capo').textContent=label
  }
  $('current').textContent=timecode(t)
  $('seek').value=t
  score.draw(t)
  progression(t)
  if(record.sections?.length){
    const section=record.sections.findLast(s=>s.time<=t+.001)
    const label=section?.name||'Sections'
    if($('review').dataset.label!==label){
      $('review').dataset.label=label
      $('review').innerHTML=icon('list-music')+'<span>'+escapeText(label)+'</span>'+icon('chevron-down','tiny')
      $('review').title='Jump to section · '+label
      $('review').setAttribute('aria-label',$('review').title)
    }
  }
}
let raf
function step() {
  if(loop && video.currentTime>=loop.end-.01) video.currentTime = loop.start
  draw()
  if(!video.paused)raf=requestAnimationFrame(step)
}
function control(id,label,symbol) {
  $(id).innerHTML=icon(symbol)
  $(id).setAttribute('aria-label',label)
  $(id).title=label
}
function toggleLoop(on){
  if(on){
    const bar=score.lastBar*score.barTicks
    loop={start:score.seconds(bar),end:score.seconds(bar+score.barTicks)}
    if(loop.end-loop.start<.1) loop=null
    if(loop)notify('Looping bar '+(score.lastBar+1))
  } else loop=null
  $('loop').setAttribute('aria-pressed',Boolean(loop))
  $('loop').title=loop?'Stop looping':'Loop current bar'
}
function seek(time){
  if(!score) return
  time=Math.max(0,Math.min(song.duration,time))
  if(loop && (time<loop.start || time>=loop.end)) toggleLoop(false)
  video.currentTime=time
  draw()
}
function toggle(){
  if(!score) return
  if (video.paused) video.play().catch(()=>notify('Playback is unavailable. Try reopening this project.'))
  else video.pause()
}
function jump(by) {
  if(!score)return
  const bar=score.lastBar+by
  seek(bar<=0?0:bar>=score.bars?song.duration:score.seconds(bar*score.barTicks)+.002)
}
function zoom(diff){
  if(!score)return
  score.delta-=Math.sign(diff)
  score.invalidate()
  draw()
}
function displayFrets(frets) {
  if(!score)return
  score.frets=frets
  $('frets').setAttribute('aria-pressed',frets)
  $('notes').setAttribute('aria-pressed',!frets)
  score.lastLive=null
  draw()
}
function volume(){
  video.muted=userMuted || solo
  stem.muted=userMuted
  stem.volume=video.volume
  const v=userMuted?0:video.volume
  control('mute',v?'Mute':'Unmute',v?'volume-2':'volume-x')
  $('volume').value=v
  $('volume').style.setProperty('--val',v*100+'%')
}
function playbackSpeed() {
  stem.playbackRate=video.playbackRate=Number($('rate').value)

}
video.onplay=()=>{
  cancelAnimationFrame(raf)
  control('play','Pause','pause')
  step()
}
video.onpause=()=>{
  stem.pause()
  control('play','Play','play')
  cancelAnimationFrame(raf)
  draw()
}
video.onended=()=>{if(loop){seek(loop.start);toggle()}}
video.onseeked=()=>{draw();soloSync(true)}

video.onclick=toggle
bind('play',toggle)
bind('prev',()=>jump(-1))
bind('next',()=>jump(1))
bind('loop',()=>toggleLoop(!loop))
bind('mute',()=>{if(!video.volume) video.volume=.8;userMuted=!userMuted;volume()})
bind('frets',()=>displayFrets(true))
bind('notes',()=>displayFrets(false))
bind('out',()=>zoom(-25))
bind('in',()=>zoom(25))
function changeNotation(numbers,sheet=false){
  if(!score || (score.isDrums && numbers))return
  if(score.numbered===numbers && (numbers || !score.staffPages || score.readingStaff===sheet))return
  confirmLeave(()=>{
    setEditing(false)
    score.numbered=numbers
    if(!score.isDrums)numberView=numbers
    if(!numbers)score.reading=sheet
    score.key=notationKey()
    if(!score.isDrums)localStorage.setItem('numbers:'+project,numbers?'1':'0')
    score.invalidate()
    $('staff').scrollLeft=0
    draw()
  })
}
bind('showSheet',()=>changeNotation(false,true))
bind('showRoll',()=>changeNotation(false))
bind('showTab',()=>changeNotation(false))
bind('showNumbers',()=>changeNotation(true))
$('jpKey').onchange=()=>{
  if(!score)return
  localStorage.setItem('jpKey:'+project,$('jpKey').value)
  score.key=notationKey()
  score.measures=null
  numberLinks()
  score.invalidate()
  draw()
}
bind('jpHelp',()=>popup('简谱 · Jianpu',`
  <p><b>1 = ${jpKeys[notationKey()]}</b>　数字 1 至 7 依次表示七个音级。调号按实际音高标记，小调以 6 为主音。切换调号只改变读谱方式。</p>
  <h3>音高与和弦</h3><p>上方每个点升一个八度，下方每个点降一个八度。♯ 和 ♭ 分别升、降半音。上下叠放的数字同时发声。钢琴双行中 R 为右手，L 为左手。</p>
  <h3>节奏与延音</h3><p>0 是休止符，横线 — 表示再延长一拍。下划线每多一条，时值减半。右侧附点延长一半，小弧线表示延续前一个音。上方的 3 表示三连音。</p>
  <h3>Reading the numbers</h3><p>1–7 are scale degrees. Dots above or below shift octaves. 0 is a rest, a dash adds a beat, and an arc carries a note. Each underline halves the duration. Stacked notes sound together.</p>`))
bind('videoFull',()=>{
  if(document.fullscreenElement)document.exitFullscreen()
  else if($('movie').requestFullscreen)$('movie').requestFullscreen()
  else video.webkitEnterFullscreen?.()
})
bind('expand',()=>{
  const expanded=$('notation').classList.toggle('expanded')
  control('expand',expanded?'Collapse score':'Expand score',expanded?'minimize':'expand')
  if(score?.readingStaff || score?.numbered){score.invalidate();draw()}
  $(expanded?'notation':'studio').scrollIntoView({block:expanded?'center':'end',behavior:'smooth'})
})
$('rate').onchange=playbackSpeed
$('volume').oninput=e=>{userMuted=false;video.volume=Number(e.target.value);volume()}
$('seek').oninput=e=>seek(Number(e.target.value))
$('staff').onclick=e=>{
  if(!score)return
  if(score.numbered){
    const cell=e.target.closest('.jpSymbol')
    const tick=cell?Number(cell.dataset.from):score.atX(e.clientX-$('staff').getBoundingClientRect().left)
    seek(score.seconds(tick)+.002)
    return
  }
  const bar=e.target.closest('[data-measure]')
  if(bar){
    const tick=(Number(bar.dataset.measure)-1)*score.barTicks
    seek(tick?score.seconds(tick)+.002:0)
    return
  }
  const n=e.target.closest('[data-id]')
  if(n) {
    const index=Number(n.dataset.id)
    seek(score.notes[index].time+.005)
    if(editing)editNote(index)
  } else {
    const rect=$('staff').getBoundingClientRect(), x=e.clientX-rect.left
    if(!editing){seek(score.seconds(score.atX(x)));return}
    const tick=score.snap(x)
    const string=score.stringAt(e.clientY-rect.top)
    const start=score.seconds(tick)
    if(start>=song.duration){notify('Choose a beat within the video.');return}
    const existing=score.notes.find(n=>!n.remove && n.tick===tick && n.string===string)
    seek(start+.005)
    if(existing)editNote(existing.i)
    else editNote(score.notes.length,{i:score.notes.length,time:start,end:score.seconds(tick+120),
      tick,ticks:120,string,fret:0,midi:song.tuning[string-1]+song.capo,added:true})
  }
}
const observer = new ResizeObserver(()=>{if(score){score.invalidate();draw()}})
for (const id of ['neck','staff','wave'])observer.observe($(id))
document.fonts.ready.then(()=>{score?.invalidate();draw()})

function closeMenu(){
  $('exports').hidden=true
  $('export').setAttribute('aria-expanded',false)
}
bind('export',()=>{
  const open=$('exports').hidden
  $('exports').hidden=!open
  $('export').setAttribute('aria-expanded',open)
})
document.addEventListener('click',e=>{if(!e.target.closest('#export'))closeMenu()})
bind('openGP',async()=>{
  video.pause()
  try{await api('projects/'+project+'/open','POST')}
  catch(e){error(e.message)}
})
async function load(id,initial=false,link=null){
  video.pause()
  const next=await api('projects/'+id)
  modal.close()
  sessionStorage.removeItem('task')
  localStorage.setItem('last',id)
  if(!initial && location.search)window.history.replaceState(null,'',location.pathname)
  project=id
  record=next
  detectedKey=inferKey(next)
  numberView=localStorage.getItem('numbers:'+project)==='1'
  const savedKey=localStorage.getItem('jpKey:'+project)??next.notationKey
  $('jpKey').innerHTML='<option value="auto">1 = '+jpKeys[detectedKey]+' · 自动</option>'+
    jpKeys.map((name,i)=>'<option value="'+i+'">1 = '+name+'</option>').join('')
  $('jpKey').value=jpKeys[savedKey]?savedKey:'auto'
  $('jpMeter').textContent=next.meter+'/4'
  solo=false
  lastChange=''
  score=null
  song=next
  stem.pause()
  stem.removeAttribute('src')
  stem.load()
  history=[]
  setEditing(false)
  toggleLoop(false)
  $('title').textContent=song.title
  $('title').title=song.title
  $('demo').hidden=id!=='demo' && !song.tracks
  $('studio').classList.toggle('duet',song.mode==='duet')
  $('demo').textContent=song.midiSource?'MIDI':song.mode==='duet'?'Duet':song.mode==='trio'?'Trio':song.tracks?'Band':'Demo'
  $('chart').hidden=!song.chords
  $('timings').hidden=!song.noteExport
  $('gp').innerHTML=icon('file-music')+(song.tracks?'Full band score':'Guitar Pro score')+' <small>.gp</small>'
  delete $('review').dataset.label
  const caution=song.sections?.length?'Sections':song.checks?.length?'Compare guitars':song.guitarSplit==='spatial'?'Check guitar split':
    song.guitarSplit==='guided'?'Review players':song.guitarSplit==='combined'?(song.mode==='three'?'Combined guitars':'Guide guitars'):
    song.guitarSplit==='stereo'?'Check guitar split':song.guitarSplit==='pitch'?'Pitch split':
    (!song.hand && !song.audioOnly && (!song.visibility?.samples || song.hintCount<song.visibility.samples*.25))?'Review fingering':''
  $('review').hidden=!caution
  $('review').innerHTML=icon(song.checks?.length?'audio-waveform':'circle-alert')+caution
  $('review').title=caution
  $('review').setAttribute('aria-label',caution||'Transcription details')
  $('tuning').textContent=song.tuningName||'Standard'
  $('capo').textContent=song.capo?'Capo '+song.capo:'No capo'
  $('tempo').textContent=song.bpm+' BPM'
  $('meter').textContent=(song.midiMeter||[song.meter,4]).join('/')
  $('length').textContent=timecode(song.duration)
  $('seek').max=song.duration
  $('editorOpen').disabled=false
  $('editorOpen').classList.toggle('hasDraft',!!projects.projects.find(p=>p.id===id)?.draft)
  $('studio').classList.toggle('midi',!!song.midiSource)
  $('scoreXml').href='/api/projects/'+id+'/score/all.musicxml?save=true'
  $('xmlZip').href='/api/projects/'+id+'/score/musicxml.zip?save=true'
  $('scoreMidi').href='/api/projects/'+id+'/score/all.mid?save=true'
  $('scorePdf').href='/api/projects/'+id+'/score/all.pdf?save=true'
  $('openGP').hidden=!projects.mac
  $('gp').hidden=!song.native
  const base='/api/projects/'+project+'/'
  for(const [key,filename] of Object.entries({gp:'score.gp',gp5:'score.gp5',film:'practice.mp4',chart:'chords.csv',timings:'notes.csv'})){
    $(key).href=base+filename+'?save=true'
  }
  const requested=next.tracks?.find(t=>t.id===link?.get('part'))
  const part=requested?.id || next.tracks?.find(t=>t.notes.length)?.id || 'guitar1'
  selectPart(part)
  video.onloadedmetadata=()=>{
    playbackSpeed()
    const bar=Number(link?.get('bar'))
    if(Number.isInteger(bar) && bar>=1 && bar<=score.bars){
      seek(bar===1?0:score.seconds((bar-1)*score.barTicks)+.002)
      return
    }
    const first = initial && id==='demo' && score.notes[0]
    seek(first ? first.time+.055 : 0)
  }
  video.preload=id==='demo'?'auto':'metadata'
  video.src=base+'source.mp4'
  video.load()
  zoom(0)
  displayFrets(true)
  volume()
}
function confirmLeave(fn){
  if(!history.length) return fn()
  popup('Discard your changes?',`<p>Your original project will stay in the library. Save a copy to keep your note corrections.</p>
    <div class="actions"><button id="stay">Keep editing</button><button id="leave" class="danger">Discard changes</button></div>`)
  bind('stay',()=>modal.close())
  bind('leave',()=>{history=[];score=new Score(song);setEditing(false);draw();modal.close();fn()})
}
async function returnToStudio(target,part,time,format,key,revision){
  $('editorOpen').classList.toggle('hasDraft',!!revision)
  if(target){
    projects=await api('studio')
    await load(target,false,new URLSearchParams({part}))
    if(!video.readyState)await new Promise(resolve=>video.addEventListener('loadedmetadata',resolve,{once:true}))
  }
  if(record.tracks?.some(p=>p.id===part)&&selected!==part)selectPart(part)
  if(format==='简谱'){
    $('jpKey').value=String(key)
    $('jpKey').onchange()
  }
  changeNotation(format==='简谱',format==='Sheet')
  seek(time)
  $('editorOpen').focus({preventScroll:true})
}
bind('editorOpen',()=>confirmLeave(async()=>{
  if(!record||$('editor')||$('editorOpen').disabled)return
  video.pause()
  $('editorOpen').disabled=true
  $('toast').hidden=true
  try{
    await openEditor({record,id:project,part:selected,tick:Math.round(score.at(video.currentTime)),
      key:notationKey(),numbered:score.numbered,api,notify,close:returnToStudio,
      saved:async(...args)=>{await returnToStudio(...args);notify('Version saved · Export MIDI, Guitar Pro or PDF')},
    })
  }catch(e){error(e.message)}
  finally{$('editorOpen').disabled=false}
}))
bind('library',()=>confirmLeave(library))
async function library(){
  try{
    projects=await api('studio')
    popup('Projects',`<p>Saved on this computer</p><div style="margin:16px 0">${projects.projects.map(p=>`
    <div class="recent ${p.id===project?'current':''}"><button class="plain pick" data-key="${p.id}">${icon('film')}<span>${escapeText(p.title)}
    <small>${p.draft?'Draft · ':''}${p.parent?'Version · ':''}${p.band?'Band  ·  ':p.id==='demo'?'Demo  ·  ':''}${timecode(p.duration)}  ·  ${p.notes} notes</small></span></button>
    ${p.bundled?'':`<button class="plain icon" data-remove="${p.id}" aria-label="Remove project">${icon('trash-2')}</button>`}</div>`).join('')}</div>
    <div class="actions"><button id="new" class="primary">${icon('upload')}Import recording</button></div>`)
    bind('new',()=>importVideo())
    body.querySelectorAll('[data-key]').forEach(b=>b.onclick=()=>load(b.dataset.key).catch(e=>error(e.message)))
    body.querySelectorAll('[data-remove]').forEach(b=>b.onclick=()=>deleteProject(b.dataset.remove))
  }catch(e){error(e.message)}
}
function deleteProject(key){
  const title=projects.projects.find(p=>p.id===key).title
  popup('Remove project?',`<p>Delete “${escapeText(title)}” and its exports from Fretveil? Your original video and any downloaded copies will stay on your computer.</p>
    <div class="actions"><button id="back">Cancel</button><button id="delete" class="danger">Remove project</button></div>`)
  bind('back',library)
  bind('delete',async()=>{
    try{await api('projects/'+key,'DELETE');if(key===project)await load('demo');library()}
    catch(e){error(e.message)}
  })
}
bind('help',()=>popup('Using Fretveil',`<p>Drop a local recording or paste a public YouTube or Bilibili link. Choose a band lineup or Solo guitar. Clear neck views help with fingering for one guitarist. Processing runs on this computer.</p><h3>Playing with the band</h3><p>Pick an instrument above the score and press Solo to hear it alone. Select Chords to browse the progression. Export saves the selected part, its audio, or the full arrangement.</p>
  <h3>Score editor</h3><p>Import MIDI or open any part. Select notes on the staff, tab or numbered score. Drag blocks to move them and their right edges to resize. Play Original, Score or Solo. Drafts stay on this computer. Save a version before exporting MusicXML, PDF, MIDI or Guitar Pro.</p>
  <h3>Drums and Sibelius</h3><p>On Drums, switch between 鼓谱 and Grid. Stems point up for hands and down for feet. An X marks a cymbal, a circled X an open hi-hat. Choose Export → Drum sheet for a printable part.</p>
  <p>Export → MusicXML · Sibelius saves the full score, the selected part, or a ZIP with both the score and all parts. Unzip first, then choose File → Open in Sibelius. Chord labels are text. Guitar Pro retains the detailed guitar techniques.</p>
  <h3>Checking a take</h3><p>Click a number to jump to that note. Use Edit tab to change a fret, technique or hold length, then save a copy. Export opens the score in Guitar Pro 8 or saves a synchronized MP4.</p>
  <h3>Positions and holds</h3><p>The Beats column shows the written length of each sounding string. Select a guitar before exporting its practice video. Edit tab → Neck position adjusts fingering for a range of bars. Export → Note timings includes the release time and written length of every note.</p>
  <h3>Two guitars</h3><p>Use the info button beside the title to mark picking hands or fret positions. Hollow markers indicate an inferred player. A filled marker means a visual cue favored this player, with no guarantee of the precise string.</p>
  <h3>Reading techniques</h3><p>Bars after a fret show the hold length. H and P link a hammer-on or pull-off to the next note on that string. S marks a slide, LR means let ring and PM means palm mute.</p>
  <p>Bend up the curved arrow by the amount shown in whole tones, then release on a down arrow. A straight up arrow means pre-bend. Dashes mean hold and a wavy line means vibrato. Choose Techniques to jump between bends or Edit tab to inspect the pitch curve.</p>
  <h3>Keyboard shortcuts</h3>${[['Play or pause','Space'],['Previous or next bar','←   →'],['Loop this bar','L'],['Mute or unmute','M'],['Import recording','I']].map(([k,v])=>`<div class="hotkey">${k}<kbd>${v}</kbd></div>`).join('')}`))
function compareGuitars(){
  popup('Compare guitars',`<p>Choose a passage to loop with one guitar isolated. Press Play, then switch instruments to compare them or turn off Solo for the full mix.</p>
    <div class="passages">${record.checks.map((row,i)=>{
      const part=record.tracks.find(t=>t.id===row.part)
      return `<button data-passage="${i}" style="--part:${colors[row.part]}">
        <time>${timecode(row.time)}</time><span>${escapeText(row.label)}</span>
        <strong>${escapeText(part.name)}</strong>${icon('repeat')}</button>`
    }).join('')}</div>
    <p class="passageNote">Hollow markers show uncertain assignments. Overlapping phrases may be audible on more than one guitar.</p>
`)
  for(const button of body.querySelectorAll('[data-passage]'))button.onclick=()=>{
    const row=record.checks[Number(button.dataset.passage)]
    modal.close()
    selectPart(row.part)
    seek(row.time)
    setSolo(true)
    loop={start:row.time,end:row.end}
    $('loop').setAttribute('aria-pressed','true')
    $('loop').title='Stop looping'
  }
}
function sectionList(){
  const sections=record.sections
  const active=sections.findLastIndex(s=>s.time<=video.currentTime+.001)
  popup('Jump to section',`<div class="sectionList">${sections.map((s,i)=>`
    <button data-section="${i}" aria-pressed="${i===active}">
      <time>${timecode(s.time)}</time><span>${escapeText(s.name)}</span><small>Bar ${s.bar}</small>
    </button>`).join('')}</div>`)
  body.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'center'})
  for(const button of body.querySelectorAll('[data-section]'))button.onclick=()=>{
    modal.close()
    seek(sections[Number(button.dataset.section)].time+.002)
  }
}
bind('review',()=>record.sections?.length?sectionList():record.checks?.length?confirmLeave(compareGuitars):$('details').click())
bind('details',()=>{
  if(!song)return
  if(record.midiSource){
    popup('MIDI score','<p>'+record.tracks.length+' parts · '+record.bpm+' BPM</p><p>Score editor lets you adjust pitch, start time, duration and velocity. The source is a synthesized reference. MIDI keeps note timing at 480 ticks per beat. Printed rhythms may be simplified.</p>')
    return
  }
  const v=song.visibility
  const hand=record.hand?'Fingering favors fret '+record.hand+'.':record.hintCount?'Hand position helped place notes at '+record.hintCount+' points.':'Fingering relies on the audio.'
  if(record.mode==='duet'){
    popup('Duet transcription',`<p>${escapeText(record.title)} · ${timecode(record.duration)}</p>
      <h3>Practicing a vocal line</h3><p>The keyboard shows all three vocal parts. Choose a voice to follow its melody in the score. Solo guide and the vocal WAV downloads play synthesized notes. Turn Solo guide off to hear the original singers.</p>
      <p>Voice assignments are estimates, especially when the singers overlap. ${record.tracks.some(t=>t.id==='keys2')?'The second keyboard may include sounds from other instruments.':'Piano includes both keyboard parts. Its solo audio may include spill from other instruments.'}</p>
      <h3>${record.tracks.length} parts · ${song.meter}/4 · ${record.bpm} BPM</h3>
      <div class="partCounts">${record.tracks.map(t=>`<span style="--part:${colors[t.id]||'#78d6c1'}">${escapeText(t.name)} <small>${t.notes.length} notes</small></span>`).join('')}</div>
      ${record.tracks.some(t=>t.pianoPages?.length)?'<h3>Piano</h3><p>Choose Sheet for both hands or Roll for individual note lengths. Click a bar number to play from its start, or click the music to seek within the bar.</p>':''}
      <p>The beat grid follows the recording. Check fast runs, drum fills and fingerings by ear. The practice video follows electric guitar and vocals.</p>
      ${record.sections?.length?'<div class="actions"><button class="primary" id="browseSections">Jump to section</button></div>':''}`)
    if($('browseSections'))bind('browseSections',sectionList)
    return
  }
  if(record.tracks){
    const guitarNotes=record.tracks.filter(t=>t.kind==='guitar').flatMap(t=>t.notes)
    const evidence=record.guitarSplit==='spatial'?
      `Guitars were isolated by stereo position and transcribed separately. ${record.checks?.length?
        'Camera review helped match the parts to instruments. Visible hand positions guided '+guitarNotes.filter(n=>n.handCenter!=null).length+' attacks.':
        'Left, center and right describe the mix. A player can move between positions.'}
       Hollow markers flag ${guitarNotes.filter(n=>n.assignment==='inferred').length} uncertain attacks. Similar notes can appear on more than one track.`:
      record.guitarSplit==='combined' && record.mode==='three'?'The mix did not contain three distinct stereo positions. One tab covers the audible guitars.':
      record.guitarSplit==='guided'?
      `Camera cues favored a player on ${guitarNotes.filter(n=>n.assignment==='camera').length} of ${guitarNotes.length} guitar attacks. Hollow markers show inferred assignments. A hand position was available for ${guitarNotes.filter(n=>n.handCenter!=null).length} attacks. Shared pitches can bleed into both audio tracks.`:
      record.guitarSplit==='combined'?'The stereo mix did not support two distinct guitars. This tab combines their notes into one playable part. Some pitches may be omitted. Add observations of each player to create a two-guitar copy.':
      record.guitarSplit==='single'?'One guitar stem, with no player split. '+hand:
      record.guitarSplit==='pitch'?'This older project used pitch to group the guitar notes. The parts do not identify individual players.':
      'These experimental parts use stereo placement alone. The video does not identify players. Notes can move between parts.'
    const parts=record.tracks.map(t=>escapeText(t.name)+' · '+t.notes.length+' notes').join('<br>')
    popup('Band transcription',`<p>${escapeText(record.title)} · ${timecode(record.duration)}</p>
      <h3>${record.tracks.length} estimated parts</h3><p>${parts}</p>
      <p>${evidence} Drum notation covers kick, snare, hi-hat and crash.</p>
      ${record.mode!=='three' && ['guided','combined','stereo','pitch'].includes(record.guitarSplit)?'<div class="actions"><button id="guide" class="primary">Guide the guitars</button></div>':''}
      <h3>Pulse and harmony</h3><p>${song.bpm} BPM · ${song.meter}/4 · ${record.chords.length} chord changes<br>
      ${record.beats?.length?'The beat grid follows timing changes in the recording.':'The score uses one tempo.'} Check extended chords, passing notes and fingerings by ear.</p>
      ${record.credit?`<h3>Recording</h3><p>${escapeText(record.credit)}</p>`:''}`)
    if($('guide'))bind('guide',()=>confirmLeave(()=>openGuide()))
    return
  }
  popup('Transcription details',`<p>${escapeText(song.title)} · ${song.notes.length} notes · ${timecode(song.duration)}</p>
    <h3>Fretboard visibility</h3><p>${v.samples?'The neck was clear in '+v.detected+' of '+v.samples+' frames checked.':escapeText(song.visionReason||'Using sound alone.')}
    ${song.hand?`Fingering favors fret ${song.hand}.`:song.hintCount?`The hand position helped place notes at ${song.hintCount} points in the video.`:'Hand position was uncertain. String choices rely on pitch and comfortable fingerings.'}</p>
    ${$('review').hidden?'':'<p>Hand tracking was limited, so check the selected strings carefully. For a phrase that stays in one position, set a preferred fret during import.</p>'}
    <h3>Rhythm and tuning</h3><p>${song.tuningName} · ${song.tuning.slice().reverse().map(pitch).join(' ')} · Capo ${song.capo}<br>
    ${song.bpm} BPM · ${song.meter}/4 · Sixteenth-note grid</p>
    <p>The tab is an estimate. Check fast playing, ringing chords and alternate fingerings against the video.</p>
`)
})

function setEditing(on) {
  editing=on
  $('editTools').hidden=!editing
  const list=score?techniques():[], count=list.length, bends=list.filter(n=>n.bend?.length).length
  $('marks').querySelector('span').textContent='Techniques'+(count?' · '+count:'')
  $('marks').title='Guitar techniques'+(bends?' · '+bends+' bend'+(bends===1?'':'s'):'')
  $('marks').setAttribute('aria-label',$('marks').title)
  $('marks').classList.toggle('hasBends',!!bends)
  $('edit').setAttribute('aria-pressed',editing)
  $('export').disabled=$('position').disabled=!!history.length
  $('save').disabled=$('undo').disabled=!history.length
  $('editMsg').textContent=history.length?`${history.length} unsaved edit${history.length===1?'':'s'}`:'Select a fret to edit its technique or hold length. Click a blank string to add a note.'
}
bind('edit',()=>{const next=!editing;confirmLeave(()=>setEditing(next))})
function editNote(index, draft){
  const n=draft || score.notes[index]
  const zone=song.neckZones?.find(([a,b])=>n.time>=a && n.time<b)
  const minimum=(n.neckCapo??zone?.[2]??song.capo)-song.capo
  const maximum=(song.maxFret??24)-song.capo
  const options=song.tuning.map((m,i)=>`<option value="${i+1}" ${i+1===n.string?'selected':''}>${i+1}  ·  ${pitch(m)}${octave(m)}</option>`).join('')
  popup(draft?'Add note':'Edit note',`<p>Bar ${Math.floor(n.tick/score.barTicks)+1} · ${n.time.toFixed(3)} s · ${Math.round((n.end-n.time)*1000)} ms${n.assignment?' · '+(n.assignment==='camera'?'Visual cue':n.assignment==='stereo'?'Stereo position':'Inferred player'):''}</p>
    <div class="fields"><label>String<select id="str">${options}</select></label><label>Fret<input id="fret" type="number" min="${minimum}" max="${maximum}" value="${Math.max(minimum,n.fret)}"></label>
    <label>Technique<select id="tech"><option value="">Normal</option><option value="bend">Bend</option><option value="hammer">H · Hammer-on</option><option value="pull">P · Pull-off</option><option value="slide">S · Slide</option><option value="vibrato">~ · Vibrato</option><option value="palmMute">PM · Palm mute</option></select></label>
    <label>Hold length (beats)<input id="lengthBeats" type="number" step="0.25" min="0.25" max="48" value="${n.ticks/480}"></label></div>
    <div id="bendTools" hidden>
      <div class="fields"><label>Bend amount<select id="bendHeight">
        ${n.bend?.length?'<option value="keep">Keep curve · '+bendAmount(n.bend)+'</option>':''}
        ${[.5,1,1.5,2,2.5,3,3.5,4].map(v=>`<option value="${v}">${bendAmount([[0,v]])} · ${v} semitone${v===1?'':'s'}</option>`).join('')}
      </select></label><div id="bendPreview"></div></div>
      <label class="check"><input id="bendRelease" type="checkbox">Release to the original pitch</label>
      <label class="check"><input id="bendVibrato" type="checkbox">Vibrato on the bend</label>
    </div>
    <label class="check"><input type="checkbox" id="ring">Let ring across other notes</label>
    <p id="result" aria-live="polite"></p><div class="actions"><button id="erase" class="danger">Remove note</button><button id="apply" class="primary">Apply change</button></div>`)
  $('erase').hidden=!!draft
  if(draft)$('apply').textContent='Add note'
  $('tech').value=n.bend?.length?'bend':n.technique||(n.vibrato?'vibrato':'')
  $('bendHeight').value=n.bend?.length?'keep':'2'
  $('bendVibrato').checked=!!n.vibrato
  $('bendRelease').checked=!!n.bend?.length && n.bend.at(-1)[1]===0
  $('ring').checked=!!n.letRing
  const change=()=>{
    const string=Number($('str').value), fret=$('fret').valueAsNumber
    const midi=song.tuning[string-1]+song.capo+fret
    const technique=$('tech').value, length=$('lengthBeats')
    const bending=technique==='bend', keep=$('bendHeight').value==='keep'
    const amount=Number($('bendHeight').value)
    const bend=!bending?null:keep?n.bend:$('bendRelease').checked?
      [[0,0],[20,amount],[40,amount],[60,0]]:[[0,0],[25,amount],[60,amount]]
    const vibrato=bending?$('bendVibrato').checked:!!(n.vibrato && n.technique && n.technique===technique)
    $('bendTools').hidden=!bending
    $('bendRelease').parentElement.hidden=keep
    $('bendPreview').innerHTML=bending?bendPreview(bend):''
    const lane=score.byTick.filter(x=>x.i!==index && !x.remove && x.string===string && x.tick>=n.tick)
    const next=lane[0]
    const span=next ? next.tick-n.tick : Infinity
    const jump=next?.fret-fret
    const canLink={hammer:jump>0 && (jump<=5||!fret), pull:jump<0 && (jump>=-5||!next?.fret),
      slide:!!jump && fret>0 && next?.fret>0}
    const link=Object.hasOwn(canLink,technique)
    length.disabled=link
    if(link && next)length.value=span/480
    const ticks=length.valueAsNumber*480
    $('ring').disabled=technique==='palmMute'
    if($('ring').disabled)$('ring').checked=false
    let reason=''
    if(!Number.isInteger(fret)||fret<minimum||fret>maximum)reason='Enter a playable fret number.'
    else if(bending && fret<=minimum)reason='Choose a fretted note for a bend.'
    else if(span===0)reason='This string already has a note on this beat.'
    else if(link && !next)reason='Choose the first note of a pair on the same string.'
    else if(link && !canLink[technique])reason=technique==='slide'?'Slide between two different fretted notes.':
      'Choose a '+(technique==='hammer'?'higher':'lower')+' destination within five frets, or use an open string.'
    else if(!Number.isInteger(ticks/120)||ticks<120||ticks>48*480)reason='Use 0.25 to 48 beats in quarter-beat steps.'
    else if(ticks>span)reason='The next note on this string starts in '+span/480+' beats.'
    else if(ticks!==n.ticks && n.tick+ticks>120*Math.ceil((score.at(song.duration)+1)/120))reason='The hold extends beyond the recording.'
    $('apply').disabled=!!reason
    $('result').classList.toggle('danger',!!reason)
    $('result').textContent=reason || `${pitch(midi)}${octave(midi)} · `+
      (link?`Fret ${fret} → ${next.fret} on string ${string}`:`Hold for ${ticks/480} ${ticks===480?'beat':'beats'}`)
    return {string,fret,midi,technique,ticks,bend,vibrato,letRing:$('ring').checked,
      end:ticks===n.ticks?n.end:score.seconds(n.tick+ticks)}
  }
  $('str').onchange=()=>{
    const f=n.midi-song.tuning[Number($('str').value)-1]-song.capo
    if(f>=minimum && f<=maximum) $('fret').value=f
    change()
  }
  $('fret').oninput=$('lengthBeats').oninput=$('tech').onchange=change
  $('bendHeight').onchange=$('bendRelease').onchange=change
  change()
  const commit=data=>{
    history.push(draft?{i:index,insert:true}:{...n})
    if(draft)score.notes.push(n)
    Object.assign(n,data)
    modal.close()
    score.invalidate();draw();setEditing(true)
  }
  bind('apply',()=>commit(change()))
  bind('erase',()=>commit({remove:true}))
}
bind('undo',()=>{
  const prev=history.pop()
  if(prev.insert) score.notes.pop()
  else score.notes[prev.i]=prev
  score.invalidate();draw();setEditing(true)
})
bind('save',async()=>{
  const changes=[...new Set(history.map(n=>n.i))].map(i=>{
    const n=score.notes[i]
    return {index:n.added?null:i,tick:n.tick,string:n.string,fret:n.fret,remove:!!n.remove,
      technique:n.technique||'',bend:n.bend||null,vibrato:!!n.vibrato,letRing:!!n.letRing,ticks:n.ticks}
  }).filter(n=>!(n.index===null && n.remove))
  if(!changes.length){history=[];setEditing(false);return}
  try{
    const task=await api('projects/'+project+'/edit?part='+selected,'POST',changes)
    await monitor(task.id)
  }catch(e){error(e.message)}
})

function importVideo(picked=null,previous=null){
  file=null
  const options=Object.keys(projects.tunings).map(t=>`<option>${escapeText(t)}</option>`).join('')
  popup('Import recording',`<form id="setup">
    <div class="sourceTabs" role="group" aria-label="Recording source">
      <button type="button" id="localTab" aria-pressed="true">${icon('folder-open')}Local file</button>
      <button type="button" id="urlTab" aria-pressed="false">${icon('external-link')}Paste link</button>
    </div>
    <button id="zone" type="button">${icon('upload')}<span>Drop video, audio or MIDI here, or browse</span><small>Recording up to 4 GB · MIDI up to 4 MB</small></button>
    <div id="linkBox" hidden>
      <label for="recordingUrl">Video or audio link</label>
      <input type="text" id="recordingUrl" inputmode="url" autocomplete="off" spellcheck="false" autocapitalize="none" maxlength="4096" placeholder="Paste a YouTube or Bilibili link" aria-describedby="linkHint">
      <small id="linkHint">YouTube, Bilibili, Vimeo, SoundCloud or direct HTTPS media. Use public recordings you have permission to download.</small>
    </div>
    <div class="pickMode"><label><input name="setting" type="radio" value="band" ${projects.bandAvailable===false?'disabled':'checked'}>Band</label><label><input name="setting" type="radio" value="solo" ${projects.bandAvailable===false?'checked':''}>Solo guitar</label></div>
    <div class="fields lineup"><label>Lineup<select id="lineup" name="mode"><option value="trio">Trio · Guitar, bass and drums</option><option value="quartet">Quartet · Guitar, bass, drums and keys</option><option value="band">Two guitars, bass, drums and keys</option><option value="three">Three guitars, bass and drums</option></select></label></div>
    <p id="hint"></p>
    <details id="setupDetails"><summary>Instrument &amp; tempo</summary>
    <div class="fields">
      <label>Tuning<select name="tuning">${options}</select></label>
      <label>Capo<select name="capo">${Array.from({length:13},(_,i)=>`<option value="${i}">${i?'Fret '+i:'No capo'}</option>`).join('')}</select></label>
      <label>Tempo (BPM)<input name="bpm" type="number" min="35" max="240" placeholder="Auto"></label>
      <label>Time signature<select name="meter">${[2,3,4,5,6,7,8,9,10,11,12].map(i=>`<option value="${i}" ${i===4?'selected':''}>${i}/4</option>`).join('')}</select></label>
    </div>
    <div id="soloFields" hidden><label class="check"><input type="checkbox" name="strict" value="true">Require a visible fretboard</label>
    <details><summary>Hand position</summary><div class="fields"><label>Preferred fret<input type="number" name="hand" min="1" max="24" placeholder="Auto"></label></div><small>For a phrase played in one position, enter the fret nearest your fingers, counting from the capo.</small></details></div>
    </details>
    <div class="fields trim"><label>Start<input name="start" inputmode="decimal" placeholder="00:00"></label><label>End<input name="end" inputmode="decimal" placeholder="End of recording"></label></div>
    <div class="importPrefs"><label class="check"><input type="checkbox" id="playAfter" checked>Play when ready</label><small>20 min per clip</small></div>
    <p id="invalid" class="danger" role="alert"></p><div class="actions"><button type="submit" class="primary" id="start">Choose recording</button></div>
    </form>`)
  bind('localTab',()=>chooseSource(false))
  bind('urlTab',()=>chooseSource(true))
  $('recordingUrl').oninput=()=>{
    $('invalid').textContent=''
    $('start').disabled=!$('recordingUrl').value.trim()
  }
  function modeHint(){
    const band=$('setup').elements.setting.value==='band'
    const pair=band && $('lineup').value==='band'
    const three=band && $('lineup').value==='three'
    $('lineup').closest('.fields').hidden=!band
    $('soloFields').hidden=pair||three
    $('hint').textContent=projects.bandAvailable===false?'Solo guitar is installed. Run deploy.py install and restart to enable Band.':
      three?'Follow three guitar positions in a stereo mix. When the mix is too narrow, the guitars share a tab.':
      pair?'Overlapping guitars may share one tab. Use the info button after import to add picking and hand-position cues.':
      band?'One guitar stays intact. A clear view of the fretting hand helps place notes.':'Use visible hand positions when available. Otherwise, infer the tab from the audio.'
  }
  for(const r of $('setup').elements.setting)r.onchange=modeHint
  $('lineup').onchange=modeHint
  if(previous){
    for(const name of ['mode','capo','bpm','tuning','hand','meter','start','end']){
      const value=previous.get(name)
      if(value!==null && (name!=='mode'||value!=='solo'))$('setup').querySelector('[name="'+name+'"]').value=value
    }
    $('setup').elements.setting.value=previous.get('mode')==='solo'?'solo':'band'
    $('setup').elements.strict.checked=previous.has('strict')
    if(previous.has('strict')||previous.has('hand'))$('setupDetails').open=true
  }
  modeHint()
  $('choose').value=''
  bind('zone',()=>$('choose').click())
  $('choose').onchange=e=>setFile(e.target.files[0])
  $('setup').onsubmit=e=>{
    e.preventDefault()
    const remote=!$('linkBox').hidden
    if(!remote&&!file){$('choose').click();return}
    if(!remote&&/[.](mid|midi)$/i.test(file.name)){
      const data=new FormData()
      data.set('file',file)
      send(data,false)
      return
    }
    const data=new FormData(e.target)
    if(remote){
      const url=$('recordingUrl').value.trim()
      if(!url){$('recordingUrl').focus();return}
      data.set('url',url)
    }else data.set('file',file)
    if(data.get('setting')==='solo')data.set('mode','solo')
    data.delete('setting')
    if(['three','band'].includes(data.get('mode'))){data.delete('hand');data.delete('strict')}
    if(!data.get('bpm'))data.delete('bpm')
    if(!data.get('hand'))data.delete('hand')
    for(const k of ['start','end']){
      const raw=data.get(k).trim()
      if(!raw){data.delete(k);continue}
      if(!/^(?:[0-9]+:)?[0-9]+(?:[.][0-9]+)?$/.test(raw) || (raw.includes(':') && Number(raw.split(':')[1])>=60)){
        $('invalid').textContent='Use minutes and seconds, such as 04:39.'
        return
      }
      data.set(k,raw.split(':').reduce((a,v)=>a*60+Number(v),0))
    }
    if(data.has('end')){
      const span=Number(data.get('end'))-Number(data.get('start')||0)
      if(span<1||span>1200){$('invalid').textContent='Choose a clip between 1 second and 20 minutes.';return}
    }
    send(data,$('playAfter').checked)
  }
  if(typeof picked==='string')chooseSource(true,picked)
  else if(picked)setFile(picked)
}
function chooseSource(remote,value){
  $('localTab').setAttribute('aria-pressed',!remote)
  $('urlTab').setAttribute('aria-pressed',remote)
  $('setup').classList.toggle('midiFile',!remote && /[.](mid|midi)$/i.test(file?.name||''))
  $('zone').hidden=remote
  $('linkBox').hidden=!remote
  $('invalid').textContent=''
  if(remote){
    const input=$('recordingUrl')
    if(value!==undefined)input.value=value
    $('start').textContent='Download & transcribe'
    $('start').disabled=!input.value.trim()
    input.focus()
  }else if(file)fileSummary()
  else{$('start').textContent='Choose recording';$('start').disabled=false}
}
function setFile(picked){
  if(!picked)return
  file=picked
  chooseSource(false)
}
function fileSummary(){
  $('zone').innerHTML=icon('file-video')+'<span>'+escapeText(file.name)+'</span><small>'+ (file.size/1024**2).toFixed(1)+' MB · Choose another file</small>'
  if(/[.](mid|midi)$/i.test(file.name)){
    $('start').textContent='Import MIDI'
    $('start').disabled=file.size>4*1024**2
    $('invalid').textContent=$('start').disabled?'Choose a MIDI file up to 4 MB.':''
    return
  }
  $('start').textContent='Transcribe recording'
  const big=file.size>4*1024**3
  $('invalid').textContent=big?'File exceeds 4 GB. Trim it or export a smaller copy.':''
  $('start').disabled=big
}
function progressPopup(label='Preparing your recording'){
  popup('Preparing your score',`<p id="taskLabel" role="status">${escapeText(label)}</p><progress id="progress" value="0" max="1"></progress>
    <small>Processing on this computer</small><div class="actions"><button id="cancel">Cancel</button></div>`, true)
  bind('cancel',async()=>{
    $('cancel').disabled=true
    if(uploading){uploading.abort();return}
    if(pending) {
      try{await api('status/'+pending,'DELETE')}
      catch(e){notify(e.message)}
    }
  })
}
function send(data,autoplay){
  progressPopup(data.has('url')?'Checking the recording link':'Copying the recording locally')
  const req=uploading=new XMLHttpRequest()
  req.open('POST','/api/projects')
  req.upload.onprogress=e=>{if(e.lengthComputable) $('progress').value=.05*e.loaded/e.total}
  const retry=()=>{
    importVideo(data.get('url')||data.get('file'),data)
    $('playAfter').checked=autoplay
  }
  req.onabort=()=>{uploading=null;modal.close()}
  req.onerror=()=>{uploading=null;error('The studio is offline. Reopen Fretveil and try again.',retry)}
  req.onload=()=>{
    uploading=null
    if(req.status!==200){
      let msg
      try{msg=JSON.parse(req.responseText).detail}catch{}
      error(typeof msg==='string'?msg:'Could not read the recording. Check the file and settings.',retry)
      return
    }
    monitor(JSON.parse(req.responseText).id,retry,autoplay)
  }
  req.send(data)
}
async function monitor(id,retry,autoplay=false){
  pending=id
  sessionStorage.setItem('task',id)
  progressPopup()
  try{
    while(pending===id){
      const state=await api('status/'+id)
      $('taskLabel').textContent=state.message
      $('progress').value=.05+.95*state.progress
      if(state.state==='done'){
        await load(id)
        notify(record.midiSource?'MIDI ready · Open Score editor to make changes':record.guitarSplit==='combined'?'The guitars overlap. Saved one combined guitar part.':'Guitar Pro score and video ready')
        file=null
        if(autoplay && !document.hidden){
          video.play().catch(()=>notify('Score ready. Press Play to start the recording.'))
        }
        return
      }
      if(state.state==='cancelled'){modal.close();return}
      if(state.state==='error'){error(state.message,retry);return}
      await new Promise(r=>setTimeout(r,400))
    }
  }catch(e){error(e.message,retry)}
  finally{pending=null;sessionStorage.removeItem('task')}
}
bind('import',()=>confirmLeave(()=>importVideo()))
function acceptsRecording(){
  return !$('editor') && projects && !pending && !uploading && (!modal.open || $('setup'))
}
function receiveRecording(picked){
  if(!picked || !acceptsRecording())return
  if(modal.open){
    if(typeof picked==='string')chooseSource(true,picked)
    else setFile(picked)
  }else confirmLeave(()=>importVideo(picked))
}
document.addEventListener('paste',e=>{
  if(!acceptsRecording()||e.target.closest?.('#recordingUrl,textarea,[contenteditable]'))return
  const text=e.clipboardData?.getData('text/plain')||''
  if(!/https?:\/\//i.test(text))return
  e.preventDefault()
  receiveRecording(text.trim())
})
document.addEventListener('dragover',e=>{
  const types=e.dataTransfer.types
  if(!types.includes('Files')&&!types.includes('text/uri-list')&&!types.includes('text/plain'))return
  e.preventDefault()
  if(!acceptsRecording())return
  if(modal.open)$('zone').classList.add('over')
  else $('drop').hidden=false
})
document.addEventListener('dragleave',e=>{
  if(!e.relatedTarget){$('drop').hidden=true;$('zone')?.classList.remove('over')}
})
document.addEventListener('drop',e=>{
  e.preventDefault()
  $('drop').hidden=true
  $('zone')?.classList.remove('over')
  const file=e.dataTransfer.files[0]
  const text=e.dataTransfer.getData('text/uri-list').split(/\r?\n/).find(l=>/^https?:/i.test(l))||e.dataTransfer.getData('text/plain')
  if(file)receiveRecording(file)
  else if(/https?:\/\//i.test(text))receiveRecording(text.trim())
})
document.addEventListener('keydown',e=>{
  if(e.key==='Escape')closeMenu()
  if(e.altKey||e.metaKey||e.ctrlKey||modal.open||!score || e.target.matches('select,input')) return
  if(e.code==='Space'&&e.target.matches('button,a') && e.target.matches(':focus-visible') && e.target.id!=='play')return
  const action={Space:toggle,ArrowLeft:()=>jump(-1),ArrowRight:()=>jump(1),
    KeyM:()=>$('mute').click(),KeyI:()=>$('import').click(),KeyL:()=>$('loop').click()}[e.code]
  if(action){e.preventDefault();action()}
})
async function start(){
  try{
    projects=await api('studio')
    const resumed=sessionStorage.getItem('task')
    const last=localStorage.getItem('last')
    const available=id=>projects.projects.some(p=>p.id===id)
    const main=available('demo')?'demo':projects.projects[0]?.id
    const link=new URLSearchParams(location.search)
    const requested=link.get('project')
    const id=available(requested)?requested:available(last)?last:main
    if(projects.projects.length)await load(id,true,id===requested?link:null)
    else importVideo()
    if(resumed)monitor(resumed)
  }catch(e){error(e.message,start)}
}
start()
bind('position',()=>{
  const first=Math.min(score.bars,Math.floor(score.at(video.currentTime)/score.barTicks)+1)
  const current=score.live(video.currentTime).find(n=>n.fret)
  popup('Neck position',`<p>Keep the pitches and favor a new area of the neck for this passage. Count from the nut. A new string can shorten a ringing note or break a linked technique.</p>
    <form id="movePhrase"><div class="fields">
    <label>First bar<input id="barFirst" type="number" min="1" max="${score.bars}" value="${first}" required></label>
    <label>Last bar<input id="barLast" type="number" min="1" max="${score.bars}" value="${first}" required></label>
    <label>Center fret<input id="centerFret" type="number" min="${song.capo+1}" max="${song.maxFret||24}" value="${(current?.fret||5)+song.capo}" required></label>
    </div><div class="actions"><button class="primary">Save a copy</button></div></form>`)
  $('barFirst').oninput=()=>$('barLast').min=$('barFirst').value
  $('movePhrase').onsubmit=async e=>{
    e.preventDefault()
    try {
      const task=await api('projects/'+project+'/position?part='+selected,'POST',
        {first:+$('barFirst').value,last:+$('barLast').value,fret:+$('centerFret').value})
      await monitor(task.id)
    }catch(e){error(e.message)}
  }
})

function openGuide(draft=structuredClone(record.playerMarkers||[[],[]]), initial=video.currentTime){
  const names=record.guitarSplit==='guided'?record.tracks.slice(0,2).map(t=>t.name):['Guitar A','Guitar B']
  const choices=names.map((name,i)=>`<option value="${i}">${escapeText(name)}</option>`).join('')
  const showVideo=!record.audioOnly
  popup('Guide the guitars',`<div id="guidance">
    <p>Mark short passages where you can tell who plays. Include several attacks for each guitar. Leave hidden players unknown.</p>
    <div id="cueFrame"><video id="cueVideo" playsinline preload="auto"></video><span hidden id="cuePoint"></span></div>
    <div class="row"><button id="preview" aria-label="Play or pause preview">${icon('play')}</button>
      <input id="cueSeek" type="range" aria-label="Choose cue time" min="0" step=".01" max="${record.duration}">
      <output id="cueClock"></output></div>
    <div class="fields"><label>Player<select id="who">${choices}</select></label>
    <label>Observation<select id="what"><option value="1">Picking</option><option value="0">Resting</option>
      <option value="fret">Fret position only</option>${showVideo?'<option value="pick">Track picking hand</option>':''}</select></label>
    <label id="spanLabel">Length in seconds<input id="cueSpan" min=".05" max="${record.duration}" type="number" step=".05" value="1"></label>
    <label>Center fret<input id="cueFret" placeholder="Optional" min="0" max="24" type="number"></label></div>
    <small id="cueHelp"></small><div class="actions"><button id="addCue">Add cue</button>
    <button class="primary" id="build">Create a copy</button></div>
    <h3 id="cueSummary"></h3><div id="cueList"></div></div>`)
  const v=$('cueVideo'), slider=$('cueSeek'), point=$('cuePoint'), help=$('cueHelp')
  v.src='/api/projects/'+project+'/source.mp4'
  v.volume=video.volume
  v.muted=userMuted
  let xy=null
  const updateClock=()=>{
    slider.value=v.currentTime
    $('cueClock').textContent=v.currentTime.toFixed(2)+' s'
  }
  v.onloadedmetadata=()=>{v.currentTime=initial;updateClock()}
  v.ontimeupdate=updateClock
  const clearPoint=()=>{xy=null;point.hidden=true}
  v.onplay=()=>{clearPoint();$('preview').innerHTML=icon('pause')}
  v.onpause=()=>{if($('preview'))$('preview').innerHTML=icon('play')}
  bind('preview',()=>v.paused?v.play():v.pause())
  modal.addEventListener('close',()=>{v.ontimeupdate=v.onpause=null;v.pause();v.removeAttribute('src');v.load()},{once:true})
  slider.oninput=()=>{v.pause();clearPoint();v.currentTime=+slider.value;updateClock()}
  const helpText=()=>{
    const tracking=$('what').value==='pick'
    $('spanLabel').hidden=tracking
    help.textContent=tracking?'Select the picking hand in the frame. Motion is tracked for up to 2.35 seconds on either side.':'The interval starts at the preview time. The center fret is the physical location of the fretting hand.'
    $('cueFrame').classList.toggle('tracking',tracking)
    clearPoint()
  }
  $('what').onchange=$('who').onchange=helpText
  helpText()
  v.onclick=e=>{
    if(!showVideo)return
    v.pause()
    $('what').value='pick'
    helpText()
    const r=v.getBoundingClientRect()
    xy={x:(e.clientX-r.left)/r.width,y:(e.clientY-r.top)/r.height}
    point.style.left=xy.x*100+'%'
    point.style.top=xy.y*100+'%'
    point.hidden=false
  }
  const redraw=()=>{
    const rows=draft.flatMap((items,k)=>items.map((item,i)=>({item,i,k}))).sort((a,b)=>a.item.time-b.item.time)
    $('cueSummary').textContent=rows.length+' cues'
    $('build').disabled=!rows.length
    $('cueList').innerHTML=rows.map(({item,i,k})=>{
      const kind=item.x!=null?'Pick point':item.activity==null?'':item.activity>.5?'Picking':'Resting'
      const interval=item.time.toFixed(2)+(item.end?'–'+item.end.toFixed(2):'')+' s'
      return `<div class="row"><button class="plain cueJump" data-copy="${k},${i}">
        <span>${escapeText(names[k])} · ${[kind,item.fret!=null?'Fret '+item.fret:''].filter(Boolean).join(' · ')}</span>
        <small>${interval}</small></button><button class="plain icon" aria-label="Remove cue" data-cut="${k},${i}">${icon('x')}</button></div>`
    }).join('')
  }
  $('cueList').onclick=e=>{
    const b=e.target.closest('button')
    if(!b)return
    const [k,i]=(b.dataset.cut||b.dataset.copy).split(',').map(Number)
    if(b.dataset.cut){draft[k].splice(i,1);redraw();return}
    const item=draft[k][i]
    v.pause();v.currentTime=item.time
    $('who').value=k
    $('what').value=item.x!=null?'pick':item.activity==null?'fret':item.activity>.5?'1':'0'
    $('cueFret').value=item.fret??''
    $('cueSpan').value=item.end?(item.end-item.time).toFixed(3):1
    helpText()
    if(item.x!=null){
      xy={x:item.x,y:item.y}
      point.style.left=item.x*100+'%';point.style.top=item.y*100+'%';point.hidden=false
    }
  }
  redraw()
  bind('addCue',()=>{
    v.pause()
    const time=v.currentTime, mode=$('what').value, group=draft[+$('who').value]
    const fret=$('cueFret').valueAsNumber
    const cue={time}
    if(time>=record.duration){help.textContent='Select a point before the end of the recording.';return}
    if(!$('cueFret').checkValidity()||mode==='fret'&&!Number.isFinite(fret)){
      help.textContent='Choose a fret between 0 and 24.';return
    }
    if(Number.isFinite(fret))cue.fret=fret
    if(mode==='pick'){
      if(!xy){help.textContent='Click the picking hand in the preview first.';return}
      Object.assign(cue,xy)
    }else{
      const span=$('cueSpan').valueAsNumber
      if(!(span>0)){help.textContent='Choose a length in seconds.';return}
      cue.end=Math.min(record.duration,time+span)
      if(mode!=='fret')cue.activity=Number(mode)
    }
    group.push(cue)
    redraw();helpText()
    help.textContent='Added to '+names[+$('who').value]+' at '+time.toFixed(2)+' s.'
  })
  bind('build',async()=>{
    v.pause()
    const retry=()=>openGuide(draft,v.currentTime)
    try{
      const task=await api('projects/'+project+'/guide','POST',draft)
      await monitor(task.id,retry)
    }catch(e){error(e.message,retry)}
  })
}
