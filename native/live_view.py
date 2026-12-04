"""Bilingual LifePanel conversation surface for voice-only exploration."""

from contextlib import suppress
import json
from pathlib import Path
import sys
from time import monotonic, sleep

from PIL import Image, ImageDraw

from language import load_preferences, translate
from visuals import BG, BLUE, HEIGHT, INK, MUTED, PAPER, WIDTH
from visuals import backdrop, caption_bubble, fit_lines, font, glass, paint_pet, pet_badge, stage

END=(497,21,611,64)
PET_CENTER=(320,226)


def paint(state, now, language='en', caption='', greeted=None):
    frame=backdrop().copy()
    draw=ImageDraw.Draw(frame,'RGBA')
    glass(draw,(16,12,624,72))
    title=translate('纯语音',language)
    draw.text((32,23),title,INK,font(29),anchor='lt')
    glass(draw,END,BLUE)
    draw.text((554,42),translate('结束对话',language),PAPER,font(16),anchor='mm')
    stage(draw,PET_CENTER,87,now*.65)
    mood={'小龙虾在说':'speaking','听到你了':'hearing','语音连接中':'connecting'}.get(state,'listening')
    paint_pet(frame,PET_CENTER,187,now,mood,greeted)
    if not caption and greeted is not None and now-greeted<2.0:
        caption=translate('嗨，我在呢！',language)
    if caption:
        width=506
        rows=fit_lines(caption,width-28,font(19))[-4:]
        end=432
        y=end-43-23*len(rows)
        caption_bubble(frame,67,y,width,rows,translate('小龙虾',language),font(19),font(14),tip_x=PET_CENTER[0])
    label=translate(state,language)
    badge=pet_badge(label,mood,font(15))
    frame.paste(badge,(20,441),badge)
    return frame


def main(folder,language):
    from maix import app, display, image, touchscreen

    lcd=display.Display()
    touch=touchscreen.TouchScreen()
    width,height=lcd.width(),lcd.height()
    scale=min(width/WIDTH,height/HEIGHT)
    size=round(WIDTH*scale),round(HEIGHT*scale)
    left,top=(width-size[0])//2,(height-size[1])//2
    feed=folder/'conversation.json'
    caption_mtime=0
    conversation={}
    pressed_before=True
    greeted=None
    next_language_check=0
    try:
        while not app.need_exit():
            now=monotonic()
            if now>=next_language_check:
                next_language_check=now+.25
                language=load_preferences()['interface']
            x,y,pressed=touch.read()
            x,y=(x-left)/scale,(y-top)/scale
            if pressed and not pressed_before:
                if END[0]<=x<=END[2] and END[1]<=y<=END[3]:
                    return 0
                if abs(x-PET_CENTER[0])<86 and abs(y-PET_CENTER[1])<86:
                    greeted=now
            pressed_before=pressed
            with suppress(OSError,ValueError):
                stamp=feed.stat().st_mtime_ns
                if stamp!=caption_mtime:
                    conversation=json.loads(feed.read_text(encoding='utf-8'))
                    caption_mtime=stamp
            state='语音连接中'
            if (folder/'direct-connection').exists() or (folder/'session-ready').exists():
                state='可以说话了'
            if now-conversation.get('voice_at',0)<.85:
                state='小龙虾在说'
            elif now-conversation.get('heard_at',0)<1.55:
                state='听到你了'
            caption=conversation.get('text','') if now-conversation.get('at',0)<40 else ''
            frame=paint(state,now,language,caption,greeted)
            if (width,height)!=(WIDTH,HEIGHT):
                screen=Image.new('RGB',(width,height),BG)
                screen.paste(frame.resize(size,Image.Resampling.BILINEAR),(left,top))
                frame=screen
            lcd.show(image.from_bytes(width,height,image.Format.FMT_RGB888,frame.tobytes()))
            sleep(max(.01,.07-(monotonic()-now)))
    finally:
        touch.close()
        lcd.close()
    return 0


if __name__=='__main__':
    raise SystemExit(main(Path(sys.argv[1]),sys.argv[2]))
