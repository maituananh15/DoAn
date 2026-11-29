"""Prepare private device pairing header; Wi-Fi stays in local provisioning UI."""
from pathlib import Path
import os
import re
from configure_wifi import prepare, ROOT

def prepare_wss(root=ROOT, sketch='WSS_Check'):
    tokenfile=root/'.runtime/wifi-token'
    if not tokenfile.exists():prepare(root)
    token=tokenfile.read_text().strip()
    if not re.fullmatch('[a-f0-9]{64}',token):raise ValueError('Token không hợp lệ')
    target=root/sketch/'pairing.h'
    target.parent.mkdir(parents=True,exist_ok=True)
    previous=os.umask(0o077)
    try:
        target.write_text('#pragma once\nconstexpr char DEVICE_TOKEN[]="'+token+'";\n')
        target.chmod(0o600)
    finally:os.umask(previous)
    return target
if __name__=='__main__':
    prepare_wss()
    print('Đã chuẩn bị mã riêng cho WSS; không cần Wi-Fi trong code.')
