"""Serve the UI on loopback. Tracks stay in the local library."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Thread, Lock
import json
import shutil
import subprocess
import sys
import time
import traceback
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Form, UploadFile, Request, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict

import catalog
import downie
import music
import singing
import studio
import studio_api
import video
from companion import Companion
from remote import Remote

MAX_UPLOAD = 1024**3

BASE = Path(__file__).resolve().parent
DATA = BASE/'library'
pool = ThreadPoolExecutor(max_workers=1)
jobs = {}
waiters = {}
wait_lock = Lock()
playback_lock = Lock()
playback_cache = {}
Mode = Literal['auto','melody','vocal','singing']


@asynccontextmanager
async def lifespan(app):
    try:
        if remote.enabled and DATA==BASE/'library' and 'pytest' not in sys.modules:
            try:await remote.start()
            except Exception:traceback.print_exc()
        yield
    finally:
        await remote.stop(shutdown=True)
        await phone.stop()
        # The launcher terminates uvicorn via SIGTERM, before Python's atexit.
        with playback_lock:
            for _, wav in playback_cache.values():
                wav.close()
            playback_cache.clear()


app = FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
phone=Companion(app,BASE)
remote=Remote(sys.modules[__name__],Path.home()/'Library/Application Support/Shipu/remote.json')


@app.middleware('http')
async def local_only(request: Request, call_next):
    if request.scope.get('shipu_phone') is not phone and request.url.hostname not in ('127.0.0.1','localhost','testserver'):
        return JSONResponse({'detail':'仅支持本机访问'},status_code=403)
    origin = request.headers.get('origin')
    if origin and origin!='http://'+request.headers['host']:
        return JSONResponse({'detail':'请从拾谱打开'},status_code=403)
    if request.method=='POST' and int(request.headers.get('content-length') or 0)>MAX_UPLOAD+16384:
        return JSONResponse({'detail':'文件不能超过 1 GB'},status_code=413)
    res = await call_next(request)
    res.headers['Cache-Control']='no-store'
    res.headers['Referrer-Policy']='no-referrer'
    res.headers['X-Frame-Options']='DENY'
    return res


@app.get('/api/phone')
def phone_status():
    return phone.status()

@app.get('/api/android.apk')
def android_app():
    apk=BASE/'output'/'拾谱-Android.apk'
    if not apk.is_file():raise HTTPException(404,'请先构建安卓版。')
    return FileResponse(apk,media_type='application/vnd.android.package-archive',filename='Shipu.apk')


@app.get('/api/remote')
async def remote_status():
    return remote.status()


@app.post('/api/remote')
async def manage_remote(request:Request):
    if request.headers.get('x-shipu')!='desktop':
        raise HTTPException(403,'请从 Mac 上的拾谱设置远程连接。')
    try:data=await request.json()
    except ValueError:data=None
    action=data.get('action') if isinstance(data,dict) else None
    try:
        if action=='start':return await remote.start()
        if action in ('stop','forget'):return await remote.stop(forget=action=='forget')
    except Exception as exc:
        raise HTTPException(503,'远程设置失败，请检查网络和本机存储后重试。') from exc
    raise HTTPException(400,'请选择远程连接方式。')


@app.post('/api/phone')
async def share(request:Request):
    if request.headers.get('x-shipu')!='desktop':
        raise HTTPException(403,'请从 Mac 上的拾谱开启连接。')
    data=await request.json()
    if not isinstance(data,dict) or not isinstance(data.get('host'),str):
        raise HTTPException(400,'请选择连接地址。')
    return await phone.configure(data['host'])


def save(folder, obj):
    folder.mkdir(exist_ok=True,parents=True)
    temp = folder/(uuid4().hex+'.tmp')
    temp.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    temp.replace(folder/'info.json')


def read(folder):
    return json.loads((folder/'info.json').read_text(encoding='utf-8'))


def track(uid):
    if uid=='demo':
        folder = DATA/'demo'
        if not (folder/'info.json').is_file() or not (folder/'audio.mp3').is_file():
            folder.mkdir(parents=True,exist_ok=True)
            info, sample = music.demo()
            music.encode(sample,folder/'audio.mp3')
            save(folder,dict(info,id='demo'))
        return folder
    if len(uid)!=32 or not all(c in '0123456789abcdef' for c in uid) or not (DATA/uid/'info.json').is_file():
        raise HTTPException(404,'未找到该曲谱。')
    return DATA/uid


def status(uid,progress,message,state='running',**extra):
    jobs[uid]=dict(id=uid,progress=progress,message=message,state=state,**extra)


def failed(uid,folder,error):
    # Only remove the staging area, never the video supplied by Downie.
    shutil.rmtree(folder,ignore_errors=True)
    if not isinstance(error,ValueError):
        traceback.print_exc()
    status(uid,0,str(error) if isinstance(error,ValueError) else '处理失败，请检查文件和识别模式。','error')


def process(uid, folder, name, mode, remote, url, start, end, downloaded=None, audio_only=False, previous=None, midi=False):
    def update(pct, message):
        status(uid,pct,message)
    try:
        source = None
        path = folder/('audio.mp3' if previous else 'input')
        if midi:
            if start or end is not None:raise ValueError('MIDI 请直接导入完整文件。')
            info,project=studio.import_midi(path,folder,update)
            save(folder/'studio',dict(project,state='done',version=1))
            path.unlink()
            save(folder,dict(info,id=uid,title=name[:160],created=int(time.time()*1000)))
            status(uid,100,'MIDI 已导入','done')
            return
        if previous:
            source=previous.get('source')
            if source and source.get('method')=='downie':
                source=dict(source,downloadId=source.get('downloadId') or previous['id'])
        if remote:
            update(2,'下载音频')
            source = catalog.download(remote,path,update)
            name = source['title']
        if downloaded:
            path=downloaded
            name=path.stem
            provider='YouTube' if url.startswith(video.YOUTUBE) else 'B 站'
            source=dict(method='downie',kind='video',link=url,provider=provider,
                        creator='Downie 4',title=name,license='')
            update(14,'FFmpeg 正在提取 MP3')
            extracted=music.extract_mp3(path,start,end)
            if audio_only:
                folder.rmdir()
                status(uid,100,'已提取 MP3','done',audioOnly=True,filename=extracted.name)
                return
        elif url:
            source = video.download(url,path,update,start,end)
            name = source['title']
        update(16,'FFmpeg 正在读取音轨')
        # Preserve left/right cues for later stem separation, even with a
        # melody-only first pass. The notation engine receives a mono mix.
        stereo=music.decode(path,start,end,stereo=True)
        y=stereo.mean(axis=0)
        info = music.analyze(y,mode,update,stereo=stereo,vocal_file=folder/'vocals.mp3')
        update(94,'生成简谱')
        if downloaded:
            shutil.copyfile(extracted,folder/'audio.mp3')
        elif not previous:
            music.encode(stereo,folder/'audio.mp3')
            path.unlink()
        clip_start=previous.get('clipStart',0) if previous else start
        save(folder,dict(info,id=uid,title=name[:160],source=source,clipStart=clip_start,created=int(time.time()*1000)))
        status(uid,100,'完成','done')
    except Exception as exc:
        failed(uid,folder,exc)


def download_in_background(uid,folder,url,mode,start,end,audio_only,stop):
    # Waiting for Downie should not block uploads, the analyzer or an app restart.
    dest=downie.ROOT/uid
    try:
        dest.mkdir(parents=True,exist_ok=False)
        downie.launch(url,dest)
        status(uid,4,'等待 Downie 4 完成下载','waiting')
        path=downie.wait(dest,stop)
        with wait_lock:
            waiters.pop(uid,None)
            if stop.is_set() or not path:
                folder.rmdir()
                status(uid,0,'已停止等待，Downie 中的下载不受影响。','cancelled')
                return
            status(uid,12,'视频已下载，准备提取音频')
        pool.submit(process,uid,folder,path.stem,mode,None,url,start,end,path,audio_only)
    except Exception as exc:
        with wait_lock:
            waiters.pop(uid,None)
        failed(uid,folder,exc)


def submit(mode, file=None, remote=None, url=None, start=0, end=None, method='direct', audio_only=False, previous=None):
    if mode=='singing' and not audio_only and not singing.ready():
        raise HTTPException(503,'未安装人声分离模型，请使用人声优先模式。')
    if not 0<=start<=86400 or (end is not None and not .5<=end-start<=music.LIMIT):
        raise HTTPException(422,'请检查起止时间，片段需在 0.5 秒至 10 分钟内。')
    if len(jobs)>60:
        for k,v in list(jobs.items())[:30]:
            if v['state'] not in ('running','waiting'):
                jobs.pop(k,None)
    uid = uuid4().hex
    folder = DATA/uid
    folder.mkdir(parents=True)
    name = '未命名曲谱'
    if previous:
        name = previous['title'][:145]+' · 人声分离版'
        # Own the input before queueing so the original can be edited or removed.
        try:
            shutil.copyfile(DATA/previous['id']/'audio.mp3',folder/'audio.mp3')
        except OSError as exc:
            shutil.rmtree(folder,ignore_errors=True)
            raise HTTPException(404,'找不到原音，请重新导入文件。') from exc
    if file:
        if not file.size or file.size>MAX_UPLOAD:
            folder.rmdir()
            raise HTTPException(422,'请选择 1 GB 以内的音频或视频。')
        name = Path(file.filename or name).stem.strip() or name
        with (folder/'input').open('wb') as out:
            shutil.copyfileobj(file.file,out)
    jobs[uid] = dict(state='running',progress=1,message='等待处理',id=uid)
    if method=='downie':
        stop=Event()
        with wait_lock:
            waiters[uid]=stop
        Thread(target=download_in_background,args=(uid,folder,url,mode,start,end,audio_only,stop),daemon=True).start()
    else:
        midi=bool(file and Path(file.filename or '').suffix.lower() in ('.mid','.midi'))
        pool.submit(process,uid,folder,name,mode,remote,url,start,end,previous=previous,midi=midi)
    return {'id':uid}


@app.get('/api/health')
def health():
    return {'app':'shipu','vocal':music.MODEL.is_file(),'singing':singing.ready(),'video':True,'downie':bool(downie.application())}


@app.get('/api/search')
def search(q: str = Query(min_length=1, max_length=100), source: Literal['openverse','bili','youtube']='openverse'):
    if not q.strip():
        raise HTTPException(422,'请输入歌名。')
    try:
        if source!='openverse':
            return video.search(q.strip(),source)
        return catalog.search(q.strip())
    except ValueError as exc:
        raise HTTPException(503,str(exc)) from exc


class Online(BaseModel):
    id: str
    mode: Mode = 'auto'


@app.post('/api/online')
def online(request: Online):
    if request.id not in catalog.cache:
        raise HTTPException(404,'此结果已失效，请重新搜索。')
    return submit(request.mode,remote=request.id)


class VideoRequest(BaseModel):
    method: Literal['direct','downie'] = 'direct'
    audioOnly: bool = False
    url: str = Field(min_length=1,max_length=2048)
    mode: Mode = 'auto'
    start: float = 0
    end: float | None = None


@app.post('/api/video')
def import_video(request: VideoRequest):
    try:
        url = video.canonical(request.url)
    except ValueError as exc:
        raise HTTPException(422,video.INVALID) from exc
    if request.method=='downie' and not downie.application():
        raise HTTPException(503,'没有找到 Downie 4，请选择内置取音。')
    if request.audioOnly and request.method!='downie':
        raise HTTPException(422,'仅提取 MP3 需要选择 Downie 4。')
    return submit(request.mode,url=url,start=request.start,end=request.end,
                  method=request.method,audio_only=request.audioOnly)


@app.post('/api/downie/{uid}/stop')
def stop_waiting(uid: str):
    with wait_lock:
        if uid not in waiters:
            raise HTTPException(409,'下载已完成或等待已结束。')
        waiters[uid].set()
    return {'stopping':True}


@app.post('/api/downie/{uid}/reveal')
def reveal(uid: str):
    if not downie.reveal(uid):
        raise HTTPException(404,'找不到本次下载的文件夹。')
    return {'opened':True}


@app.post('/api/import')
def upload(file: UploadFile, mode: Mode = Form('auto'), start: float = Form(0), end: float | None = Form(None)):
    return submit(mode,file=file,start=start,end=end)


@app.get('/api/progress/{uid}')
def progress(uid: str):
    if uid not in jobs:
        raise HTTPException(404,'任务不存在。')
    return jobs[uid]


@app.get('/api/tracks')
def listing():
    result = []
    for path in DATA.glob('*/info.json'):
        if path.parent.name=='demo':
            continue
        meta = read(path.parent)
        result.append({k:meta[k] for k in ('id','title','duration','bpm','key','created','mode')})
    return sorted(result,key=lambda x:-x['created'])


@app.get('/api/tracks/{uid}')
def get_track(uid: str):
    return read(track(uid))


@app.get('/api/tracks/{uid}/audio')
def audio(uid: str):
    return FileResponse(track(uid)/'audio.mp3',media_type='audio/mpeg')


@app.get('/api/tracks/{uid}/playback/{channel}')
def playback(uid: str, channel: Literal['audio','vocals']):
    # Browser MP3 seeks can land far from currentTime, especially for VBR.
    # Cache two sample-addressable streams so switching tracks stays fast.
    source = track(uid)/(channel+'.mp3')
    with playback_lock:
        if not source.is_file():
            raise HTTPException(404,'找不到这条音轨。')
        stamp = source.stat().st_mtime_ns
        previous, wav = playback_cache.pop(source, (None, None))
        if stamp != previous:
            try:
                wav = NamedTemporaryFile(prefix='shipu-', suffix='.wav')
                music.playback_wav(source, wav.name)
            except (OSError, subprocess.SubprocessError):
                # Keep playback available even when the temp volume is full.
                traceback.print_exc()
                return FileResponse(source,media_type='audio/mpeg')
        playback_cache[source] = stamp, wav
        if len(playback_cache) > 2:
            playback_cache.pop(next(iter(playback_cache)))
    response = FileResponse(wav.name,media_type='audio/wav')
    # Keep an evicted temporary file alive until this range request finishes.
    response.playback_file = wav
    return response


@app.get('/api/tracks/{uid}/vocals')
def vocals(uid: str):
    file = track(uid)/'vocals.mp3'
    if not file.is_file():
        raise HTTPException(404,'这份曲谱没有单独的人声音轨。')
    return FileResponse(file,media_type='audio/mpeg')


@app.post('/api/tracks/{uid}/singing')
def transcribe_again(uid: str):
    if uid=='demo':
        raise HTTPException(422,'示例曲为器乐演奏。')
    return submit('singing',previous=read(track(uid)))


class Changes(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False,extra='forbid',str_strip_whitespace=True)
    title: str = Field(default=None,min_length=1,max_length=160)
    key: int = Field(default=None,ge=0,le=11)
    notes: list[tuple[float,float,int]] = Field(default=None,min_length=1,max_length=20000)
    bpm: float = Field(default=None,ge=30,le=240)
    meter: Literal[2,3,4] = None
    grid: Literal[2,4] = None
    pickup: int = Field(default=None,ge=0,le=7)


@app.patch('/api/tracks/{uid}')
def patch(uid: str, changes: Changes):
    folder=track(uid)
    info=read(folder)
    if changes.notes:
        prev=0
        for a,b,n in changes.notes:
            if not prev<=a<b<=info['duration']+.001 or not 21<=n<=108:
                raise HTTPException(422,'音符时间或音高不正确。')
            prev=b
    info.update(changes.model_dump(exclude_unset=True))
    save(folder,info)
    return {'saved':True}


@app.delete('/api/tracks/{uid}')
def delete(uid: str):
    folder = track(uid)
    if uid in splitting:raise HTTPException(409,'正在分轨，请等完成后再删除。')
    with playback_lock:
        playback_cache.pop(folder/'audio.mp3', None)
        playback_cache.pop(folder/'vocals.mp3', None)
        shutil.rmtree(folder)
    return {'deleted':True}


splitting=studio_api.mount(app,sys.modules[__name__])

app.mount('/',StaticFiles(directory=BASE/'static',html=True),name='static')
