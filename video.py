"""Search public video pages and retrieve one selected audio track."""
from functools import lru_cache
import re
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
import requests
import yt_dlp

from catalog import MAX_BYTES

HEADERS = {'User-Agent': 'ShIPu/1.0 (local audio transcription)'}
BILI = 'https://www.bilibili.com/video/'
YOUTUBE = 'https://www.youtube.com/watch?v='
INVALID = '请粘贴 B 站视频链接、BV 号或 YouTube 视频链接。'
OPTIONS = dict(quiet=True, no_warnings=True, cachedir=False, socket_timeout=12,
               retries=1, extractor_retries=0, noplaylist=True, noprogress=True)


def canonical(text):
    """Reduce the submitted value to a known host, video id and optional part."""
    text = text.strip()
    if re.fullmatch(r'BV[a-zA-Z0-9]{10}|av[0-9]+', text):
        return BILI + text + '/'
    parts = urlsplit(text)
    if parts.scheme not in ('https','http') or parts.netloc.lower() != parts.hostname:
        raise ValueError(INVALID)
    path = parts.path.rstrip('/')
    params = parse_qs(parts.query)
    if parts.hostname in ('bilibili.com','www.bilibili.com','m.bilibili.com'):
        match = re.fullmatch(r'/video/(BV[a-zA-Z0-9]{10}|av[0-9]+)', path)
        if match:
            p = params.get('p',[''])[0]
            suffix = '?p='+p if re.fullmatch(r'[1-9][0-9]{0,4}',p) else ''
            return BILI+match[1]+'/'+suffix
    if parts.hostname == 'b23.tv' and re.fullmatch(r'/[a-zA-Z0-9]{3,32}',path):
        return 'https://b23.tv'+path
    code = ''
    if parts.hostname == 'youtu.be':
        code = path[1:]
    if parts.hostname in ('youtube.com','www.youtube.com','m.youtube.com','music.youtube.com'):
        if path == '/watch':
            code = params.get('v',[''])[0]
        elif path.startswith(('/shorts/','/embed/','/live/')):
            code = path.split('/',2)[2]
    if re.fullmatch(r'[a-zA-Z0-9_-]{11}',code):
        return YOUTUBE+code
    raise ValueError(INVALID)


def cards(html):
    rows = {}
    for card in BeautifulSoup(html,'html.parser').select('.bili-video-card'):
        heading = card.select_one('a[href] h3')
        if not heading:
            continue
        href = heading.find_parent('a')['href']
        if href.startswith('//'):
            href = 'https:'+href
        try:
            url = canonical(href)
        except ValueError:
            continue
        if not url.startswith(BILI) or 'creative_id=' in href:
            continue
        author = card.select_one('.bili-video-card__info--author')
        duration = card.select_one('.bili-video-card__stats__duration')
        seconds = 0
        if duration:
            stamp = duration.get_text(strip=True)
            if re.fullmatch(r'\d+(?::\d+){1,2}',stamp):
                for num in stamp.split(':'):
                    seconds = seconds*60+int(num)
        rows[url] = dict(link=url, title=heading.get('title') or heading.get_text(strip=True),
                         creator=author.get_text(strip=True) if author else 'B 站',
                         length=seconds, provider='B 站')
        if len(rows)>=12:
            break
    return list(rows.values())


@lru_cache(48)
def search(q, source):
    if source == 'bili':
        try:
            response = requests.get('https://search.bilibili.com/all',params={'keyword':q},
                                    headers=HEADERS,timeout=(5,10))
            response.raise_for_status()
            return cards(response.content.decode('utf-8','replace'))
        except requests.RequestException as exc:
            raise ValueError('暂时无法获取 B 站结果，可以在站内搜索后粘贴视频链接。') from exc
    try:
        with yt_dlp.YoutubeDL(dict(OPTIONS,extract_flat=True)) as dl:
            entries = dl.extract_info('ytsearch10:'+q, download=False)['entries']
            return [dict(link=YOUTUBE+item['id'],title=item.get('title') or q,
                         creator=item.get('channel') or item.get('uploader') or 'YouTube',
                         length=item.get('duration') or 0,provider='YouTube')
                    for item in entries if item and re.fullmatch('[A-Za-z0-9_-]{11}',item.get('id',''))
                    and not item.get('is_live')]
    except yt_dlp.utils.DownloadError as exc:
        raise ValueError('暂时无法获取 YouTube 结果，请检查网络或粘贴视频链接。') from exc


def download(url, target, update, start, end):
    if url.startswith('https://b23.tv/'):
        try:
            with requests.get(url,headers=HEADERS,timeout=10,allow_redirects=False,stream=True) as response:
                url = canonical(response.headers.get('Location',''))
                if not url.startswith(BILI):
                    raise ValueError(INVALID)
        except (requests.RequestException,ValueError) as exc:
            raise ValueError('无法解析短链接，请从视频播放页复制完整链接。') from exc
    provider = 'B 站' if url.startswith(BILI) else 'YouTube'
    limit_error = '音轨超过 120 MB，请导入本地文件或录制需要的片段。'

    def check(info, *, incomplete=False):
        if info.get('is_live') or info.get('live_status') in ('is_upcoming','is_live'):
            raise ValueError('不支持直接提取直播音轨。')
        duration = info.get('duration')
        if duration and start>=duration:
            raise ValueError('起始时间超出了视频时长。')
        if duration and not end and duration-start>600:
            raise ValueError('视频超过 10 分钟，请设置截取片段的起止时间。')
        if info.get('filesize',0) and info['filesize']>MAX_BYTES:
            raise ValueError(limit_error)

    def progress(status):
        size = status.get('downloaded_bytes') or 0
        total = status.get('total_bytes') or status.get('total_bytes_estimate') or 0
        if size>MAX_BYTES or total>MAX_BYTES:
            raise ValueError(limit_error)
        update(4+min(10,int(size*10/total)) if total else 5, '下载'+provider+'音轨')

    update(2,'读取'+provider+'视频信息')
    opts = dict(OPTIONS, outtmpl=str(target).replace('%','%%'), format='bestaudio[protocol=https]/best[protocol=https]',
                match_filter=check, playlistend=1, max_filesize=MAX_BYTES,
                progress_hooks=[progress],nooverwrites=True)
    try:
        with yt_dlp.YoutubeDL(opts) as dl:
            info = dl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as exc:
        raise ValueError(provider+' 暂时无法直接提取此视频，请检查网络和链接，或选择其他公开版本。') from exc
    if not info or not target.is_file() or not target.stat().st_size:
        raise ValueError('没有获取到可用音轨，请检查视频时长和文件大小。')
    if target.stat().st_size>MAX_BYTES:
        raise ValueError(limit_error)
    if info.get('entries'):
        info=next(iter(info['entries']))
    return dict(title=info.get('title') or '视频音轨', creator=info.get('uploader') or info.get('channel') or '',
                link=url,provider=provider,license=info.get('license') or '',kind='video')
