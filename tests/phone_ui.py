"""Exercise actual desktop and mobile listeners in isolation, never bind a LAN address in CI."""
import sys, tempfile, threading, time, io
from pathlib import Path
import uvicorn, numpy as np
from playwright.sync_api import sync_playwright
from scipy.io.wavfile import write
from test_music import synth,SR
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import companion,server

def run():
    with sync_playwright() as pw:
        b=pw.chromium.launch(channel='chrome',headless=True)
        mac=b.new_page(viewport={'width':1160,'height':790})
        phone=b.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
        errors=[]
        for p in [mac,phone]:
            p.on('pageerror',lambda e:errors.append(str(e)))
            p.set_default_timeout(8000)
        mac.goto('http://127.0.0.1:18688/')
        mac.wait_for_selector('#score .symbol')
        assert mac.is_visible('#phone')
        mac.click('#phone')
        mac.click('#startPhone')
        mac.wait_for_selector('#pairPin')
        assert mac.locator('#pairQr').evaluate('e=>e.complete&&e.naturalWidth>0')
        url=mac.inner_text('#phoneUrl')
        pin=mac.inner_text('#pairPin')
        phone.goto(url)
        phone.fill('input[name=pin]',pin)
        phone.click('form button')
        phone.wait_for_selector('#tracks')
        assert phone.is_hidden('#phone') and phone.is_hidden('#record')
        phone.click('#demo')
        phone.wait_for_selector('#score .symbol')
        assert phone.is_hidden('#edit')
        phone.click('#harp')
        assert phone.is_visible('#harpGuide')
        phone.click('#practice')
        phone.tap('#score [data-note="2"]')
        phone.tap('#score [data-note="5"]')
        phone.wait_for_function('!audio.paused&&audio.currentTime>0.6')
        phone.click('#play')
        phone.click('#finishPractice')
        assert phone.evaluate('document.documentElement.scrollWidth')<=390
        phone.click('#import')
        audio=io.BytesIO()
        write(audio,SR,(synth([(60,1),(64,1),(67,1),(72,1)]*3)*30000).astype(np.int16))
        phone.set_input_files('#file',{'name':'手机独奏.wav','mimeType':'audio/wav','buffer':audio.getvalue()})
        phone.select_option('#mode','melody')
        phone.click('#start')
        phone.wait_for_function("!!localStorage.getItem('shipu.pending')")
        phone.reload()
        phone.wait_for_selector('#songName:text("手机独奏")',timeout=14000)
        assert phone.is_hidden('#rename')
        phone.click('#library')
        phone.wait_for_selector('#tracks .row')
        assert not phone.locator('[data-delete]:visible').count()
        assert len(list(server.DATA.glob('*/info.json')))==2
        phone.goto(url+'/#share='+ 'https%3A%2F%2Fwww.bilibili.com%2Fvideo%2FBV1Te4y1C7od')
        phone.wait_for_selector('#downloader')
        assert phone.is_hidden('#recordVideo')
        assert phone.input_value('#downloader')=='direct'
        assert 'BV1Te4y1C7od' in phone.get_attribute('#originalPage','href')
        mac.wait_for_selector('#paired')
        mac.click('#stopPhone')
        mac.wait_for_selector('#startPhone')
        assert not server.phone.session
        assert not errors,errors
        b.close()
        print('Pair, touch playback, import, resume, link sharing and revoke passed')

if __name__=='__main__':
    companion.local_addresses=lambda:['127.0.0.1']
    companion.PORT=18689
    with tempfile.TemporaryDirectory() as folder:
        server.DATA=Path(folder)
        service=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18688,log_level='error'))
        worker=threading.Thread(target=service.run,daemon=True)
        worker.start()
        while not service.started:time.sleep(.1)
        try:run()
        finally:
            service.should_exit=True
            worker.join(4)
