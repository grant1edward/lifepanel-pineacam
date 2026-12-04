"""Build a Maix app-store ZIP from the explicit public application files."""

from pathlib import Path
import re
import json
import wave
from zipfile import ZIP_DEFLATED,ZipFile

ROOT=Path(__file__).resolve().parent
NATIVE=ROOT/'native'
APP_ID='lifepanel_cam'
FILES=(
    'app.yaml','icon.png','demo.json','main.py','panel.py','visuals.py','guide_motion.py','guide_audio.py','guide-copy.json','language.py','strings-en.json','explore.py','playout.py','voice_style.py',
    'video_runtime.py','video_camera.py','video_worm.py','live_view.py','desk_pet.py','desktop.py','desk_media.py','molty.png','openclaw-license.txt','installation.py',
    'personal_status.py','life_memory.py','recent_context.py','profile_extract.py','profile_transfer.py','profile-upload.html','pdf_text.py','wake_words.py',
    'vendor/pypdf-6.21.4-py3-none-any.whl','vendor/qrcode-8.2-py3-none-any.whl',
    'vendor/sherpa_onnx-1.12.33-cp313-cp313-manylinux2014_aarch64.manylinux_2_17_aarch64.whl',
    'vendor/sherpa_onnx_core-1.12.33-py3-none-manylinux2014_aarch64.whl',
    'vendor/pypinyin-0.55.0-py2.py3-none-any.whl',
    'wake-model/tokens.txt','wake-model/en.phone',
    'wake-model/encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx',
    'wake-model/decoder-epoch-13-avg-2-chunk-8-left-64.onnx',
    'wake-model/joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx',
    'narration/startup.wav',
)
HELPERS=('board_profile.py','import_profile.py')


def build():
    manifest=(NATIVE/'app.yaml').read_text(encoding='utf-8')
    assert re.search(rf'^id: {APP_ID}$',manifest,re.MULTILINE)
    version=re.search(r'^version: (\d+\.\d+\.\d+)$',manifest,re.MULTILINE).group(1)
    guide=json.loads((NATIVE/'demo.json').read_text(encoding='utf-8'))['guide']
    script=json.loads((NATIVE/'guide-copy.json').read_text(encoding='utf-8'))
    required_scenes={'welcome','language','more',*(page['key'] for page in guide)}
    if set(script)!=required_scenes or any(not text.get('zh') or not text.get('en') for text in script.values()):
        raise ValueError('Every guide scene needs Chinese and English narration.')
    narration=tuple(f'narration/{language}/{page}.wav' for page in script for language in ('zh','en'))
    for clip in narration:
        with wave.open(str(NATIVE/clip),'rb') as source:
            if (source.getnchannels(),source.getsampwidth(),source.getframerate())!=(1,2,24000) or source.getnframes()<12000:
                raise ValueError(f'Invalid guide audio: {clip}')
    files=(*FILES, *narration, *(f'guide/{page["key"]}{suffix}.png' for page in guide for suffix in ('','-en')))
    release=ROOT/'release'
    release.mkdir(exist_ok=True)
    path=release/f'{APP_ID}_v{version}.zip'
    temporary=path.with_suffix('.tmp')
    try:
        with ZipFile(temporary,'w',ZIP_DEFLATED) as output:
            for relative in files:
                output.write(NATIVE/relative,f'{APP_ID}/{relative}')
            for relative in HELPERS:
                output.write(ROOT/relative,f'{APP_ID}/{relative}')
        with ZipFile(temporary) as output:
            expected={f'{APP_ID}/{file}' for file in (*files,*HELPERS)}
            if set(output.namelist())!=expected or output.testzip() is not None:
                raise ValueError('The app archive did not pass its integrity check.')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    print(path)


if __name__=='__main__':
    build()
