"""Ảnh OLED SSD1306, dựng chữ tiếng Việt trên PC."""
import unicodedata
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
FONT_PATH="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

@lru_cache(maxsize=1)
def text_font():
    return ImageFont.truetype(FONT_PATH,11)

def wrap_lines(text):
    font=text_font()
    text=unicodedata.normalize('NFC',text)
    probe=ImageDraw.Draw(Image.new('1',(128,64)))
    lines=[]
    line=''
    for word in text.split():
        proposed=(line+' '+word).strip()
        if probe.textlength(proposed,font=font)>126 and line:
            lines.append(line);line=word
        else:line=proposed
        while probe.textlength(line,font=font)>126:
            end=len(line)
            while end>1 and probe.textlength(line[:end],font=font)>126:end-=1
            lines.append(line[:end]);line=line[end:]
    if line:lines.append(line)
    return lines

def fits_page(text, rows=3):
    return len(wrap_lines(text)) <= rows

def render_pages(title, text=''):
    font=text_font()
    lines=wrap_lines(text)
    pages=[]
    speaking = title == 'Đang phát'
    rows = 4 if speaking else 3
    for offset in range(0,max(1,len(lines)),rows):
        im=Image.new('1',(128,64));draw=ImageDraw.Draw(im)
        if not speaking:
            draw.text((1,-1),title,font=font,fill=1)
            draw.line((0,14,127,14),fill=1)
        for i,line in enumerate(lines[offset:offset+rows]):
            draw.text((1,(1 if speaking else 16)+i*15),line,font=font,fill=1)
        frame=bytearray(1024)
        for y in range(64):
            for x in range(128):
                if im.getpixel((x,y)):frame[(y//8)*128+x]|=1<<(y%8)
        pages.append(bytes(frame))
    return pages
