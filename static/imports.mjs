import {captureTab} from './recorder.mjs'

const $=id=>document.getElementById(id)
const clipPicker='<div class="clip"><label><input type="checkbox" id="useClip"> 截取片段</label><small>最长 10 分钟</small></div>'+
  '<div id="range" hidden><label>开始<input id="startTime" value="0:00" placeholder="分:秒"></label><label>结束<input id="endTime" placeholder="分:秒"></label></div>'+
  '<div class="hintError" id="clipError" role="alert"></div>'
function timeValue(raw){
  const s=raw.trim()
  if(!/^(?:\d+:)?\d+(?:\.\d+)?$/.test(s))return NaN
  if(!s.includes(':'))return Number(s)
  const [m,n]=s.split(':').map(Number)
  return n<60?60*m+n:NaN
}
function clipRange(){
  if(!$('useClip').checked)return {}
  const start=timeValue($('startTime').value),end=timeValue($('endTime').value)
  let message=''
  if(!Number.isFinite(start+end))message='请填写开始和结束时间，例如 0:30 到 1:45。'
  else if(end-start<.5)message='结束时间至少比开始时间晚 0.5 秒。'
  else if(end-start>600)message='片段最长为 10 分钟。'
  $('clipError').textContent=message
  return message?null:{start,end}
}
function setupClip(length=0){
  $('useClip').onchange=()=>{
    $('range').hidden=!$('useClip').checked
    $('clipError').textContent=''
  }
  if(length>600)$('useClip').click()
}

function extractLink(value){
  if(/^(?:BV[a-zA-Z0-9]{10}|av[0-9]+)$/.test(value))return 'https://www.bilibili.com/video/'+value+'/'
  const found=value.match(/https?:\/\/[^\s，。、【】「」<>]+/i)
  if(!found)return null
  try{
    const url=new URL(found[0])
    if(/^(?:(?:www\.|m\.)?bilibili\.com|b23\.tv|(?:(?:www|m|music)\.)?youtube\.com|youtu\.be)$/.test(url.host)&&!url.username&&!url.password)return url.href
  }catch{}
  return false
}

export function mountImports({api,send,load,dialog,watchTransfer,toast,icon,fmt,esc,failure,canDrop,phoneMode=false}){
  const remote=document.documentElement.hasAttribute('data-remote')
  const limit=remote?'120 MB':'1 GB'
  const modal=$('dialog')
  const names={bili:'B 站',youtube:'YouTube',openverse:'开放曲库'}
  let version=0,stopCapture,previewURL
  let downieReady=false
  let modePicker='<label class="field">旋律识别<select id="mode"><option value="auto">自动选择</option><option value="singing">AI 人声分离</option><option value="vocal">人声优先（快速）</option><option value="melody">器乐旋律</option></select></label>'
  const ready=api('/api/health').then(health=>{
    downieReady=!!health.downie
    if(!health.singing)modePicker=modePicker.replace('value="singing"','value="singing" disabled')
    return health
  }).catch(()=>({}))
  function dispose(){
    version++
    stopCapture?.(true)
    stopCapture=null
    if(previewURL)URL.revokeObjectURL(previewURL)
    previewURL=null
  }
  // The previous dialog's close event may arrive after a new search opens.
  modal.addEventListener('close',()=>{if(!modal.open)dispose()})
  window.addEventListener('pagehide',dispose)

  function revealButton(id,node){
    node.onclick=async()=>{
      try{await send('/api/downie/'+id+'/reveal',{})}
      catch(err){node.textContent=err.message}
    }
  }
  function mp3Ready(id,name){
    dialog('MP3 已提取','<div class="selectedVideo">'+icon('file-audio')+'<div><b>'+esc(name)+'</b><small>音频和原视频已保存在同一个文件夹</small></div></div>'+
      '<button class="primary" id="showMP3">'+icon('folder-open')+'在 Finder 中显示</button>')
    revealButton(id,$('showMP3'))
  }
  async function runJob(request,retry,{downie=false,audioOnly=false,upload=false}={}){
    $('audio').pause()
    dispose()
    dialog(audioOnly?'正在提取 MP3':'正在生成简谱','<p id="stage">'+(downie?'发送到 Downie 4':'准备音频')+'</p><progress id="progress" max="100"></progress>'+
      '<p class="meta" id="processNote">'+(phoneMode?'正在发送到 Mac，收到确认前请保留此页。':'音轨提取和简谱分析在本机完成。')+'</p>'+
      '<div class="sourceLinks" id="waitLinks" hidden><button id="showFolder">'+icon('folder-open')+'打开下载文件夹</button>'+
      '<button id="stopDownie">停止等待</button></div>',true)
    let id,stopTransfer
    if(remote&&upload){
      $('stage').textContent='准备发送文件…'
      $('processNote').textContent='远程传输可能较慢。收到 Mac 确认前请保留此页。'
      stopTransfer=watchTransfer($('stage'),$('progress'),true)
    }
    try{
      try{id=(await request).id}finally{stopTransfer?.()}
      if(phoneMode)localStorage.setItem('shipu.pending',id)
      if(downie){
        revealButton(id,$('showFolder'))
        $('stopDownie').onclick=async()=>{
          $('stopDownie').disabled=true
          try{await send('/api/downie/'+id+'/stop',{})}
          catch(err){if($('processNote'))$('processNote').textContent=err.message}
        }
      }
      for(;;){
        const job=await api('/api/progress/'+id)
        if(phoneMode&&!['waiting','running'].includes(job.state))localStorage.removeItem('shipu.pending')
        if(job.state==='error'||job.state==='cancelled')throw new Error(job.message)
        if(job.state==='done'){
          if(job.audioOnly)return mp3Ready(id,job.filename)
          break
        }
        const waiting=job.state==='waiting'
        $('waitLinks').hidden=!waiting
        $('stage').textContent=job.message+(waiting?'…':'　'+job.progress+'%')
        if(waiting)$('progress').removeAttribute('value')
        else $('progress').value=job.progress
        $('processNote').textContent=waiting?'如有选集、画质或下载确认，请在 Downie 4 中处理。完成后会自动提取音频。停止等待不会取消 Downie 的下载。':
          (phoneMode?'Mac 已接收，切走后会继续处理。请保持电脑唤醒。':downie?'原视频和 MP3 会保存在本机的 Downie下载 文件夹。':'音轨提取和简谱分析在本机完成。')
        await new Promise(resolve=>setTimeout(resolve,waiting?850:350))
      }
      await load(id)
      modal.close()
      toast(downie?'已生成简谱，原视频和 MP3 已保留':'已生成简谱，保存到我的曲谱')
    }catch(err){
      if(phoneMode&&id&&localStorage.getItem('shipu.pending')){
        dialog('重新连接任务','<p>'+esc(err.message)+'</p><p>如已完成制谱，可以在「我的曲谱」中打开。</p><button class="primary" id="retryJob">重新连接</button><button class="secondary" id="leaveJob">返回曲库</button>')
        $('retryJob').onclick=()=>runJob({id})
        $('leaveJob').onclick=()=>{localStorage.removeItem('shipu.pending');modal.close();$('library').click()}
        return
      }
      if(retry)retry(err.message,id)
      else failure(err)
    }
  }
  function fileDialog(file,take=null,notice=''){
    dispose()
    const preview=take?'<audio controls id="preview"></audio><label class="field">曲名<input id="takeName" maxlength="150" value="'+esc(take.title)+'"></label>'+
      '<div class="sourceLinks"><button id="again">'+icon('rotate-ccw')+'重新录制</button><a id="saveTake">'+icon('download')+'保存录音</a></div>':
      '<label class="pick">'+icon('cloud-upload')+'<b id="filename">点击选择或拖入音频、视频'+(phoneMode?'':'、MIDI')+'</b><small id="filesize">MP3、WAV、M4A、MP4、MOV、MKV、WebM'+(phoneMode?'':'、MID')+' 等</small><small>文件最大 '+limit+'，视频只提取音轨</small><input id="file" type="file" accept="audio/*,video/*,.ogg,.opus,.aac,.m4a,.flac,.wav,.mp3,.aiff,.mp4,.webm,.mov,.mkv,.flv,.m4v,.avi'+(phoneMode?'':',.mid,.midi')+'"  hidden></label>'
    dialog(take?'试听录音':phoneMode?'导入音视频':'导入音视频或 MIDI',preview+modePicker+clipPicker+
      '<button id="start" class="primary" disabled>'+icon('audio-lines')+'生成简谱</button>'+
      '<p class="meta">'+(remote?'文件将通过网络发到 Mac。视频较大时，直接分享链接可节省手机流量。':phoneMode?'文件将发送到已配对的 Mac 处理。':'只在本机处理。')+'超过 10 分钟的内容请截取片段。</p>')
    setupClip()
    $('clipError').textContent=notice
    function choose(f){
      if(!f)return
      if(!f.size||f.size>(remote?120*1024**2:1024**3)){
        $('filename').textContent='请选择 '+limit+' 以内的有效文件'
        $('start').disabled=true
        return
      }
      const midi=!phoneMode&&/\.midi?$/i.test(f.name)
      $('mode').parentElement.hidden=$('useClip').closest('.clip').hidden=midi
      if(midi){$('useClip').checked=false;$('useClip').onchange()}
      $('start').innerHTML=icon('audio-lines')+(midi?'导入 MIDI 音轨':'生成简谱')
      $('clipError').textContent=midi&&f.size>16*1024**2?'MIDI 上限为 16 MB。':notice
      file=f
      $('filename').textContent=f.name
      $('filesize').textContent=(f.size/1048576).toFixed(2)+' MB　·　点击重新选择'
      $('start').disabled=midi&&f.size>16*1024**2
    }
    if(take){
      previewURL=URL.createObjectURL(take.blob)
      $('preview').src=previewURL
      $('saveTake').href=previewURL
      $('saveTake').download=take.title+'.'+take.ext
      $('takeName').oninput=()=>$('saveTake').download=($('takeName').value.trim()||'网页录音')+'.'+take.ext
      $('again').onclick=()=>recordDialog($('takeName').value)
      $('start').disabled=false
    }else{
      $('file').onchange=e=>choose(e.target.files[0])
      choose(file)
    }
    $('start').onclick=()=>{
      const clip=clipRange()
      if(!clip)return
      const body=new FormData()
      if(take){
        take.title=$('takeName').value.trim()||'网页录音'
        $('preview').pause()
        body.set('file',take.blob,take.title.replace(/[/\\]/g,'-')+'.'+take.ext)
      }else body.set('file',file)
      body.set('mode',$('mode').value)
      for(const [k,v] of Object.entries(clip))body.set(k,v)
      runJob(api('/api/import',{method:'POST',body}),message=>fileDialog(file,take,message),{upload:true})
    }
  }

  function recordDialog(name=''){
    dispose()
    $('audio').pause()
    const title=name||'网页录音 '+new Date().toLocaleDateString('sv-SE')
    const token=version
    dialog('录制网页声音','<div class="recordGuide"><div>'+icon('monitor')+'</div><b>先在另一个标签页打开视频</b>'+
      '<p>用电脑版 Chrome 或 Edge，选择视频所在的标签页，勾选「分享标签页音频」。分享后播放所需片段，再回到拾谱停止录音。</p></div>'+
      '<p class="hintError" id="recordHint" role="alert"></p>'+
      '<button class="primary" id="pickTab">'+icon('audio-lines')+'选择标签页并录音</button>'+
      '<p class="meta">只录所选标签页的声音，不保存画面，也不使用麦克风。请仅录制有权使用的内容。</p>')
    const failed=message=>{
      if(token!==version)return
      if(!$('pickTab'))recordDialog(title)
      $('recordHint').textContent=message
      $('pickTab').disabled=false
    }
    $('pickTab').onclick=()=>{
      $('pickTab').disabled=true
      $('recordHint').textContent=''
      let lastSound=0
      captureTab({
        cancelled:()=>token!==version || !modal.open,
        error:failed,
        ready:stop=>{
          stopCapture=stop
          dialog('正在录制标签页','<div class="recordGuide"><b id="counter">00:00</b><div class="meter"><div id="level"></div></div><p id="listen">请在选中的标签页播放视频</p></div>'+
            '<button class="primary" id="stopRecording">'+icon('circle-stop')+'停止并试听</button><div class="sourceLinks"><small>录满约 10 分钟自动停止</small><button id="discard">放弃录音</button></div>')
          $('stopRecording').onclick=()=>stop()
          $('discard').onclick=()=>recordDialog(title)
        },
        tick:(seconds,peak)=>{
          if(peak>.001)lastSound=seconds
          $('counter').textContent=fmt(seconds)
          $('level').style.width=Math.min(100,100*Math.sqrt(peak))+'%'
          $('listen').textContent=lastSound&&seconds-lastSound<2?'已收到标签页声音':'请在选中的标签页播放视频'
        },
        complete:(blob,ext)=>fileDialog(null,{blob,ext,title})
      })
    }
  }
  function videoDialog(row,back=null,notice=''){
    dispose()
    const {title,creator,link,length}=row
    const detail=[creator,length?fmt(length):''].filter(Boolean).map(esc).join(' · ')
    const downloader='<label class="field">下载方式<select id="downloader"><option value="downie" '+(downieReady?'':'disabled')+'>Downie 4'+(downieReady?'':'（未安装）')+'</option><option value="direct">内置取音</option></select></label>'
    dialog('从视频提取旋律','<div class="selectedVideo">'+icon('video')+'<div><b>'+esc(title)+'</b><small>'+detail+'</small>'+
      '<a id="originalPage" target="_blank" rel="noopener noreferrer" href="'+esc(link)+'">打开原视频 '+icon('arrow-up-right')+'</a></div></div>'+
      downloader+modePicker+clipPicker+'<div class="extractActions"><button class="primary" id="extract"></button>'+
      '<button class="secondary" id="onlyMP3">'+icon('headphones')+'仅提取 MP3</button></div>'+
      '<p class="meta" id="methodHint"></p>'+
      '<div class="sourceLinks"><button id="back">'+(back?'返回搜索结果':'导入本地视频')+'</button><button id="recordVideo">'+icon('audio-waveform')+'录制标签页</button></div>')
    setupClip(length)
    $('clipError').textContent=notice
    $('downloader').value=downieReady&&!phoneMode?'downie':'direct'
    function displayMethod(){
      const downie=$('downloader').value==='downie'
      $('onlyMP3').hidden=!downie
      $('extract').innerHTML=icon('audio-lines')+(downie?'下载并制谱':'提取音频并制谱')
      $('methodHint').textContent=downie?(phoneMode?'Mac 上的 Downie 4 会保留视频和 MP3，可能需要在电脑上确认。':'Downie 4 下载视频，FFmpeg 自动提取 MP3。两份文件都会保留，请仅处理有权使用的内容。'):'使用内置工具提取音轨，下载上限 120 MB。请仅处理有权使用的内容。'
    }
    $('downloader').onchange=displayMethod
    displayMethod()
    $('recordVideo').onclick=()=>recordDialog(title)
    $('back').onclick=back||(()=>fileDialog())
    function begin(audioOnly){
      const clip=clipRange()
      if(!clip)return
      const mode=$('mode').value,method=$('downloader').value
      const downie=method==='downie'
      runJob(send('/api/video',{url:link,mode,method,audioOnly,...clip}),(message,id)=>{
        videoDialog(row,back,message)
        $('mode').value=mode
        $('downloader').value=method
        $('downloader').onchange()
        if(clip.end){
          $('useClip').checked=true
          $('range').hidden=false
          $('startTime').value=clip.start
          $('endTime').value=clip.end
        }
        if(downie&&id&&!phoneMode){
          const button=document.createElement('button')
          button.className='showSaved'
          button.textContent='打开本次下载文件夹'
          revealButton(id,button)
          $('clipError').append(button)
        }
      },{downie,audioOnly})
    }
    $('extract').onclick=()=>begin(false)
    $('onlyMP3').onclick=()=>begin(true)
  }
  async function search(q,source='bili'){
    dispose()
    const token=version
    const url=extractLink(q)
    if(url===false){
      dialog('导入视频','<p>支持 B 站和 YouTube 的视频链接。其他平台可以在浏览器播放后录制标签页声音。</p><button class="primary" id="other">'+icon('audio-lines')+'网页录音</button>')
      $('other').onclick=()=>recordDialog()
      return
    }
    if(url)return videoDialog({link:url,title:'视频链接',creator:new URL(url).hostname})
    if(!q || q.length>100){toast('请输入 100 个字以内的歌名或视频链接');return}
    const sites={bili:'https://search.bilibili.com/all?keyword=',youtube:'https://www.youtube.com/results?search_query='}
    const tabs=Object.entries(names).map(([key,name])=>'<button data-service="'+key+'" class="'+(source===key?'chosen':'')+'">'+name+'</button>').join('')
    const external=sites[source]?'<a href="'+sites[source]+encodeURIComponent(q)+'" target="_blank" rel="noopener noreferrer">去 '+names[source]+' 搜索 '+icon('arrow-up-right')+'</a>':'<button id="instead">导入本地文件</button>'
    dialog('在线搜歌','<form id="lookup"><input class="textField" id="keyword" aria-label="歌名或视频链接" value="'+esc(q)+'" maxlength="2048" required><button aria-label="搜索">'+icon('search')+'</button></form>'+
      '<div class="services">'+tabs+'</div><div id="hits"><p>正在搜索'+names[source]+'…</p><progress></progress></div>'+
      '<div class="sourceLinks">'+external+'<button id="recordHit">'+icon('audio-waveform')+'网页录音</button></div>')
    $('recordHit').onclick=()=>recordDialog(q)
    if($('instead'))$('instead').onclick=()=>fileDialog()
    $('lookup').onsubmit=e=>{e.preventDefault();$('search').value=$('keyword').value;search($('keyword').value.trim(),source)}
    for(const tab of modal.querySelectorAll('[data-service]')){
      tab.onclick=()=>search($('keyword').value.trim()||q,tab.dataset.service)
    }
    try{
      const list=await api('/api/search?source='+source+'&q='+encodeURIComponent(q))
      if(version!==token || !modal.open)return
      const open=source==='openverse'
      const rows=list.map((r,i)=>{
        const info=[r.creator,open?r.provider:'',open?r.license:'',r.length?fmt(r.length):''].filter(Boolean).map(esc).join(' · ')
        return '<div class="result">'+icon(open?'music':'video')+'<div class="info"><a class="resultTitle" target="_blank" rel="noopener noreferrer" href="'+esc(/^https?:\/\//.test(r.link)?r.link:'#')+'" title="'+esc(r.title)+'"><b>'+esc(r.title)+'</b>'+icon('arrow-up-right')+'</a><small>'+info+'</small></div>'+
          '<button class="go" '+(open?'data-online="'+i+'"':'data-video="'+i+'"')+'>'+(open?'下载制谱':'提取制谱')+'</button></div>'
      }).join('')
      $('hits').innerHTML=list.length?(open?modePicker:'')+'<div class="scrollResults">'+rows+'</div>':'<p class="nothing">未找到相关结果，试试其他平台或粘贴视频链接。</p>'
      for(const el of modal.querySelectorAll('[data-video]')){
        el.onclick=()=>videoDialog(list[+el.dataset.video],()=>search(q,source))
      }
      for(const el of modal.querySelectorAll('[data-online]')){
        el.onclick=()=>runJob(send('/api/online',{id:list[+el.dataset.online].id,mode:$('mode').value}))
      }
    }catch(err){
      if(version===token&&modal.open)$('hits').textContent=err.message
    }
  }
  $('searchForm').onsubmit=e=>{
    e.preventDefault()
    const q=$('search').value.trim()
    if(!q){$('search').focus();toast('输入歌名或视频链接后按回车');return}
    search(q)
  }
  $('record').onclick=()=>recordDialog()
  $('import').onclick=()=>fileDialog()
  window.addEventListener('dragover',e=>{
    if(!e.dataTransfer.types.includes('Files'))return
    e.preventDefault()
    if(!modal.open)$('drop').hidden=false
  })
  window.addEventListener('dragleave',e=>{if(!e.relatedTarget)$('drop').hidden=true})
  window.addEventListener('drop',e=>{
    e.preventDefault();$('drop').hidden=true
    if(canDrop()&&(!modal.open||$('file'))&&e.dataTransfer.files.length)fileDialog(e.dataTransfer.files[0])
  })
  return {ready,runJob}
}
