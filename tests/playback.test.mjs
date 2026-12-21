import test from 'node:test'
import assert from 'node:assert/strict'
import {quantize, simplifiedTrack, playingEvent, playbackTimeline} from '../static/notation.mjs'

const song={bpm:120,offset:4,meter:4,pickup:0,grid:4,key:0,
  notes:[[4,4.27,60],[4.36,4.82,62],[4.91,7.12,64],[10.11,10.68,67]]}

test('recording follows detected attacks, including the gaps hidden by simplified spacing',()=>{
  for(const view of [song,simplifiedTrack(song)]){
    const notation=quantize(view)
    const timeline=playbackTimeline(view,notation)
    assert.equal(timeline.at(2),null)
    assert.equal(timeline.at(4.30),null)
    for(const e of notation.events){
      const [a,b]=song.notes[e.idx]
      assert.equal(timeline.timeAtTick(e.start),a)
      assert.equal(timeline.at(a).idx,e.idx)
      assert.equal(timeline.at(b-.001).idx,e.idx)
      assert.notEqual(timeline.at(b)?.idx,e.idx)
    }
  }
})

test('synth uses the MIDI grid, including pickup, ties and rests',()=>{
  for(const view of [song,simplifiedTrack({...song,pickup:3})]){
    const notation=quantize(view)
    const score=playbackTimeline(view,notation,true)
    for(let i=0;i<1400;i++){
      const t=i/100
      const audible=playingEvent(view,notation.events,t)
      assert.equal(score.at(t)?.idx??-1,audible?.idx??-1)
      if(audible)assert.ok(Math.abs(score.at(t).noteEnd-audible.end)<1e-6)
    }
  }
})

test('click and highlight agree on continuations, rests, and bar jumps in both modes',()=>{
  for(const view of [{...song,pickup:1},simplifiedTrack({...song,pickup:3})]){
    const notation=quantize(view)
    for(const synth of [true,false]){
      const timeline=playbackTimeline(view,notation,synth)
      for(const v of notation.bars.flat()){
        const time=timeline.timeAtTick(v.t)
        assert.equal(timeline.at(time).t,v.t)
      }
      const measures=notation.bars.map(bar=>timeline.timeAtTick(bar[0].t))
      assert.equal(timeline.jump(0,1),measures[0])
      assert.equal(timeline.jump(measures[0]+.05,1),measures[1])
      assert.equal(timeline.jump(measures[1],-1),measures[0])
      assert.equal(timeline.jump(20,-1),measures.at(-1))
      assert.ok(timeline.jump(20,1)>=20)
      assert.equal(timeline.at(8).idx,-1)
    }
  }
})

test('a dropped grace note cannot start the surviving numeral early',()=>{
  const view=simplifiedTrack({...song,notes:[[4,4.07,64],[4.08,4.6,65],[4.6,5,66]]})
  const notation=quantize(view)
  assert.equal(notation.events[0].idx,1)
  const timeline=playbackTimeline(view,notation)
  assert.equal(timeline.at(4.04),null)
  assert.equal(timeline.at(4.08).idx,1)
  assert.equal(timeline.timeAtTick(0),4.08)
})

test('practice loop includes the last symbol, orders clicks and clamps pickups and trailing rests',()=>{
  const view={...song,duration:10.7}
  const score=quantize(view)
  for(const synth of [false,true]){
    const tl=playbackTimeline(view,score,synth)
    assert.equal(typeof tl.range,'function')
    const symbols=score.bars.flat(), a=symbols[1], b=symbols[3]
    const pair=tl.range(b.t,a.t)
    assert.equal(pair.start,tl.timeAtTick(a.t))
    assert.ok(Math.abs(pair.end-tl.timeAtTick(symbols[4].t))<1e-6)
    assert.deepEqual(pair,tl.range(a.t,b.t))
    assert.ok(tl.range(a.t,a.t).end>pair.start)
    assert.equal(tl.range(a.t,symbols.at(-1).t).end,view.duration)
    assert.equal(tl.range(9999,b.t),null)
  }
  const short={...view,notes:[[0,.4,60]],offset:0,pickup:2}
  assert.equal(playbackTimeline(short,quantize(short)).range(0,4).start,0)
})
