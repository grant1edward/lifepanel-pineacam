"""Build a Maix app-store ZIP from the explicit public application files."""

from pathlib import Path
import re
import json
from zipfile import ZIP_DEFLATED,ZipFile

ROOT=Path(__file__).resolve().parent
NATIVE=ROOT/'native'
APP_ID='lifepanel_cam'
FILES=(
    'app.yaml','icon.png','demo.json','main.py','panel.py','explore.py','playout.py',
    'video_runtime.py','video_worm.py','desk_pet.py','desktop.py','desk_media.py','molty.png','openclaw-license.txt','installation.py',
    'personal_status.py','life_memory.py','recent_context.py','profile_extract.py','profile_transfer.py','profile-upload.html','pdf_text.py',
    'vendor/pypdf-6.21.4-py3-none-any.whl','vendor/qrcode-8.2-py3-none-any.whl',
)
HELPERS=('board_profile.py','import_profile.py')


def build():
    manifest=(NATIVE/'app.yaml').read_text(encoding='utf-8')
    assert re.search(rf'^id: {APP_ID}$',manifest,re.MULTILINE)
    version=re.search(r'^version: (\d+\.\d+\.\d+)$',manifest,re.MULTILINE).group(1)
    guide=json.loads((NATIVE/'demo.json').read_text(encoding='utf-8'))['guide']
    files=(*FILES, *(f'guide/{page["key"]}.png' for page in guide))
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
