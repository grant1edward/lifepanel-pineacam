"""Short visual walkthroughs driven by the guide page's local clock."""

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw

from language import translate
from visuals import BLUE, MUTED, PAPER, TINT, font, glass, paint_pet

DURATION=3.6
SIZE=(246,200)


@lru_cache(maxsize=10)
def illustration(key, language):
    suffix='-en' if language=='en' else ''
    with Image.open(Path(__file__).parent/'guide'/f'{key}{suffix}.png') as source:
        return source.convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)


def reveal(scene, original, box, elapsed, start, blank='white'):
    progress=min(1.,max(0.,(elapsed-start)/.52))
    if progress==1:
        return
    artwork=original.crop(box)
    empty=Image.new('RGB',artwork.size,blank)
    scene.paste(Image.blend(empty,artwork,progress),(box[0],box[1]))


def language_demo(language, elapsed, font_path):
    t=lambda text:translate(text,language)
    scene=Image.new('RGB',SIZE,'#eaf2fd')
    draw=ImageDraw.Draw(scene,'RGBA')
    glass(draw,(13,17,233,180),PAPER,15)
    after=elapsed>=2.02
    shown=('zh' if language=='en' else 'en') if after else language
    draw.text((26,32),translate('我的档案',shown),BLUE,font(19,font_path),anchor='lt')
    glass(draw,(25,69,123,96),TINT)
    glass(draw,(130,69,220,96),BLUE if after else TINT)
    draw.text((74,82),translate('家庭',shown),BLUE,font(12,font_path),anchor='mm')
    draw.text((175,82),translate('实时探索',shown),PAPER if after else BLUE,font(12,font_path),anchor='mm')
    paint_pet(scene,(44,141),51,min(elapsed,DURATION),'speaking' if 1.05<=elapsed<2.4 else 'idle')
    if elapsed>=.65:
        glass(draw,(73,121,226,159),PAPER,11)
        spoken=t('切换成英文') if language=='zh' else 'Switch to Chinese'
        draw.text((149,140),spoken,BLUE,font(13,font_path),anchor='mm')
    if after:
        draw.text((155,167),t('界面已切换'),MUTED,font(10,font_path),anchor='mt')
    return scene


def more_demo(language, elapsed, font_path):
    scene=Image.new('RGB',SIZE,'#eaf2fd')
    draw=ImageDraw.Draw(scene,'RGBA')
    glass(draw,(14,16,232,111),PAPER,15)
    draw.text((26,29),translate('健康',language),BLUE,font(17,font_path),anchor='lt')
    draw.text((219,37),translate('模拟读数',language),MUTED,font(10,font_path),anchor='rt')
    draw.line((27,91,214,91),fill='#d6dcf1',width=1)
    points=((31,81),(64,71),(99,76),(133,58),(171,69),(211,60))
    count=min(len(points),1+int(elapsed/.28))
    if count>1:
        draw.line(points[:count],fill='#6366b9',width=2)
    for x,y in points[:count]:
        draw.ellipse((x-3,y-3,x+3,y+3),fill='#6366b9')
    if elapsed>=1.85:
        glass(draw,(14,124,232,181),TINT,15)
        draw.text((26,136),translate('百宝商城',language),BLUE,font(16,font_path),anchor='lt')
        draw.text((27,158),translate('预览即将推出的服务',language),MUTED,font(11,font_path),anchor='lt')
    return scene


def guide_frame(key, language, elapsed, font_path):
    if key=='language':
        return language_demo(language,elapsed,font_path)
    if key=='more':
        return more_demo(language,elapsed,font_path)
    original=illustration(key,language)
    scene=original.copy()
    draw=ImageDraw.Draw(scene,'RGBA')
    if key=='overview':
        for index,box in enumerate(((11,29,96,62),(160,46,245,80),(79,144,165,177))):
            if elapsed>index*.83 and (elapsed<(index+1)*.83 or elapsed>2.49):
                draw.rounded_rectangle(box,14,outline='#736bdc',width=2)
    elif key=='profile':
        reveal(scene,original,(26,92,220,142),elapsed,.92)
        reveal(scene,original,(26,147,224,178),elapsed,1.84)
        if elapsed<1.17:
            x=27+round(98*min(elapsed,1.17)/1.17)
            glass(draw,(x,104,x+56,133),BLUE,7)
            draw.text((x+28,118),'PDF',PAPER,font(12,font_path),anchor='mm')
    elif key=='memory':
        reveal(scene,original,(41,58,218,107),elapsed,.58)
        reveal(scene,original,(41,109,218,157),elapsed,1.62)
    elif key=='explore':
        x=49+int(min(elapsed/1.5,1.)*106)
        if elapsed<1.5:
            draw.line((x,54,x,129),fill=(114,255,221,224),width=2)
        else:
            draw.rounded_rectangle((46,53,160,130),2,outline='#a7ffd8',width=2)
        if elapsed>=1.15:
            rise=1+round(9*max(0.,1.-abs(elapsed-1.5)/.45))
            draw.ellipse((182-rise,108-rise,182+rise,108+rise),outline='#ffe6fd',width=2)
    elif key=='family':
        reveal(scene,original,(27,58,198,95),elapsed,.48)
        reveal(scene,original,(49,103,220,140),elapsed,1.4)
        reveal(scene,original,(28,147,219,181),elapsed,2.26)
    return scene
