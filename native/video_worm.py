"""Composite the transparent pet into the vendor video preview."""

from contextlib import suppress
from functools import lru_cache
import json
import os
from pathlib import Path
import struct
import sys
from time import monotonic, time

from PIL import Image

from language import translate
from visuals import PET_STATES, caption_bubble, fit_lines, font, pet_art, pet_badge

STATE = Path.home()/'.local/state/lifepanel-cam/worm-speaking'
CONVERSATION = Path(__file__).with_name('conversation.json')
PET_SIZE = 94


def pet_position(width, height):
    return width-PET_SIZE-22, height-PET_SIZE-91


def composite(frame, width, height, overlay, left, top):
    tile_width,tile_height=overlay.size
    if left<0 or top<0 or left+tile_width>width or top+tile_height>height:
        return
    stride = tile_width*3
    offsets = range((top*width+left)*3, ((top+tile_height)*width+left)*3, width*3)
    view = memoryview(frame)
    tile = Image.frombytes('RGB', overlay.size,
                           b''.join(view[start:start+stride] for start in offsets))
    tile.paste(overlay, (0,0), overlay)
    pixels = memoryview(tile.tobytes())
    for row, start in enumerate(offsets):
        view[start:start+stride] = pixels[row*stride:(row+1)*stride]


@lru_cache(maxsize=8)
def caption_overlay(text, width, language):
    face=font(18)
    rows=fit_lines(text,width-32,face)[-3:]
    overlay=Image.new('RGBA',(width,49+23*len(rows)))
    caption_bubble(overlay,0,0,width-4,rows,translate('小龙虾',language),face,font(14))
    return overlay


@lru_cache(maxsize=8)
def mood_badge(mood, language):
    return pet_badge(translate(PET_STATES[mood][0],language),mood,font(13))


def main():
    from maix import display,image,touchscreen

    width,height=(int(sys.argv[1]),int(sys.argv[2])) if len(sys.argv)>=3 else (640,480)
    language=os.environ.get('LIFEPANEL_INTERFACE_LANGUAGE','zh')
    lcd=display.Display(width=width,height=height)
    touch=None
    with suppress(RuntimeError,OSError):
        touch=touchscreen.TouchScreen()
    pressed_before=True
    greeted=None
    left,top=pet_position(width,height)
    feed=sys.stdin.buffer
    frame_size=width*height*3
    frame=bytearray(frame_size)
    speaking=hearing=False
    caption=''
    next_check=0
    print('LifePanel: transparent video desk pet ready.',file=sys.stderr,flush=True)
    try:
        while header := feed.read(4):
            if len(header)!=4:
                break
            size=struct.unpack('<I',header)[0]
            if size!=frame_size:
                break
            if feed.readinto(frame)!=size:
                break
            now=monotonic()
            if touch is not None:
                x,y,pressed=touch.read()
                if pressed and not pressed_before and left <= x < left+PET_SIZE and top <= y < top+PET_SIZE:
                    greeted=now
                    print('LifePanel: desk pet greeted.',file=sys.stderr,flush=True)
                pressed_before=pressed
            if now>=next_check:
                next_check=now+.14
                try:
                    conversation=json.loads(CONVERSATION.read_text(encoding='utf-8'))
                    speaking=now-conversation.get('voice_at',0)<.85
                    hearing=now-conversation.get('heard_at',0)<1.55
                    caption=conversation.get('text','') if now-conversation.get('at',0)<40 else ''
                except (OSError,ValueError):
                    with suppress(OSError):
                        speaking=time()-STATE.stat().st_mtime<.85
            ready=any(CONVERSATION.with_name(name).is_file() for name in ('session-ready','direct-connection'))
            mood='speaking' if speaking else 'hearing' if hearing else 'listening' if ready else 'connecting'
            pet=pet_art(PET_SIZE,now,mood,greeted)
            if caption and width>=420 and height>=340:
                overlay=caption_overlay(caption,min(422,width-145),language)
                composite(frame,width,height,overlay,23,height-92-overlay.height)
            composite(frame,width,height,pet,left,top)
            badge=mood_badge(mood,language)
            composite(frame,width,height,badge,left+(PET_SIZE-badge.width)//2,top-badge.height-8)
            lcd.show(image.from_bytes(width,height,image.Format.FMT_RGB888,bytes(frame),copy=False))
    finally:
        if touch is not None:
            touch.close()
        lcd.close()


if __name__=='__main__':
    main()
