"""Independent language preferences for the panel and the voice assistant."""

from functools import lru_cache
import json
import os
from pathlib import Path

if os.name=='posix':
    import fcntl

PREFERENCES = Path.home()/'.local/state/lifepanel-cam/language.json'
LANGUAGES = ('zh', 'en')
VOICE_MODES = ('auto', *LANGUAGES)


def load_preferences():
    try:
        value = json.loads(PREFERENCES.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        value = {}
    if not isinstance(value, dict):
        value = {}
    interface=value.get('interface')
    interface=interface if interface in LANGUAGES else 'zh'
    mode=value.get('voice_mode')
    mode=mode if mode in VOICE_MODES else 'auto'
    return {'interface':interface,'voice':interface if mode=='auto' else mode,'voice_mode':mode}


def save_preference(key, language, *, initial=False):
    from personal_status import save_value

    if (key=='interface' and language not in LANGUAGES
            or key=='voice' and language not in VOICE_MODES
            or key not in ('interface','voice')):
        raise ValueError('Invalid language preference')
    PREFERENCES.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with PREFERENCES.with_suffix('.lock').open('a') as lock:
        if os.name=='posix':
            fcntl.flock(lock,fcntl.LOCK_EX)
        preferences = load_preferences()
        interface,mode=preferences['interface'],preferences['voice_mode']
        if key=='interface' and (initial or interface!=language):
            interface,mode=language,'auto'
        elif key=='voice':
            mode=language
        if initial or (interface,mode)!=(preferences['interface'],preferences['voice_mode']):
            save_value(PREFERENCES,{'interface':interface,'voice_mode':mode})
        return {'interface':interface,'voice':interface if mode=='auto' else mode,'voice_mode':mode}


@lru_cache(maxsize=1)
def english_strings():
    return json.loads(Path(__file__).with_name('strings-en.json').read_text(encoding='utf-8'))


def translate(label, language):
    return english_strings().get(label, label) if language == 'en' else label


def translate_demo(value, language):
    if language != 'en':
        return value
    if isinstance(value, dict):
        return {key: translate_demo(item, language) for key, item in value.items()}
    if isinstance(value, list):
        return [translate_demo(item, language) for item in value]
    return translate(value, language) if isinstance(value, str) else value
