import asyncio,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
import server,uvicorn
with tempfile.TemporaryDirectory() as folder:
    server.DATA=Path(folder)
    session=server.phone.new_session('10.0.2.2')
    session.pin='030405'
    async def run():
        if os.getenv('REMOTE_TEST')=='1':
            from remote import Remote
            remote=Remote(server,Path(folder)/'mac.json')
            state=await remote.start()
            Path(os.environ['SHIPU_TEST_CODE']).write_text(state['invite'])
        try:
            config=uvicorn.Config(session,host='127.0.0.1',port=18686,proxy_headers=False,ws='none',lifespan='off')
            await uvicorn.Server(config).serve()
        finally:
            if os.getenv('REMOTE_TEST')=='1':await remote.stop()
    asyncio.run(run())
