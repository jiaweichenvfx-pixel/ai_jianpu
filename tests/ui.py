"""Run against a temporary library, using the installed Google Chrome."""
import os
from pathlib import Path
import tempfile
import time
import sys
import threading
import io

import uvicorn
from playwright.sync_api import sync_playwright
from scipy.io.wavfile import write
import numpy as np

from test_music import synth, SR
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server


def check_pinned_controls(page):
    # A Playwright locator click would scroll an off-screen button into view,
    # hiding the very bug this test is intended to catch.
    def click_visible(selector):
        control=page.locator(selector)
        assert control.evaluate("""el=>{
            const r=el.getBoundingClientRect()
            return r.top>=0 && r.bottom<=innerHeight && r.left>=0 && r.right<=innerWidth &&
              el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))
        }"""), (selector,control.bounding_box())
        box=control.bounding_box()
        page.mouse.click(box['x']+box['width']/2, box['y']+box['height']/2)

    for width in [1120,375]:
        page.set_viewport_size({'width':width,'height':480})
        page.reload()
        page.wait_for_function('audio.readyState>=2 && document.querySelector("#score .symbol")')
        click_visible('#play')
        page.evaluate('audio.currentTime=audio.duration*.65')
        page.wait_for_function('scrollY>160 && !audio.seeking && document.querySelector("#score .now")')
        assert page.get_attribute('#follow','aria-pressed')=='true'
        y=page.evaluate('scrollY')
        click_visible('#play')
        page.wait_for_function('audio.paused')
        assert page.evaluate('scrollY')==y
        click_visible('#play')
        page.wait_for_function('!audio.paused')
        page.mouse.move(width/2,320)
        page.mouse.wheel(0,-360)
        page.wait_for_selector('#follow[aria-pressed="false"]')
        away=page.evaluate('scrollY')
        page.evaluate('audio.currentTime=audio.duration*.86')
        page.wait_for_function('!audio.seeking && document.querySelector("#score .now")')
        assert page.evaluate('scrollY')==away
        click_visible('#follow')
        page.wait_for_function("""()=>{
          const r=document.querySelector('#score .now')?.getBoundingClientRect()
          return r && r.top>=document.querySelector('#player').getBoundingClientRect().bottom &&
              r.bottom<=innerHeight
        }""")
        assert page.get_attribute('#follow','aria-pressed')=='true'
        click_visible('#play')
        page.wait_for_function('audio.paused')
        page.keyboard.press('Space')
        page.wait_for_function('!audio.paused')
        page.keyboard.press('Space')
        page.wait_for_function('audio.paused')
    page.set_viewport_size({'width':1440,'height':960})
    page.reload()
    page.wait_for_selector('#score .symbol')



def check_practice(page):
    for width in (1130,375):
        page.set_viewport_size({'width':width,'height':640})
        page.reload()
        page.wait_for_function('audio.readyState>=2 && document.querySelector("#score .symbol")')
        assert page.is_visible('#harp')
        page.click('#harp')
        assert page.is_visible('#harpGuide')
        assert page.get_attribute('#synth','aria-pressed')=='true'
        assert page.locator('#score .harpTab').count()==83
        page.click('#original')
        assert '原音' in page.inner_text('#harpGuide')
        page.click('#synth')
        page.click('#harp')
        assert not page.locator('#score .harpTab').count()
        page.click('#original')
        assert page.is_visible('#practice')
        page.click('#practice')
        assert page.is_visible('#practicePanel') and page.evaluate('audio.paused')
        page.click('#score [data-note="3"]')
        page.click('#score [data-note="1"]')
        page.wait_for_function('!audio.paused && !audio.seeking')
        assert page.locator('#score .inRange').count()==3
        assert page.get_attribute('#score .pointA','data-note')=='1'
        assert page.get_attribute('#score .pointB','data-note')=='3'
        assert page.is_visible('#breath')
        page.check('#breath')
        page.evaluate('audio.currentTime=1.8')
        page.wait_for_function('audio.paused && document.querySelector("#practiceText").innerText.includes("换气")')
        page.wait_for_function('!audio.paused && !audio.seeking')
        page.wait_for_function('audio.currentTime<1 && !audio.seeking')
        assert page.evaluate('audio.currentTime')>=.31
        page.click('#play')
        page.uncheck('#breath')
        page.click('#synth')
        assert page.locator('#score .inRange').count()==3
        page.click('#pickAgain')
        assert not page.locator('#score .inRange').count()
        page.keyboard.press('Escape')
        assert page.is_hidden('#practicePanel')
        page.click('#edit')
        page.locator('#score [data-note="72"]').first.click()
        assert page.locator('#editor').evaluate('e=>e.getBoundingClientRect().top>=player.getBoundingClientRect().bottom-1')
        assert page.locator('#score .selected').first.evaluate('e=>e.getBoundingClientRect().bottom<=innerHeight')
        page.click('#edit')
    page.set_viewport_size({'width':1440,'height':960})
    page.reload()
    page.wait_for_selector('#score .symbol')

def run(chrome, base):
    browser=chrome.launch(channel='chrome', headless=True)
    page=browser.new_page(viewport={'width':1440,'height':960})
    errors=[]
    page.on('pageerror',lambda err:errors.append(str(err)))
    page.set_default_timeout(12000)
    response=page.goto(base)
    assert response.ok, 'The music studio should be available'
    page.wait_for_selector('#score .symbol')
    page.wait_for_timeout(300)
    page.screenshot(path='/tmp/jianpu-check/desktop.png',full_page=True)
    assert page.title().startswith('拾谱')
    check_practice(page)
    check_pinned_controls(page)
    assert page.get_attribute('#simple','aria-pressed')=='true'
    assert not page.locator('#score .tie').count()
    page.click('#play')
    page.wait_for_timeout(870)
    assert page.locator('audio').evaluate('el=>el.currentTime')>.2
    page.click('#play')
    page.click('#synth')
    page.click('#score [data-note="6"]')
    page.click('#play')
    page.wait_for_timeout(480)
    page.click('#play')
    assert page.locator('audio').evaluate('el=>el.currentTime')>2
    page.click('#edit')
    assert page.is_disabled('#simple')
    assert page.get_attribute('#originalScore','aria-pressed')=='true'
    page.click('#score [data-note="0"]')
    page.click('#higher')
    assert page.locator('#score [data-note="0"]').first.text_content().strip()=='4'
    page.click('#undo')
    page.click('#edit')
    assert page.get_attribute('#simple','aria-pressed')=='true'
    page.click('#export')
    with page.expect_download() as download:
        page.click('#midi')
    assert download.value.suggested_filename.endswith('.mid')
    page.click('#export')
    with page.expect_download() as download:
        page.click('#png')
        page.wait_for_timeout(300)
    assert download.value.path().stat().st_size>10000
    download.value.save_as('/tmp/jianpu-check/picture.png')
    page.pdf(path='/tmp/jianpu-check/test.pdf',format="A4")
    page.set_viewport_size({'width':390,'height':844})
    page.wait_for_timeout(300)
    page.screenshot(path='/tmp/jianpu-check/phone.png',full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth')<=390
    assert page.locator('#search').bounding_box()['width']>140
    page.click('#import')
    assert 'video/*' in page.get_attribute('#file','accept')
    buf=io.BytesIO()
    write(buf,SR,(synth([(60,1),(64,1),(67,1),(72,1)]*3)*30000).astype(np.int16))
    page.set_input_files('#file',{'name':'录音测试.wav','mimeType':'audio/wav','buffer':buf.getvalue()})
    page.click('#start')
    page.wait_for_selector('#songName:text("录音测试")',timeout=18000)
    page.click('#library')
    page.wait_for_selector('#tracks :text("录音测试")')
    uid=page.locator('#tracks [data-open]').first.get_attribute('data-open')
    linked=browser.new_page()
    linked.goto(base+'?track='+uid)
    linked.wait_for_selector('#score .symbol')
    assert linked.inner_text('#songName')=='录音测试'
    linked.close()
    page.click('#tracks [data-open]')
    page.click('#originalScore')
    page.click('#settings')
    assert page.is_enabled('#grid') and page.input_value('#grid')=='4'
    page.click('#close')
    page.reload()
    page.wait_for_selector('#originalScore[aria-pressed="true"]')
    page.click('#simple')
    page.click('#settings')
    assert page.is_disabled('#grid') and page.input_value('#grid')=='2'
    page.select_option('#pickup','1')
    page.click('#settingsSave')
    assert page.locator('#score .symbol').first.text_content()=='0'
    page.click('#key')
    page.click('[data-key="2"]')
    page.wait_for_timeout(530)
    page.reload()
    page.wait_for_selector('#songName:text("录音测试")')
    assert 'D' in page.locator('#key').inner_text()
    assert page.get_attribute('#simple','aria-pressed')=='true'
    assert page.evaluate("async id=>(await (await fetch('/api/tracks/'+id)).json()).grid",uid)==4
    assert page.locator('#score .symbol').first.text_content()=='0'
    page.set_viewport_size({'width':1280,'height':860})
    page.fill('#search','【视频】 https://b23.tv/aa777?track=demo')
    page.press('#search','Enter')
    page.wait_for_selector('#extract')
    assert 'b23.tv' in page.get_attribute('#originalPage','href')
    if page.evaluate("async()=> (await (await fetch('/api/health')).json()).downie"):
        assert page.locator('#downloader').count()==1
        assert page.input_value('#downloader')=='downie'
        assert page.is_visible('#onlyMP3')
        page.select_option('#downloader','direct')
        assert not page.is_visible('#onlyMP3')
        page.select_option('#downloader','downie')
    page.click('#useClip')
    page.fill('#startTime','2:00')
    page.fill('#endTime','1:00')
    page.click('#extract')
    assert '结束' in page.inner_text('#clipError')
    page.click('#close')
    page.click('#record')
    page.screenshot(path='/tmp/jianpu-check/recorder.png')
    # Only a generated oscillator and an empty canvas are supplied in this test.
    page.evaluate("""() => {
      navigator.mediaDevices.getDisplayMedia = async () => {
        const ctx=new AudioContext(),out=ctx.createMediaStreamDestination()
        const osc=ctx.createOscillator()
        for(let i=0;i<12;i++) osc.frequency.setValueAtTime([261.6,330,392,523][i%4],ctx.currentTime+i*.35)
        osc.connect(out)
        osc.start()
        window.testContext=ctx
        const track=document.createElement('canvas').captureStream(10).getVideoTracks()[0]
        track.getSettings=()=>({displaySurface:'browser'})
        window.testInput = new MediaStream([track,...out.stream.getAudioTracks()])
        return window.testInput
      }
    }""")
    page.click('#pickTab')
    page.wait_for_selector('#stopRecording')
    page.wait_for_timeout(3200)
    page.click('#stopRecording')
    page.wait_for_selector('#preview')
    assert page.evaluate("testInput.getTracks().every(t=>t.readyState==='ended')")
    page.fill('#takeName','标签页旋律')
    with page.expect_download() as rec:
        page.click('#saveTake')
    assert rec.value.path().stat().st_size>1500
    page.click('#start')
    page.wait_for_selector('#songName:text("标签页旋律")', timeout=20000)
    assert len(page.locator('#score [data-note="0"]').all())>=1
    page.click('#export')
    assert page.locator('#mp3').count()==1
    with page.expect_download() as exported:
        page.click('#mp3')
    assert exported.value.suggested_filename=='标签页旋律.mp3'
    assert exported.value.path().stat().st_size>3000
    page.click('#record')
    page.click('#pickTab')
    page.wait_for_selector('#stopRecording')
    page.click('#discard')
    page.wait_for_timeout(200)
    assert page.evaluate("testInput.getTracks().every(t=>t.readyState==='ended')")
    page.evaluate("navigator.mediaDevices.getDisplayMedia=async()=>new MediaStream()")
    page.click('#pickTab')
    page.wait_for_selector('#recordHint:text("音频")')
    page.click('#close')
    if os.environ.get('VIDEO_ONLINE'):
        page.fill('#search','茉莉花 钢琴')
        page.press('#search','Enter')
        page.wait_for_function('() => !document.querySelector("#hits progress")',timeout=22000)
        print("Search panel",page.inner_text('#content')[:130], errors, flush=True)
        page.wait_for_selector('[data-video]',timeout=3000)
        page.screenshot(path='/tmp/jianpu-check/bili.png')
        page.locator('[data-video]').first.click()
        page.wait_for_selector('#extract')
        if not page.is_checked('#useClip'):
            page.click('#useClip')
        page.fill('#startTime','0:01')
        page.fill('#endTime','0:11')
        page.screenshot(path='/tmp/jianpu-check/extract.png')
        if os.environ.get('DOWNIE_ONLINE'):
            page.select_option('#downloader','downie')
        else:
            page.select_option('#downloader','direct')
        page.click('#extract')
        if os.environ.get('DOWNIE_ONLINE'):
            page.wait_for_selector('#stopDownie',timeout=15000)
            page.screenshot(path='/tmp/jianpu-check/await-downie.png')
        page.wait_for_selector('#source :text("B 站")',timeout=90000)
        assert page.inner_text('#duration')=='00:10'
        page.wait_for_timeout(300)
        if os.environ.get('DOWNIE_ONLINE'):
            assert page.is_visible('#showDownload')
            assert 'Downie 4' in page.inner_text('#source')
            page.screenshot(path='/tmp/jianpu-check/done-downie.png',full_page=True)
        print("Bilibili clip imported")
    if os.environ.get('ONLINE'):
        page.fill('#search','茉莉花')
        page.press('#search','Enter')
        page.click('[data-service="openverse"]')
        page.wait_for_selector('[data-online]', timeout=30000)
        page.screenshot(path='/tmp/jianpu-check/online.png')
        page.locator('.result').filter(has_text='KS演示').locator('[data-online]').first.click()
        page.wait_for_selector('#songName:text("KS演示")', timeout=60000)
        page.screenshot(path='/tmp/jianpu-check/real.png',full_page=True)
        print('Online audio imported')
    assert not errors,errors
    browser.close()


if __name__=='__main__':
    Path("/tmp/jianpu-check").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        server.DATA=Path(tmp)/"library"
        server.downie.ROOT=Path(tmp)/"Downie下载"
        config=uvicorn.Config(server.app,host='127.0.0.1',port=18682,log_level='error')
        service=uvicorn.Server(config)
        worker=threading.Thread(target=service.run,daemon=True)
        worker.start()
        while not service.started: time.sleep(.1)
        try:
            with sync_playwright() as pw:
                run(pw.chromium,'http://127.0.0.1:18682/')
        finally:
            service.should_exit=True
            worker.join(3)
        print('UI checks passed')
