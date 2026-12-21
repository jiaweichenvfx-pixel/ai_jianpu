import {test} from 'node:test'
import assert from 'node:assert/strict'
import {existsSync} from 'node:fs'
const hasEngine = existsSync('static/notation.mjs')
const engine = hasEngine && await import('../static/notation.mjs')
const tune = {key:0, bpm:120, meter:4, grid:4, offset:0,
  notes:[[0,.25,60],[.25,.375,61],[.375,.5,62],[.5,1.5,72],[2,2.75,55],[2.75,3,60]]}
test('movable do and octave placement',()=>{
  assert.ok(hasEngine)
  assert.deepEqual(engine.degree(60,0),[1,0,false])
  assert.deepEqual(engine.degree(61,0),[1,0,true])
  assert.deepEqual(engine.degree(60,5),[5,-1,false])
  assert.deepEqual(engine.degree(72,0),[1,1,false])
  assert.deepEqual(engine.degree(59,11),[1,0,false])
})
test('time values, dotted duration, rests and holds',()=>{
  assert.ok(hasEngine)
  let {bars}=engine.quantize(tune)
  assert.equal(bars.length,2)
  assert.deepEqual(bars[0].map(x=>x.text),['1','1','2','1','–','0'])
  assert.deepEqual(bars[0].map(x=>x.lines),[1,2,2,0,0,0])
  assert.equal(bars[1][0].dots,-1)
  assert.equal(bars[1][0].dotted,true)
  for (let bar of bars) assert.equal(bar.reduce((a,x)=>a+x.len,0),16)
  assert.match(engine.drawRow(bars,0,4),/data-note="3"/)
})
test('short notes colliding on the grid do not break measure length',()=>{
  assert.ok(hasEngine)
  const {bars}=engine.quantize({...tune, meter:3, notes:[[0,.04,57],[.04,.29,59],[.3,2.72,70]]})
  assert.equal(bars.length,2)
  assert.equal(bars[0][0].text,'7')
  for (let bar of bars) assert.equal(bar.reduce((a,x)=>a+x.len,0),12)
})
test('export is a standard MIDI file',()=>{
  assert.ok(hasEngine)
  const midi = engine.toMidi(tune)
  assert.equal(String.fromCharCode(...midi.slice(0,4)),'MThd')
  assert.equal(String.fromCharCode(...midi.slice(14,18)),'MTrk')
  assert.strictEqual(new DataView(midi.buffer).getUint32(18), midi.length-22)
  assert.deepEqual(Array.from(midi.slice(-3)),[255,47,0])
})
test('a pickup adds initial rests, sustain across the beat has no fractional dash',()=>{
  const {bars}=engine.quantize({...tune,pickup:1,notes:[[0,.5,60],[.5,1.375,62]]})
  assert.equal(bars[0][0].text,'0')
  assert.equal(bars[0][0].len,2)
  assert.ok(bars[0].every(x=>x.text!=='–'||x.len===4))
  assert.match(engine.drawRow(bars,0,4),/class="tie"/)
})
test('synth follows displayed note lengths, including rests and notes merged by rounding',()=>{
  const track={...tune,grid:2,pickup:1,offset:.1,notes:[[.1,.13,60],[.13,.39,63],[.86,1.12,64]]}
  const {events}=engine.quantize(track)
  assert.equal(events.length,2)
  assert.equal(engine.playingEvent(track,events,.12).idx,1)
  assert.equal(engine.playingEvent(track,events,.12).end,.35)
  assert.equal(engine.playingEvent(track,events,.55),null)
  assert.equal(engine.playingEvent(track,events,.92).idx,2)
})
