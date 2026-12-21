// Reference onset and length are measured in quarter notes. Origin is in seconds.
import {quantize} from '../static/notation.mjs'
import {readFileSync} from 'node:fs'
import {pathToFileURL} from 'node:url'

// Longest ordered one-to-one match. Repeated pitches cannot reuse the same event.
function matches(ref, predicted, accepts) {
  const best=new Uint32Array(predicted.length+1)
  for(const note of ref){
    let diagonal=0
    for(let i=0;i<predicted.length;i++){
      const previous=best[i+1]
      best[i+1]=Math.max(best[i],previous,diagonal+Number(accepts(note,predicted[i])))
      diagonal=previous
    }
  }
  return best.at(-1)
}

export function compare(track, reference, tolerance=.25) {
  const {bpm,origin,notes,segments}=reference
  const start=(track.offset-origin)*bpm/60
  const scale=bpm/track.bpm/4
  const lead=(track.pickup||0)*2
  const predicted=quantize(track).events.map(e=>[
    start+(e.start-lead)*scale,e.pitch,(e.end-e.start)*scale
  ])
  const near=(x,y)=>Math.abs(x-y)<=tolerance+1e-7
  const pitch=(a,b)=>a[1]===b[1]
  const onset=(a,b)=>near(a[0],b[0])
  const both=(a,b)=>onset(a,b)&&pitch(a,b)
  const duration=(a,b)=>both(a,b)&&near(a[2],b[2])
  const checks={pitch,onset,both,duration}
  const total={ref:0,got:0,pitch:0,onset:0,both:0,duration:0}
  let end=-Infinity
  const rows=segments.map(([section,a,b])=>{
    if(a<end || b<=a)throw new Error('参考片段必须按时间排序且不能重叠')
    end=b
    const ref=notes.filter(([t])=>t>=a&&t<b)
    // Use the nearest eighth-note slot only for assigning an event to a segment.
    // Matching itself uses the unrounded performance time.
    const got=predicted.filter(([t])=>t>=a-.25&&t<b-.25)
    const row={section,ref:ref.length,got:got.length}
    for(const [key,test] of Object.entries(checks))row[key]=matches(ref,got,test)
    for(const key in total)total[key]+=row[key]
    return row
  })
  return {rows,total}
}

if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href){
  const [, ,track,ref]=process.argv
  const load=file=>JSON.parse(readFileSync(file,'utf8'))
  console.log(JSON.stringify(compare(load(track),load(ref)),null,2))
}
