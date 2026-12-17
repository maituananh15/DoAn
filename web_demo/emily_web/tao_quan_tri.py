"""Tạo tài khoản quản trị, hoặc cấp quyền quản trị cho tài khoản đã có.

Chạy trong thư mục web_demo:  ../.venv/bin/python -m emily_web.tao_quan_tri <tên đăng nhập>
"""

import argparse
from getpass import getpass
from pathlib import Path

from .store import EmilyStore


def main(argv=None, ask=getpass, say=print) -> int:
    parser = argparse.ArgumentParser(description="Tạo hoặc cấp quyền tài khoản quản trị Emily")
    parser.add_argument("username", help="tên đăng nhập")
    parser.add_argument("--ten", default="Quản trị viên", help="tên hiển thị")
    parser.add_argument("--db", default=str(Path(__file__).resolve().parents[1] / "emily.db"))
    args = parser.parse_args(argv)
    store = EmilyStore(args.db)
    if store.grant_admin(args.username):
        say(f"Tài khoản {args.username} đã có quyền quản trị, dùng mật khẩu cũ để đăng nhập.")
        return 0
    password = ask("Mật khẩu (8 đến 128 ký tự): ")
    if password != ask("Nhập lại mật khẩu: "):
        say("Hai mật khẩu không khớp.")
        return 1
    try:
        store.create_admin(args.username, args.ten, password)
    except ValueError as exc:
        say(str(exc))
        return 1
    say(f"Đã tạo tài khoản quản trị {args.username}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
