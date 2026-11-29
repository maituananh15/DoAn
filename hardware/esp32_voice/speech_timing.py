"""Cuộn cửa sổ bốn dòng theo từ trong audio, không bỏ trang."""
import re
import unicodedata
from difflib import SequenceMatcher
import numpy as np
from display import wrap_lines, render_pages


def key(word):
    return re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFD',word.lower().replace('đ','d')).encode('ascii','ignore').decode())


def word_starts(model, pcm, text):
    # PCM 24k -> 16k; cùng PhoWhisper đã nạp, không thêm model GPU.
    audio = np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768
    audio = np.interp(np.arange(0,len(audio),1.5),np.arange(len(audio)),audio).astype(np.float32)
    peak = float(np.max(np.abs(audio)))
    if peak: audio /= peak
    segments,_ = model.transcribe(audio,language='vi',word_timestamps=True,
        vad_filter=False,condition_on_previous_text=False,beam_size=1)
    recognized=[]
    for segment in segments:
        for word in segment.words or []:
            recognized.extend((key(w),word.start) for w in word.word.split())
    expected=[key(w) for w in text.split()]
    starts={}
    for block in SequenceMatcher(None,expected,[w for w,_ in recognized],autojunk=False).get_matching_blocks():
        for offset in range(block.size):
            starts[block.a+offset]=recognized[block.b+offset][1]
    if len(starts)<len(expected)*.7:
        raise ValueError('Audio tổng hợp không khớp đủ lời; không phát đoạn có thể thiếu chữ')
    positions=sorted(starts)
    return np.interp(np.arange(len(expected)),positions,[starts[i] for i in positions]).tolist()


def scroll_cues(text, starts):
    lines=wrap_lines(text)
    counts=[len(line.split()) for line in lines]
    cues=[(0.,render_pages('Đang phát',' '.join(lines[:4]))[0])]
    # Cuộn một dòng khi bắt đầu đọc dòng thứ ba của cửa sổ hiện tại.
    for first in range(1,max(1,len(lines)-3)):
        word=min(sum(counts[:first+1]),len(starts)-1)
        cues.append((float(starts[word]),render_pages('Đang phát',' '.join(lines[first:first+4]))[0]))
    return cues
