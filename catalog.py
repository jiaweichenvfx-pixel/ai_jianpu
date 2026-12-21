"""Openverse audio catalog, keeping attribution with downloaded scores."""
from functools import lru_cache
from threading import Lock
from urllib.parse import urlsplit, urljoin

import requests

API = 'https://api.openverse.org/v1/audio/'
LICENSES = ['cc0','pdm','by','by-sa','by-nc','by-nc-sa']
HEADERS = {'User-Agent':'ShIPu/1.0 (local audio transcription; https://openverse.org/)'}
MAX_BYTES = 120*1024**2
ALIASES = {'小星星':'twinkle twinkle little star', '两只老虎':'frère jacques',
           '欢乐颂':'ode to joy', '致爱丽丝':'für elise','生日快乐':'happy birthday',
           '铃儿响叮当':'jingle bells','友谊地久天长':'auld lang syne','卡农':'pachelbel canon'}
SOURCES = {'wikimedia_audio':'Wikimedia Commons','jamendo':'Jamendo','freesound':'Freesound'}
cache = {}
lock = Lock()


def safe_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ''
    return (parsed.scheme=='https' and parsed.netloc==host and
            any(host==domain or host.endswith('.'+domain) for domain in
                ['wikimedia.org','jamendo.com','freesound.org','archive.org','ccmixter.org']))


def select(items, query):
    results = {}
    for entry in items:
        url = entry.get('url','')
        duration = (entry.get('duration') or 0)/1000
        if (not safe_url(url) or entry.get('license') not in LICENSES
                or duration>600 or 0<duration<3 or (entry.get('filesize') or 0)>MAX_BYTES):
            continue
        uid = entry['id']
        info = dict(id=uid, title=entry.get('title') or query,
                    creator=entry.get('creator') or '佚名', length=duration,
                    provider=SOURCES.get(entry.get('source'),'Openverse'),
                    license=entry['license'].upper()+' '+(entry.get('license_version') or ''),
                    licenseUrl=entry.get('license_url'), link=entry.get('foreign_landing_url'))
        with lock:
            if len(cache)>2048:
                cache.pop(next(iter(cache)))
            cache[uid]=(url,info)
        results[uid]=info
    def rank(row):
        name = row['title'].casefold()
        return (name!=query.casefold(),query.casefold() not in name,row['provider']!='Wikimedia Commons')
    ranked = sorted(results.values(), key=rank)
    return ranked[:10]


@lru_cache(48)
def _fetch(q):
    response = requests.get(API, headers=HEADERS, params=dict(q=q,license=','.join(LICENSES),page_size=20),timeout=(5,15))
    if response.status_code==429:
        raise ValueError('本次查询次数已达曲库限制，请稍后再试。')
    response.raise_for_status()
    return response.json()['results']


def search(q):
    term = ALIASES.get(q,q)
    try:
        return select(_fetch(term),term)
    except requests.RequestException as e:
        raise ValueError('暂时无法连接 Openverse，请检查网络或导入本地音频。') from e


def download(uid, target, update):
    url, info = cache[uid]
    try:
        for _ in range(5):
            if not safe_url(url):
                break
            with requests.get(url,stream=True,headers=HEADERS,timeout=(8,30),allow_redirects=False) as r:
                if r.is_redirect:
                    url = urljoin(url,r.headers['location'])
                    continue
                r.raise_for_status()
                length = int(r.headers.get('Content-Length') or 0)
                if length>MAX_BYTES:
                    raise ValueError('音频超过 120 MB，请选择其他版本。')
                with target.open('wb') as f:
                    for chunk in r.iter_content(131072):
                        f.write(chunk)
                        if f.tell()>MAX_BYTES:
                            raise ValueError('音频超过 120 MB，请选择其他版本。')
                        if length:
                            update(int(13*f.tell()/length),'下载音频')
                return info
    except requests.RequestException:
        pass
    raise ValueError('源站暂时无法提供此音频，请换一个搜索结果重试。')
