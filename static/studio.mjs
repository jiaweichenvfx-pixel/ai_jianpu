// All lanes share the player's single clock. A new rendered buffer takes over at
// the current position, even if the user has scrubbed while it was rendering.
const $=id=>document.getElementById(id)
const colors=['#1c896c','#bc7d34','#5079ac','#aa6e92','#7f71b5','#468e98']
const noteName=p=>['C','C♯','D','D♯','E','F','F♯','G','G♯','A','B♭','B'][p%12]+(Math.floor(p/12)-1)
const sign=n=>n>0?'+'+n:String(n)

export function mountStudio({api,send,esc,fmt,icon,toast,keys,locate,beep,load,setAudio,song,playhead,setHarp}){
  const rack=$('mixRack'),toggle=$('mixOpen')
  let uid,base,project,states,engine,source,shift=0,applied=0,active=false
  let generation=0,request=0,controller,timer,poll,editor=null
  const pitchSelect=()=>Array.from({length:25},(_,i)=>i-12).map(x=>
    '<option value="'+x+'">'+(x?sign(x)+' 半音':'原调')+' · '+keys[(song().key+x+12)%12]+'</option>').join('')
  function reset(){
    generation++
    clearTimeout(poll)
    unselect()
    if(source)URL.revokeObjectURL(source)
    uid=source=project=editor=null
    shift=applied=0
    rack.innerHTML=''
    rack.hidden=true
    toggle.setAttribute('aria-expanded','false')
  }
  function unselect(){
    active=false
    clearTimeout(timer)
    controller?.abort()
    request++
    rack.setAttribute('aria-busy','false')
    if($('listenMix'))$('listenMix').setAttribute('aria-pressed','false')
    if($('mixStatus'))$('mixStatus').textContent=''
  }
  function visibility(open){
    rack.hidden=!open
    toggle.setAttribute('aria-expanded',String(open))
    if(open)clock(playhead())
  }
  function open(){
    if(!song())return
    visibility(true)
    if(uid===song().id)return
    uid=song().id
    base='/api/tracks/'+uid+'/studio'
    rack.innerHTML='<p class="mixMessage">正在读取音轨…</p>'
    inspect()
  }
  toggle.onclick=()=>rack.hidden?open():visibility(false)
  $('mixed').onclick=()=>{
    open()
    rack.scrollIntoView({block:'nearest'})
  }
  async function inspect(start=false,job=null){
    const token=generation
    const stage=(pct,message)=>{
      rack.innerHTML='<div class="mixProgress"><b>'+esc(message)+'</b><progress max="100" value="'+pct+'"></progress><span>'+pct+'%</span><small>可以收起混音台，分轨会在 Mac 上继续。</small></div>'
    }
    try{
      if(start){
        stage(1,'等待处理')
        job=(await send(base,{})).id
      }
      if(token!==generation)return
      if(job){
        const status=await api('/api/progress/'+job)
        if(token!==generation)return
        if(status.state==='error')throw new Error(status.message)
        if(status.state!=='done'){
          stage(status.progress,status.message)
          poll=setTimeout(()=>inspect(false,job),850)
          return
        }
      }
      const data=await api(base)
      if(token!==generation)return
      if(data.state==='running')return inspect(false,data.id)
      if(data.state==='new'){
        rack.innerHTML='<div class="mixIntro"><div><h2>把歌曲拆成六条音轨</h2><p>人声、鼓组、贝斯、吉他、钢琴和其他伴奏。分轨和 MIDI 识别都在本机完成，结果会随曲谱保存。</p><small>曲中没有的乐器可能只剩微弱串音。已有 MIDI 文件可直接从顶部导入。</small></div><button class="primary" id="splitTracks">'+icon('audio-lines')+'生成音轨与 MIDI</button></div>'
        $('splitTracks').onclick=()=>inspect(true)
        return
      }
      project=data
      engine=data.kind
      states=data.tracks.map(()=>({gain:100,muted:false,solo:false}))
      drawRack()
      if(engine==='midi')preview()
    }catch(err){
      if(token!==generation)return
      rack.innerHTML='<div class="mixIntro"><p>'+esc(err.message)+'</p><button id="retryMix" class="secondary">重试</button></div>'
      $('retryMix').onclick=()=>inspect()
    }
  }
  const gains=()=>{
    const anySolo=states.some(s=>s.solo)
    return states.map(s=>s.muted||(anySolo&&!s.solo)?0:s.gain/100)
  }
  const params=()=>'?engine='+engine+'&levels='+gains().join(',')+'&shift='+shift
  function preview(wait=0){
    clearTimeout(timer)
    controller?.abort()
    const serial=++request
    const signal=(controller=new AbortController()).signal
    rack.setAttribute('aria-busy','true')
    $('mixStatus').textContent=shift?'正在移调并混音…':'正在混音…'
    timer=setTimeout(async()=>{
      try{
        const res=await fetch(base+'/audio'+params(),{signal})
        if(!res.ok)throw new Error((await res.json()).detail)
        const blob=await res.blob()
        if(serial!==request)return
        const old=source
        source=URL.createObjectURL(blob)
        applied=shift
        active=true
        setAudio('mixed')
        if(old)URL.revokeObjectURL(old)
        $('listenMix').setAttribute('aria-pressed','true')
        $('mixStatus').textContent=gains().some(Boolean)?'已切换到混音':'全部静音'
      }catch(err){
        if(serial===request)$('mixStatus').textContent=err.message||'混音失败，请重试。'
      }finally{
        if(serial===request)rack.setAttribute('aria-busy','false')
      }
    },wait)
  }
  function clock(seconds){
    if(!project||rack.hidden)return
    rack.style.setProperty('--progress',Math.min(100,100*seconds/project.duration)+'%')
    editor?.clock(seconds)
  }
  function drawLane(i){
    const item=project.tracks[i],canvas=$('lane'+i)
    const g=canvas.getContext('2d')
    g.clearRect(0,0,canvas.width,canvas.height)
    g.fillStyle=colors[i%6]
    if(engine==='audio'){
      item.peaks.forEach((v,x)=>{
        const h=1+v*34
        g.fillRect(2*x,37-h,1.5,h*2)
      })
    }else if(item.notes.length){
      let min=127,max=0
      for(const [,,p] of item.notes){min=Math.min(p,min);max=Math.max(max,p)}
      for(const [a,b,p,v] of item.notes){
        g.globalAlpha=.36+.64*v/127
        g.fillRect(a/project.duration*1600,4+58*(max-p)/Math.max(1,max-min),Math.max(3,(b-a)*1600/project.duration),8)
      }
      g.globalAlpha=1
    }
  }
  function sync(){
    const levels=gains()
    states.forEach((s,i)=>{
      const row=$('lane'+i).closest('.mixRow')
      row.classList.toggle('quiet',!levels[i])
      row.querySelector('[data-solo]').setAttribute('aria-pressed',s.solo)
      row.querySelector('[data-mute]').setAttribute('aria-pressed',s.muted)
      row.querySelector('input').value=s.gain
      row.querySelector('output').textContent=s.gain+'%'
    })
    $('mixShift').value=String(shift)
    $('mixShift').title='只移动有音高的声部，鼓组不移调'
    for(const btn of rack.querySelectorAll('[data-engine]'))btn.setAttribute('aria-pressed',engine===btn.dataset.engine)
    clock(playhead())
  }
  function preset(type){
    const lead=$('mixLead').value
    for(const [i,s] of states.entries()){
      const t=project.tracks[i]
      s.solo=false
      s.gain=100
      s.muted=type==='rhythm'?!(t.drums||t.id==='bass'||(t.program>=32&&t.program<40)):
        type!=='all'&&(project.kind==='audio'?t.id==='vocals':i===Number(lead))
    }
    if(type==='harp'){
      setHarp()
      shift=song().key>6?12-song().key:-song().key
    }else if(type==='all')shift=0
    sync()
    preview()
  }
  function engineChange(value){
    engine=value
    project.tracks.forEach((_,i)=>drawLane(i))
    sync()
    preview()
  }
  const safe=s=>s.replace(/[/\\:*?"<>|]/g,'_').slice(0,115)
  async function saveFile(url,name){
    const token=generation
    const status=$('mixStatus')
    status.textContent='正在准备导出…'
    try{
      const response=await fetch(url)
      if(!response.ok)throw new Error((await response.json()).detail)
      const a=document.createElement('a')
      const blob=await response.blob()
      if(token!==generation)return
      a.href=URL.createObjectURL(blob)
      a.download=safe(song().title)+' - '+name
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
      status.textContent='已生成 '+name
    }catch(err){status.textContent=err.message||'导出失败，请重试。'}
  }
  function drawRack(){
    const native=project.kind==='midi'
    const tracks=project.tracks
    rack.innerHTML='<div class="mixTop"><h2>多轨混音</h2><div class="mixSwitch">'+
      (!native?'<button data-engine="audio">音频分轨</button>':'')+
      '<button data-engine="midi">MIDI 试听</button></div><button id="listenMix">'+icon('headphones')+'听混音</button>'+
      '<span id="mixStatus" role="status"></span><button id="collapseMix">收起 '+icon('chevron-down')+'</button></div>'+
      '<div class="mixPresets"><button id="mixReset">还原</button><button id="backing">'+(native?'去主旋律':'去人声')+'</button>'+
      '<button id="rhythmMix">鼓和贝斯</button><button id="harpMix">C 调口琴伴奏</button>'+
      '<label>移调<select id="mixShift">'+pitchSelect()+'</select></label></div>'+
      '<div class="mixRows">'+tracks.map((item,i)=>{
        const name=esc(item.name)
        return '<div class="mixRow" style="--lane:'+colors[i%6]+'">'+
          '<button class="mixName" data-edit-track="'+i+'" title="编辑 '+name+' 的 MIDI"><i></i><span><b>'+name+'</b><small>'+item.notes.length+' 音符 · 编辑</small></span></button>'+
          '<button data-mute="'+i+'" aria-label="静音 '+name+'">静音</button><button data-solo="'+i+'" aria-label="独奏 '+name+'">独奏</button>'+
          '<div class="lane"><canvas width="1600" height="74" id="lane'+i+'" title="点击定位"></canvas></div>'+
          '<div class="mixGain"><input type="range" min="0" max="150" step="1" aria-label="'+name+' 音量"><output></output></div>'+
          '<button class="singleAudio" title="导出单轨 MP3" aria-label="导出 '+name+' MP3">'+icon('download')+'</button></div>'
      }).join('')+'</div><div id="pianoEditor" hidden></div>'+
      '<div class="mixBottom"><label>练习谱旋律<select id="mixLead">'+(!native?'<option value="">原简谱</option>':'')+
      tracks.map((track,i)=>'<option value="'+i+'">'+esc(track.name)+'</option>').join('')+'</select></label>'+
      '<button class="secondary" id="saveMulti">'+icon('file-music')+'多轨 MIDI</button>'+
      '<button class="secondary" id="saveMix">'+icon('download')+'混音 MP3</button>'+
      '<button class="primary" id="savePractice">保存练习版</button></div>'+
      '<p id="mixHint">点音轨名称可校对 MIDI。多轨 MIDI 保留全部声部，混音 MP3 和练习版采用当前听到的音轨与音量。'+
      (native?'MIDI 试听为合成音色。':'AI 识别可能有串音或错音。')+'</p>'
    if(native)$('mixLead').value=String(Math.max(0,tracks.findIndex(t=>!t.drums)))
    $('mixReset').onclick=()=>preset('all')
    $('backing').onclick=()=>preset('backing')
    $('rhythmMix').onclick=()=>preset('rhythm')
    $('harpMix').onclick=()=>preset('harp')
    $('collapseMix').onclick=()=>visibility(false)
    $('mixShift').onchange=e=>{shift=Number(e.target.value);preview()}
    $('listenMix').onclick=()=>preview()
    for(const btn of rack.querySelectorAll('[data-engine]'))btn.onclick=()=>engineChange(btn.dataset.engine)
    tracks.forEach((item,i)=>{
      const canvas=$('lane'+i),row=canvas.closest('.mixRow'),s=states[i]
      canvas.onclick=e=>locate(e.offsetX/canvas.clientWidth*project.duration)
      row.querySelector('[data-edit-track]').onclick=()=>editTrack(i)
      row.querySelector('[data-mute]').onclick=()=>{s.muted=!s.muted;if(s.muted)s.solo=false;sync();preview()}
      row.querySelector('[data-solo]').onclick=()=>{s.solo=!s.solo;if(s.solo)s.muted=false;sync();preview()}
      row.querySelector('input').oninput=e=>{s.gain=Number(e.target.value);sync();preview(210)}
      row.querySelector('.singleAudio').onclick=()=>saveFile(base+'/audio?engine='+engine+'&format=mp3&shift='+shift+'&levels='+
        tracks.map((_,j)=>+(i===j)).join(','),safe(item.name)+'.mp3')
      drawLane(i)
    })
    $('saveMulti').onclick=()=>saveFile(base+'/midi?shift='+shift,'多轨.mid')
    $('saveMix').onclick=()=>saveFile(base+'/audio'+params()+'&format=mp3','混音.mp3')
    $('savePractice').onclick=async e=>{
      const button=e.currentTarget,hint=$('mixHint'),lead=$('mixLead').value
      const token=generation
      button.disabled=true
      hint.textContent='正在生成独立的练习曲谱…'
      try{
        const result=await send(base+'/practice'+params()+(lead!==''?'&lead='+lead:''),{})
        if(token!==generation)return
        hint.innerHTML='已保存到「我的曲谱」，手机连接后可打开并保存离线副本。 <button id="openPractice">打开练习版 ↗</button>'
        $('openPractice').onclick=()=>load(result.id,$('harp').getAttribute('aria-pressed')==='true'?'harp':undefined).then(()=>setAudio('original')).catch(err=>toast(err.message))
      }catch(err){hint.textContent=err.message}
      finally{button.disabled=false}
    }
    sync()
  }
  function editTrack(i){
    const panel=$('pianoEditor'),item=project.tracks[i]
    for(const button of rack.querySelectorAll('[data-edit-track]'))button.setAttribute('aria-pressed',+button.dataset.editTrack===i)
    panel.hidden=false
    const span=Math.min(project.duration,10)
    let index=Math.max(0,item.notes.findIndex(n=>n[1]>playhead()))
    let from=0,lo=0,hi=0,history=[],saving=false
    panel.innerHTML='<div class="rollTop"><b>'+esc(item.name)+' · MIDI</b><button id="rollPrev">‹ 上一段</button><span id="rollTime"></span><button id="rollNext">下一段 ›</button>'+
      '<button id="savePart">导出单轨 MIDI</button><button id="closeRoll" aria-label="关闭音符编辑">'+icon('x')+'</button></div>'+
      '<div class="rollArea"><canvas id="roll" width="1900" height="310" aria-label="钢琴卷帘"></canvas><i id="rollHead"></i></div>'+
      '<form id="rollForm"><label>音高 <input type="number" min="0" max="127" id="editPitch" required></label><b id="noteName"></b>'+
      '<label>起点（秒）<input type="number" min="0" id="editStart" step="any" required></label>'+
      '<label>时长（秒）<input type="number" min=".001" id="editLength" step="any" required></label>'+
      '<label>力度 <input type="number" min="1" max="127" id="editVelocity" required></label>'+
      '<button class="primary" id="applyNote">保存音符</button><button type="button" id="insertNote">新增</button>'+
      '<button type="button" id="deleteNote">删除</button><button type="button" id="undoNote">撤销</button></form>'+
      '<small id="rollTip">点击音符试听和修改，双击空白处新增。编辑只更新 MIDI，选择此轨为练习谱旋律后可另存简谱。</small>'
    const canvas=$('roll'),g=canvas.getContext('2d'),width=canvas.width,height=canvas.height
    const fields=['editPitch','editStart','editLength','editVelocity'].map($)
    const x=t=>width*(t-from)/span
    const y=p=>(hi-p+.5)*height/(hi-lo+1)
    const fill=([a,b,p,v])=>{
      fields.forEach((el,j)=>el.value=[p,a,+((b-a).toFixed(6)),v][j])
      $('noteName').textContent=noteName(p)
    }
    function draw(){
      const visible=item.notes.filter(([a,b])=>a<from+span&&b>from)
      lo=Math.max(0,Math.min(60,...visible.map(n=>n[2]))-2)
      hi=Math.min(127,Math.max(lo+11,...visible.map(n=>n[2]))+2)
      const h=height/(hi-lo+1)
      g.clearRect(0,0,width,height)
      for(let p=lo;p<=hi;p++){
        g.fillStyle=[1,3,6,8,10].includes(p%12)?'#edf3f1':'#f8faf9'
        g.fillRect(0,y(p)-h/2,width,h)
        if(p%12===0){
          g.fillStyle='#758982'
          g.font='17px sans-serif'
          g.fillText(noteName(p),5,y(p)+6)
        }
      }
      const beat=60/song().bpm
      for(let j=Math.floor(from/beat);j*beat<from+span;j++){
        g.fillStyle=j%song().meter?'#dde7e2':'#c1d7cd'
        g.fillRect(x(j*beat),0,2,height)
      }
      item.notes.forEach(([a,b,p,v],n)=>{
        if(b<=from||a>=from+span)return
        g.fillStyle=n===index?'#df8a32':colors[i%6]
        g.globalAlpha=n===index?1:.42+v/220
        g.fillRect(x(a),y(p)-h*.4,Math.max(4,x(b)-x(a)-1),h*.8)
      })
      g.globalAlpha=1
      $('rollTime').textContent=fmt(from)+' – '+fmt(from+span)
      $('rollPrev').disabled=from<=0
      $('rollNext').disabled=from+span>=project.duration-.0001
      $('deleteNote').disabled=index<0
      $('undoNote').disabled=!history.length
      $('rollForm').querySelector('#applyNote').textContent=index<0?'添加音符':'保存音符'
      editor.clock(playhead())
    }
    function select(n,center=false){
      index=item.notes[n]?n:-1
      if(index>=0){
        const note=item.notes[n]
        if(center)from=Math.min(project.duration-span,Math.max(0,note[0]-span*.25))
        fill(note)
      }else fill([from,Math.min(from+.25,project.duration),item.drums?36:60,90])
      draw()
    }
    editor={clock(seconds){
      const head=$('rollHead')
      head.hidden=seconds<from||seconds>from+span
      head.style.left=100*(seconds-from)/span+'%'
    }}
    select(index,true)
    function page(direction){
      from=Math.min(project.duration-span,Math.max(0,from+span*direction))
      select(item.notes.findIndex(n=>n[1]>from&&n[0]<from+span))
    }
    $('rollPrev').onclick=()=>page(-1)
    $('rollNext').onclick=()=>page(1)
    fields[0].oninput=()=>{$('noteName').textContent=noteName(+fields[0].value)}
    canvas.onclick=e=>{
      const a=from+span*e.offsetX/canvas.clientWidth
      const p=hi-Math.floor((hi-lo+1)*e.offsetY/canvas.clientHeight)
      const n=item.notes.findIndex(note=>note[0]<=a&&note[1]>=a&&note[2]===p)
      if(n>=0){
        select(n)
        locate(item.notes[n][0])
        if(!item.drums)beep(p,.32)
      }else{
        locate(a)
        if(e.detail>=2){
          index=-1
          fill([+a.toFixed(4),Math.min(a+.25,project.duration),p,90])
          draw()
        }
      }
    }
    $('insertNote').onclick=()=>{
      const t=Math.min(project.duration-.02,Math.max(from,playhead()))
      index=-1
      fill([+t.toFixed(4),Math.min(t+.25,project.duration),+fields[0].value,90])
      draw()
    }
    $('closeRoll').onclick=()=>{
      panel.hidden=true
      editor=null
      for(const b of rack.querySelectorAll('[data-edit-track]'))b.setAttribute('aria-pressed','false')
    }
    $('savePart').onclick=()=>saveFile(base+'/midi?shift='+shift+'&part='+i,safe(item.name)+'.mid')
    async function commit(notes,pick,undo=false){
      if(saving)return
      saving=true
      const token=generation,local=editor
      const buttons=panel.querySelectorAll('button')
      buttons.forEach(b=>b.disabled=true)
      try{
        const result=await send(base,{index:i,notes,version:project.version},'PATCH')
        if(token!==generation)return
        if(undo)history.pop()
        else{history.push(item.notes);if(history.length>12)history.shift()}
        project.version=result.version
        Object.assign(item,result.track)
        const row=$('lane'+i).closest('.mixRow')
        row.querySelector('.mixName small').textContent=item.notes.length+' 音符 · 编辑'
        engineChange('midi')
        if(editor===local){
          const n=pick?item.notes.findIndex(n=>n[0]===pick[0]&&n[2]===pick[2]):-1
          select(n>=0?n:Math.max(0,Math.min(index,item.notes.length-1)),true)
          $('rollTip').textContent='MIDI 已保存。原音和原谱未更改，选择此轨为练习谱旋律即可另存。'
        }
      }catch(err){toast(err.message)}
      finally{
        saving=false
        buttons.forEach(b=>b.disabled=false)
        if(editor===local)draw()
      }
    }
    $('rollForm').onsubmit=e=>{
      e.preventDefault()
      const [p,a,d,v]=fields.map(el=>Number(el.value))
      if(a+d>project.duration+.00001)return toast('音符超出歌曲长度。')
      const note=[a,+(a+d).toFixed(6),p,v]
      const notes=item.notes.filter((_,n)=>n!==index)
      notes.push(note)
      commit(notes,note)
    }
    $('deleteNote').onclick=()=>commit(item.notes.filter((_,n)=>n!==index))
    $('undoNote').onclick=()=>commit(history.at(-1),null,true)
    panel.scrollIntoView({block:'nearest'})
  }
  return {open,reset,clock,unselect,source:()=>source,active:()=>active,pitch:()=>applied}
}
