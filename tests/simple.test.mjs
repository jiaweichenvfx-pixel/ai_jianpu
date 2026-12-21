import test from 'node:test'
import assert from 'node:assert/strict'
import * as music from '../static/notation.mjs'

const tune={meter:4,key:0,grid:4,bpm:120,offset:0}
const simple=t=>music.quantize(music.simplifiedTrack(t))

test('simplified singing skips isolated, far out-of-range detections but keeps original indices',()=>{
  const notes=Array.from({length:48},(_,i)=>[i*.5,(i+1)*.5,60+i%5])
  notes[0][2]=36
  notes[24][2]=86
  notes[47][2]=35
  const track={...tune,mode:'singing',notes}
  const original=structuredClone(track)
  const view=music.simplifiedTrack(track)
  const sheet=music.quantize(view)
  assert.deepEqual(sheet.events.map(e=>e.idx),notes.map((_,i)=>i).filter(i=>![0,24,47].includes(i)))
  assert.equal(music.playbackTimeline(view,sheet).timeAtTick(sheet.events[0].start),.5)
  assert.equal(music.playbackTimeline(view,sheet).at(12.1)?.idx,-1)
  assert.equal(music.quantize(track).events.length,48)
  assert.deepEqual(track,original)
  assert.equal(simple({...track,mode:'melody'}).events.length,48)
  assert.equal(simple({...track,notes:notes.slice(0,10)}).events.length,10)
  notes[1][2]=37
  notes[24][2]=74
  notes[47][2]=73
  assert.equal(simple(track).events.length,48)
})

test('an offbeat attack crossing a beat stays a single numeral, with no arcs',()=>{
  const song={...tune,notes:[[0,.25,60],[.25,.75,62],[.75,1.5,64],[1.5,2,64]]}
  const original=structuredClone(song)
  const {bars,events}=simple(song)
  assert.deepEqual(bars.flat().map(v=>v.text),['1','2','3','3'])
  assert.deepEqual(bars.flat().map(v=>v.len),[2,4,6,4])
  assert.equal(bars[0][2].dotted,true)
  assert.equal(events.length,4)
  assert.doesNotMatch(music.drawRow(bars,0,4),/class="tie"/)
  assert.deepEqual(song,original)
  assert.ok(music.quantize(song).bars.flat().some(v=>v.tied))
})

test('one pitch per attack even across bars, keeping exact beats and octave marks',()=>{
  const t={...tune,notes:[[0,2.25,73],[2.25,2.5,73],[2.5,5,55]]}
  const {bars,events}=simple(t)
  assert.equal(bars.length,3)
  const all=bars.flat()
  assert.equal(all.filter(n=>n.sharp).length,2)
  assert.equal(all.filter(n=>n.text==='5').length,1)
  assert.equal(bars[1][0].text,'–')
  assert.equal(bars[1][0].len,2)
  assert.equal(bars[1][0].lines,1)
  assert.equal(bars[1][0].dots,0)
  assert.equal(bars[1][0].idx,0)
  assert.ok(all.every(n=>!n.tied))
  assert.equal(music.playingEvent(music.simplifiedTrack(t),events,2.12).idx,0)
  assert.equal(music.playingEvent(music.simplifiedTrack(t),events,2.26).idx,1)
})

test('align the eighth-note grid to a regular phrase despite an early first note',()=>{
  const notes=[[1,1.5,60], ...Array.from({length:36},(_,i)=>{
    const start=1.625+i*.25+(i%2?.01:-.01)
    return [start,start+.21,64]
  })]
  const t={...tune,notes,offset:1,pickup:1}
  const view=music.simplifiedTrack(t)
  const {bars,events}=music.quantize(view)
  assert.equal(events.length,notes.length)
  assert.equal(events[0].start,2)
  assert.equal(bars[0][0].text,'0')
  for(const e of events.slice(1))assert.ok(Math.abs(view.offset+(e.start-2)*15/view.bpm-notes[e.idx][0])<.04)
  assert.ok(music.toMidi(view).length>0)
})

test('short gaps close, long breaks remain, no cross-song changes or grid drift',()=>{
  const t={...tune,notes:[[0,.27,60],[.5,.75,60],[2,2.5,62]]}
  const {events,bars}=simple(t)
  assert.deepEqual(events.map(e=>[e.start,e.end]),[[0,4],[4,6],[16,20]])
  assert.ok(bars[0].some(v=>v.text==='0'))
  assert.equal(music.simplifiedTrack(t).offset,0)
  assert.equal(t.grid,4)
  assert.equal(music.quantize(t).events[0].end,2)
})

test('all simplified bars are complete, with one visible attack per event in every meter',()=>{
  for(const meter of [2,3,4])for(let pickup=0;pickup<meter*2;pickup++){
    const notes=Array.from({length:100},(_,i)=>[i*.547,i*.547+.12+(i%8)*.059,48+i%26])
    const t={...tune,meter,pickup,notes,bpm:107}
    const {events,bars}=simple(t)
    const all=bars.flat()
    assert.equal(all.filter(v=>v.idx!==-1&&v.text!=='–').length,events.length)
    for(const bar of bars)assert.equal(bar.reduce((sum,v)=>sum+v.len,0),meter*4)
    for(const e of events)assert.equal(all.filter(v=>v.idx===e.idx).reduce((sum,v)=>sum+v.len,0),e.end-e.start)
    assert.ok(all.every(v=>v.lines<2&&!v.tied&&[2,4,6].includes(v.len)))
  }
})

test('a full bar of silence is one rest, still occupying its true length',()=>{
  const {bars}=simple({...tune,notes:[[0,1,60],[4,4.5,62]]})
  assert.equal(bars[1].length,1)
  assert.equal(bars[1][0].idx,-1)
  assert.equal(bars[1][0].len,16)
  assert.match(music.drawRow(bars,0,4),/休 4 拍/)
})

test('a clearly raised final repeat gets a new key label without changing pitch or playback',()=>{
  const phrase=Array.from({length:32},(_,i)=>[60,62,64,67,69,67,64,62][i%8])
  const song={...tune,notes:[...phrase,...phrase.map(p=>p+1)].map((p,i)=>[i*.25,(i+1)*.25,p])}
  const {events,bars}=simple(song)
  assert.deepEqual(events.map(e=>e.pitch),song.notes.map(n=>n[2]))
  assert.equal(bars.flat().filter(n=>n.sharp).length,0)
  assert.match(music.drawRow(bars,4,4),/1 = D♭/)
  assert.deepEqual(bars[4].map(v=>v.text),bars[0].map(v=>v.text))
  assert.doesNotMatch(music.drawRow(music.quantize(song).bars,4,4),/1 = D♭/)
  const unrelated={...song,notes:song.notes.map(([a,b,p],i)=>[a,b,i<32?p:61])}
  assert.equal(simple(unrelated).bars[4][0].sharp,true)
})
