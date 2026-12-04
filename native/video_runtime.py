"""Stage each vendor session with private logs and the LifePanel video feeder."""

import os
from pathlib import Path
from shutil import copy2
import signal
import subprocess
import sys
from contextlib import suppress
from time import sleep

from explore import DEFAULT_CONFIG, HERE

BUSY = Path('/maixapp/modelbest/run/busy')


def prepare_harness(folder, mode):
    original=DEFAULT_CONFIG.parent
    feeder=original/'feeder_display.py'
    if mode=='video' and (not feeder.is_file() or 'RGB888' not in feeder.read_text(encoding='utf-8')):
        raise OSError('Missing compatible vendor display bridge')
    for name in ('o5-harness-rs','o5-hwref-capture','o5-axera-capture'):
        copy2(original/name,folder/name)
        (folder/name).chmod(0o700)
    for name in ('assets','map_sign.py','map_demos','config.example.json'):
        source=original/name
        if source.exists():
            (folder/name).symlink_to(source.resolve(),target_is_directory=source.is_dir())
    (folder/'o5_harness_rs.log').symlink_to('/dev/null')
    if mode=='video':
        copy2(HERE/'video_camera.py',folder/'feeder_camera.py')
        copy2(HERE/'video_worm.py',folder/'feeder_display.py')
        for name in ('desk_pet.py','molty.png','visuals.py','language.py','strings-en.json'):
            copy2(HERE/name,folder/name)
    elif feeder.is_file():
        (folder/'feeder_display.py').symlink_to(feeder.resolve())


def run(folder, *arguments, voice_language=None):
    owned=False
    stamp=str(os.getpid())
    try:
        if BUSY.parent.is_dir():
            descriptor=os.open(BUSY,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o644)
            with os.fdopen(descriptor,'w',encoding='ascii') as marker:
                marker.write(stamp)
            owned=True
        if voice_language:
            arguments=(*arguments,'--headless')
        child=subprocess.Popen([str(folder/'o5-harness-rs'),*arguments],cwd=folder,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        view=None
        try:
            def stop(signum,_frame):
                if child.poll() is None:
                    child.send_signal(signum)
                if view is not None and view.poll() is None:
                    view.send_signal(signum)
            for signum in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
                signal.signal(signum,stop)
            if voice_language is None:
                return child.wait()
            view=subprocess.Popen([sys.executable,str(HERE/'live_view.py'),str(folder),voice_language],
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            while child.poll() is None and view.poll() is None:
                sleep(.08)
            if view.poll() is not None:
                return view.returncode
            return child.returncode
        finally:
            for process in (view,child):
                if process is None or process.poll() is not None:
                    continue
                with suppress(ProcessLookupError):
                    process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    finally:
        if owned:
            try:
                if BUSY.read_text().strip()==stamp:
                    BUSY.unlink()
            except OSError:
                pass


if __name__=='__main__':
    if len(sys.argv)>3 and sys.argv[2]=='--lifepanel-voice-view':
        raise SystemExit(run(Path(sys.argv[1]),voice_language=sys.argv[3]))
    raise SystemExit(run(Path(sys.argv[1]),*sys.argv[2:]))
