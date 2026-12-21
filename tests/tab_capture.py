"""End-to-end test with a generated melody in a separate, isolated Chrome test tab."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import sys
import threading
import time

import uvicorn
from playwright.sync_api import sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server


def check(base):
    # Only the uniquely named tab created in this clean test browser can be chosen.
    title='Shipu-test-'+uuid4().hex
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True,ignore_default_args=['--mute-audio'],
            args=['--auto-select-tab-capture-source-by-title='+title])
        context=browser.new_context()
        source=context.new_page()
        source.set_content('<title>'+title+'</title><button>Play test scale</button>')
        source.evaluate("""()=>{
          document.querySelector('button').onclick=()=>{
            const a=new AudioContext()
            const osc=a.createOscillator()
            const gain=a.createGain()
            gain.gain.value=.018
            for(let i=0;i<64;i++){
              osc.frequency.setValueAtTime([261.625,329.63,392,523.25][i%4],a.currentTime+.5*i)
            }
            osc.connect(gain).connect(a.destination)
            osc.start()
            osc.stop(a.currentTime+32)
            window.testAudio=a
          }
        }""")
        source.click('button')
        page=context.new_page()
        page.on('pageerror',lambda e:print('PAGE ERROR',e))
        page.set_default_timeout(12000)
        page.goto(base)
        page.wait_for_selector('#score .symbol')
        page.click('#record')
        page.evaluate('''()=>{
          const original=navigator.mediaDevices.getDisplayMedia.bind(navigator.mediaDevices)
          navigator.mediaDevices.getDisplayMedia=async opts=>{
            window.granted=await original(opts)
            return granted
          }
        }''')
        page.click('#pickTab')
        page.wait_for_function("""()=>document.querySelector('#stopRecording') ||
          document.querySelector('#recordHint')?.textContent""")
        assert page.locator('#stopRecording').count(),page.locator('#content').inner_text()
        print('Capture device status',page.evaluate('granted.getTracks().map(t=>[t.kind,t.readyState,t.muted,t.enabled])'),flush=True)
        page.wait_for_timeout(3800)
        print('Test tone status',source.evaluate('[testAudio.state,testAudio.currentTime]'),flush=True)
        print('Audio indicator:',page.locator('#listen').text_content(),flush=True)
        page.screenshot(path='/tmp/jianpu-check/tabmeter.png')
        page.click('#stopRecording')
        page.wait_for_selector('#preview')
        page.fill('#takeName','浏览器测试音阶')
        page.click('#start')
        page.wait_for_function('''()=>document.querySelector('#songName').textContent==='浏览器测试音阶'
          || document.querySelector('#clipError')?.textContent''',timeout=15000)
        assert page.locator('#songName').text_content()=='浏览器测试音阶',page.locator('#content').inner_text()
        track=page.evaluate("""async()=>await(await fetch('/api/tracks/'+localStorage.getItem('shipu.current'))).json()""")
        notes=[n[2] for n in track['notes']]
        print('Captured MIDI pitches:',notes)
        assert {60,64,67,72}.issubset(notes)
        browser.close()


if __name__=='__main__':
    Path('/tmp/jianpu-check').mkdir(exist_ok=True)
    with TemporaryDirectory() as tmp:
        server.DATA=Path(tmp)
        service=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18687,log_level='error'))
        worker=threading.Thread(target=service.run,daemon=True)
        worker.start()
        while not service.started: time.sleep(.1)
        try:
            check('http://127.0.0.1:18687/')
        finally:
            service.should_exit=True
            worker.join(3)
