// Beat positions use integer sixteenth-note ticks. Key is the pitch class of 1.
export const keys=['C','D♭','D','E♭','E','F','F♯','G','A♭','A','B♭','B']

// Standard Richter tuning. Conventional bends land strictly between the
// two reeds. For G4 prefer 3 blow, which does not require holding a draw.
const fingering=new Map()
const blow=[60,64,67,72,76,79,84,88,91,96], draw=[62,67,71,74,77,81,83,86,89,93]
for(let i=0;i<10;i++){
  const add=(p,air,bend=0)=>fingering.set(p,{available:true,air,bend,label:(i+1)+air+['','′','″','‴'][bend]})
  add(draw[i],'吸')
  add(blow[i],'吹')
  const top=Math.max(draw[i],blow[i])
  for(let p=top-1;p>Math.min(draw[i],blow[i]);p--)add(p,top===draw[i]?'吸':'吹',top-p)
}
export function harpTab(midi){
  return fingering.get(midi)??{available:false,label:midi<60||midi>96?'超界':'特殊'}
}

export function forHarp(track){
  // Pick one transposition for the entire song so no interval is folded.
  // Prefer conventional holes over bends, then the middle register.
  let shift=0,best=Infinity
  const events=quantize(track).events
  for(let delta=-36-track.key;delta<=72;delta+=12){
    if(track.notes.some(([, ,p])=>p+delta<0||p+delta>127))continue
    let cost=0
    for(const {pitch} of events){
      const p=pitch+delta,tab=harpTab(p)
      cost+=Math.abs(p-77)*.04+(tab.available?tab.bend*3:24)
    }
    if(cost<best){best=cost;shift=delta}
  }
  return {...track,harp:true,key:0,shift,notes:track.notes.map(([a,b,p])=>[a,b,p+shift])}
}

export function degree(midi,key) {
  const delta=midi-(60+(key>6 ? key-12 : key))
  const pc=((delta%12)+12)%12
  return [[1,1,2,2,3,4,4,5,5,6,6,7][pc], Math.floor(delta/12), [1,3,6,8,10].includes(pc)]
}

// Vocal separation can leave a lone bass or high instrumental note between
// phrases. Keep the raw indices for editing, seeking and synthesizer lookup.
function isolatedPitches({mode,notes}){
  const skip=new Set()
  if(mode!=='singing'||notes.length<32)return skip
  const pitch=notes.map(n=>n[2]).sort((a,b)=>a-b)
  const q=f=>pitch[Math.floor(pitch.length*f)]
  const median=q(.5), low=q(.25)-12, high=q(.75)+12
  notes.forEach(([, ,p],i)=>{
    if(Math.abs(p-median)<19 || (low<=p&&p<=high))return
    if(notes.slice(Math.max(0,i-2),i+3).every(n=>n===notes[i]||Math.abs(n[2]-p)>=16))skip.add(i)
  })
  return skip
}

// A late or early first attack can put the entire phrase halfway between
// eighths. Use the circular mean of the onsets when a common pulse is clear.
export function simplifiedTrack(track) {
  const {bpm,offset,notes}=track
  const skip=isolatedPitches(track)
  const count=notes.length-skip.size
  let x=0,y=0
  for(const [i,[a]] of notes.entries()){
    if(skip.has(i))continue
    const phase=(a-offset)*bpm*Math.PI/15
    x+=Math.cos(phase)
    y+=Math.sin(phase)
  }
  let shift=0
  if(count>=12 && Math.hypot(x,y)>.24*count){
    shift=Math.max(-.999,Math.min(.999,Math.atan2(y,x)/Math.PI))
  }
  return {...track,simple:true,skip,grid:2,offset:Math.max(0,offset+shift*15/bpm)}
}

// Re-label a final transposed repeat only if both the scale and the earlier
// melody agree. This affects movable-do numbers only, never the MIDI pitches.
function finalRepeat(events,key,size) {
  if(events.length<48)return null
  const chromatic=p=>Number(degree(p,key)[2])
  const total=events.reduce((sum,e)=>sum+chromatic(e.pitch),0)
  if(total<12)return null
  let best=null
  for(const shift of [1,-1,2,-2]){
    let before=total,after=0
    for(let i=events.length-1;i>=24;i--){
      before-=chromatic(events[i].pitch)
      after+=chromatic(events[i].pitch-shift)
      const bar=Math.floor(events[i].start/size)
      if(events[i-1].start>=bar*size)continue
      const n=events.length-i, saved=total-before-after
      if(n<24 || before>.18*i || after>.14*n || saved<Math.max(12,.35*n))continue
      if(!best||saved>best.saved)best={bar,shift,saved,i}
    }
  }
  if(!best)return null
  const sample=events.slice(best.i,best.i+32)
  const byTick=new Map(events.slice(0,best.i).map(e=>[e.start,e.pitch]))
  for(let lag=size;lag<=sample[0].start;lag+=size){
    if(sample.at(-1).start-lag>=best.bar*size)continue
    const matches=sample.filter(e=>byTick.get(e.start-lag)===e.pitch-best.shift)
    if(matches.length>=sample.length*.65 && new Set(matches.map(e=>e.pitch%12)).size>=4){
      return {bar:best.bar,shift:best.shift,key:(key+best.shift+12)%12}
    }
  }
  return null
}

export function quantize(track) {
  const {meter,bpm,notes,key,grid,offset,simple}=track
  const unit=4/grid
  const lead=(track.pickup||0)*2
  const tick=s=>Math.max(0,Math.round((s-offset)*bpm*grid/60)*unit+lead)
  const size=4*meter
  const events=[]
  notes.forEach(([a,b,pitch],idx)=>{
    if(simple&&track.skip?.has(idx))return
    const start=tick(a), end=Math.max(tick(b),start+unit)
    const last=events.at(-1)
    if (last?.start===start) {
      if (b-a<last.duration) return
      events.pop()
    }
    events.push({idx,start,end,pitch,duration:b-a})
  })
  const bars=[]
  const change=simple?finalRepeat(events,key,size):null
  function append(start,end,idx,pitch) {
    const shift=change&&start>=change.bar*size?change.shift:0
    const [number,dots,sharp]=pitch ? degree(pitch-shift-(track.harp?12:0),key):[0,0,false]
    for(let t=start;t<end;) {
      const bar=Math.floor(t/size)
      const remaining=end-t
      const continuation=t!==start && !!pitch
      const barRest=simple && !pitch && t%size===0 && remaining>=size
      let len
      if(barRest){
        len=size
      }else if(simple){
        // Split only at a barline. A dotted numeral can carry the half beat
        // before any whole-beat extensions, even when it starts off the beat.
        const span=Math.min(remaining,size-t%size)
        len=!continuation && span>=6 && span%4===2 ? 6 : Math.min(span,4)
      }else{
        len=Math.min(remaining,4-t%4)
        if(pitch && t%4===0 && remaining===6 && t%size+6<=size) len=6
      }
      const hold=continuation && (simple || (len===4 && t%size!==0 && t-start>=4))
      const tied=continuation && !hold
      if (!bars[bar]) bars[bar]=[]
      bars[bar].push({text:barRest?'休 '+meter+' 拍':hold?'–':String(number),dots:hold?0:dots,sharp:!hold&&sharp,
        harp:track.harp,tab:track.harp&&pitch&&!continuation?harpTab(pitch):null,
        tied,dotted:len===3||len===6,lines:len===1?2:len<4?1:0,at:t%size,len,idx,t})
      t+=len
    }
  }
  let cursor=0
  events.forEach((event,i)=>{
    const next=events[i+1]
    if(next) {
      const gap=notes[next.idx][0]-notes[event.idx][1]
      const shortGap=simple ? gap<Math.min(.32,30/bpm) : gap<Math.min(.2,22/bpm)
      if (event.end>next.start || shortGap) event.end=next.start
    }
    if(cursor<event.start) append(cursor,event.start,-1,0)
    append(event.start,event.end,event.idx,event.pitch)
    cursor=event.end
  })
  append(cursor,Math.ceil(cursor/size)*size,-1,0)
  if(change)for(let i=change.bar;i<bars.length;i++)bars[i][0].localKey=change.key
  return {events,bars}
}

// SVG rows print at vector resolution and wrap only between measures.
export function drawRow(bars,start,count) {
  const row=bars.slice(start,start+count)
  const width=260*count+56
  const height=row[0][0].harp?119:94
  let out='<svg class="line" viewBox="0 0 '+width+' '+height+'" xmlns="http://www.w3.org/2000/svg" role="group" aria-label="第 '+(start+1)+' 小节起"><text x="10" y="53" fill="#95a59f" font-size="13" font-weight="500">'+String(start+1).padStart(2,'0')+'</text>'
  let previous=26
  row.forEach((bar,num)=>{
    const x0=42+260*num
    const key=bar[0].localKey
    if(key!=null && (num===0||row[num-1][0].localKey!==key)){
      out+='<text x="'+(x0+11)+'" y="15" fill="#126e58" font-size="16" font-weight="600">1 = '+keys[key]+'</text>'
    }
    const total=bar.reduce((sum,v)=>sum+Math.sqrt(v.len),0)
    let pos=x0+10
    for (let n=0;n<bar.length;n++) {
      const v=bar[n]
      const span=240*Math.sqrt(v.len)/total
      const cx=pos+span/2
      if(v.tied){
        const y=24-Math.max(0,v.dots)*4
        out+='<path class="tie" fill="none" stroke="currentColor" stroke-width="1.5" d="M'+previous+' '+y+' Q'+((cx+previous)/2)+' '+(y-14)+' '+cx+' '+y+'"/>'
      }
      previous=cx
      const barRest=v.idx===-1&&v.len>=8
      const w=Math.min(barRest?96:36,span-1)
      const scale=Math.min(1,span/(v.sharp?26:21))
      const label=v.text==='–'?(v.len===2?'延长半拍':'延长一拍'):(v.sharp?'升':'')+v.text+(v.tab?' '+v.tab.label:'')
      out+='<g class="symbol" data-tick="'+v.t+'" data-note="'+v.idx+'" transform="translate('+cx+' 47)" aria-label="'+label+'">'
      out+='<rect class="hit" x="'+(-span/2)+'" y="-38" width="'+span+'" height="76" fill="transparent"/>'
      out+='<rect class="lit" x="'+(-w/2)+'" y="-29" width="'+w+'" height="58" rx="8" fill="none"/>'
      if(v.tab){
        const color=!v.tab.available?'#9c5131':v.tab.air==='吹'?'#087356':'#3461a1'
        const scaleX=Math.min(1,(span-1)/(v.tab.label.length*9+8))
        out+='<text class="harpTab" y="54" font-size="17" text-anchor="middle" fill="'+color+'" transform="scale('+scaleX+' 1)">'+v.tab.label+'</text>'
      }
      out+='<g transform="scale('+scale+' 1)">'
      if(barRest)out+='<text x="0" y="6" fill="#677b73" font-size="17" text-anchor="middle">'+v.text+'</text>'
      else out+='<text x="0" y="10" fill="currentColor" font-size="28" text-anchor="middle" font-weight="500">'+v.text+'</text>'
      if(v.sharp) out+='<text x="-15" y="-3" fill="currentColor" font-size="16" font-weight="600">♯</text>'
      if(v.dotted) out+='<circle cx="13" cy="1" r="2" fill="currentColor"/>'
      for(let i=0;i<Math.abs(v.dots);i++) {
        const y=v.dots>0?-18-i*6:17+4*v.lines+i*6
        out+='<circle cx="0" cy="'+y+'" r="2" fill="currentColor"/>'
      }
      out+='</g>'
      for(let line=1;line<=v.lines;line++) {
        const connectsLeft=v.text!=='–' && bar[n-1]?.text!=='–' && bar[n-1]?.lines>=line && v.at%4!==0
        const connectsRight=v.text!=='–' && bar[n+1]?.text!=='–' && bar[n+1]?.lines>=line && (v.at+v.len)%4!==0
        const left=connectsLeft?span/2+.2:Math.min(10,span*.45)
        const right=connectsRight?span/2+.2:Math.min(10,span*.45)
        out+='<path d="M'+(-left)+' '+(11+line*4)+'H'+right+'" stroke="currentColor" stroke-width="1.6"/>'
      }
      out+='</g>'
      pos+=span
    }
    const end=x0+260
    out+='<path stroke="#35433f" stroke-width="1.45" d="M'+end+' 30v34"/>'
    if(start+num===bars.length-1) out+='<path stroke="#263631" stroke-width="4" d="M'+(end+6)+' 30v34"/>'
  })
  return out+'</svg>'
}

export function toMidi(track) {
  const {events}=quantize(track)
  const tempo=Math.round(60000000/track.bpm)
  const bytes=[0,255,81,3,tempo>>16,(tempo>>8)&255,tempo&255,0,255,88,4,track.meter,2,24,8]
  function delta(ticks) {
    let x=ticks*120
    const nums=[x&127]
    while((x>>=7)>0) nums.unshift(128|(x&127))
    bytes.push(...nums)
  }
  let prev=0
  for(const event of events) {
    delta(event.start-prev)
    bytes.push(0x90,event.pitch,90)
    delta(event.end-event.start)
    bytes.push(0x80,event.pitch,0)
    prev=event.end
  }
  bytes.push(0,255,47,0)
  const len=bytes.length
  return new Uint8Array([77,84,104,100,0,0,0,6,0,0,0,1,1,224,77,84,114,107,
    len>>>24,len>>>16,len>>>8,len,...bytes])
}

function indexAt(events,time) {
  let lo=0,hi=events.length
  while(lo<hi) {
    const mid=(lo+hi)>>1
    if(events[mid].start<=time)lo=mid+1
    else hi=mid
  }
  return lo-1
}

// Keep the score synthesizer on the same beat grid as its exported MIDI.
export function playingEvent(track,events,time) {
  const lead=(track.pickup||0)*2
  const tick=(time-track.offset)*track.bpm/15+lead+1e-7
  const active=events[indexAt(events,tick)]
  if(!active || active.end<=tick)return null
  return {idx:active.idx,end:track.offset+(active.end-lead)*15/track.bpm}
}

// A single note may cover several symbols, including dashes on the next line.
// Stretch those symbols over the recorded note. Only the synth plays the grid.
export function playbackTimeline(track,{bars},synth=false) {
  const {notes,bpm,offset}=track
  const tick=15/bpm, lead=(track.pickup||0)*2
  const symbols=bars.flat(), spans=[], measures=[], byTick=new Map()
  for(let i=0;i<symbols.length;){
    const {idx,t}=symbols[i]
    let j=i+1
    while(j<symbols.length && symbols[j].idx===idx)j++
    const last=symbols[j-1]
    const length=last.t+last.len-t
    let start=offset+(t-lead)*tick, end=start+length*tick
    if(!synth){
      if(idx>=0){
        [start,end]=notes[idx]
      }else{
        // Fit printed rests between real attacks, excluding any unscored intro.
        const before=notes[symbols[i-1]?.idx]?.[1]
        const after=notes[symbols[j]?.idx]?.[0]
        start=before??(after-length*tick)
        end=after??(start+length*tick)
      }
    }
    const position=x=>start+(x-t)/length*(end-start)
    for(let k=i;k<j;k++){
      const v=symbols[k]
      const span={idx,t:v.t,start:position(v.t),end:position(v.t+v.len),noteEnd:end}
      spans.push(span)
      byTick.set(v.t,span)
      if(v.at===0)measures.push(span)
    }
    i=j
  }
  return {
    at(time){
      // HTML media seeks can round down to the preceding microsecond.
      const t=time+.000001
      const span=spans[indexAt(spans,t)]
      return span && t<span.end ? span : null
    },
    timeAtTick:t=>byTick.get(t)?.start,
    range(a,b){
      const first=byTick.get(Math.min(a,b)), last=byTick.get(Math.max(a,b))
      if(!first||!last)return null
      const start=Math.max(0,first.start)
      const end=Math.min(track.duration??Infinity,last.end)
      return end>start?{start,end}:null
    },
    jump(time,direction){
      const end=spans.at(-1).end
      if(time+.000001>=end)return direction<0 ? measures.at(-1).start : track.duration??time
      const bar=indexAt(measures,time+.000001)+direction
      return bar<0 ? 0 : measures[bar]?.start??end
    }
  }
}
