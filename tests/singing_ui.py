"""Exercise retry and synchronized audio switching with a generated stereo track."""
from pathlib import Path
import sys,tempfile,threading,time
import uvicorn
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server, music, singing
from test_music import synth

def check_highlight_adjustment(page):
    # At 0.75x, delaying the display by 400 ms shifts the cursor by 0.30 s.
    writes=[]
    page.on('request',lambda r:writes.append(r.url) if r.method=='PATCH' else None)
    page.click('#settings')
    page.locator('#highlightDelay').fill('400')
    assert page.inner_text('#delayValue')=='延后 400 毫秒'
    page.click('#settingsSave')
    page.locator('#score [data-note="1"]').first.click()
    page.wait_for_function('!audio.seeking')
    assert abs(page.evaluate('audio.currentTime')-4.59)<.001
    assert page.get_attribute('#score .now','data-note')=='1'
    page.click('#play')
    page.wait_for_function('audio.currentTime>4.67')
    assert page.get_attribute('#score .now','data-note')=='0'
    page.wait_for_function('audio.currentTime>4.93')
    assert page.get_attribute('#score .now','data-note')=='1'
    page.keyboard.press('[')
    assert '延后 375 毫秒' in page.get_attribute('#settings','title')
    page.keyboard.press(']')
    assert '延后 400 毫秒' in page.get_attribute('#settings','title')
    page.click('#play')
    page.keyboard.press(']')
    page.reload()
    page.wait_for_selector('#score .symbol')
    page.click('#settings')
    assert page.input_value('#highlightDelay')=='400'
    page.click('#resetDelay')
    assert page.inner_text('#delayValue')=='0 毫秒'
    page.click('#close')
    page.click('#settings')
    assert page.input_value('#highlightDelay')=='400'
    page.locator('#highlightDelay').fill('-150')
    assert page.inner_text('#delayValue')=='提前 150 毫秒'
    page.click('#resetDelay')
    page.click('#settingsSave')
    assert not writes,writes


def run(base):
    uid='c'*32
    path=server.DATA/uid
    y=synth([(62,1),(66,1),(69,1),(74,1)]*5)
    server.save(path,dict(music.analyze(y,'melody'),id=uid,title='试听',created=0))
    music.encode(y,path/'audio.mp3')
    singing.ready=lambda:True
    singing.separate=lambda x,progress:x[0]*.5
    singing.transcribe=lambda x,progress:[[4,4.59,62],[4.59,5,66],[5,5.5,69],[5.5,6,74]]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1360,'height':880})
        page.set_default_timeout(6000)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(base+'?track='+uid)
        page.wait_for_selector('#score .symbol')
        page.click('#import')
        assert page.locator('#mode option[value="singing"]').count()==1
        page.click('#close')
        assert not page.is_visible('#vocals')
        assert not page.is_visible('#firstNote')
        page.click('#retranscribe')
        page.wait_for_selector('#vocals:visible')
        assert '人声分离' in page.inner_text('#badge')
        page.click('#play')
        page.wait_for_function('document.querySelector("audio").currentTime>1.1')
        page.click('#vocals')
        page.wait_for_function('document.querySelector("audio").src.endsWith("/vocals") && !document.querySelector("audio").paused')
        page.wait_for_timeout(200)
        assert page.locator('audio').evaluate('a=>a.currentTime')>1.1
        page.click('#synth')
        assert page.locator('audio').evaluate('a=>a.muted')
        page.click('#original')
        page.wait_for_timeout(300)
        assert page.locator('audio').evaluate('a=>!a.muted&&!a.paused&&a.currentTime>1.2&&a.src.endsWith("/audio")')
        page.click('#play')
        page.click('#vocals')
        assert page.locator('audio').evaluate('a=>a.paused&&a.currentTime>1.2')
        page.click('#firstNote')
        page.wait_for_function('document.querySelector("audio").currentTime>=4')
        assert page.locator('audio').evaluate('a=>a.src.endsWith("/vocals")&&!a.paused&&a.currentTime<5')
        page.click('#play')
        for channel in ['vocals','original']:
            page.click('#'+channel)
            page.locator('#score [data-note="1"]').first.click()
            page.wait_for_function('audio.readyState>=2 && !audio.seeking')
            assert abs(page.evaluate('audio.currentTime')-4.59)<.001
            assert page.get_attribute('#score .now','data-note')=='1'
            page.evaluate('audio.currentTime=4.55')
            page.wait_for_function('!audio.seeking && document.querySelector("#score .now")?.dataset.note==="0"')
            page.click('#originalScore')
            assert page.get_attribute('#score .now','data-note')=='0'
            page.click('#simple')
        page.click('#synth')
        assert page.get_attribute('#score .now','data-note')=='1'
        page.click('#original')
        assert page.get_attribute('#score .now','data-note')=='0'
        page.click('#rate')
        page.click('[data-speed="0.75"]')
        page.click('#play')
        page.wait_for_function('audio.currentTime>4.7')
        assert page.get_attribute('#score .now','data-note')=='1'
        page.click('#vocals')
        page.wait_for_function('audio.currentTime>5.1')
        assert page.evaluate('audio.playbackRate')==.75
        assert page.get_attribute('#score .now','data-note')=='2'
        page.click('#play')
        check_highlight_adjustment(page)
        assert page.locator('#source a[download]').count()==2
        for width in [320,375,390,720,900,1240]:
            page.set_viewport_size({'width':width,'height':844})
            assert page.locator('#rate').bounding_box()['x']+page.locator('#rate').bounding_box()['width']<=width
            assert page.locator('#firstNote').bounding_box()['x']+page.locator('#firstNote').bounding_box()['width']<=width
        page.click('#library')
        page.wait_for_selector('#tracks .row')
        assert page.locator('.row').count()==2
        assert not errors,errors
        browser.close()
        print('Saved a new score, switched between three tracks, original preserved.')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as temp:
        server.DATA=Path(temp)
        service=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18687,log_level='error'))
        worker=threading.Thread(target=service.run,daemon=True)
        worker.start()
        while not service.started:time.sleep(.1)
        try:run('http://127.0.0.1:18687/')
        finally:
            service.should_exit=True
            worker.join(3)
