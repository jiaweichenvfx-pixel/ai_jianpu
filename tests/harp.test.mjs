import test from 'node:test'
import assert from 'node:assert/strict'
import * as score from '../static/notation.mjs'

test('C Richter tab distinguishes blow/draw, bends, unavailable notes and middle C scale',()=>{
  assert.equal(typeof score.harpTab,'function')
  const label=midi=>score.harpTab(midi).label
  assert.deepEqual([72,74,76,77,79,81,83,84].map(label),['4吹','4吸','5吹','5吸','6吹','6吸','7吸','7吹'])
  assert.deepEqual([61,65,66,68,69,70,73,80,87,90,94,95].map(label),
    ['1吸′','2吸″','2吸′','3吸‴','3吸″','3吸′','4吸′','6吸′','8吹′','9吹′','10吹″','10吹′'])
  for(const midi of [59,97,63,75,78,82,85,92])assert.equal(score.harpTab(midi).available,false)
  assert.equal(label(67),'3吹')
  assert.equal(label(96),'10吹')
})

test('C practice moves the entire tune into a playable register and keeps rhythm and originals',()=>{
  assert.equal(typeof score.forHarp,'function')
  const track={meter:4,key:9,grid:4,bpm:120,offset:0,notes:[57,59,61,62,64,66,68,69].map((n,i)=>[i*.5,i*.5+.43,n])}
  const old=structuredClone(track)
  const view=score.forHarp(score.simplifiedTrack(track))
  assert.deepEqual(track,old)
  assert.equal(view.key,0)
  assert.equal(view.shift,15)
  assert.deepEqual(view.notes.map(n=>n[2]),[72,74,76,77,79,81,83,84])
  const {bars,events}=score.quantize(view)
  assert.deepEqual(events.map(e=>e.start),score.quantize(track).events.map(e=>e.start))
  assert.equal(events[0].pitch,72)
  const row=score.drawRow(bars,0,2)
  assert.match(row,/4吹/)
  assert.match(row,/7吸/)
  assert.doesNotMatch(score.drawRow(score.quantize(track).bars,0,2),/4吹/)
  assert.ok(score.toMidi(view).includes(84))
})
