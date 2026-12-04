"""On-device bilingual keyword spotting and editable wake phrases."""

from contextlib import suppress
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from select import select
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import wave
from zipfile import ZipFile

from explore import DEFAULT_CONFIG, HERE, STATE

DEFAULT_WAKE={'zh':'小龙虾','en':'OpenClaw'}
WAKE_SETTINGS=STATE/'wake-words.json'
WAKE_MODEL=HERE/'wake-model'
WAKE_RUNTIME=STATE/'wake-runtime-1.12.33'
WAKE_WHEELS=(
    'sherpa_onnx-1.12.33-cp313-cp313-manylinux2014_aarch64.manylinux_2_17_aarch64.whl',
    'sherpa_onnx_core-1.12.33-py3-none-manylinux2014_aarch64.whl',
    'pypinyin-0.55.0-py2.py3-none-any.whl',
)
RATE=16_000
BLOCK=1280


def load_wake_words():
    try:
        value=json.loads(WAKE_SETTINGS.read_text(encoding='utf-8'))
    except (OSError,ValueError):
        return DEFAULT_WAKE.copy()
    return {key:value.get(key,default) if isinstance(value,dict) and isinstance(value.get(key),str) else default
            for key,default in DEFAULT_WAKE.items()}


def enable_runtime():
    import fcntl

    WAKE_RUNTIME.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with WAKE_RUNTIME.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if not (WAKE_RUNTIME/'ready').is_file():
            WAKE_RUNTIME.mkdir(mode=0o700,parents=True,exist_ok=True)
            for filename in WAKE_WHEELS:
                with ZipFile(HERE/'vendor'/filename) as package:
                    package.extractall(WAKE_RUNTIME)
            (WAKE_RUNTIME/'ready').touch(mode=0o600)
    location=str(WAKE_RUNTIME)
    if location not in sys.path:
        sys.path.insert(0,location)


@lru_cache(maxsize=8)
def phones_for_phrase(language, phrase):
    if language=='zh':
        if re.fullmatch(r'[\u3400-\u9fff]{2,10}',phrase) is None:
            raise ValueError('中文唤醒词请填写 2 到 10 个汉字。')
        enable_runtime()
        from pypinyin import lazy_pinyin, Style

        phones=[]
        for syllable in lazy_pinyin(phrase,style=Style.TONE):
            match=re.fullmatch(r'(zh|ch|sh|[bpmfdtnlgkhjqxrzcswy])?(.+)',syllable)
            phones.extend(part for part in match.groups() if part)
    else:
        if len(phrase)>40 or re.fullmatch(r"[A-Za-z]+(?:[ '-][A-Za-z]+)*",phrase) is None:
            raise ValueError('英文唤醒词请填写不超过 40 个字符的英文短语。')
        words=phrase.lower().replace('openclaw','open claw').replace('-',' ').split()
        lookup={}
        with (WAKE_MODEL/'en.phone').open(encoding='utf-8') as lexicon:
            for line in lexicon:
                row=line.split()
                if len(row)<2:
                    continue
                word,*pronunciation=row
                if word.lower() in words:
                    lookup.setdefault(word.lower(),pronunciation)
                if len(lookup)==len(set(words)):
                    break
        if any(word not in lookup for word in words):
            raise ValueError('英文唤醒词请使用常见词，多个词用空格分开。')
        phones=[phone for word in words for phone in lookup[word]]
    symbols={line.split()[0] for line in (WAKE_MODEL/'tokens.txt').read_text(encoding='utf-8').splitlines() if line}
    if len(phones)<3 or any(phone not in symbols for phone in phones):
        raise ValueError('请使用可以识别的中文或英文短语作为唤醒词。')
    return ' '.join(phones)


def save_wake_words(payload):
    from personal_status import save_value

    if not isinstance(payload,dict):
        raise ValueError('请填写中英文唤醒词。')
    words={}
    for language,default in DEFAULT_WAKE.items():
        phrase=payload.get(language,'')
        if not isinstance(phrase,str):
            raise ValueError('请填写中英文唤醒词。')
        phrase=' '.join(phrase.split()) or default
        phones_for_phrase(language,phrase)
        words[language]=phrase
    return save_value(WAKE_SETTINGS,words)


def create_spotter(folder):
    enable_runtime()
    import sherpa_onnx

    current=load_wake_words()
    options={kind:str(next(WAKE_MODEL.glob(f'{kind}-*-chunk-8-left-64*.onnx')))
             for kind in ('encoder','decoder','joiner')}
    config=Path(folder)/'keywords.txt'
    phrases=[f'{phones_for_phrase(lang,phrase)} @{lang}' for lang,phrase in current.items()]
    if current['zh']==DEFAULT_WAKE['zh']:
        phrases.append('x iáo l óng x iā @zh')
    if current['en'].lower().replace(' ','')=='openclaw':
        phrases.extend(('OW1 P AH0 N K L AA1 @en','OW1 P AH0 N K L AO0 @en'))
    config.write_text('\n'.join(phrases)+'\n',encoding='utf-8')
    return sherpa_onnx.KeywordSpotter(**options,tokens=str(WAKE_MODEL/'tokens.txt'),
                                     keywords_file=str(config),num_threads=1,max_active_paths=8,
                                     keywords_score=1.65,keywords_threshold=.15)


def detect(spotter, stream, raw):
    import numpy as np

    samples=np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768
    stream.accept_waveform(RATE,samples)
    while spotter.is_ready(stream):
        spotter.decode_stream(stream)
        if spotter.get_result(stream):
            return True
    return False


def mic_sound(raw):
    from array import array

    samples=array('h')
    samples.frombytes(raw)
    sample=samples[::8]
    if not sample:
        return False
    center=sum(sample)/len(sample)
    return sum((value-center)**2 for value in sample)/len(sample)>550**2


def microphone_keyword(spotter, ready, armed=None):
    device=DEFAULT_CONFIG.parent/'o5-axera-capture'
    sources=[
        [str(device),'--float-moderate'],
        ['arecord','-q','-D','plughw:0,0','-t','raw','-c','1','-r',str(RATE),
         '-f','S16_LE','--buffer-time=160000','--period-time=40000'],
    ]
    for command in sources:
        if armed is not None and not armed.exists():
            return 1
        with suppress(OSError,subprocess.SubprocessError):
            result=listen_from(command,spotter,ready,armed)
            if result!=2:
                return result
    return 2


def listen_from(command, spotter, ready, armed):
    stream=spotter.create_stream()
    mic=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    sound=ready.with_name(ready.name+'-sound')
    try:
        with mic.stdout:
            pending=bytearray()
            confirmed=False
            sound_after=0
            empty=0
            while armed is None or armed.exists():
                if not select([mic.stdout],[],[],.14)[0]:
                    empty+=1
                    if empty>=12:
                        return 2
                    continue
                raw=os.read(mic.stdout.fileno(),BLOCK*2)
                if not raw:
                    return 2
                empty=0
                pending.extend(raw)
                if len(pending)>=BLOCK*2:
                    if not confirmed:
                        ready.touch(mode=0o600)
                        confirmed=True
                    block=pending[:BLOCK*2]
                    now=monotonic()
                    if armed is not None and now>=sound_after and mic_sound(block):
                        sound.touch(mode=0o600)
                        sound_after=now+.17
                    if detect(spotter,stream,block):
                        return 0
                    del pending[:BLOCK*2]
        return 1
    finally:
        if mic.poll() is None:
            with suppress(ProcessLookupError):
                mic.terminate()
        try:
            mic.wait(timeout=.45)
        except subprocess.TimeoutExpired:
            mic.kill()
            mic.wait()
        ready.unlink(missing_ok=True)
        sound.unlink(missing_ok=True)


def wake(ready, wav=None):
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    with TemporaryDirectory(prefix='lifepanel-wake-',dir=WAKE_SETTINGS.parent) as folder:
        spotter=create_spotter(folder)
        ready=Path(ready)
        if not wav:
            return microphone_keyword(spotter,ready)
        stream=spotter.create_stream()
        with wave.open(str(wav),'rb') as source:
            if (source.getnchannels(),source.getsampwidth(),source.getframerate())!=(1,2,RATE):
                return 2
            ready.touch(mode=0o600)
            while raw:=source.readframes(BLOCK):
                if detect(spotter,stream,raw):
                    return 0
        return 0 if detect(spotter,stream,bytes(RATE*2)) else 1


def wake_monitor(ready, armed, triggered, capturing):
    ready,armed,triggered,capturing=map(Path,(ready,armed,triggered,capturing))
    with TemporaryDirectory(prefix='lifepanel-wake-',dir=STATE) as folder:
        spotter=create_spotter(folder)
        while True:
            if not armed.exists() or triggered.exists():
                sleep(.08)
                continue
            capturing.touch(mode=0o600)
            try:
                if armed.exists():
                    result=microphone_keyword(spotter,ready,armed)
                    if result==0 and armed.exists():
                        triggered.touch(mode=0o600)
                    elif result==2:
                        sleep(.22)
            finally:
                capturing.unlink(missing_ok=True)
