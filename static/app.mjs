import {keys,quantize,simplifiedTrack,drawRow,toMidi,playbackTimeline,forHarp} from './notation.mjs'
import {mountImports} from './imports.mjs'
import {mountStudio} from './studio.mjs'
import {landscape} from './landscape.mjs'

const $=id=>document.getElementById(id)
const phoneMode=document.documentElement.hasAttribute('data-phone')
const remoteMode=document.documentElement.hasAttribute('data-remote')
const offline=document.documentElement.hasAttribute('data-offline')
let localMedia={}
const icon=name=>'<svg class="icon '+name+'" aria-hidden="true"><use href="/icons.svg#'+name+'"/></svg>'
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'","&#39;")
const link=(url,name)=>/^https?:\/\//i.test(url)?'<a target="_blank" rel="noopener noreferrer" href="'+esc(url)+'">'+esc(name)+'</a>':esc(name)
const fmt=time=>[Math.floor(time/60),Math.floor(time%60)].map(n=>String(n).padStart(2,'0')).join(':')
const endpoint=id=>'/api/tracks/'+encodeURIComponent(id)
const playbackURL=(id,channel)=>remoteMode?localMedia[channel==='vocals'?'vocals':'audio']:endpoint(id)+'/playback/'+(channel==='vocals'?'vocals':'audio')
const audio=$('audio'), modal=$('dialog'), pop=$('popover'), sheet=$('score')
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))
const arrow=icon('chevron-down')
let song, notation, selection=-1, editing=false, synth=false, mute=false, following=true, zoom=0
let scoreTrack, timeline, symbols, simple=true
let harp=false
let undo=[],redo=[],current=-1,hot=null, displayedBars=0, toastTimer, busy=false
let saving=Promise.resolve()
document.querySelectorAll('[data-icon]').forEach(el=>{el.outerHTML=icon(el.dataset.icon)})
$('scenery').innerHTML=landscape()

// Transfer counters come from the phone itself. No polling over the relay.
function watchTransfer(label,bar,upload=false){
  let stopped=false
  async function update(){
    if(stopped||!label?.isConnected)return
    try{
      const {channel,done,total}=await api('/api/transfer')
      if(stopped||!label.isConnected)return
      if(total){
        const title=channel==='upload'?'正在发送文件':channel==='vocals'?'正在保存人声':'正在保存原音'
        label.textContent=upload&&done===total?'正在等待 Mac 确认接收…':
          title+'　'+(done/1048576).toFixed(1)+' / '+(total/1048576).toFixed(1)+' MB'
        bar.max=100
        bar.value=100*done/total
      }
    }catch{}
    setTimeout(update,550)
  }
  setTimeout(update,300)
  return ()=>{stopped=true}
}
async function api(url,options={}){
  let res
  if(remoteMode&&options.method==='POST'){
    // WebView exposes headers to the native resource handler. Only pass metadata
    // here. The native picker supplies the actual file descriptor.
    const form=options.body
    let payload=form
    if(form instanceof FormData){
      const {file,...fields}=Object.fromEntries(form)
      payload=JSON.stringify({...fields,name:file.name,size:file.size})
    }
    options={method:'POST',headers:{'X-Shipu-Body':encodeURIComponent(payload)}}
  }
  try{res=await fetch(url,options)}catch{throw new Error(remoteMode?'暂时无法连接 Mac，请重试或返回离线练习。':phoneMode?'与 Mac 的连接中断，请检查 Wi-Fi 和手机连接开关。':'无法连接本机服务，请重新启动拾谱。')}
  if(res.status===404&&url==='/api/phone')throw new Error('请从 Mac 菜单栏退出并重新打开拾谱，启用新版手机连接。')
  const body=await res.json()
  if(!res.ok) throw new Error(typeof body.detail==='string'?body.detail:'请求失败，请检查输入后重试。')
  return body
}
function send(url,data,method='POST'){
  return api(url,{method,body:JSON.stringify(data),headers:{'Content-Type':'application/json'}})
}
function toast(text){
  $('toast').textContent=text
  $('toast').hidden=false
  clearTimeout(toastTimer)
  toastTimer=setTimeout(()=>$('toast').hidden=true,3100)
}
function dialog(title,body,locked=false){
  cancelBreath()
  busy=locked
  $('close').hidden=locked
  modal.querySelector('h2').textContent=title
  $('content').innerHTML=body
  if(!modal.open)modal.showModal()
  modal.scrollTop=0
}
function failure(err){
  dialog('暂时无法完成','<p>'+esc(err.message)+'</p><button class="secondary" id="ok">知道了</button>')
  $('ok').onclick=()=>modal.close()
}
modal.oncancel=e=>{if(busy)e.preventDefault()}
modal.onclose=()=>{if(!modal.open)busy=false}
$('close').onclick=()=>modal.close()
modal.onclick=e=>{
  if(e.target!==modal||busy)return
  const {left,right,top,bottom}=modal.getBoundingClientRect()
  if(e.clientX<left||e.clientX>right||e.clientY<top||e.clientY>bottom)modal.close()
}
function menu(button,body,choose){
  pop.innerHTML=body
  pop.showPopover()
  const b=button.getBoundingClientRect()
  pop.style.left=Math.max(6,Math.min(innerWidth-pop.offsetWidth-8,b.left))+'px'
  pop.style.top=Math.max(6,b.bottom+pop.offsetHeight+10>innerHeight?b.top-pop.offsetHeight-8:b.bottom+7)+'px'
  pop.onclick=e=>{
    const target=e.target.closest('button')
    if(target){pop.hidePopover();choose(target)}
  }
}
const choice=(name,value,title,on)=>'<button data-'+name+'="'+value+'" class="'+(on?'chosen':'')+'">'+title+(on?icon('check'):'')+'</button>'
function config(field,values,labels,caption){
  return '<p>'+caption+'</p>'+values.map((x,i)=>choice(field,x,labels[i],song[field]===x)).join('')
}
function change(update){
  if(Object.keys(update).some(k=>['bpm','meter','pickup','grid','notes'].includes(k)))endPractice()
  Object.assign(song,update)
  const id=song.id
  if(id!=='demo'&&!phoneMode){
    saving=saving.then(()=>send(endpoint(id),update,'PATCH')).catch(err=>toast('保存失败，'+err.message))
  }
  draw()
}

function onDesk(isDesk){
  $('desk').hidden=!isDesk
  $('collection').hidden=isDesk
  $('studio').classList.toggle('active',isDesk)
  $('library').classList.toggle('active',!isDesk)
  if(isDesk&&song)requestAnimationFrame(()=>{draw();drawWave()})
  window.scrollTo(0,0)
}
async function load(id,view){
  endPractice()
  audio.pause()
  await saving
  let stopTransfer,data
  if(remoteMode&&!offline){
    dialog('同步到手机','<p id="syncStage">正在读取曲谱…</p><progress id="syncBar"></progress><p class="meta">保存曲谱和音频后就可以离线练习。请保留此页。</p>',true)
    stopTransfer=watchTransfer($('syncStage'),$('syncBar'))
  }
  try{data=await api(endpoint(id))}finally{stopTransfer?.()}
  if(remoteMode){
    const media={}
    try{
      for(const channel of data.hasVocals?['audio','vocals']:['audio']){
        const res=await fetch(endpoint(id)+'/'+channel)
        if(!res.ok)throw new Error('音频未保存完整，请重新打开。')
        media[channel]=URL.createObjectURL(await res.blob())
      }
    }catch(err){Object.values(media).forEach(url=>URL.revokeObjectURL(url));throw err}
    Object.values(localMedia).forEach(url=>URL.revokeObjectURL(url))
    localMedia=media
    if(!offline){modal.close();toast('已保存到手机，可离线练习')}
  }
  rack?.reset()
  song=data
  simple=(view||localStorage.getItem('shipu.view.'+id))!=='original'
  localStorage.setItem('shipu.current',id)
  editing=false;selection=-1;undo=[];redo=[]
  harp=view==='harp'||(!view&&localStorage.getItem('shipu.harp.'+id)==='on')
  stopClock()
  notation=timeline=null
  audio.src=playbackURL(id,'original')
  audio.playbackRate=speed
  $('duration').textContent=fmt(song.duration)
  $('elapsed').textContent='00:00'
  $('badge').hidden=false
  $('badge').textContent=id==='demo'?'示例曲':song.mode==='midi'?'多轨 MIDI':song.mode==='practice'?'伴奏练习':song.hasVocals?'AI 人声分离':song.mode==='vocal'?'人声优先':'器乐旋律'
  $('vocals').hidden=!song.hasVocals
  $('retranscribe').hidden=true
  imports.ready.then(health=>{
    if(song.id===id)$('retranscribe').hidden=!health.singing||id==='demo'||!!song.hasVocals||song.mode==='midi'
  })
  $('rename').hidden=id==='demo'
  const s=song.source
  const credit=s?[link(s.link,s.provider),esc(s.creator),s.license?link(s.licenseUrl,s.license):''].filter(Boolean).join(' · '):''
  $('source').innerHTML=id==='demo'?'':(credit?'音频来自 '+credit+'　':'')+
    (song.clipStart?'片段起点 '+fmt(song.clipStart)+'　':'')+
    '<a href="'+endpoint(song.id)+'/audio" download="'+esc(song.title)+'.mp3">保存音频 MP3</a>'
  if(song.hasVocals){
    $('source').insertAdjacentHTML('beforeend','　<a href="'+endpoint(id)+'/vocals" download="'+esc(song.title)+' - 人声.mp3">保存人声 MP3</a>')
  }
  if(s?.method==='downie'){
    $('source').insertAdjacentHTML('beforeend','<button id="showDownload">'+icon('folder-open')+'查看原视频和 MP3</button>')
    $('showDownload').onclick=()=>send('/api/downie/'+(s.downloadId||id)+'/reveal',{}).catch(err=>toast(err.message))
  }
  $(harp&&song.mode!=='practice'?'synth':'original').click()
  onDesk(true)
  draw()
  drawWave()
  if(!phoneMode&&song.mode==='midi')rack.open()
}
function draw(){
  if(!song || $('desk').hidden)return
  $('songName').textContent=song.title
  $('songName').title=song.title
  $('key').innerHTML=(harp&&!editing?'原调 ':'1 = ')+keys[song.key]+arrow
  $('meter').innerHTML=song.meter+'/4'+arrow
  $('tempo').innerHTML='<span class="beat">♩</span> = '+song.bpm+arrow
  const simplified=simple&&!editing
  scoreTrack=simplified?simplifiedTrack(song):song
  if(harp&&!editing)scoreTrack=forHarp(scoreTrack)
  $('practice').disabled=$('harp').disabled=editing
  $('harp').setAttribute('aria-pressed',String(!!scoreTrack.harp))
  $('simple').setAttribute('aria-pressed',String(simplified))
  $('originalScore').setAttribute('aria-pressed',String(!simplified))
  $('simple').disabled=$('originalScore').disabled=editing
  $('printHeading').innerHTML='<h1>'+esc(song.title)+'</h1><p>'+scoreCaption(scoreTrack)+'</p>'
  notation=quantize(scoreTrack)
  showHarpGuide()
  timeline=playbackTimeline(scoreTrack,notation,synth)
  const {bars,events}=notation
  const shifted=bars.findIndex(bar=>bar[0].localKey!=null)
  $('keyChange').textContent=shifted<0?'':'第 '+(shifted+1)+' 小节起  1 = '+keys[bars[shifted][0].localKey]
  $('holdGuide').hidden=!simplified||!bars.some(bar=>bar.some(v=>v.text==='–'&&v.len===2))
  $('notationGuide').hidden=shifted<0&&$('holdGuide').hidden
  $('firstNote').hidden=timeline.timeAtTick(events[0].start)<3
  const defaultCount=scoreTrack.harp?Math.max(1,Math.min(4,Math.floor(sheet.clientWidth/308))):sheet.clientWidth<550?2:sheet.clientWidth<840?3:4
  displayedBars=Math.max(1,Math.min(6,defaultCount-zoom))
  const rows=[]
  for(let i=0;i<bars.length;i+=displayedBars) rows.push(drawRow(bars,i,displayedBars))
  sheet.innerHTML=rows.join('')
  symbols=new Map(Array.from(sheet.querySelectorAll('.symbol'),el=>[+el.dataset.tick,el]))
  $('out').disabled=displayedBars>=6
  $('in').disabled=displayedBars<=1
  $('zoom').textContent=Math.round(defaultCount/displayedBars*100)+'%'
  const omitted=scoreTrack.skip?.size
  $('stats').textContent=bars.length+' 小节　·　'+events.length+' 个音符'+(omitted?'　·　已略去 '+omitted+' 个孤立音':'')
  paintRange()
  $('edit').classList.toggle('on',editing)
  $('edit').innerHTML=editing?icon('check')+'完成':icon('pencil-line')+'编辑'
  $('editor').hidden=!editing
  hot=null;current=-2
  highlight()
  editControls()
}
function scoreCaption(t){
  return '1 = '+keys[t.key]+'　　 '+t.meter+'/4　　 ♩ = '+t.bpm+(t.simple?'　　 极简':'')+(t.harp?'　　 C 调十孔 · 4吹为中音 1':'')
}
function showHarpGuide(){
  const guide=$('harpGuide')
  guide.hidden=!scoreTrack?.harp
  if(guide.hidden)return
  const shift=scoreTrack.shift
  const unavailable=notation.bars.flat().filter(s=>s.tab&&!s.tab.available).length
  guide.innerHTML='<strong>十孔 · 1 = C</strong><span><b>4吹</b> 中音 1　<em>4吸</em> 中音 2　′ 压半音</span>'+
    '<span>'+(synth?'简谱试听':rack?.active()?((song.key+rack.pitch()+12)%12===0?'混音为 C 调，可跟吹':'请在混音台选「C 调口琴伴奏」'):song.key===0?'原音为 C 调，可跟吹':'原音 / 人声未移调，跟吹请选「简谱」')+
    (shift?'　谱面'+(shift>0?'升':'降')+Math.abs(shift)+' 个半音':'')+'</span>'+
    (unavailable?'<span>'+unavailable+' 个音超出常规吹吸和压音范围</span>':'')
}
$('harp').onclick=()=>{
  if(!song||editing)return
  harp=!harp
  localStorage.setItem('shipu.harp.'+song.id,harp?'on':'off')
  silence()
  draw()
  if(harp&&song.mode!=='practice'&&!(rack?.active()&&(song.key+rack.pitch()+12)%12===0))setAudio('synth')
}
function editControls(){
  if(!editing)return
  sheet.querySelectorAll('.selected').forEach(e=>e.classList.remove('selected'))
  const note=song.notes[selection]
  $('current').textContent=note?fmt(note[0])+'　'+keys[note[2]%12]+(Math.floor(note[2]/12)-1):'编辑原谱 · 点击音符开始校对'
  for(const id of ['lower','higher','removeNote','divide','join'])$(id).disabled=!note
  if(note){
    $('lower').disabled=note[2]<=21
    $('higher').disabled=note[2]>=108
    $('removeNote').disabled=song.notes.length<2
    $('divide').disabled=note[1]-note[0]<.09
    $('join').disabled=selection>=song.notes.length-1
    sheet.querySelectorAll('[data-note="'+selection+'"]').forEach(e=>e.classList.add('selected'))
  }
  $('undo').disabled=!undo.length
  $('redo').disabled=!redo.length
}
function setScoreMode(value){
  if(!song||editing||simple===value)return
  endPractice()
  simple=value
  localStorage.setItem('shipu.view.'+song.id,simple?'simple':'original')
  silence()
  draw()
}
$('simple').onclick=()=>setScoreMode(true)
$('originalScore').onclick=()=>setScoreMode(false)
$('edit').onclick=()=>{
  endPractice()
  editing=!editing
  $('practice').disabled=editing
  if(editing)audio.pause()
  if(!editing&&undo.length)toast(song.id==='demo'?'示例曲的修改仅在本次打开时有效':'已保存到我的曲谱')
  selection=-1
  draw()
}
$('finishEdit').onclick=()=>$('edit').click()
function revise(fn){
  const notes=song.notes.map(n=>n.slice())
  undo.push(song.notes)
  if(undo.length>60)undo.shift()
  redo=[]
  fn(notes,selection)
  change({notes})
  if(notes[selection])beep(notes[selection][2],.38)
}
$('higher').onclick=()=>revise((arr,i)=>arr[i][2]++)
$('lower').onclick=()=>revise((arr,i)=>arr[i][2]--)
$('divide').onclick=()=>revise((arr,i)=>{
  const [a,b,p]=arr[i]
  arr.splice(i,1,[a,(a+b)/2,p],[(a+b)/2,b,p])
})
$('join').onclick=()=>revise((arr,i)=>{arr[i][1]=arr[i+1][1];arr.splice(i+1,1)})
$('removeNote').onclick=()=>revise((arr,i)=>{arr.splice(i,1);selection=-1})
function restore(from,to){
  if(from.length){selection=-1;to.push(song.notes);change({notes:from.pop()})}
}
$('undo').onclick=()=>restore(undo,redo)
$('redo').onclick=()=>restore(redo,undo)
$('out').onclick=()=>{zoom--;draw()}
$('in').onclick=()=>{zoom++;draw()}
$('zoom').onclick=()=>{zoom=0;draw()}
$('key').onclick=()=>menu($('key'),'<p>选择调号</p><div class="keypad">'+keys.map((k,i)=>'<button data-key="'+i+'" class="'+(i===song.key?'chosen':'')+'">'+k+'</button>').join('')+'</div>',el=>change({key:+el.dataset.key}))
$('meter').onclick=()=>menu($('meter'),config('meter',[2,3,4],['2/4','3/4','4/4'],'选择拍号'),el=>change({meter:+el.dataset.meter,pickup:(song.pickup||0)%(2*Number(el.dataset.meter))}))
const delayKey='shipu.highlightDelay', delayStep=25, delayLimit=500
const clampDelay=ms=>Math.max(-delayLimit,Math.min(delayLimit,Math.round(ms/delayStep)*delayStep||0))
const delayText=ms=>(ms<0?'提前 ':ms>0?'延后 ':'')+Math.abs(ms)+' 毫秒'
let highlightDelay=clampDelay(Number(localStorage.getItem(delayKey)))
function showTiming(){
  $('settings').classList.toggle('adjusted',highlightDelay!==0)
  $('settings').title='节奏设置与跟谱微调'+(highlightDelay?' · 高亮'+delayText(highlightDelay):'')
}
function setDelay(ms){
  highlightDelay=clampDelay(ms)
  localStorage.setItem(delayKey,highlightDelay)
  showTiming()
  highlight()
  toast(highlightDelay?'高亮'+delayText(highlightDelay):'已恢复默认跟谱时间')
}
showTiming()
$('settings').onclick=()=>{
  const options=Array.from({length:song.meter*2},(_,n)=>'<option value="'+n+'">第 '+(Math.floor(n/2)+1)+' 拍'+(n%2?'后半拍':'')+'</option>').join('')
  dialog('节奏设置','<label class="field">最短音符时值<select id="grid"><option value="2">八分音符</option><option value="4">十六分音符</option></select></label>'+
    (scoreTrack.simple?'<p>极简按八分音符显示。切回「原谱」可调整最短时值。</p>':'')+
    '<label class="field">首音位置<select id="pickup">'+options+'</select></label>'+
    '<p>旋律从弱拍开始时，可以在首音前补入休止符，让后面的小节线对齐强拍。</p>'+
    '<div class="timing"><div class="sectionHeading"><label for="highlightDelay">跟谱微调</label>'+
    '<output id="delayValue" for="highlightDelay"></output><button id="resetDelay">归零</button></div>'+
    '<div class="delaySlider">提前<input type="range" id="highlightDelay" min="-'+delayLimit+'" max="'+delayLimit+'" step="'+delayStep+'">延后</div>'+
    '<small>高亮比声音快就往右调。只调整播放时的高亮，对本浏览器中的所有曲谱生效。</small></div>'+
    '<button class="primary" id="settingsSave">应用</button>')
  const slider=$('highlightDelay')
  function updateDelay(){
    const text=delayText(+slider.value)
    $('delayValue').textContent=text
    slider.setAttribute('aria-valuetext',text)
    $('resetDelay').disabled=+slider.value===0
  }
  slider.value=highlightDelay
  slider.oninput=updateDelay
  $('resetDelay').onclick=()=>{slider.value=0;updateDelay()}
  updateDelay()
  $('pickup').value=song.pickup||0
  $('grid').value=scoreTrack.grid
  $('grid').disabled=!!scoreTrack.simple
  $('settingsSave').onclick=()=>{
    const settings={}
    if(+$('pickup').value!==(song.pickup||0))settings.pickup=+$('pickup').value
    if(!$('grid').disabled && +$('grid').value!==song.grid)settings.grid=+$('grid').value
    if(Object.keys(settings).length)change(settings)
    if(+slider.value!==highlightDelay)setDelay(+slider.value)
    modal.close()
  }
}
function form(title,body,submit){
  dialog(title,'<form id="fields">'+body+'<button type="submit" class="primary">确定</button></form>')
  $('fields').onsubmit=e=>{e.preventDefault();submit();modal.close()}
  $('value').select()
}
$('tempo').onclick=()=>form('调整速度','<label class="field">每分钟拍数（BPM）<input type="number" id="value" required min="30" max="240" step="0.1" value="'+song.bpm+'"></label><p>调整拍速会重新划分音符时值。原音的播放速度保持不变。</p>',()=>change({bpm:+$('value').value}))
$('rename').onclick=()=>form('重命名曲谱','<input class="textField" id="value" required maxlength="160" value="'+esc(song.title)+'">',()=>{const title=$('value').value.trim();if(title)change({title})})

// The media element is the only transport clock, including for score preview.
let ctx,voice,frame,speed=1
function silence(){
  if(voice){voice.stop();voice=null}
}
function beep(midi,duration){
  if(mute)return
  if(!ctx)ctx=new AudioContext()
  ctx.resume()
  silence()
  const osc=ctx.createOscillator(),gain=ctx.createGain(),now=ctx.currentTime
  osc.type='triangle'
  osc.frequency.value=440*2**((midi-69)/12)
  gain.gain.setValueAtTime(0,now)
  gain.gain.linearRampToValueAtTime(.24,now+.01)
  gain.gain.exponentialRampToValueAtTime(.15,now+duration*.78)
  gain.gain.linearRampToValueAtTime(0,now+duration)
  osc.connect(gain).connect(ctx.destination)
  osc.start(now)
  osc.stop(now+duration+.01)
  voice=osc
}
// Let the title and waveform scroll away, leaving only the controls pinned.
const player=$('player')
new ResizeObserver(()=>{
  $('desk').style.setProperty('--transport-height',$('transport').offsetHeight+'px')
}).observe($('transport'))
new ResizeObserver(([entry])=>{
  player.style.setProperty('--pin-top',-entry.target.offsetHeight+'px')
}).observe(player.querySelector('.playerInner'))

let followY=0
function setFollowing(enabled){
  following=enabled
  followY=window.scrollY
  $('follow').setAttribute('aria-pressed',String(enabled))
  $('followLabel').textContent=enabled?'自动跟谱':'恢复跟谱'
  $('follow').title=enabled?'关闭自动滚动，保留音符高亮':'回到当前音符并恢复自动滚动'
}
window.addEventListener('scroll',()=>{
  // Ignore scrolling requested by the score itself and small layout shifts.
  if(following&&!audio.paused&&!modal.open&&Math.abs(window.scrollY-followY)>8)setFollowing(false)
},{passive:true})
function followHighlight(requested=false){
  if(!requested&&!$('mixRack').hidden)return
  if(!following||!hot||(!requested&&audio.paused)||$('desk').hidden||modal.open||pop.matches(':popover-open'))return
  const rect=hot.getBoundingClientRect()
  const top=player.getBoundingClientRect().bottom+$('editor').offsetHeight
  if(rect.bottom>innerHeight-32||rect.top<top+6){
    const pinned=player.offsetHeight-player.querySelector('.playerInner').offsetHeight+$('editor').offsetHeight
    window.scrollBy({behavior:'instant',top:(rect.top+rect.bottom-innerHeight-pinned)/2})
    followY=window.scrollY
  }
}
function highlight(){
  if(!timeline)return
  const t=audio.currentTime
  const playing=frame!=null && !audio.paused && !audio.seeking
  if(synth && playing){
    const tone=timeline.at(t)
    const active=tone?.idx??-1
    if(active!==current){
      current=active
      silence()
      if(active>=0)beep(scoreTrack.notes[active][2],Math.max(.03,(tone.noteEnd-t)/audio.playbackRate))
    }
  }
  // Output latency is wall-clock time. Scale the visual offset only.
  const span=timeline.at(playing?t-highlightDelay*audio.playbackRate/1000:t)
  const item=span && symbols.get(span.t)
  if(item!==hot){
    hot?.classList.remove('now')
    hot=item
    hot?.classList.add('now')
    followHighlight()
  }
}
function drawWave(){
  if(!song || $('desk').hidden)return
  const canvas=$('waveform'), w=canvas.clientWidth, h=canvas.clientHeight
  const dpr=window.devicePixelRatio||1
  if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){
    canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr)
  }
  const g=canvas.getContext('2d')
  g.setTransform(dpr,0,0,dpr,0,0)
  g.clearRect(0,0,w,h)
  const pos=audio.currentTime/song.duration, peaks=song.peaks
  const count=Math.floor(w/4)
  g.lineCap='round';g.lineWidth=2.25
  for(let i=0;i<count;i++){
    const index=Math.floor(i/count*peaks.length)
    const x=i*w/count+2
    const half=Math.max(1.5,peaks[index]*h*.455)
    g.strokeStyle=i/count<=pos?'#f1fff2':'rgba(183,233,210,.68)'
    g.beginPath();g.moveTo(x,h/2-half);g.lineTo(x,h/2+half);g.stroke()
  }
  $('head').style.left=(pos*100)+'%'
  $('wave').setAttribute('aria-valuenow',Math.round(pos*100))
  $('elapsed').textContent=fmt(audio.currentTime)
}
function refresh(){
  rack?.clock(audio.currentTime)
  highlight()
  drawWave()
}
function animate(){
  if(repeatSection())return
  frame=requestAnimationFrame(animate)
  refresh()
}
function stopClock(){
  cancelAnimationFrame(frame)
  frame=null
  current=-2
  silence()
}
function startClock(){
  if(audio.paused||audio.seeking||frame!=null)return
  animate()
  followHighlight()
}
function seek(t){
  if(!song)return
  stopClock()
  audio.currentTime=Math.max(0,Math.min(song.duration,t))
  refresh()
}
sheet.onclick=e=>{
  const el=e.target.closest('.symbol')
  if(!el)return
  const i=+el.dataset.note
  if(practice&&!practice.bounds)return pickPoint(+el.dataset.tick)
  if(editing){audio.pause();selection=i;editControls()}
  locate(timeline.timeAtTick(+el.dataset.tick))
  if(i>=0&&audio.paused)beep(scoreTrack.notes[i][2],.4)
}
function scrub(e){
  const rect=$('wave').getBoundingClientRect()
  locate(song.duration*(e.clientX-rect.left)/rect.width)
}
$('wave').onpointerdown=e=>{$('wave').setPointerCapture(e.pointerId);scrub(e)}
$('wave').onpointermove=e=>{if($('wave').hasPointerCapture(e.pointerId))scrub(e)}
$('wave').onkeydown=e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft')locate(audio.currentTime+(e.key==='ArrowRight'?1:-1))}
$('play').onclick=()=>{
  if(!song)return
  if(breathTimer){cancelBreath();return}
  if(practice&&!practice.bounds)endPractice()
  if(!audio.paused)return audio.pause()
  if(!ctx)ctx=new AudioContext()
  ctx.resume()
  audio.play().catch(err=>{if(err.name!=='AbortError')toast('无法播放，请重新打开曲谱。')})
}
$('firstNote').onclick=()=>{
  endPractice()
  const first=timeline.timeAtTick(notation.events[0].start)
  // Leave a short lead-in so the first consonant and attack are audible.
  seek(first-.25)
  if(audio.paused)$('play').click()
}
audio.onplay=()=>{
  if(audio.paused)return
  followY=window.scrollY
  $('play').innerHTML=icon('pause')
  silence()
}
audio.onplaying=startClock
audio.onpause=()=>{
  if(!audio.paused)return
  stopClock()
  $('play').innerHTML=icon(breathTimer?'pause':'play')
  refresh()
}
audio.onwaiting=()=>{if(!audio.paused)stopClock()}
audio.onseeking=()=>{
  if(!audio.paused)stopClock()
  refresh()
}
audio.onseeked=()=>{
  refresh()
  if(audio.readyState>=HTMLMediaElement.HAVE_FUTURE_DATA)startClock()
}
audio.onloadedmetadata=()=>{audio.playbackRate=speed;refresh()}
audio.onended=()=>{if(!repeatSection())seek(0)}
audio.ontimeupdate=()=>{if(!audio.paused)repeatSection()}
function jump(direction){
  if(timeline)locate(timeline.jump(audio.currentTime,direction))
}
$('prev').onclick=()=>jump(-1)
$('next').onclick=()=>jump(1)
function setAudio(channel){
  if(!song)return
  silence()
  if(channel!=='mixed')rack?.unselect()
  $('mixed').hidden=channel!=='mixed'
  const wasSynth=synth
  synth=channel==='synth'
  if(notation)showHarpGuide()
  if(notation && wasSynth!==synth){
    timeline=playbackTimeline(scoreTrack,notation,synth)
    if(practice?.bounds){
      practice.bounds=timeline.range(practice.a,practice.b)
      if(!practice.bounds)endPractice()
      else{paintRange();seek(practice.bounds.start)}
    }
  }
  audio.muted=synth||mute
  const src=channel==='mixed'?rack.source():playbackURL(song.id,channel)
  if(!synth&&audio.getAttribute('src')!==src){
    const t=audio.currentTime, playing=!audio.paused
    stopClock()
    audio.src=src
    audio.playbackRate=speed
    audio.currentTime=t
    if(playing)audio.play().catch(err=>{if(err.name!=='AbortError')toast('切换音轨失败，请检查音频文件。')})
  }
  for(const id of ['original','vocals','synth','mixed']){
    $(id).classList.toggle('on',id===channel)
    $(id).setAttribute('aria-pressed',String(id===channel))
  }
  $('volume').innerHTML=icon(mute?'volume-x':'volume-2')
  current=-2
  highlight()
}
for(const id of ['original','vocals','synth'])$(id).onclick=()=>setAudio(id)
$('volume').onclick=()=>{mute=!mute;setAudio(document.querySelector('.segment .on').id)}
function fullLoop(active){
  audio.loop=active
  $('loop').classList.toggle('on',active)
  $('loop').setAttribute('aria-pressed',String(active))
}
$('loop').onclick=()=>{endPractice();fullLoop(!audio.loop);toast(audio.loop?'已开启整曲循环':'已关闭整曲循环')}

// Store score ticks so switching to the synth can use its own beat grid.
let practice=null, breathTimer
function paintRange(){
  $('practicePanel').hidden=!practice
  $('practice').setAttribute('aria-pressed',String(!!practice))
  sheet.classList.toggle('picking',!!practice&&!practice.bounds)
  sheet.querySelectorAll('.inRange,.pointA,.pointB').forEach(el=>el.classList.remove('inRange','pointA','pointB'))
  if(!practice)return
  const {a,b,bounds}=practice
  $('pickAgain').hidden=a==null
  const from=1+Math.floor(a/(song.meter*4)),to=1+Math.floor(b/(song.meter*4))
  $('practiceText').textContent=bounds?'第 '+from+(from===to?'':'–'+to)+' 小节 · '+(bounds.end-bounds.start).toFixed(1)+' 秒':
    a==null?'点选起始音符':'点选结束音符'
  if(a!=null)symbols.get(a)?.classList.add('pointA')
  if(!bounds)return
  symbols.get(b)?.classList.add('pointB')
  for(const [t,el] of symbols)if(t>=a&&t<=b)el.classList.add('inRange')
}
function cancelBreath(){
  if(!breathTimer)return
  clearTimeout(breathTimer)
  breathTimer=null
  $('play').innerHTML=icon('play')
  paintRange()
}
function endPractice(){
  if(!practice)return
  cancelBreath()
  practice=null
  paintRange()
}
function beginPractice(){
  cancelBreath()
  audio.pause()
  fullLoop(false)
  practice={}
  paintRange()
}
function pickPoint(t){
  if(practice.a==null){
    practice.a=t
    seek(timeline.timeAtTick(t))
  }else{
    const bounds=timeline.range(practice.a,t)
    if(!bounds)return toast('这段超出音频范围，请重新选择')
    practice={a:Math.min(t,practice.a),b:Math.max(t,practice.a),bounds}
    seek(bounds.start)
    $('play').click()
  }
  paintRange()
}
function locate(t){
  cancelBreath()
  const range=practice?.bounds
  if(practice&&(!range||t<range.start||t>=range.end))endPractice()
  seek(t)
}
function repeatSection(){
  const range=practice?.bounds
  if(!range||audio.seeking||breathTimer||(!audio.ended&&audio.currentTime<range.end))return false
  const rest=$('breath').checked
  if(rest)audio.pause()
  seek(range.start)
  if(rest){
    $('practiceText').textContent='换气中…'
    breathTimer=setTimeout(()=>{cancelBreath();$('play').click()},1000)
  }else if(audio.paused)$('play').click()
  return true
}
$('practice').onclick=()=>practice?endPractice():beginPractice()
$('finishPractice').onclick=endPractice
$('pickAgain').onclick=beginPractice
$('follow').onclick=()=>{setFollowing(!following);followHighlight(true)}
$('rate').onclick=()=>menu($('rate'),[.5,.75,1,1.25,1.5,2].map(x=>choice('speed',x,x+'×',x===speed)).join(''),el=>{
  speed=+el.dataset.speed
  audio.defaultPlaybackRate=audio.playbackRate=speed
  current=-2
  $('rate').innerHTML=(Number.isInteger(speed)?speed.toFixed(1):speed)+'×'+arrow
})
window.addEventListener('keydown',e=>{
  if(modal.open||$('desk').hidden||e.target.matches('input, select, textarea')||pop.matches(':popover-open'))return
  if(e.key==='Escape'&&practice)endPractice()
  if(!audio.paused&&!e.metaKey&&!e.ctrlKey&&!e.altKey&&!e.shiftKey&&!e.isComposing){
    if(e.code==='BracketLeft'||e.code==='BracketRight'){
      e.preventDefault()
      setDelay(highlightDelay+(e.code==='BracketLeft'?-delayStep:delayStep))
    }
  }
  if(e.code==='Space'){e.preventDefault();if(!e.repeat)$('play').click()}
  if(editing&&(e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='z'){e.preventDefault();$(e.shiftKey?'redo':'undo').click()}
})
let resize
window.onresize=()=>{clearTimeout(resize);resize=setTimeout(()=>{zoom=0;draw();drawWave()},90)}

const rack=phoneMode?null:mountStudio({api,send,esc,fmt,icon,toast,keys,locate,beep,load,setAudio,
  song:()=>song,playhead:()=>audio.currentTime,
  setHarp:()=>{
    if(editing)$('finishEdit').click()
    if(!harp){harp=true;localStorage.setItem('shipu.harp.'+song.id,'on');draw()}
  }
})
const imports=mountImports({api,send,load,dialog,watchTransfer,toast,icon,fmt,esc,failure,canDrop:()=>!busy,phoneMode})
$('retranscribe').onclick=()=>imports.runJob(send(endpoint(song.id)+'/singing',{}))

$('studio').onclick=()=>song?onDesk(true):offline?toast('请从离线曲谱选择一首曲子'):load(localStorage.getItem('shipu.current')||'demo').catch(()=>load('demo')).catch(failure)
$('demo').onclick=()=>load('demo').catch(failure)
async function library(){
  endPractice()
  audio.pause()
  await saving
  if(remoteMode){
    document.querySelector('.sectionHeading h1').textContent=offline?'离线曲谱':'Mac 曲库'
    $('demo').hidden=offline
    onDesk(false)
    $('tracks').innerHTML='<div class="empty">'+(offline?'正在读取手机曲谱…':'正在读取 Mac 曲库…')+'</div>'
  }
  const list=await api('/api/tracks')
  onDesk(false)
  $('tracks').innerHTML=list.length?list.map(t=>
    '<div class="row"><button class="cover" aria-label="打开曲谱" data-open="'+t.id+'">'+icon('music')+'</button><button class="info" data-open="'+t.id+'"><b>'+esc(t.title)+'</b><small>'+new Date(t.created).toLocaleDateString('zh-CN')+'　·　'+fmt(t.duration)+'　·　1 = '+keys[t.key]+'　·　♩ = '+t.bpm+'</small></button><button class="ico" data-delete="'+t.id+'" aria-label="删除曲谱">'+icon('trash-2')+'</button></div>').join(''):
    offline?'<div class="empty">'+icon('library')+'<p>暂无离线曲谱。返回并连接 Mac，打开一首曲子即可保存。</p></div>':
    '<div class="empty">'+icon('library')+'<p>还没有曲谱，导入音频或搜歌后会自动保存在这里。</p><button class="primary" id="first">导入文件</button></div>'
  if($('first'))$('first').onclick=()=>$('import').click()
  for(const el of document.querySelectorAll('[data-open]'))el.onclick=()=>load(el.dataset.open).catch(failure)
  for(const el of document.querySelectorAll('[data-delete]'))el.onclick=()=>{
    const id=el.dataset.delete
    dialog(offline?'移除离线曲谱':'删除曲谱','<p>将从本机删除「'+esc(list.find(t=>t.id===id).title)+'」的简谱和回放音频。'+(offline?'Mac 上的曲谱会保留。':'原始文件不受影响。')+'</p><button class="primary danger" id="confirm">确认删除</button>')
    $('confirm').onclick=async()=>{
      try{
        await api(endpoint(id),{method:'DELETE'})
        modal.close()
        if(song?.id===id){
          if(offline){
            song=null
            audio.removeAttribute('src')
            Object.values(localMedia).forEach(url=>URL.revokeObjectURL(url))
            localMedia={}
          }else await load('demo')
        }
        await library()
      }catch(err){failure(err)}
    }
  }
}
$('library').onclick=()=>library().catch(failure)
function connectionTabs(remote){
  $('content').insertAdjacentHTML('afterbegin','<div class="connectTabs"><button id="lanTab" aria-pressed="'+!remote+'">同一 Wi-Fi</button><button id="remoteTab" aria-pressed="'+remote+'">远程连接</button></div>')
  $('lanTab').onclick=()=>connections()
  $('remoteTab').onclick=()=>remoteSettings()
}
async function remoteSettings(action){
  const previous=$('remoteTab')
  if(action)for(const el of $('content').querySelectorAll('button'))el.disabled=true
  try{
    const status=await api('/api/remote',action?{
      method:'POST',headers:{'Content-Type':'application/json','X-Shipu':'desktop'},body:JSON.stringify({action})
    }:{})
    if(!modal.open||previous!==$('remoteTab'))return
    const {active,paired,invite,qr}=status
    $('phone').classList.toggle('remoteOn',active)
    dialog('手机连接',
      (paired?'<h3>已绑定一部安卓手机</h3><p>开启后，重启拾谱也会自动恢复连接。暂停期间手机仍能练习已保存的曲谱。</p>':
      invite?'<div class="phoneBox"><img id="remoteQr" alt="拾谱安卓端专用配对码" src="'+esc(qr)+'"><b>在安卓拾谱中点「扫码绑定」</b><div id="expires"></div>'+
        '<details><summary>相机不可用？查看配对码</summary><input class="textField" id="remoteCode" aria-label="一次性配对码" readonly value="'+esc(invite)+'"></details></div>':
      '<h3>在外面也能用手机制谱</h3><p>把<a class="apkLink" href="/api/android.apk" download>拾谱安卓版</a>安装到手机，开启远程连接，再用拾谱扫码。只需绑定一次，手机可以使用移动网络。</p><p>绑定的手机能读取曲库、发送文件和视频链接制谱。打开过的曲谱和音频会保存在手机上，可离线练习。</p>')+
      '<p class="meta" id="relayState"></p>'+
      '<button class="'+(active?'secondary':'primary')+'" id="'+(active?'remoteStop':'remoteStart')+'">'+(active?(paired?'暂停远程连接':'取消配对'):'开启远程连接'+(paired?'':'并显示二维码'))+'</button>'+
      (paired?'<button id="forgetPhone">解除绑定</button>':'')+
      '<p class="meta">请保持 Mac 唤醒、联网并运行拾谱。远程连接使用端到端加密和 iroh 公共测试中转，网络不稳定时可能暂时无法连接。</p>')
    connectionTabs(true)
    const button=$('remoteStop')||$('remoteStart')
    button.onclick=()=>remoteSettings(active?'stop':'start')
    if(paired)$('forgetPhone').onclick=()=>{
      if(confirm('解除后需要重新扫码。手机已保存的离线曲谱仍会保留。'))remoteSettings('forget')
    }
    if(invite)$('remoteCode').onclick=e=>e.target.select()
    function refresh(state){
      $('relayState').textContent=!active?(paired?'远程连接已暂停':''):state.recent?'手机刚刚访问过此 Mac':state.ready?'中转已连接，等待手机访问。':'正在连接中转，长时间未连接请检查网络。'
      if($('expires'))$('expires').textContent='剩余 '+fmt(state.seconds)+' · 请勿转发配对码'
    }
    refresh(status)
    const current=()=>modal.open&&button.isConnected&&!button.disabled
    async function check(){
      if(!current())return
      try{
        const next=await api('/api/remote')
        if(!current())return
        if(next.active!==active||next.paired!==paired||next.invite!==invite)return remoteSettings()
        refresh(next)
        setTimeout(check,1500)
      }catch(err){if(current())failure(err)}
    }
    if(active)setTimeout(check,1500)
  }catch(err){if(modal.open)failure(err)}
}
async function connections(host){
  try{
    const status=await api('/api/phone',host===undefined?{}:{
      method:'POST',headers:{'Content-Type':'application/json','X-Shipu':'desktop'},body:JSON.stringify({host})
    })
    $('phone').classList.toggle('on',status.active)
    if(!status.active){
      const choices=status.hosts.map(h=>'<option>'+esc(h)+'</option>').join('')
      dialog('手机连接','<h3>在手机上打开拾谱</h3><p>用同一 Wi-Fi 下的手机扫码，或在安卓客户端输入电脑地址。手机可以浏览曲库、导入音视频、制谱和练习，原谱编辑留在 Mac 上。</p>'+
        (choices?'<label class="field">Mac 局域网地址<select id="phoneHost">'+choices+'</select></label>'+
        '<p class="meta">仅在可信的私人网络内使用。局域网采用 HTTP 明文传输。一次只配对一部手机，最长 8 小时，可随时关闭。</p>'+
        '<button class="primary" id="startPhone">开启连接并显示配对码</button>':
        '<p>未找到可用的局域网地址，请先连接私人 Wi-Fi。</p>'))
      connectionTabs(false)
      if($('startPhone'))$('startPhone').onclick=()=>connections($('phoneHost').value)
      return
    }
    const address=esc(status.url)
    dialog('手机连接','<div class="phoneBox">'+(status.paired?
      '<h3 id="paired">手机已配对</h3><p>已连接一部手机。请保持 Mac 唤醒和拾谱运行。</p>':
      '<img id="pairQr" alt="手机扫码打开配对页" src="'+esc(status.qr)+'"><p>手机扫码后输入配对码</p><strong id="pairPin">'+status.pin+'</strong>')+
      '<p>电脑地址　<span id="phoneUrl">'+address+'</span></p>'+
      '<small>'+(status.paired?'关闭连接后如需继续使用，请重新配对。':'配对码 5 分钟内有效，请勿分享给他人。')+'</small></div>'+
      '<button id="stopPhone" class="secondary">关闭手机连接</button>')
    connectionTabs(false)
    const stop=$('stopPhone')
    let timer
    stop.onclick=()=>{clearTimeout(timer);stop.disabled=true;connections('')}
    async function check(){
      if(!modal.open||!stop.isConnected||stop.disabled)return
      try{
        const next=await api('/api/phone')
        if(!modal.open||!stop.isConnected||stop.disabled)return
        if(!next.active||next.paired!==status.paired)return connections()
        timer=setTimeout(check,2000)
      }catch(err){if(modal.open&&stop.isConnected)failure(err)}
    }
    timer=setTimeout(check,1500)
  }catch(err){failure(err)}
}
$('phone').onclick=()=>{
  if($('phone').classList.contains('remoteOn')){
    dialog('手机连接','<p>正在读取连接状态…</p>')
    remoteSettings()
  }else connections()
}
if(!phoneMode)api('/api/remote').then(status=>$('phone').classList.toggle('remoteOn',status.active)).catch(()=>{})
$('help').onclick=()=>phoneMode?
  dialog('手机练习','<p>导入手机里的音频或视频，或在搜索框粘贴 B 站分享链接。收到文件后 Mac 会继续制谱，切回页面可以查看结果。</p><p>点「C 调口琴」显示十孔琴的吹吸孔位。4吹为中音 1，4吸为中音 2，每个 ′ 代表压低半音。选择「简谱」听移调后的旋律。</p><p>点「选段练习」，再点两个音符，勾选「换气 1 秒」可以在每次重复前稍作停顿。手动滑动后点「恢复跟谱」即可继续。</p><p>请保持 Mac 唤醒。调号、速度等改动仅供本次试听，手机不会覆盖 Mac 的原谱。请只处理有权使用的内容。</p>'):
  dialog('使用帮助',
  '<h3>多轨混音</h3><p>打开一首歌后点「多轨混音」生成六条音轨。可独奏、静音、调音量、导出单轨 MP3 或多轨 MIDI。「C 调口琴伴奏」会去掉人声，伴奏移到 C 调，鼓点保持原音。点「保存练习版」后，在手机曲库打开即可离线使用。</p><p>导入 .mid 或 .midi 会直接打开音轨。点音轨名称编辑 MIDI，原音与原简谱会保留。选择主旋律轨并保存练习版可以生成对应简谱。</p>'+
  '<h3>C 调十孔口琴</h3><p>点「C 调口琴」显示标准 Richter 排列的孔位，自动选择合适音区。4吹为中音 1，4吸为中音 2，′、″、‴ 分别压低一、二、三个半音。「特殊」需超吹等技巧，「超界」超出琴的音域。简谱试听、打印、PNG 和 MIDI 随谱移调，原音和人声保留录音音高。编辑时显示原谱。</p>'+
  '<h3>选段练习</h3><p>点「选段练习」，再点首尾两个音符，包含最后一个音。可切换音轨、放慢速度或勾选「换气 1 秒」。点「退出」或按 Esc 恢复正常播放。变更谱面节奏或点选区外的音符会退出选段。</p>'+
  '<h3>极简与原谱</h3><p>极简按八分音符整理节奏，合并短空隙，同一位置的短音可能省略。每次起音只写一个数字，横线延长一拍，带下划线的横线延长半拍。检测到末段重复旋律转调时，谱面会标出新调号，实际音高不变。</p><p>可随时切回「原谱」查看细节。编辑时自动显示原谱，完成后恢复之前的样式。简谱试听、图片、打印和 MIDI 均跟随当前谱面。</p>'+
  '<h3>AI 人声分离</h3><p>自动选择检测到歌声后会尝试本机分离人声。也可以在导入时指定「AI 人声分离」，或在已有曲谱下方点「分离人声另制新谱」。此模式处理时间较长，完成后可切换原音、人声和简谱试听。快速处理可选「人声优先（快速）」。</p>'+
  '<h3>从音频开始</h3><p>输入歌名按回车，选择 B 站、YouTube 或开放曲库。也能粘贴视频链接、BV 号，或直接拖入本地音视频。支持截取最多 10 分钟的片段。每次只提取一条主旋律，哼唱、独奏和人声清晰的录音效果更好。</p>'+
  '<h3>Downie 4 下载</h3><p>选择视频后点「下载并制谱」，拾谱会在下载完成后用 FFmpeg 提取 MP3。点击「仅提取 MP3」可以跳过制谱。原视频和音频保存在项目的 Downie下载 文件夹，删除曲谱不会移除它们。</p>'+
  '<h3>网页录音</h3><p>在电脑版 Chrome 或 Edge 的另一个标签页中打开视频，点「网页录音」，选择那个标签页并分享音频。播放所需片段，回到拾谱停止并试听。只处理你有权使用的内容。</p>'+
  '<h3>怎样读简谱</h3><p>数字 1 到 7 表示音阶，0 是休止。上点和下点表示高、低八度。每条下划线将时值减半，右侧圆点增加一半时值，横线延长一拍。</p>'+
  '<h3>听谱和校对</h3><p>按空格播放或暂停，点音符定位，切换「原音」和「简谱」对照。分节默认从第一个音符起按 4/4 划分。点击调号、拍号、速度和调节图标可调整记谱方式。</p>'+
  '<p>往下看谱时，播放控制会留在屏幕顶部。播放中手动滚动会暂停自动跟谱，高亮继续更新。点「恢复跟谱」可以回到当前音符。</p>'+
  '<p>播放时按 [ 让高亮提前，按 ] 让高亮延后，每次 25 毫秒。点节奏设置中的「跟谱微调」可以归零。</p>'+
  '<p>识别可能出现错音、漏音和节拍偏移。进入编辑后点选音符，可升降半音、拆分、合并或改为休止。用 ⌘ Z 撤销。示例曲的修改不会永久保存。</p>'+
  '<h3>保存和导出</h3><p>导入的曲谱保存在本机 library 目录。导出菜单支持图片、MIDI、MP3 和打印，在打印面板选择「存储为 PDF」即可得到 PDF 曲谱。</p>')

// Exports
function download(blob,suffix,track=scoreTrack){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(blob)
  a.download=track.title.replace(/[/\\:*?"<>|]/g,'_')+(track.simple?' - 极简':'')+(track.harp?' - C调十孔':'')+suffix
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}
async function png(){
  const track=scoreTrack
  const bars=notation.bars, rows=Math.ceil(bars.length/4)
  const rowHeight=track.harp?119:94, height=rows*rowHeight+185
  const canvas=document.createElement('canvas')
  const scale=Math.min(2,Math.sqrt(15000000/(1160*height)),16000/height)
  canvas.width=Math.round(1160*scale);canvas.height=Math.round(height*scale)
  const g=canvas.getContext('2d')
  g.scale(scale,scale)
  g.fillStyle='white'
  g.fillRect(0,0,1160,height)
  g.fillStyle='#192e27'
  g.textAlign='center'
  g.font='600 33px sans-serif'
  g.fillText(song.title,580,63,1070)
  g.font='18px sans-serif'
  g.fillText(scoreCaption(track),580,106,540)
  if(!$('notationGuide').hidden){
    g.save()
    g.font='15px sans-serif'
    g.fillStyle='#526b62'
    g.textAlign='left'
    g.fillText($('keyChange').textContent,52,106)
    g.textAlign='right'
    if(!$('holdGuide').hidden)g.fillText('横线延长一拍，加下划线延长半拍',1108,106)
    g.restore()
  }
  for(let i=0;i<rows;i++){
    const svg=drawRow(bars,i*4,4).replace('<svg ','<svg width="1096" height="'+rowHeight+'" color="#172521" font-family="Helvetica Neue, Arial, sans-serif" ')
    const image=new Image()
    image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)
    await image.decode()
    g.drawImage(image,32,125+rowHeight*i)
  }
  g.fillStyle='#677b73'
  g.font='14px sans-serif'
  const source=track.source
  g.fillText(source?[source.creator,source.provider,source.license,source.link].filter(Boolean).join(' · '):'拾谱',580,height-22,1080)
  const blob=await new Promise(resolve=>canvas.toBlob(resolve))
  if(!blob)throw new Error('无法生成长图，请使用打印 / PDF 导出。')
  download(blob,'.png',track)
}
$('export').onclick=()=>menu($('export'),
  '<button id="png">'+icon('image')+'简谱图片 PNG</button><button id="print">'+icon('printer')+'打印 / PDF</button><button id="midi">'+icon('file-music')+'旋律 MIDI</button><button id="mp3">'+icon('headphones')+'回放音频 MP3</button>',el=>{
    if(el.id==='mp3'){
      const a=document.createElement('a')
      a.href=endpoint(song.id)+'/audio'
      a.download=song.title+'.mp3'
      a.click()
    }
    if(el.id==='png')png().catch(failure)
    if(el.id==='print')window.print()
    if(el.id==='midi')download(new Blob([toMidi(scoreTrack)],{type:'audio/midi'}),'.mid')
  })
async function openInitialTrack(){
  if(phoneMode){
    const pending=localStorage.getItem('shipu.pending')
    if(!offline&&pending&&/^[a-f0-9]{32}$/.test(pending))return imports.runJob({id:pending})
    return library()
  }
  const url=new URL(location.href)
  const id=url.searchParams.get('track')
  if(id && /^[a-f0-9]{32}$/.test(id)){
    // A shared link should not override later selections when the user reloads.
    url.searchParams.delete('track')
    const view=url.searchParams.get('view')
    const showMixer=url.searchParams.get('mix')==='1'
    url.searchParams.delete('mix')
    url.searchParams.delete('view')
    history.replaceState(null,'',url)
    try {await load(id,view);if(showMixer)rack.open();return}
    catch {toast('未找到链接中的曲谱，正在打开最近使用的曲谱。')}
  }
  await load(localStorage.getItem('shipu.current')||'demo').catch(()=>load('demo'))
}
function sharedLink(){
  if(offline||!phoneMode||!location.hash.startsWith('#share='))return
  const raw=new URLSearchParams(location.hash.slice(1)).get('share')
  if(!raw||busy)return
  history.replaceState(null,'',location.pathname)
  $('search').value=raw.slice(0,2048)
  $('searchForm').requestSubmit()
}
window.addEventListener('hashchange',sharedLink)
openInitialTrack().then(sharedLink).catch(failure)
