"""Desktop pairing controls using an isolated loopback endpoint."""
import sys, time, tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
import uvicorn
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server
from remote import Remote

class Isolated(Remote):
    async def start(self):
        return await super().start(local=True)

def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1180,'height':760})
        page.set_default_timeout(4000)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto('http://127.0.0.1:18694')
        page.wait_for_selector('#score .symbol')
        page.click('#phone')
        page.wait_for_selector('#startPhone')
        assert page.is_visible('#remoteTab')
        page.click('#remoteTab')
        page.click('#remoteStart')
        page.wait_for_selector('#remoteQr')
        assert page.locator('#remoteQr').evaluate('i=>i.complete&&i.naturalWidth>0')
        assert page.locator('#remoteCode').input_value().startswith('sp1.')
        page.screenshot(path='/tmp/jianpu-check/remote.png')
        page.click('#remoteStop')
        page.wait_for_selector('#remoteStart')
        assert not server.remote.enabled
        page.click('#lanTab')
        page.wait_for_selector('#startPhone')
        assert not errors,errors
        browser.close()

if __name__=='__main__':
    Path('/tmp/jianpu-check').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        server.DATA=Path(t)/'library'
        server.remote=Isolated(server,Path(t)/'remote.json')
        service=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18694,log_level='error'))
        thread=threading.Thread(target=service.run,daemon=True)
        thread.start()
        while not service.started:time.sleep(.05)
        try:run()
        finally:
            service.should_exit=True
            thread.join(4)
    print('Mac remote controls passed.')
