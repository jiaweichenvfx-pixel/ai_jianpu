"""Desktop mix, playback, MIDI editing and saving a phone-ready copy."""
import io,sys,time,tempfile,threading
from pathlib import Path
import uvicorn,mido
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server
from test_studio import sequence

def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':930})
        errors=[]
        page.on('pageerror',lambda err:errors.append(str(err)))
        page.set_default_timeout(9000)
        page.goto('http://127.0.0.1:18695/')
        page.wait_for_selector('#score .symbol')
        assert page.is_visible('#mixOpen')
        page.click('#mixOpen')
        page.click('#splitTracks')
        page.wait_for_selector('#mixRack .mixRow',timeout=90000)
        assert page.locator('.mixRow').count()==6
        page.click('#backing')
        page.wait_for_selector('#mixed.on')
        assert page.locator('.mixRow').first.locator('[data-mute]').get_attribute('aria-pressed')=='true'
        page.click('.mixRow:nth-child(2) [data-solo]')
        page.click('#harpMix')
        page.wait_for_selector('#harp[aria-pressed=true]')
        page.wait_for_function("document.getElementById('mixRack').getAttribute('aria-busy')==='false'")
        page.screenshot(path='/tmp/jianpu-check/desk-mixer.png')
        with page.expect_download() as download:page.click('#saveMulti')
        assert len(mido.MidiFile(download.value.path()).tracks)==7
        page.click('#mixOpen')
        page.click('#import')
        page.set_input_files('#file',dict(name='小乐队.mid',mimeType='audio/midi',buffer=sequence()))
        page.click('#start')
        page.wait_for_selector('#mixRack .mixRow')
        assert page.locator('.mixRow').count()==2
        page.locator('[data-edit-track]').first.click()
        page.wait_for_selector('#roll')
        page.fill('#editPitch','66')
        page.click('#applyNote')
        page.wait_for_function("document.getElementById('editPitch').value==='66' && !document.getElementById('applyNote').disabled")
        page.wait_for_selector('#mixed.on')
        page.click('#play')
        page.wait_for_function('audio.currentTime>.12 && !audio.paused')
        page.click('#play')
        page.screenshot(path='/tmp/jianpu-check/desk-midi.png')
        with page.expect_download() as download:page.click('#saveMulti')
        midi=mido.MidiFile(download.value.path())
        assert any(m.type=='note_on' and m.note==66 for m in midi)
        page.click('#savePractice')
        page.wait_for_selector('#openPractice')
        assert len(server.listing())==2
        for w in [1280,830,390]:
            page.set_viewport_size({'width':w,'height':860})
            page.wait_for_timeout(220)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),w
        assert not errors,errors
        browser.close()

if __name__=='__main__':
    Path('/tmp/jianpu-check').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        server.DATA=Path(tmp)
        service=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18695,log_level='error'))
        thread=threading.Thread(target=service.run,daemon=True)
        thread.start()
        while not service.started:time.sleep(.05)
        try:run()
        finally:
            service.should_exit=True
            thread.join(5)
    print('Six stems, backing, harp, aligned playback, MIDI import/edit/export and practice copy passed.')
