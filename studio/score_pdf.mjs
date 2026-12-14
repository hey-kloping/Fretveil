// Paginate whole engraved systems so no staff gets cut at a page break.
import {Settings, importer, rendering} from '@coderline/alphatab'
import PDFDocument from 'pdfkit'
import SVGtoPDF from 'svg-to-pdfkit'
import {readFileSync,existsSync} from 'node:fs'
import {fileURLToPath} from 'node:url'
const settings=new Settings()
settings.core.engine='svg'
settings.core.enableLazyLoading=false
const score=importer.ScoreLoader.loadScoreFromBytes(readFileSync(process.argv[2]),settings)
const renderer=new rendering.ScoreRenderer(settings)
renderer.width=1060
const doc=new PDFDocument({size:'A4',autoFirstPage:false,margin:0,info:{Title:score.title,Author:'Fretveil'}})
doc.pipe(process.stdout)
doc.registerFont('Bravura',fileURLToPath(new URL('../node_modules/@coderline/alphatab/dist/font/Bravura.otf',import.meta.url)))
let cjk
for(const [font,index] of [['/System/Library/Fonts/STHeiti Light.ttc','STHeitiSC-Light'],['C:/Windows/Fonts/msyh.ttc','MicrosoftYaHei'],['/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc','NotoSansCJKsc-Regular']]){
  if(!existsSync(font))continue
  try{doc.registerFont('CJK',font,index).font('CJK');cjk=true;break}catch{}
}
let y=Infinity,page=0
function newPage(){
  doc.addPage()
  doc.font('Helvetica-Bold').fontSize(9).fillColor('#BD5128').text('F R E T V E I L',32,29)
  doc.font('Helvetica').fontSize(9).fillColor('#47525C').text('S C O R E    /    '+ ++page,487,29,{lineBreak:false})
  const title=score.title+(score.tracks.length===1?'   /   '+score.tracks[0].name:'')
  doc.font(cjk&&/[^\x00-\xff]/.test(title)?'CJK':'Helvetica-Bold').fontSize(16).fillColor('#202731')
     .text(title,32,46,{width:530,height:22,ellipsis:true})
  doc.moveTo(32,74).lineTo(563,74).strokeColor('#D9DDE0').stroke()
  y=84
}
renderer.error.on(e=>{throw e})
renderer.partialRenderFinished.on(e=>{
  const scale=Math.min(544/e.width,717/e.height)
  if(y+e.height*scale>807)newPage()
  // alphaTab normally supplies the music typeface in a browser stylesheet.
  const svg=e.renderResult.replaceAll('class="at"', 'font-family="Bravura" font-size="34"')
    .replace(/font:(?:italic |bold )*([0-9.]+)px [^;']+/g,'font-size:$1px')
  doc.save().translate((595.28-e.width*scale)/2,y).scale(scale)
  SVGtoPDF(doc,svg,0,0,{assumePt:true,fontCallback:(family,bold,italic)=>
      family.includes('Bravura')?'Bravura':bold?'Helvetica-Bold':italic?'Helvetica-Oblique':'Helvetica'})
  doc.restore()
  y+=e.height*scale+6
})
renderer.renderScore(score,score.tracks.map((_,i)=>i))
if(!page)throw Error('No score systems')
doc.end()
