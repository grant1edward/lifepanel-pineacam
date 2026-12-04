#!/usr/bin/env python3
"""Feed the vendor Harness RGB frames at the requested delivery rate."""

import os
import struct
import sys
from time import monotonic, sleep


def main():
    # Maix native logging uses stdout. Keep it out of the binary frame stream.
    pipe=os.dup(sys.stdout.fileno())
    with open(os.devnull,'wb') as null:
        os.dup2(null.fileno(),sys.stdout.fileno())
    from maix import camera, image
    from maix._maix.camera import AeMode

    args=sys.argv[1:]
    width,height=map(int,args[:2]) if len(args)>=2 and args[0].isdigit() else (512,384)
    fps=int(args[args.index('--fps')+1]) if '--fps' in args else 12
    interval=1/max(1,fps)
    header=struct.pack('<I',width*height*3)
    sensor=camera.Camera(width,height,image.Format.FMT_RGB888)
    try:
        sensor.set_fps(fps)
        sensor.exp_mode(AeMode.Auto)
        if '--hmirror' in args:
            sensor.hmirror(1)
        if '--vflip' in args:
            sensor.vflip(1)
        next_frame=0
        with os.fdopen(pipe,'wb') as output:
            while True:
                frame=sensor.read(block=False)
                if frame is None:
                    sleep(.005)
                    continue
                now=monotonic()
                if now<next_frame:
                    continue
                # Drain the sensor between deliveries so a slow consumer sees the current scene.
                if now-next_frame>interval:
                    next_frame=now
                next_frame+=interval
                output.write(header)
                output.write(frame.to_bytes())
                output.flush()
    except (BrokenPipeError,KeyboardInterrupt):
        pass
    finally:
        sensor.close()


if __name__=='__main__':
    main()
