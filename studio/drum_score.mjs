// Feed the same engraved hits to MusicXML and the printable drum part.
import {readFileSync,existsSync} from 'node:fs'
import {fileURLToPath} from 'node:url'
import {drumBars,drumStaff,drumKey,height} from '../static/drum-score.mjs'

const {notes,meter,count,first,signature,title,bpm,sections}=JSON.parse(readFileSync(0,'utf8'))
const bars=drumBars(notes,meter,count,first,signature)
if(process.argv[2]==='json'){
  const kit=Object.fromEntries(notes.map(n=>[n.midi,drumKey(n.midi)]))
  process.stdout.write(JSON.stringify({kit,bars}))
}else{
  const {default:PDFDocument}=await import('pdfkit')
  const {default:SVGtoPDF}=await import('svg-to-pdfkit')
  const doc=new PDFDocument({size:'A4',margin:0,autoFirstPage:false,info:{Title:title,Author:'Fretveil'}})
  doc.pipe(process.stdout)
  doc.registerFont('Bravura',fileURLToPath(new URL('../node_modules/@coderline/alphatab/dist/font/Bravura.otf',import.meta.url)))
  let cjk
  for(const [path,index] of [['/System/Library/Fonts/STHeiti Light.ttc','STHeitiSC-Light'],['C:/Windows/Fonts/msyh.ttc','MicrosoftYaHei'],['/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc','NotoSansCJKsc-Regular']]){
    if(!existsSync(path))continue
    try{doc.registerFont('CJK',path,index).font('CJK');cjk=true;break}catch{}
  }
  const ink='#202831',muted='#50616f',accent='#be4719'
  function label(text,x,y,size,color,width=510){
    text=text.replace(/[‘’]/g,"'").replace(/[“”]/g,'"')
    doc.font(cjk&&/[^\x00-\xff]/.test(text)?'CJK':'Helvetica-Bold').fontSize(size).fillColor(color)
    doc.text(text,x,y,{width,height:size*1.6,ellipsis:true,lineBreak:true})
  }
  const span=meter*480,width=524,short=count<=12
  let y=Infinity,page=0
  for(let i=0;i<count;){
    const start=Math.max(first,i*span)
    let total=0,j=i
    while(j<count && j-i<(short?2:4)){
      const times=[...new Set(bars[j].flatMap(v=>v.map(b=>b.tick)))].sort((a,b)=>a-b)
      times.push((j+1)*span)
      const gap=Math.min(120,...times.slice(1).map((t,k)=>t-times[k]))
      const size=(times.at(-1)-times[0])*Math.max(.135,19/gap)
      if(j>i && (total+size>1010||sections[j+1]))break
      total+=size;j++
    }
    const spanWidth=Math.max(total,Math.min(920,(j-i)*340))
    const scale=width/Math.max(short?760:980,spanWidth+80)
    const x=t=>68+(t-start)*spanWidth/(j*span-start)
    if(y+height*scale+12>784){
      doc.addPage()
      label('F R E T V E I L',36,30,9,accent)
      label('D R U M S    /    '+String(++page).padStart(2,'0'),469,30,9,muted)
      label(title,36,49,16,ink,425)
      label(signature.join('/')+'   ·   '+bpm+' BPM',466,54,10,ink)
      doc.moveTo(36,76).lineTo(560,76).lineWidth(.7).stroke('#ccd2d6')
      doc.moveTo(36,788).lineTo(560,788).lineWidth(.7).stroke('#ccd2d6')
      label('Up stems   Hands        /        Down stems   Feet',36,799,8,muted)
      label('Circle around X   Open hi-hat',434,799,8,muted)
      y=98
      if(page===1){
        const used=new Set(notes.map(n=>n.midi))
        const keys=[36,38,45,47,50,42,46,44,51,49].filter(k=>used.has(k))
        for(const [index,key] of keys.entries()){
          const cx=36+index*width/keys.length
          const info=drumKey(key), cy=100-info.step*2.5
          doc.lineWidth(.4)
          for(let k=-2;k<=2;k++)doc.moveTo(cx,100+5*k).lineTo(cx+19,100+5*k).stroke('#89949a')
          if(info.step>=6)doc.moveTo(cx+4,85).lineTo(cx+15,85).stroke(ink)
          const head={normal:0xe0a4,x:0xe0a9,'circle-x':0xe0b3}[info.head]
          doc.font('Bravura').fontSize(20).fillColor(ink).text(String.fromCodePoint(head),cx+6.5,cy,{baseline:'alphabetic',lineBreak:false})
          label(info.name,cx,116,8,muted,60)
        }
        if(keys.length)y=151
      }
    }
    const svg=drumStaff({bars:bars.slice(i,j),notes,x,start,span,signature,print:true,final:j===count})
    for(let k=i;k<j;k++){
      const xx=36+x(Math.max(start,k*span))*scale
      label(first&&k===0?'Pickup':String(first?k:k+1),xx,y-4,8,muted)
      if(sections[k+1])label(sections[k+1],xx+22,y-15,9,accent,530-xx)
    }
    doc.save().translate(36,y+4).scale(scale)
    SVGtoPDF(doc,`<svg width="${spanWidth+80}" height="${height}">${svg}</svg>`,0,0,{assumePt:true,fontCallback:()=> 'Bravura'})
    doc.restore()
    y+=height*scale+14
    i=j
  }
  doc.end()
}
