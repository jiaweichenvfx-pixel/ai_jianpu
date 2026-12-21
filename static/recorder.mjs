// Capture only the audio from one explicitly selected browser tab.
export async function captureTab({ready, tick, complete, error, cancelled}) {
  let input, recorder, timer, context
  let discarded=false, finished=false
  const chunks=[]
  function release(){
    clearInterval(timer)
    input?.getTracks().forEach(track=>track.stop())
    context?.close().catch(()=>{})
    context=null
  }
  function stop(discard=false){
    discarded ||= discard
    if(finished)return
    finished=true
    if(recorder?.state==='recording')recorder.stop()
    release()
  }
  try{
    if(!navigator.mediaDevices?.getDisplayMedia || !window.MediaRecorder){
      throw new Error('当前浏览器不支持标签页录音，请用电脑版 Chrome 或 Edge 打开拾谱。')
    }
    input=await navigator.mediaDevices.getDisplayMedia({
      video:{displaySurface:'browser'},audio:{suppressLocalAudioPlayback:false},
      selfBrowserSurface:'exclude',monitorTypeSurfaces:'exclude',
      systemAudio:'exclude',surfaceSwitching:'exclude'
    })
    if(cancelled()){stop(true);return}
    const audio=input.getAudioTracks()[0], screen=input.getVideoTracks()[0]
    if(!audio || screen?.getSettings().displaySurface!=='browser'){
      throw new Error('没有获得标签页音频。请用 Chrome 或 Edge 选择浏览器标签页，并勾选「分享标签页音频」。')
    }
    // getDisplayMedia requires a video track. No frames enter the recorder.
    screen.enabled=false
    const stream=new MediaStream([audio])
    const mimeType=['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus']
      .find(type=>MediaRecorder.isTypeSupported(type))
    if(!mimeType)throw new Error('浏览器无法编码这段录音，请改用 Chrome 或 Edge。')
    recorder=new MediaRecorder(stream,{mimeType,audioBitsPerSecond:160000})
    context=new AudioContext()
    await context.resume()
    if(cancelled()){stop(true);return}
    const meter=context.createAnalyser()
    meter.fftSize=1024
    const samples=new Float32Array(meter.fftSize)
    context.createMediaStreamSource(stream).connect(meter)
    recorder.ondataavailable=({data})=>{if(data.size&&!discarded)chunks.push(data)}
    recorder.onstop=()=>{
      release()
      if(discarded || cancelled())return
      const blob=new Blob(chunks,{type:mimeType})
      if(!blob.size || performance.now()-start<550){
        error('录音时间太短，请播放视频后重新录制。')
        return
      }
      const ext=mimeType.includes('mp4')?'m4a':mimeType.includes('ogg')?'ogg':'webm'
      complete(blob,ext)
    }
    recorder.onerror=()=>{stop(true);if(!cancelled())error('录制中断，请重新选择标签页。')}
    for(const track of input.getTracks())track.onended=()=>stop()
    const start=performance.now()
    recorder.start(500)
    ready(stop)
    timer=setInterval(()=>{
      const seconds=(performance.now()-start)/1000
      meter.getFloatTimeDomainData(samples)
      let peak=0
      for(const n of samples)peak=Math.max(peak,Math.abs(n))
      tick(seconds,peak)
      if(seconds>=599)stop()
    },100)
  }catch(err){
    stop(true)
    if(!cancelled())error(err.name==='NotAllowedError'?'已取消共享或未授权。请重新选择有声音的视频标签页。':err.message)
  }
}
