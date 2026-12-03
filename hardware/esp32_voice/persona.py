"""Tên và câu gọi của bản robot Emily; không sửa lời câu hỏi BHXH."""
import re
import unicodedata

NAME = 'Emily'
GREETING = ('Xin chào! Mình là Emily, trợ lý tư vấn bảo hiểm xã hội. '
            'Bạn muốn hỏi điều gì? Mình đang nghe.')
WAKE_PHRASES = {'hi emily', 'hai emily', 'hai e mi ly', 'hi e mi ly',
                'hai em mi ly', 'hai em mi li', 'hai e mi li', 'hi em mi ly',
                'hai em mi', 'hai emili', 'hi emili'}


def normalized(text):
    text = unicodedata.normalize('NFD', text.casefold()).replace('đ', 'd')
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', text).split())


def is_wake_phrase(text):
    return normalized(text) in WAKE_PHRASES


def introduction(text):
    words = normalized(text)
    if words in {'xin chao', 'chao', 'hello', 'hi', 'xin chao emily', 'chao emily',
                 'ban ten la gi', 'ban ten gi', 'ban la ai', 'emily la ai'} or is_wake_phrase(text):
        return GREETING
    return None
