"""Short speech prebuffer on a private loopback connection to the Harness."""

import asyncio
from contextlib import suppress
from hmac import compare_digest
import json
import logging
import os
from secrets import token_urlsafe
import subprocess
import sys
from threading import Event, Thread
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

import websockets

from explore import DEFAULT_CONFIG, STATE, VENDOR_APP

HOST = 'api.modelbest.cn'
ROUTE = '/v1/realtime'
MODEL = 'minicpm-o5-realtime'
VIDEO_PREBUFFER = .28
AUDIO_PREBUFFER = .16
MAX_PENDING = 3 * 1024 * 1024
AUDIO_FIELDS = {'audio','audio_base64','audio_chunk','audio_data','audio_frames','pcm','pcm_audio','pcm_b64','wav'}


def decode_event(frame):
    try:
        event = json.loads(frame)
    except (ValueError,UnicodeError):
        return {}
    return event if isinstance(event,dict) else {}


def has_media(event, depth=2):
    if depth < 0 or not isinstance(event,dict):
        return False
    for key,value in event.items():
        if key in AUDIO_FIELDS and isinstance(value,(str,list,dict)) and value:
            return True
        if isinstance(value,dict) and has_media(value,depth-1):
            return True
    return False


class SpeechBuffer:
    def __init__(self, prebuffer=VIDEO_PREBUFFER):
        self.pending = []
        self.pending_size = 0
        self.deadline = None
        self.last_audio = None
        self.prebuffer = prebuffer

    def flush(self):
        frames, self.pending = self.pending, []
        self.pending_size = 0
        self.deadline = None
        return frames

    def accept(self, frame, now, event=None):
        if event is None:
            event=decode_event(frame)
        kind = event.get('type','')
        if not isinstance(kind,str):
            kind = ''
        if 'interrupt' in kind or 'cancel' in kind or kind in ('session.closed','error'):
            self.flush()
            self.last_audio = None
            return [frame]
        audio = ((kind.startswith(('response.','output.','speech.')) and
                  (event.get('kind') in ('audio','audio_pcm','audio_delta') or has_media(event)
                   or ('audio' in kind and kind.endswith('.delta'))))
                 or (not event and isinstance(frame,bytes) and len(frame) >= 256))
        if audio:
            if self.last_audio is None or now-self.last_audio >= 1.75:
                if self.deadline is None:
                    self.deadline = now+self.prebuffer
            self.last_audio = now
        if self.deadline is None:
            return [frame]
        self.pending.append(frame)
        self.pending_size += len(frame)
        return self.flush() if self.pending_size > MAX_PENDING else []


async def forward_audio(upstream, downstream, mode, observer=None):
    loop = asyncio.get_running_loop()
    buffer = SpeechBuffer(AUDIO_PREBUFFER if mode == 'audio' else VIDEO_PREBUFFER)
    announced = False
    next_worm_update = 0
    while True:
        if buffer.deadline is not None and buffer.deadline <= loop.time():
            for frame in buffer.flush():
                await downstream.send(frame)
        try:
            if buffer.deadline is None:
                frame = await upstream.recv()
            else:
                async with asyncio.timeout_at(buffer.deadline):
                    frame = await upstream.recv()
        except TimeoutError:
            continue
        except websockets.ConnectionClosedOK:
            if buffer.deadline is not None:
                await asyncio.sleep(max(0,buffer.deadline-loop.time()))
            for item in buffer.flush():
                await downstream.send(item)
            return
        previous_audio=buffer.last_audio
        now=loop.time()
        event=decode_event(frame)
        frames = buffer.accept(frame,now,event)
        if observer is not None:
            observer(event,buffer.last_audio is not None and buffer.last_audio!=previous_audio)
        if mode=='video' and buffer.last_audio is not None and buffer.last_audio!=previous_audio and now>=next_worm_update:
            with suppress(OSError):
                (STATE/'worm-speaking').touch()
            next_worm_update=now+.30
        if buffer.deadline is not None and not announced:
            print(f'LifePanel: speech prebuffer engaged ({round(buffer.prebuffer*1000)} ms).',flush=True)
            (STATE/'playout.status').write_text('active: received speech frames\n',encoding='utf-8')
            announced = True
        for item in frames:
            await downstream.send(item)


async def forward_input(downstream, upstream):
    async for frame in downstream:
        await upstream.send(frame)


def upstream_headers(route, key):
    if key:
        return {'Authorization':'Bearer '+key}
    helper = DEFAULT_CONFIG.parent / 'map_sign.py'
    env = {**os.environ,'PYTHONDONTWRITEBYTECODE':'1', 'PYTHONPATH':str(VENDOR_APP.parent)}
    result = subprocess.run([sys.executable,str(helper),'https://'+HOST+route],env=env,
                            timeout=5,capture_output=True,text=True,check=True)
    return json.loads(result.stdout)['headers']


class AudioRelay:
    def __init__(self, base, mode):
        front = base['foreground']
        endpoint = urlsplit(front.get('endpoint',''))
        if endpoint.scheme != 'wss' or endpoint.hostname != HOST or endpoint.path != ROUTE:
            raise ValueError('当前服务不使用本地平滑播放。')
        self.token = token_urlsafe(24)
        self.key = front.get('apiKey') or ''
        self.route = ROUTE+'?'+urlencode({'model':MODEL,'mode':mode})
        self.mode = mode
        self.ready = Event()
        self.session_ready = Event()
        self.last_speech = 0
        self.caption = ''
        self.caption_revision = 0
        self.caption_done = True
        self.caption_response = None
        self.stop_requested = Event()
        self.port = None
        self.failed = False
        self.thread = Thread(target=self.run,daemon=True)

    def start(self):
        self.thread.start()
        if not self.ready.wait(3) or self.port is None:
            raise OSError('语音缓冲服务未就绪。')

    def configure(self, config):
        config['foreground'].update(endpoint=f'ws://127.0.0.1:{self.port}{ROUTE}?model={MODEL}',apiKey=self.token)

    def observe(self, event, audio):
        kind=event.get('kind','')
        event_type=event.get('type','')
        if event_type=='session.created':
            self.session_ready.set()
        if audio:
            self.last_speech=monotonic()
        if kind=='listen' or event_type in ('response.done','response.cancelled','session.closed'):
            self.caption_done=True
        payload=event.get('payload')
        fields=payload if isinstance(payload,dict) else event
        text=fields.get('text') or fields.get('delta') or fields.get('transcript')
        is_text=kind in ('text','text_delta') or event_type in (
            'response.text.delta','response.output_text.delta','response.audio_transcript.delta')
        if is_text and isinstance(text,str) and text:
            response=event.get('response_id') or fields.get('response_id')
            if self.caption_done or (response and self.caption_response and self.caption_response!=response):
                self.caption=''
            self.caption_done=False
            self.caption_response=response
            self.caption=(self.caption+text)[-600:]
            self.caption_revision+=1

    def run(self):
        try:
            asyncio.run(self.serve())
        finally:
            self.ready.set()

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        self.stop = asyncio.Event()
        logger=logging.Logger('lifepanel.relay')
        logger.addHandler(logging.NullHandler())
        async with websockets.serve(self.connection,'127.0.0.1',0,close_timeout=1,max_size=MAX_PENDING,logger=logger) as server:
            (STATE/'playout.status').write_text('waiting for speech frames\n',encoding='utf-8')
            self.port = server.sockets[0].getsockname()[1]
            self.ready.set()
            if not self.stop_requested.is_set():
                await self.stop.wait()

    async def connection(self, downstream):
        request = downstream.request
        url = urlsplit(request.path)
        modes = parse_qs(url.query).get('mode',[self.mode])
        supplied = request.headers.get('Authorization','')
        if url.path != ROUTE or modes != [self.mode] or not supplied.isascii() or not compare_digest(supplied,'Bearer '+self.token):
            await downstream.close(1008,'invalid local session')
            return
        try:
            headers = await asyncio.to_thread(upstream_headers,self.route,self.key)
            async with websockets.connect('wss://'+HOST+self.route,additional_headers=headers,
                                          open_timeout=8,close_timeout=1,max_size=MAX_PENDING) as upstream:
                tasks = (asyncio.create_task(forward_input(downstream,upstream)),
                         asyncio.create_task(forward_audio(upstream,downstream,self.mode,self.observe)))
                try:
                    await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks,return_exceptions=True)
        except (OSError,ValueError,KeyError,websockets.WebSocketException,subprocess.SubprocessError):
            self.failed = True
            with suppress(websockets.ConnectionClosed):
                await downstream.close(1011,'realtime connection failed')

    def close(self):
        self.stop_requested.set()
        if self.port is not None and self.thread.is_alive():
            with suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.stop.set)
            self.thread.join(3)
