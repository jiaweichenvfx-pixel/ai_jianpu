"""Use Downie 4's per-link destination, never a global downloads folder."""
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlencode, quote

ROOT = Path(__file__).resolve().parent/'Downie下载'
POLL = .8
SETTLE = 3.
TIMEOUT = 15*60
MEDIA = {'.mp4','.webm','.mkv','.mov','.m4v','.avi','.flv','.ts','.m4a','.mp3','.aac','.opus','.ogg','.wav','.flac'}


def application():
    for root in (Path('/Applications'),Path.home()/'Applications'):
        for name in ('Downie 4.app','Setapp/Downie.app','Setapp/Downie 4.app','Downie.app'):
            app=root/name
            if (app/'Contents/Info.plist').is_file():
                return app
    return None


def scheme(url,dest):
    args={'url':url,'destination':str(dest),'postprocessing':'mp4'}
    return 'downie://XUOpenURL?'+urlencode(args,quote_via=quote)


def launch(url,dest):
    app=application()
    if not app:
        raise ValueError('没有找到 Downie 4，请选择内置取音。')
    try:
        subprocess.run(['/usr/bin/open','-g','-a',str(app),scheme(url,dest)],
                       check=True,timeout=12,capture_output=True)
    except (OSError,subprocess.SubprocessError) as exc:
        raise ValueError('无法将视频发送到 Downie 4，请确认软件能正常打开。') from exc


def candidate(dest):
    # Downie may put a finished download inside a named subfolder.
    files=[]
    if dest.is_symlink():
        raise ValueError('下载目录已改变，请重新发起任务。')
    for item in dest.rglob('*'):
        if item.is_symlink() or not item.is_file():
            continue
        parts=item.relative_to(dest).parts
        if any(p.startswith('.') or p.lower().endswith(('.download','.downie','.downiepart','.part','.tmp','.temp')) for p in parts):
            continue
        if item.suffix.lower() in MEDIA and item.stat().st_size:
            files.append(item)
    if len(files)>1:
        raise ValueError('本次下载生成了多个文件。请在下载文件夹里选中需要的视频，拖入拾谱。')
    return files[0] if files else None


def writing(path):
    try:
        result=subprocess.run(['/usr/sbin/lsof','-F','a','--',str(path)],capture_output=True,timeout=3)
    except (OSError,subprocess.TimeoutExpired):
        return False
    return any(line in (b'aw',b'au') for line in result.stdout.splitlines())


def wait(dest,stop):
    deadline=time.monotonic()+TIMEOUT
    stamp=None
    stable_since=0
    while time.monotonic()<deadline:
        if stop.wait(POLL):
            return None
        try:
            path=candidate(dest)
            if not path:
                stamp=None
                continue
            stat=path.stat()
            current=(path,stat.st_ino,stat.st_size,stat.st_mtime_ns)
            if current!=stamp:
                stamp=current
                stable_since=time.monotonic()
            elif time.monotonic()-stable_since>=SETTLE and not writing(path):
                return path
        except FileNotFoundError:
            stamp=None
    raise ValueError('等待 Downie 4 超时。请查看下载状态，完成后也可拖入本地视频。')


def reveal(uid):
    if not re.fullmatch('[a-f0-9]{32}',uid):
        return False
    folder=ROOT/uid
    if not folder.is_dir() or folder.is_symlink():
        return False
    try:
        subprocess.run(['/usr/bin/open',str(folder)],timeout=10,check=True,capture_output=True)
        return True
    except (OSError,subprocess.SubprocessError):
        return False
