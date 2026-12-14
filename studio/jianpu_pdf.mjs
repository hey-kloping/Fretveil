// Render the current pitched part without re-transcribing or changing the project.
import PDFDocument from 'pdfkit'
import {existsSync,readFileSync} from 'node:fs'
import {keys,measures,system,paintDigit} from '../static/jianpu.mjs'

const {song,key}=JSON.parse(readFileSync(0,'utf8'))
const title=String(song.title||'Fretveil').replace(/[\x00-\x1f]/g,' ').replace(/[‘’]/g,"'")
const part=song.name||'Guitar'
const keyName=keys[key].replace('♭','b').replace('♯','#')
const doc=new PDFDocument({size:'A4',margin:0,autoFirstPage:false,info:{
  Title:title+' · '+part+' · Jianpu',Creator:'Fretveil',Author:'Fretveil'
}})
doc.pipe(process.stdout)
const ink={note:'#1e252a',rest:'#697078',chord:'#057461',muted:'#636c75',rule:'#9da7ae',guide:'#cad0d3'}
const orange='#c64412'
const fonts=[
  ['/System/Library/Fonts/STHeiti Light.ttc','STHeitiSC-Light'],
  ['C:/Windows/Fonts/msyh.ttc','MicrosoftYaHei'],
  ['/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc','NotoSansCJKsc-Regular']
]
let cjk
if(/[^\x00-\xff]/.test(title+part)){
  for(const [path,name] of fonts){
    if(!existsSync(path))continue
    try{doc.font(path,name); cjk=[path,name]; break}catch{}
  }
}
function font(value,bold){
  if(cjk && /[^\x00-\xff]/.test(value))return doc.font(...cjk)
  return doc.font(bold?'Helvetica-Bold':'Helvetica')
}
function text(x,y,value,size,color,align='left',bold=false,max=Infinity){
  let str=String(value).replaceAll('♭','b').replaceAll('♯','#').replaceAll('–','-')
  if(!cjk && /[^\x00-\xff]/.test(str))str=str.replace(/[^\x00-\xff]/g,'').trim()||'Jianpu'
  font(str,bold).fontSize(size)
  if(doc.widthOfString(str)>max){
    let chars=Array.from(str)
    while(chars.length && doc.widthOfString(chars.join('')+'...')>max)chars.pop()
    str=chars.join('')+'...'
  }
  const width=doc.widthOfString(str)
  const left=align==='right'?x-width:align==='middle'?x-width/2:x
  doc.fillColor(color).text(str,left,y-size*.36,{lineBreak:false,baseline:'top'})
}
function line(x,y,r,b,w,color){
  doc.moveTo(x,y).lineTo(r,b).lineWidth(w).stroke(color)
}
function draw(row,x,y,scale){
  doc.save().translate(x,y).scale(scale)
  for(const n of row.items){
    const color=ink[n.ink]
    if(n.type==='line'){
      if(n.ink!=='guide')line(n.x,n.y,n.end,n.bottom,n.weight,color)
    }else if(n.type==='label'){
      text(n.x,n.y,n.value,n.size+1,color,n.align,true)
    }else{
      paintDigit(n,{
        text:(a,b,s,size)=>text(a,b,s,size,color,'middle',true),
        dot:(a,b,r)=>doc.circle(a,b,r).fill(color),
        line:(a,b,r,c,w)=>line(a,b,r,c,w,color),
        curve:(a,b,x1,y1,x2,y2,r,c,w)=>doc.moveTo(a,b).bezierCurveTo(x1,y1,x2,y2,r,c).lineWidth(w).stroke(color)
      })
    }
  }
  doc.restore()
}

const bars=measures(song,key)
const left=36,width=595.28-2*left,canvas=bars.length<=12?720:1040
const perLine=bars.length<=12?2:4
const pages=[]
let page,top
for(let i=0;i<bars.length;){
  const group=[]
  let natural=0
  while(i<bars.length && (!group.length || (natural+bars[i].width<=canvas*1.12 && group.length<perLine))){
    group.push(bars[i]);natural+=bars[i++].width
  }
  const row=system(group,i===bars.length && group.length<3?Math.max(natural,group.length*canvas/Math.min(3,perLine)):canvas,110)
  const scale=width/Math.max(canvas,row.width)
  const height=row.height*scale
  if(!page || top+height>778){
    top=112
    page=[]
    pages.push(page)
  }
  page.push({row,scale,y:top})
  top+=height+(bars.length<=12?25:12)
}
for(const [i,rows] of pages.entries()){
  doc.addPage()
  text(left,34,'F R E T V E I L',9,orange,'left',true)
  text(left+width,34,'J I A N P U    /    '+String(i+1).padStart(2,'0')+'   of   '+pages.length,8,ink.muted,'right',true)
  text(left,59,title,19,ink.note,'left',true,width-125)
  text(left+width,59,'1 = '+keyName,17,ink.chord,'right',true)
  text(left,84,part,10,ink.note,'left',true,width-210)
  text(left+width,84,song.meter+'/4     /     '+song.bpm+' BPM',10,ink.muted,'right',true)
  line(left,98,left+width,98,.9,ink.rule)
  for(const r of rows)draw(r.row,left,r.y,r.scale)
  line(left,791,left+width,791,.7,ink.guide)
  text(left,805,'0  Rest      /      -  Hold one beat      /      Arc  Continue      /      Dots above or below  Octave',8,ink.muted)
  text(left+width,805,'Bars '+(rows[0].row.ranges[0].bar+1)+' - '+(rows.at(-1).row.ranges.at(-1).bar+1),8,ink.chord,'right',true)
}
doc.end()
