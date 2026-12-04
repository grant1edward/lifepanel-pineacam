"""Shared speaking direction and gentle output tone shaping."""

from array import array
import sys


def speaking_style(language):
    if language=='en':
        return ('Speak like a close friend sitting nearby. Keep your voice warm, soft and relaxed, '
                'with natural emphasis and small pauses between thoughts. Use everyday words and contractions. '
                'Start right away and finish gently.')
    return ('像坐在身边的朋友一样轻声聊天，语气松弛、温暖。句中有轻重，想法之间自然停一下。'
            '用平时说话的词，直接开口，句尾自然放轻。')


class WarmVoice:
    """Blend in a low-pass component while preserving timing and peak headroom."""

    def __init__(self):
        self.low = 0.0

    def apply(self, pcm):
        samples=array('f')
        samples.frombytes(pcm)
        if sys.byteorder!='little':
            samples.byteswap()
        low=self.low
        for index,sample in enumerate(samples):
            if not -1.1<=sample<=1.1:
                sample=0.0
            low+=.43*(sample-low)
            samples[index]=.70*sample+.30*low
        self.low=low
        if sys.byteorder!='little':
            samples.byteswap()
        return samples.tobytes()
