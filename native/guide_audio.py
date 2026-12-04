"""Play packaged guide narration without blocking the touchscreen."""

from contextlib import suppress
from functools import lru_cache
from pathlib import Path
import subprocess
from time import monotonic
import wave

from desk_media import playback_command
from recent_context import RUNTIME

GUIDE_AUDIO=RUNTIME/'guide-audio'
NARRATION=Path(__file__).parent/'narration'


@lru_cache(maxsize=18)
def clip_duration(scene, language):
    with suppress(OSError,wave.Error,EOFError):
        with wave.open(str(NARRATION/language/f'{scene}.wav'),'rb') as clip:
            return clip.getnframes()/clip.getframerate()
    return 0


class GuideAudio:
    def __init__(self):
        self.process=None
        self.pending=None
        self.deadline=0
        self.owns_output=False

    @property
    def active(self):
        return self.pending is not None or (self.process is not None and self.process.poll() is None)

    def reserve(self):
        if not self.owns_output:
            GUIDE_AUDIO.touch(mode=0o600)
            self.owns_output=True

    def start(self, scene, language):
        self.start_file(NARRATION/language/f'{scene}.wav')

    def start_file(self, clip):
        self.stop()
        if clip.is_file():
            self.pending=clip
            self.deadline=monotonic()+4

    def update(self, desktop_idle):
        if self.pending is None:
            return
        if monotonic()>=self.deadline:
            self.pending=None
        elif desktop_idle:
            with suppress(OSError):
                self.process=subprocess.Popen(playback_command(self.pending),stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.pending=None

    def stop(self):
        self.pending=None
        process,self.process=self.process,None
        if process is None or process.poll() is not None:
            return
        with suppress(ProcessLookupError):
            process.terminate()
        try:
            process.wait(timeout=.2)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                process.kill()
            process.wait()

    def release(self):
        self.stop()
        if self.owns_output:
            GUIDE_AUDIO.unlink(missing_ok=True)
            self.owns_output=False
