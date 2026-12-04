"""Animate the OpenClaw Molty mascot on the device."""

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw


@lru_cache(maxsize=1)
def lobster_body():
    with Image.open(Path(__file__).with_name('molty.png')) as source:
        return source.convert('RGBA').resize((120,120),Image.Resampling.LANCZOS)


@lru_cache(maxsize=48)
def portrait(size, mood='idle', phase=0):
    canvas = Image.new('RGBA',(144,144))
    offset = (0,-3,-5,-2,0,1,0,0)[phase] if mood in ('happy','speaking') else phase//3
    canvas.alpha_composite(lobster_body(),(12,12+offset))
    draw=ImageDraw.Draw(canvas)
    y=47+offset
    for x in (57,87):
        if mood=='happy':
            draw.arc((x-7,y-2,x+7,y+10),195,345,fill='#11141b',width=3)
        elif phase==7 and mood=='idle':
            draw.line((x-5,y,x+5,y),fill='#11141b',width=3)
        else:
            shift=2 if mood in ('listening','hearing') else 0
            draw.ellipse((x-6,y-6,x+6,y+6),fill='#050810')
            draw.ellipse((x-1+shift,y-4,x+3+shift,y),fill='#00e5cc')
            if mood=='hearing':
                draw.arc((x-7,y-11,x+6,y-3),200,342,fill='#681933',width=2)
    if mood=='speaking':
        height=(3,7,11,5,4,9,7,4)[phase]
        draw.ellipse((67,y+17-height//2,77,y+17+height//2),fill='#561114')
    elif mood=='happy':
        draw.arc((65,y+8,79,y+23),15,165,fill='#501218',width=3)
    return canvas.resize((size,size),Image.Resampling.LANCZOS)


def animated_pet(size, now, greeting_started=None, mood='idle'):
    elapsed = now-greeting_started if greeting_started is not None else -1
    if 0 <= elapsed < 2:
        return greeting_frame(size, min(23, int(elapsed*12)))
    speed = {'idle':4, 'listening':5, 'hearing':8, 'speaking':8}[mood]
    return portrait(size, mood, int(now*speed)%8)


@lru_cache(maxsize=48)
def greeting_frame(size, frame):
    pet = portrait(size, 'happy', frame%8)
    if frame >= 10:
        return pet
    angle = -36*frame
    return pet.rotate(angle, resample=Image.Resampling.BICUBIC)
