"""Use synthetic media for cancellation and MP3-only UI checks without more downloads."""
from pathlib import Path
import tempfile
import threading
import time
import sys

from playwright.sync_api import sync_playwright
import uvicorn

from test_downie import make_video,LINK
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server


def run():
    folders=[]
    def submit(url,dest):
        assert url==LINK
        folders.append(dest)
        if len(folders)>1:
            make_video(dest/'测试音乐.mp4')
    server.downie.launch=submit
    server.downie.application=lambda:Path('/Applications/Downie 4.app')
    server.downie.SETTLE=.4
    server.downie.POLL=.2
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':390,'height':844})
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.set_default_timeout(10000)
        page.goto('http://127.0.0.1:18686/')
        page.wait_for_selector('#score .symbol')
        page.fill('#search',LINK)
        page.press('#search','Enter')
        page.click('#useClip')
        page.fill('#startTime','0:01')
        page.fill('#endTime','0:03')
        page.click('#extract')
        page.click('#stopDownie')
        page.wait_for_selector('#clipError:text("已停止等待")')
        assert page.input_value('#startTime')=='1' and page.input_value('#endTime')=='3'
        assert not list(folders[0].glob('*.mp3'))
        page.click('#onlyMP3')
        page.wait_for_selector('#showMP3')
        page.screenshot(path='/tmp/jianpu-check/only-mp3.png')
        assert len(list(folders[1].glob('*.mp3')))==1
        assert page.evaluate('async()=> (await (await fetch("/api/tracks")).json()).length')==0
        assert not errors,errors
        browser.close()
        print('Stop waiting, clip retention and audio-only UI passed')


if __name__=='__main__':
    Path('/tmp/jianpu-check').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        server.DATA=Path(tmp)/'library'
        server.downie.ROOT=Path(tmp)/'Downie下载'
        srv=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18686,log_level='error'))
        worker=threading.Thread(target=srv.run,daemon=True)
        worker.start()
        while not srv.started: time.sleep(.1)
        try:
            run()
        finally:
            srv.should_exit=True
            worker.join(3)
