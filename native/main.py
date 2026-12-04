#!/usr/bin/env python3
"""Keep the launcher entry alive while display ownership moves between apps."""

import fcntl
import os
import signal
import sqlite3
import subprocess
import sys
from contextlib import suppress
from secrets import token_urlsafe
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic

from desktop import DesktopAssistant, GROUP_START, PANEL_READY
from explore import EXPLORE_SCOPE, HERE, MODE_EXIT, STATE, VENDOR_APP, build_config, load_config, load_data
from explore import language_change_ready, state_update, temporary_config
from guide_audio import GUIDE_AUDIO
from language import load_preferences
from life_memory import LifeMemory, start_memory_tools, tool_config
from personal_status import load_identity, load_status
from recent_context import RUNTIME, RecentContext
from video_runtime import prepare_harness

EXIT_MODE = {value:mode for mode,value in MODE_EXIT.items()}


def stop_explore_scope():
    command = ['systemctl','stop',EXPLORE_SCOPE]
    try:
        subprocess.run(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=7,check=False)
    except subprocess.TimeoutExpired:
        # Only terminate processes in this app's own scope before releasing its panel.
        try:
            subprocess.run(['systemctl','kill','--signal=KILL',EXPLORE_SCOPE],
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3,check=False)
        except subprocess.TimeoutExpired:
            print('LifePanel scope cleanup did not respond.', file=sys.stderr, flush=True)


def expire_recent_notes(recent, stop):
    while not stop.is_set():
        with suppress(sqlite3.Error):
            recent.purge()
        stop.wait(15)


def wait_for_exploration(process, mode, preferences, relay):
    changed_at=None
    while True:
        try:
            return process.wait(timeout=.2),False
        except subprocess.TimeoutExpired:
            pass
        current=load_preferences()
        changed=current['voice']!=preferences['voice'] or (mode=='video' and current['interface']!=preferences['interface'])
        if not changed:
            changed_at=None
            continue
        now=monotonic()
        if changed_at is None:
            changed_at=now
        if language_change_ready(changed_at,now,relay.last_speech if relay else 0):
            return 0,True


def main():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    panel = [sys.executable, str(HERE / "panel.py")]
    stopped = False
    process = None
    exploring = False

    def finish(_signum, _frame):
        nonlocal stopped
        stopped = True
        if process is not None and process.poll() is None:
            if exploring:
                subprocess.run(["systemctl", "stop", "--no-block", EXPLORE_SCOPE], check=False)
            else:
                process.terminate()

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, finish)

    with (STATE / "run.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0

        recent = RecentContext()
        memory = LifeMemory()
        PANEL_READY.unlink(missing_ok=True)
        GUIDE_AUDIO.unlink(missing_ok=True)
        GROUP_START.unlink(missing_ok=True)
        desktop = DesktopAssistant(memory,recent)
        sweeper_stop = Event()
        sweeper = Thread(target=expire_recent_notes,args=(recent,sweeper_stop),daemon=True)
        sweeper.start()
        note = ""
        resume = []
        mode = None
        while not stopped:
            if mode is None:
                process = subprocess.Popen([*panel, *resume, "--note", note], cwd=HERE)
                mode = EXIT_MODE.get(process.wait())
                if mode is None or stopped:
                    break
                paused=desktop.pause()
                resume = ['--resume-explore']
                if not paused:
                    desktop.resume()
                    note = '桌面语音仍在退出，请稍后再试。'
                    mode = None
                    continue
            note = ""
            switching=False
            config_path = None
            memory_server = None
            relay = None
            harness_runtime = None
            try:
                if not VENDOR_APP.is_file():
                    raise FileNotFoundError(VENDOR_APP)
                secret = token_urlsafe(18)
                memory_server = start_memory_tools(memory,secret,recent,desktop.family)
                tools = tool_config(memory_server.server_port,secret,personal=desktop.family.personal)
                base = load_config()
                preferences = load_preferences()
                config = build_config(base,load_data(),memory.history(limit=4),tools,mode=mode,
                                      personal_status=load_status(),personal_identity=load_identity(),
                                      recent_notes=recent.recent(limit=8),language=preferences['voice'])
                harness_runtime = TemporaryDirectory(prefix='harness-',dir=RUNTIME)
                folder = Path(harness_runtime.name)
                prepare_harness(folder,mode)
                ready_file = folder/'session-ready'
                try:
                    from playout import AudioRelay

                    relay = AudioRelay(base,mode,ready_file)
                    relay.start()
                    relay.configure(config)
                except (ImportError,OSError,ValueError):
                    if relay is not None:
                        relay.close()
                        relay = None
                    (folder/'direct-connection').touch(mode=0o600)
                config_path = temporary_config(config)
                env = {**os.environ, 'O5_HARNESS_CONFIG': str(config_path),
                       'LIFEPANEL_INTERFACE_LANGUAGE': preferences['interface']}
                command = [sys.executable,str(HERE/'video_runtime.py'),harness_runtime.name]
                if mode=='audio':
                    command.extend(('--lifepanel-voice-view',preferences['interface']))
                state_update(f"explore starting {mode}")
                exploring = True
                # The vendor wrapper must run outside launcher.service. Otherwise it stops the launcher daemon.
                process = subprocess.Popen(["systemd-run", "--scope", "--quiet", "--collect",
                                            "--property=TimeoutStopSec=3s", "--unit", EXPLORE_SCOPE, *command],
                                           cwd=str(VENDOR_APP.parent), env=env)
                exit_code,switching=wait_for_exploration(process,mode,preferences,relay)
                if exit_code:
                    note = "探索已退出，请检查网络后重试。"
                if relay is not None and relay.failed:
                    note = '这轮连接中断，请检查网络后重试。'
            except (OSError, ValueError, KeyError, sqlite3.Error):
                note = "探索启动失败，请检查 Harness 和设备配置。"
            finally:
                if exploring:
                    stop_explore_scope()
                exploring = False
                if relay is not None:
                    relay.close()
                if memory_server is not None:
                    memory_server.shutdown()
                    memory_server.server_close()
                if config_path is not None:
                    config_path.unlink(missing_ok=True)
                if harness_runtime is not None:
                    harness_runtime.cleanup()
                if not switching:
                    desktop.resume()
                    mode = None
                state_update("explore switching language" if switching else "explore returned")
        desktop.close()
        GUIDE_AUDIO.unlink(missing_ok=True)
        state_update("closed")
        sweeper_stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
