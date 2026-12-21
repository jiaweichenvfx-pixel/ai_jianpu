import test from 'node:test'
import assert from 'node:assert/strict'
import {compare} from '../validation/compare.mjs'

const track={bpm:120,meter:4,key:0,grid:4,offset:1,pickup:3,
  notes:[[1,1.25,60],[1.25,1.5,60],[1.5,2,62],[2.5,3,72]]}
const reference={bpm:120,origin:0,segments:[['all',2,7]],
  // Absolute quarter-note positions, MIDI pitch, duration in quarter notes.
  notes:[[2,60,.5],[3,62,.5],[5,60,1]]}

test('one-to-one scoring handles pickup, repeats, octave error and duration separately',()=>{
  assert.deepEqual(compare(track,reference).total,
    {ref:3,got:4,pitch:2,onset:3,both:2,duration:1})
})
test('tempo conversion and onset tolerance use reference beats',()=>{
  const ref={...reference,bpm:60,notes:[[1.25,60,.25]],segments:[['all',1,2]]}
  const shifted={...track,notes:track.notes.slice(0,1)}
  assert.equal(compare(shifted,ref).total.both,1)
  assert.equal(compare(shifted,ref,.125).total.both,0)
})
test('order, shared time boundaries and grid collisions count each attack only once',()=>{
  const ref={...reference,segments:[['a',2,3],['b',3,5]],notes:[[2,62,1],[3,60,1]]}
  const shifted={...track,notes:[[1,1.02,62],[1.02,1.45,60],[1.5,2,62]]}
  const stats=compare(shifted,ref)
  assert.equal(stats.total.got,2)
  assert.equal(stats.total.pitch,0)
  assert.equal(compare(shifted,{...ref,segments:[['both',2,5]]}).total.pitch,1)
})
