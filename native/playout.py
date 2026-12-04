"""Short speech prebuffer on a private loopback connection to the Harness."""

import asyncio
from array import array
from base64 import b64decode, b64encode
from io import BytesIO
from contextlib import suppress
from hmac import compare_digest
import json
import logging
import os
from secrets import token_urlsafe
import subprocess
import sys
import wave
from threading import Event, Thread
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

import websockets

from explore import DEFAULT_CONFIG, STATE, VENDOR_APP
from voice_style import WarmVoice

HOST = 'api.modelbest.cn'
ROUTE = '/v1/realtime'
MODEL = 'minicpm-o5-realtime'
VIDEO_PREBUFFER = .42
AUDIO_PREBUFFER = .25
MAX_PENDING = 3 * 1024 * 1024
AUDIO_FIELDS = {'audio','audio_base64','audio_chunk','audio_data','audio_frames','pcm','pcm_audio','pcm_b64','wav'}
MIC_EVENTS = ('"input.append"','"input_audio_buffer.append"')
MIC_EVENTS_BYTES = tuple(event.encode('ascii') for event in MIC_EVENTS)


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
        self.pending_seconds = 0
        self.play_until = 0
        self.rebuffers = 0

    def flush(self, now):
        frames, self.pending = self.pending, []
        if self.pending_seconds:
            self.play_until=max(now,self.play_until)+self.pending_seconds
        self.pending_size = 0
        self.pending_seconds = 0
        self.deadline = None
        return frames

    def accept(self, frame, now, event=None):
        if event is None:
            event=decode_event(frame)
        kind = event.get('type','')
        if not isinstance(kind,str):
            kind = ''
        if 'interrupt' in kind or 'cancel' in kind or kind in ('session.closed','error'):
            self.flush(now)
            self.last_audio = None
            self.play_until = 0
            return [frame]
        audio = ((kind.startswith(('response.','output.','speech.')) and
                  (event.get('kind') in ('audio','audio_pcm','audio_delta') or has_media(event)
                   or ('audio' in kind and kind.endswith('.delta'))))
                 or (not event and isinstance(frame,bytes) and len(frame) >= 256))
        duration=0
        if audio:
            encoded=event.get('audio') if kind=='response.output.delta' and event.get('kind')=='audio' else None
            if isinstance(encoded,str) and not encoded.startswith('UklGR'):
                # The Harness receives little-endian 24 kHz mono float32 audio.
                padding=2 if encoded.endswith('==') else int(encoded.endswith('='))
                duration=(len(encoded)*3//4-padding)/(24000*4)
            new_turn=self.last_audio is None or now-self.last_audio>=1.75
            underflow=duration>0 and self.play_until>0 and now-self.play_until>.045
            if self.deadline is None and new_turn:
                self.deadline=now+self.prebuffer
            elif self.deadline is None and underflow:
                self.deadline=now+min(.18,self.prebuffer)
                self.rebuffers+=1
            self.last_audio = now
        if self.deadline is None:
            if duration>0:
                self.play_until=max(now,self.play_until)+duration
            return [frame]
        self.pending.append(frame)
        self.pending_size += len(frame)
        self.pending_seconds += duration
        if self.pending_size>=MAX_PENDING or self.pending_seconds>=self.prebuffer:
            return self.flush(now)
        return []


async def forward_audio(upstream, downstream, mode, observer=None):
    loop = asyncio.get_running_loop()
    buffer = SpeechBuffer(AUDIO_PREBUFFER if mode == 'audio' else VIDEO_PREBUFFER)
    announced = False
    next_worm_update = 0
    tone = WarmVoice()
    while True:
        if buffer.deadline is not None and buffer.deadline <= loop.time():
            for frame in buffer.flush(loop.time()):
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
            for item in buffer.flush(loop.time()):
                await downstream.send(item)
            return
        previous_audio=buffer.last_audio
        now=loop.time()
        event=decode_event(frame)
        if event.get('kind')=='listen' or event.get('type') in ('response.cancelled','response.done'):
            tone.low=0.0
        if event.get('type')=='response.output.delta' and event.get('kind')=='audio':
            pcm=event.get('audio')
            if isinstance(pcm,str) and len(pcm)<=MAX_PENDING:
                with suppress(ValueError):
                    raw=b64decode(pcm,validate=True)
                    if raw and not raw.startswith(b'RIFF') and len(raw)%4==0:
                        event['audio']=b64encode(tone.apply(raw)).decode('ascii')
                        frame=json.dumps(event,ensure_ascii=False,separators=(',',':'))
        frames = buffer.accept(frame,now,event)
        if observer is not None:
            observer(event,buffer.last_audio is not None and buffer.last_audio!=previous_audio)
        if mode=='video' and buffer.last_audio is not None and buffer.last_audio!=previous_audio and now>=next_worm_update:
            with suppress(OSError):
                (STATE/'worm-speaking').touch()
            next_worm_update=now+.30
        if buffer.last_audio is not None and not announced:
            print(f'LifePanel: speech prebuffer engaged ({round(buffer.prebuffer*1000)} ms).',flush=True)
            (STATE/'playout.status').write_text('active: received speech frames\n',encoding='utf-8')
            announced = True
        for item in frames:
            await downstream.send(item)


def audio_payload(value, encoding='', depth=0):
    if depth>6:
        return None
    if isinstance(value,dict):
        encoding=value.get('format') or value.get('encoding') or encoding
        # Follow audio envelopes only, so JPEG bytes never count as microphone input.
        for key in ('audio_base64','audio','input_audio','audio_chunk','source','base64','data','input','payload','content'):
            found=audio_payload(value.get(key),encoding,depth+1)
            if found:
                return found
    elif isinstance(value,list):
        for item in value:
            if isinstance(item,dict) and item.get('type') in ('audio','input_audio'):
                found=audio_payload(item,encoding,depth+1)
                if found:
                    return found
    elif isinstance(value,str) and 100<len(value)<=450_000:
        return value,str(encoding).lower()
    return None


def voice_activity(event):
    """Measure mic energy in raw PCM or WAV packets emitted by the Harness."""
    if event.get('type') not in ('input.append','input_audio_buffer.append'):
        return False
    payload=audio_payload(event)
    if payload is None:
        return False
    encoded,encoding=payload
    try:
        raw=b64decode(encoded,validate=True)
        rate=16000
        stride=1
        factor=1.0
        if raw.startswith(b'RIFF'):
            with wave.open(BytesIO(raw),'rb') as source:
                if source.getsampwidth()!=2:
                    return False
                rate,stride=source.getframerate(),source.getnchannels()
                raw=source.readframes(source.getnframes())
            samples=array('h')
            factor=32768.0
        elif encoding in ('pcm','pcm16','pcm_s16le','s16le','int16'):
            samples=array('h')
            factor=32768.0
        else:
            samples=array('f')
        samples.frombytes(raw)
    except (ValueError,wave.Error,EOFError):
        return False
    if sys.byteorder!='little':
        samples.byteswap()
    # Short windows retain brief utterances. Require more than one elevated
    # window so a tap on the screen is less likely to look like speech.
    block=max(160,rate//25)*stride
    voiced=0
    for start in range(0,len(samples),block):
        window=[value/factor for value in samples[start:start+block:stride*5] if abs(value)<=factor]
        if len(window)>=22:
            mean=sum(window)/len(window)
            power=sum((value-mean)**2 for value in window)/len(window)
            if power>.000055 and max(map(abs,window))>.021:
                voiced+=1
                if voiced>=2 or len(samples)<block*2:
                    return True
    return False


async def forward_input(downstream, upstream, observer=None):
    async for frame in downstream:
        markers=MIC_EVENTS if isinstance(frame,str) else MIC_EVENTS_BYTES
        if observer and any(marker in frame for marker in markers):
            observer(decode_event(frame))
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
    def __init__(self, base, mode, ready_file=None):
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
        self.ready_file = ready_file
        self.last_speech = 0
        self.last_heard = 0
        self.caption = ''
        self.caption_revision = 0
        self.caption_done = True
        self.caption_response = None
        self.caption_id = 0
        self.caption_at = 0
        self.next_display_update = 0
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

    def publish_display(self, now):
        self.next_display_update=now+.10
        path=self.ready_file.with_name('conversation.json')
        with suppress(OSError):
            next_path=path.with_suffix('.new')
            next_path.write_text(json.dumps({'text':self.caption,'id':self.caption_id,'at':self.caption_at,
                                             'voice_at':self.last_speech,'heard_at':self.last_heard},
                                            ensure_ascii=False),encoding='utf-8')
            next_path.replace(path)

    def observe_input(self, event):
        now=monotonic()
        if now-self.last_speech>.85 and voice_activity(event):
            self.last_heard=now
            if self.ready_file and now>=self.next_display_update:
                self.publish_display(now)

    def observe(self, event, audio):
        kind=event.get('kind','')
        event_type=event.get('type','')
        now=monotonic()
        if event_type=='session.created':
            self.session_ready.set()
            self.connection_status('session ready')
            if self.ready_file:
                with suppress(OSError):
                    self.ready_file.touch(mode=0o600)
        elif event_type=='error' and not self.session_ready.is_set():
            error=event.get('error')
            code=error.get('code','') if isinstance(error,dict) else ''
            code=str(code)
            tag=code if code.isascii() and len(code)<48 and code.replace('_','').replace('-','').isalnum() else 'unknown'
            self.connection_status(f'O5 session error: {tag}')
        if audio:
            self.last_speech=now
        if kind=='listen' or event_type in ('response.done','response.cancelled','session.closed'):
            self.caption_done=True
        payload=event.get('payload')
        fields=payload if isinstance(payload,dict) else event
        text=fields.get('text') or fields.get('delta') or fields.get('transcript')
        is_text=(event_type=='response.output.delta' and kind in ('text','text_delta')
                 or event_type in ('response.text.delta','response.output_text.delta','response.audio_transcript.delta'))
        new_caption=False
        if is_text and isinstance(text,str) and text:
            response=event.get('response_id') or fields.get('response_id')
            if self.caption_done or (response and self.caption_response and self.caption_response!=response):
                self.caption=''
                self.caption_id+=1
                new_caption=True
            self.caption_done=False
            self.caption_response=response
            self.caption=(self.caption+text)[-600:]
            self.caption_revision+=1
            self.caption_at=now
        if self.ready_file and (audio or is_text or kind=='listen') and (new_caption or now>=self.next_display_update):
            self.publish_display(now)

    def run(self):
        try:
            asyncio.run(self.serve())
        finally:
            self.ready.set()

    def connection_status(self,text):
        with suppress(OSError):
            (STATE/'playout.status').write_text(text+'\n',encoding='utf-8')

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        self.stop = asyncio.Event()
        logger=logging.Logger('lifepanel.relay')
        logger.addHandler(logging.NullHandler())
        async with websockets.serve(self.connection,'127.0.0.1',0,close_timeout=1,max_size=MAX_PENDING,logger=logger) as server:
            self.connection_status('waiting for local Harness')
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
        self.connection_status('connecting to O5')
        try:
            headers = await asyncio.to_thread(upstream_headers,self.route,self.key)
            async with websockets.connect('wss://'+HOST+self.route,additional_headers=headers,
                                          open_timeout=8,close_timeout=1,max_size=MAX_PENDING) as upstream:
                self.connection_status('O5 connected; waiting for session')
                tasks = (asyncio.create_task(forward_input(downstream,upstream,self.observe_input)),
                         asyncio.create_task(forward_audio(upstream,downstream,self.mode,self.observe)))
                try:
                    await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks,return_exceptions=True)
        except (OSError,ValueError,KeyError,websockets.WebSocketException,subprocess.SubprocessError) as exc:
            self.failed = True
            status=exc.response.status_code if isinstance(exc,websockets.InvalidStatus) else type(exc).__name__
            self.connection_status(f'O5 connection failed: {status}')
            with suppress(websockets.ConnectionClosed):
                await downstream.close(1011,'realtime connection failed')

    def close(self):
        self.stop_requested.set()
        if self.port is not None and self.thread.is_alive():
            with suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.stop.set)
            self.thread.join(3)
