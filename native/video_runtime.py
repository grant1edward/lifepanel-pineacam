"""Stage each vendor session with private logs and the LifePanel video feeder."""

import os
from pathlib import Path
from shutil import copy2
import signal
import subprocess
import sys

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
    for name in ('assets','feeder_camera.py','map_sign.py','map_demos','config.example.json'):
        source=original/name
        if source.exists():
            (folder/name).symlink_to(source.resolve(),target_is_directory=source.is_dir())
    (folder/'o5_harness_rs.log').symlink_to('/dev/null')
    if mode=='video':
        copy2(HERE/'video_worm.py',folder/'feeder_display.py')
        copy2(HERE/'desk_pet.py',folder/'desk_pet.py')
        copy2(HERE/'molty.png',folder/'molty.png')
    elif feeder.is_file():
        (folder/'feeder_display.py').symlink_to(feeder.resolve())


def run(folder, *arguments):
    owned=False
    stamp=str(os.getpid())
    try:
        if BUSY.parent.is_dir():
            descriptor=os.open(BUSY,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o644)
            with os.fdopen(descriptor,'w',encoding='ascii') as marker:
                marker.write(stamp)
            owned=True
        child=subprocess.Popen([str(folder/'o5-harness-rs'),*arguments],cwd=folder,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def stop(signum,_frame):
            if child.poll() is None:
                child.send_signal(signum)
        for signum in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
            signal.signal(signum,stop)
        return child.wait()
    finally:
        if owned:
            try:
                if BUSY.read_text().strip()==stamp:
                    BUSY.unlink()
            except OSError:
                pass


if __name__=='__main__':
    raise SystemExit(run(Path(sys.argv[1]),*sys.argv[2:]))
