"""Composite the transparent pet into the vendor video preview."""

from contextlib import suppress
from pathlib import Path
import struct
import sys
from time import monotonic, time

from PIL import Image

from desk_pet import animated_pet

STATE = Path.home()/'.local/state/lifepanel-cam/worm-speaking'
PET_SIZE = 94


def pet_position(width, height):
    return width-PET_SIZE-22, height-PET_SIZE-91


def place_pet(frame, width, height, pet):
    left, top = pet_position(width, height)
    if left < 0 or top < 0:
        return frame
    stride = PET_SIZE*3
    offsets = range((top*width+left)*3, ((top+PET_SIZE)*width+left)*3, width*3)
    view = memoryview(frame)
    tile = Image.frombytes('RGB', (PET_SIZE,PET_SIZE),
                           b''.join(view[start:start+stride] for start in offsets))
    tile.paste(pet, (0,0), pet)
    pixels = memoryview(tile.tobytes())
    result = bytearray(frame)
    for row, start in enumerate(offsets):
        result[start:start+stride] = pixels[row*stride:(row+1)*stride]
    return bytes(result)


def main():
    from maix import display,image,touchscreen

    width,height=(int(sys.argv[1]),int(sys.argv[2])) if len(sys.argv)>=3 else (640,480)
    lcd=display.Display(width=width,height=height)
    touch=None
    with suppress(RuntimeError,OSError):
        touch=touchscreen.TouchScreen()
    pressed_before=True
    greeted=None
    left,top=pet_position(width,height)
    feed=sys.stdin.buffer
    frame_size=width*height*3
    speaking=False
    next_check=0
    print('LifePanel: transparent video desk pet ready.',file=sys.stderr,flush=True)
    try:
        while header := feed.read(4):
            if len(header)!=4:
                break
            size=struct.unpack('<I',header)[0]
            if size!=frame_size:
                break
            frame=feed.read(size)
            if len(frame)!=size:
                break
            now=monotonic()
            if touch is not None:
                x,y,pressed=touch.read()
                if pressed and not pressed_before and left <= x < left+PET_SIZE and top <= y < top+PET_SIZE:
                    greeted=now
                    print('LifePanel: desk pet greeted.',file=sys.stderr,flush=True)
                pressed_before=pressed
            if now>=next_check:
                next_check=now+.3
                try:
                    speaking=time()-STATE.stat().st_mtime<1.5
                except OSError:
                    speaking=False
            pet=animated_pet(PET_SIZE,now,greeted,'speaking' if speaking else 'listening')
            frame=place_pet(frame,width,height,pet)
            lcd.show(image.from_bytes(width,height,image.Format.FMT_RGB888,frame,copy=False))
    finally:
        if touch is not None:
            touch.close()
        lcd.close()


if __name__=='__main__':
    main()
