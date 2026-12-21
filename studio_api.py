"""Desktop-only workbench. Results live beside each score, never over the source."""
import io
import math
from pathlib import Path
import shutil
import tempfile
import time
from threading import Lock, BoundedSemaphore
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, Query, Response
from pydantic import BaseModel,ConfigDict,Field
from scipy.io import wavfile

import music
import studio


class Edit(BaseModel):
    model_config=ConfigDict(allow_inf_nan=False,extra='forbid')
    index:int=Field(ge=0,lt=32)
    version:int
    notes:list[tuple[float,float,int,int]]=Field(max_length=studio.LIMIT)


def parse_levels(value,count):
    try:gains=[float(x) for x in value.split(',')]
    except ValueError:gains=[]
    if len(gains)!=count or not all(math.isfinite(x) and 0<=x<=1.5 for x in gains):
        raise HTTPException(422,'请检查各轨音量。')
    return gains


def mount(app,store):
    base='/api/tracks/{uid}/studio'
    lock=Lock()
    renders=BoundedSemaphore(2)
    running={}

    def get(uid):
        path=store.track(uid)/'studio'
        if not (path/'info.json').is_file():raise HTTPException(404,'请先生成分轨。')
        return path,store.read(path)

    @app.get(base)
    def project(uid:str):
        folder=store.track(uid)
        with lock:
            if uid in running:return dict(state='running',id=running[uid])
            if (folder/'studio/info.json').is_file():return store.read(folder/'studio')
        return dict(state='new')

    def split(job,uid,folder):
        def update(pct,msg):store.status(job,pct,msg)
        try:
            with tempfile.TemporaryDirectory(dir=folder,prefix='.tracks-') as stage:
                dest=Path(stage)
                result=studio.build(folder,dest,store.read(folder),update)
                store.save(dest,dict(result,version=1,state='done'))
                with lock:dest.rename(folder/'studio')
            store.status(job,100,'分轨已完成','done')
        except Exception as exc:
            if not isinstance(exc,ValueError):
                import traceback
                traceback.print_exc()
            store.status(job,0,str(exc) if isinstance(exc,ValueError) else '无法完成分轨，请检查可用空间和音频文件。','error')
        finally:
            with lock:running.pop(uid,None)

    @app.post(base)
    def start(uid:str):
        folder=store.track(uid)
        with lock:
            if uid in running:return {'id':running[uid]}
            if (folder/'studio/info.json').exists():raise HTTPException(409,'已有音轨，请重新打开混音台。')
            job=uuid4().hex
            running[uid]=job
            store.status(job,1,'等待处理')
            store.pool.submit(split,job,uid,folder)
        return {'id':job}

    @app.patch(base)
    def edit(uid:str,change:Edit):
        with lock:
            dest,data=get(uid)
            if change.version!=data['version']:raise HTTPException(409,'音轨已在另一窗口更新，请重新打开。')
            if change.index>=len(data['tracks']):raise HTTPException(422,'没有这条音轨。')
            for a,b,p,v in change.notes:
                if not (0<=a<b<=data['duration']+.0001 and 0<=p<=127 and 1<=v<=127):
                    raise HTTPException(422,'请检查音符位置、时长、音高和力度。')
            item=data['tracks'][change.index]
            item['notes']=sorted(change.notes)
            if data['kind']=='midi':
                item['peaks']=music.waveform(studio.synthesize(item,round(data['duration']*music.SR)))
            data['version']+=1
            store.save(dest,data)
            return dict(version=data['version'],track=item)

    @app.get(base+'/midi')
    def export_midi(uid:str,shift:int=Query(0,ge=-12,le=12),part:int|None=Query(None,ge=0)):
        dest,data=get(uid)
        if part is not None and part>=len(data['tracks']):raise HTTPException(422,'没有这条音轨。')
        return Response(studio.midi_bytes(data,store.read(dest.parent),shift,part),media_type='audio/midi')

    def render(dest,data,levels,shift,engine):
        gains=parse_levels(levels,len(data['tracks']))
        try:
            with renders:return studio.mix(dest,data,gains,shift,engine)
        except ValueError as e:raise HTTPException(422,str(e)) from e
        except OSError as e:raise HTTPException(404,'没有找到保存的音轨。') from e

    @app.get(base+'/audio')
    def audio(uid:str,levels:str,shift:int=Query(0,ge=-12,le=12),
              engine:Literal['audio','midi']='audio',format:Literal['wav','mp3']='wav'):
        dest,data=get(uid)
        y=render(dest,data,levels,shift,engine)
        if format=='mp3':
            with tempfile.TemporaryDirectory() as tmp:
                file=Path(tmp)/'mix.mp3'
                music.encode(y,file)
                return Response(file.read_bytes(),media_type='audio/mpeg')
        buffer=io.BytesIO()
        wavfile.write(buffer,music.SR,(y*32767).astype('<i2'))
        return Response(buffer.getvalue(),media_type='audio/wav')

    @app.post(base+'/practice')
    def practice(uid:str,levels:str,shift:int=Query(0,ge=-12,le=12),
                 engine:Literal['audio','midi']='audio',lead:int|None=Query(None,ge=0)):
        dest,data=get(uid)
        info=store.read(dest.parent)
        notes=info['notes']
        if lead is not None:
            if lead>=len(data['tracks']) or not data['tracks'][lead]['notes']:
                raise HTTPException(422,'请为主旋律选择有音符的音轨。')
            notes=studio.melody(data['tracks'][lead])
            info['offset']=notes[0][0]
        y=render(dest,data,levels,shift,engine)
        if abs(y).max()<.00001:raise HTTPException(422,'混音没有声音，请打开至少一条有声轨道。')
        new=uuid4().hex
        folder=store.DATA/new
        info.pop('hasVocals',None)
        info.update(id=new,mode='practice',created=int(time.time()*1000),peaks=music.waveform(y),
                    title=info['title'][:138]+' · '+('C 调' if (info['key']+shift)%12==0 else '')+'练习版',
                    notes=[[a,b,max(21,min(p+shift,108))] for a,b,p in notes],key=(info['key']+shift)%12)
        if (info.get('source') or {}).get('method')=='downie':
            info['source'].setdefault('downloadId',uid)
        folder.mkdir()
        try:
            music.encode(y,folder/'audio.mp3')
            store.save(folder,info)
        except Exception:
            shutil.rmtree(folder,ignore_errors=True)
            raise
        return {'id':new}

    return running
