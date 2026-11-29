#!/usr/bin/env python3
"""Chuẩn bị mã ghép nối PC; Wi-Fi được nhập qua web của robot."""
from pathlib import Path
import os
import re
import secrets
ROOT=Path(__file__).resolve().parent

def prepare(root=ROOT):
    runtime=root/'.runtime';runtime.mkdir(exist_ok=True)
    tokenfile=runtime/'wifi-token'
    token=tokenfile.read_text().strip() if tokenfile.exists() else secrets.token_hex(32)
    if not re.fullmatch('[a-f0-9]{64}',token):raise ValueError('Token hiện có không hợp lệ')
    oldmask=os.umask(0o077)
    try:
        tokenfile.write_text(token+'\n');tokenfile.chmod(0o600)
        target=root/'Astrobot_WiFi/pairing.h';target.parent.mkdir(exist_ok=True)
        target.write_text('#pragma once\nconstexpr char PAIRING_TOKEN[]="'+token+'";\n')
        target.chmod(0o600)
    finally:os.umask(oldmask)
    return target

def main():
    prepare()
    print('Đã chuẩn bị mã ghép nối riêng. Sau khi nạp, cấu hình Wi-Fi bằng web của robot; không cần nhập Wi-Fi vào code.')
if __name__=='__main__':main()
