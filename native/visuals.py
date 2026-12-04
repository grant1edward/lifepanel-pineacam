"""LifePanel artwork and drawing primitives for the 640 × 480 device."""

from functools import lru_cache
from math import cos, sin, tau

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from desk_pet import animated_pet

WIDTH,HEIGHT=640,480
FONT='/maixapp/share/font/SourceHanSansCN-Regular.otf'
INK,MUTED,BLUE='#1d254b','#485780','#424995'
PAPER,BG,TINT,LINE='#fafdff','#dbe6f9','#d6e3fc','#aebce6'
AMBER='#764253'
HIGHLIGHT='#f6fbff'
SPLASH_DURATION=1.85
PET_STATES={
    'idle':('点我说话','#4b568b'),
    'waiting':('等待唤醒','#6058ac'),
    'wake_sound':('检测到声音','#246e83'),
    'connecting':('正在连接','#4664a4'),
    'listening':('可以说话了','#246e83'),
    'hearing':('听到你了','#007866'),
    'speaking':('正在回复','#a03d70'),
}


@lru_cache(maxsize=32)
def font(size,path=FONT):
    return ImageFont.truetype(path,size)


@lru_cache(maxsize=2)
def backdrop(dark=False):
    base=Image.new('RGB',(160,120),'#111735' if dark else '#dbe6f9')
    draw=ImageDraw.Draw(base)
    if dark:
        draw.ellipse((-64,-52,140,117),fill='#4147a2')
        draw.ellipse((71,10,219,168),fill='#1b788e')
        draw.ellipse((20,16,137,108),fill='#242354')
    else:
        draw.ellipse((-42,-72,122,100),fill='#a8c4f9')
        draw.ellipse((55,-58,200,69),fill='#f2dffe')
        draw.ellipse((48,32,183,160),fill='#b4eaeb')
        draw.ellipse((-58,51,89,156),fill='#d7cdfe')
    return base.filter(ImageFilter.GaussianBlur(18)).resize((WIDTH,HEIGHT),Image.Resampling.BILINEAR)


def glass(draw, box, fill=PAPER, radius=16, outline=None):
    color={
        PAPER:(250,253,255,194),
        TINT:(223,232,255,172),
        BLUE:(66,73,149,241),
    }.get(fill,fill)
    if outline is None and fill in (PAPER,TINT):
        outline=(255,255,255,218)
    draw.rounded_rectangle(box,radius=radius,fill=color,outline=outline)


def stage(draw, center, radius, now):
    x,y=center
    for pad,alpha in ((0,65),(17,44),(36,30)):
        size=radius+pad
        draw.ellipse((x-size,y-size,x+size,y+size),outline=(248,252,255,alpha),width=2)
    angle=now*1.9
    for offset,ring,tint in ((0,radius,(255,255,255,222)),(1.8,radius+36,(191,248,255,208)),(3.8,radius+17,(236,210,255,205))):
        px=x+cos(angle+offset)*ring
        py=y+sin(angle+offset)*ring
        draw.ellipse((px-3,py-3,px+3,py+3),fill=tint)


def pet_position(center, now, mood):
    amplitude={'idle':3,'waiting':3,'wake_sound':4,'connecting':4,'listening':4,'hearing':6,'speaking':8}[mood]
    pace=7.0 if mood=='speaking' else 4.5
    return center[0], center[1]+round(amplitude*sin(now*pace))


def paint_pet(frame, center, size, now, mood='idle', greeting=None, opacity=255):
    x,y=pet_position(center,now,mood)
    pet=pet_art(size,now,mood,greeting)
    mask=pet if opacity==255 else pet.getchannel('A').point(lambda alpha:alpha*opacity//255)
    frame.paste(pet,(x-size//2,y-size//2),mask)


def pet_art(size, now, mood, greeting=None):
    animation='listening' if mood=='wake_sound' else mood if mood in ('listening','hearing','speaking') else 'idle'
    pet=animated_pet(size,now,greeting,animation)
    if mood=='idle':
        return pet
    overlay=Image.new('RGBA',(size,size))
    draw=ImageDraw.Draw(overlay)
    center=size//2
    stroke=max(2,size//25)
    radius=round(size*(.43+.035*sin(now*(9 if mood=='hearing' else 3))))
    box=(center-radius,center-radius,center+radius,center+radius)
    accent=PET_STATES[mood][1]
    if mood in ('waiting','connecting'):
        start=round(now*(150 if mood=='connecting' else 48))%360
        draw.arc(box,start,start+(110 if mood=='connecting' else 62),fill=accent,width=stroke)
    elif mood=='speaking':
        for i in range(5):
            x=round(size*(.29+i*.105))
            bar=max(3,round(size*(.035+.045*(1+sin(now*15+i*.9))/2)))
            draw.rounded_rectangle((x,size-3-bar,x+stroke,size-3),stroke//2,fill=accent)
    else:
        for start in (135,315):
            draw.arc(box,start,start+90,fill=accent,width=stroke)
            if mood=='hearing':
                inset=round(size*.08)
                inner=(box[0]+inset,box[1]+inset,box[2]-inset,box[3]-inset)
                draw.arc(inner,start+12,start+78,fill='#61e9c7',width=stroke)
    overlay.alpha_composite(pet)
    return overlay


def pet_badge(text, mood, face, max_width=None):
    accent=PET_STATES[mood][1]
    if max_width:
        text=fit_lines(text,max_width-32,face)[0]
    width=round(face.getlength(text))+32
    badge=Image.new('RGBA',(width,26))
    draw=ImageDraw.Draw(badge)
    draw.rounded_rectangle((0,0,width-1,25),12,fill='#f9fcff',outline=accent,width=1)
    draw.ellipse((10,9,17,16),fill=accent)
    draw.text((23,13),text,fill=accent,font=face,anchor='lm')
    return badge


@lru_cache(maxsize=100)
def fit_lines(text, width, face):
    lines=[]
    for paragraph in text.splitlines():
        remaining=paragraph.strip()
        while remaining:
            low,high=1,len(remaining)
            while low<high:
                middle=(low+high+1)//2
                if face.getlength(remaining[:middle])<=width:
                    low=middle
                else:
                    high=middle-1
            cut=low
            if cut<len(remaining) and remaining[cut].isascii() and remaining[cut].isalnum():
                space=remaining.rfind(' ',0,cut)
                if space>0 and not any(ord(char)>255 for char in remaining[:cut] if char not in '’“”'):
                    cut=space
            lines.append(remaining[:cut].rstrip())
            remaining=remaining[cut:].lstrip()
    return tuple(lines)


def caption_bubble(frame, x, y, width, lines, speaker, face, small, tip_x=None, close=False):
    draw=ImageDraw.Draw(frame,'RGBA')
    height=43+len(lines)*23
    draw.rounded_rectangle((x+2,y+4,x+width+2,y+height+4),17,fill=(25,29,78,41))
    if tip_x is not None:
        tip=max(x+18,min(x+width-19,tip_x))
        draw.polygon(((tip-8,y+3),(tip,y-9),(tip+8,y+3)),fill=(252,253,255,244))
    draw.rounded_rectangle((x,y,x+width,y+height),17,fill=(252,253,255,244),outline=(255,255,255,255))
    draw.ellipse((x+14,y+15,x+21,y+22),fill='#8076de')
    draw.text((x+28,y+10),speaker,MUTED,font=small,anchor='lt')
    if close:
        draw.text((x+width-18,y+9),'×',MUTED,font=small,anchor='rt')
    for index,line in enumerate(lines):
        draw.text((x+14,y+35+index*23),line,INK,font=face,anchor='lt')


@lru_cache(maxsize=2)
def splash_wordmark(path):
    mask=Image.new('L',(276,63))
    ImageDraw.Draw(mask).text((138,31),'LifePanel',fill=255,font=font(43,path),anchor='mm')
    return mask


def splash(progress, path=FONT):
    frame=backdrop(True).copy()
    draw=ImageDraw.Draw(frame,'RGBA')
    x,y=(320,207)
    reveal=max(0.0,min(1.0,(progress-.08)/.58))
    rise=reveal*reveal*(3-2*reveal)
    settle=max(0.0,min(1.0,(progress-.6)/.4))
    size=round(16+179*rise+27*sin(tau*settle/2)*(1-settle))
    for index,color in enumerate(((153,245,245),(190,184,255),(250,216,255))):
        radius=18+round(43*progress+36*rise)+index*15
        start=round(550*progress+index*132)
        orbit=(x-radius,y-radius,x+radius,y+radius)
        draw.ellipse(orbit,outline=(*color,40),width=1)
        draw.arc(orbit,start,start+55+index*10,fill=(*color,196-index*23),width=2)
        angle=tau*start/360
        tip_x,tip_y=x+radius*cos(angle),y+radius*sin(angle)
        draw.ellipse((tip_x-3,tip_y-3,tip_x+3,tip_y+3),fill=(*color,232))
    spark=max(0.,1.-abs(progress-.12)/.25)
    draw.ellipse((x-3,y-3,x+3,y+3),fill=(236,251,255,round(spark*240)))
    paint_pet(frame,(x,y),size,progress*1.85,'idle',opacity=round(min(1.,reveal*2.4)*255))
    title=max(0.,min(1.,(progress-.40)/.38))
    if title:
        mask=splash_wordmark(path).point(lambda alpha:round(alpha*title))
        frame.paste('#f5f7ff',(182,319+round(14*(1-title))),mask)
    draw.rounded_rectangle((274,397,366,400),radius=2,fill=(235,247,255,36))
    draw.rounded_rectangle((274,397,274+round(92*progress),400),radius=2,fill=(219,249,255,232))
    return frame
