# Dịch vụ Emily

Các unit dành cho systemd user. Tệp trong `systemd/` ghi `@REPO@`; `install-services.sh` điền đường dẫn thật của repo khi chép vào `~/.config/systemd/user`.
Các cổng nội bộ dùng `127.0.0.1`:

```text
Qdrant 6333 → RAG 4040 → AI 8877 ← TTS 3636 (AI chờ TTS mở cổng rồi mới chạy)
gateway 8766 ← tunnel robot.ragbhxh.bond
web     5050 ← tunnel app.ragbhxh.bond
```

Qdrant cần chạy bằng Docker; RAG chờ cổng 6333 tối đa 180 giây rồi
systemd thử lại nếu lỗi. Các script hiện có tự đọc môi trường/chọn GPU hoặc CPU.
`After` chỉ đảm bảo thứ tự khởi động, không đảm bảo backend đã sẵn sàng.
Web là trang quản trị, dùng Gunicorn `gthread`, 2 worker, 8 thread, timeout 120 giây.
Access log có ghi từ khóa tìm kiếm trên địa chỉ trang, không ghi mật khẩu.
Tài khoản quản trị tạo bằng lệnh `python -m emily_web.tao_quan_tri <tên>` trong `web_demo`.

## Cài và kiểm tra

Chạy từ thư mục gốc của repo khi sẵn sàng triển khai:

```bash
deploy/install-services.sh --start
deploy/emily-status.sh
journalctl --user -u emily-web -f
```

Bỏ `--start` để chỉ chép unit, nạp lại cấu hình và enable 5 dịch vụ.
Script trạng thái trả mã 0 khi cả 5 dịch vụ active, health đạt và tunnel active;
trả mã 1 nếu có lỗi. Gateway trả HTTP 401/426 vẫn được coi là sống.

Cần `loginctl enable-linger huyphung` để dịch vụ chạy khi chưa đăng nhập
(linger đã bật). Khi triển khai, đã thay `bao-gateway` bằng `emily-gateway`
và tắt tự khởi động unit cũ vì cả hai dùng cổng 8766.
`Conflicts=bao-gateway.service` khiến systemd dừng gateway cũ khi khởi động
gateway mới; script cài không trực tiếp chỉnh unit cũ hay tunnel.
Đã cấu hình ingress `app.ragbhxh.bond` trên tunnel hiện có khi triển khai.

Kiểm tra file, không khởi động dịch vụ:

```bash
python3 -m unittest deploy/test_units.py -v
```

## Đăng ký tài khoản

Ai mở trang `/dang-ky` cũng tạo được tài khoản, không cần mã mời. Mỗi tài khoản
hỏi tối đa 50 câu mỗi ngày.

## Nhật ký triển khai

**26/11/2026** — đã cài và bật 5 dịch vụ; `bao-gateway` đã dừng và tắt tự khởi động.
Sau khởi động lại dịch vụ 45 giây, `emily-status.sh` toàn OK; RAG, TTS, ASR chạy GPU
(RTX 2060 SUPER, ~4,1 GB). Tunnel thêm `app.ragbhxh.bond → 127.0.0.1:5050`
(bản cũ: `hardware/esp32_voice/.runtime/robot-tunnel.pre-app.yml`) và CNAME
`app.ragbhxh.bond` về tunnel `astrobot-doan`.
Từ Internet: `https://app.ragbhxh.bond/dang-nhap` → 200 (cookie Secure/HttpOnly, CSP),
`https://robot.ragbhxh.bond/device` không token → 401.

Qdrant (docker, dữ liệu ở `qdrant_storage/`, không mật khẩu) trước đây mở `0.0.0.0:6333`
cho cả mạng LAN. Đã tạo lại container cùng image và thư mục dữ liệu, chỉ mở
`127.0.0.1:6333`; collection `BHXH` giữ nguyên 61.701 điểm, RAG trả lời bình thường.
Nếu tạo lại lần nữa, giữ `-p 127.0.0.1:6333:6333`.

**29/11/2026**
- **Sự cố:** tunnel tắt từ 03:42. Mạng chập, `cloudflared` mất hết 4 kết nối rồi tự thoát với mã 0. Unit đặt
  `Restart=on-failure` nên systemd không bật lại.
- **Sửa:** thêm `~/.config/systemd/user/astrobot-tunnel.service.d/restart.conf` với `Restart=always` và
  `RestartSec=10`, rồi bật lại tunnel.
- **Kiểm tra từ Internet:** `https://app.ragbhxh.bond/dang-nhap` → 200, `https://robot.ragbhxh.bond/device` không token
  → 401. `emily-status.sh` toàn OK.
- Nếu cài lại máy, tạo lại tệp drop-in này.
- **Triển khai bản mới lúc 18:10:**
  - Chạy `install-services.sh`. Unit không đổi so với bản đã cài.
  - Khởi động lại cả 5 dịch vụ. Sau 10 giây `emily-status.sh` báo toàn OK; RAG nạp xong lúc 18:11:49.
  - Thử từng phần: RAG trả lời câu lương hưu trong 4,1 giây; `/api/tts` trả âm thanh trong 1,2 giây.
  - Từ Internet: app → 200, robot không token → 401.
  - Commit trên máy, chưa push.
- **Triển khai bản giọng nói lúc 23:19–23:34:**
  - Khởi động lại `emily-tts`, `emily-ai` (cắt đuôi lảm nhảm XTTS, sửa lỗi nghe BHXH/BHYT/BHTN nói tắt,
    đổi số đọc bằng lời sang chữ số) và `emily-gateway` (phát câu trả lời theo từng đoạn).
  - Test: giọng nói 936 + 88 OK, web 72 OK, triển khai 11 OK. `emily-status.sh` toàn OK.
  - Thử một lượt hỏi qua dịch vụ thật ("nữ 52 tuổi, đóng 20 năm, khi nào nghỉ hưu"): câu đệm ở giây 5,1,
    đoạn trả lời đầu ở giây 8,4, bảy đoạn nối nhau hở 0–0,2 giây, lịch sử ghi một bản, xong thì mở mic.
  - Robot cắm USB, không loa: gateway nhận lại kết nối robot qua tunnel sau khi khởi động lại.
  - 23:51, sau rà soát: khởi động lại `emily-tts`, `emily-ai` với bản sửa đổi số khi nghe ("hai năm năm tháng",
    "tám triệu tư", "hai nghìn linh tám") và cách đọc "Chương II", "CMND/CCCD", "từ 1/7 đến 31/12",
    "Nghị định 176-2025", "2021-2025". Thử nói rồi nghe lại qua dịch vụ thật: ra "2 năm 5 tháng", "8,4 triệu".
    Test giọng nói 943 + 88 OK, web 72 OK, triển khai 11 OK.
  - Commit trên máy, chưa push.

**30/11/2026**
- 00:44: robot chạy nguồn riêng, nối qua Wi-Fi; thử thật một câu (bảo hiểm y tế hộ gia đình): nghe đúng khi nói tắt
  "bê hát y tê", đọc đủ lời, 8 đoạn phát liền. Sau đó phần cứng bị chập, hoãn thử giọng.
- 00:58–01:24: thử 20 câu bằng giọng tổng hợp qua dịch vụ thật; sửa các lỗi tìm thấy (nghe nhầm, cắt đoạn, tuổi nghỉ hưu
  theo năm sinh, mức đóng của người lao động, câu hỏi nối tiếp đổi chủ đề, chữ "ngữ cảnh"); khởi động lại `emily-rag`,
  `emily-tts`, `emily-ai`, `emily-gateway`. Test giọng nói 956 + 88 OK, web 72 OK, triển khai 11 OK.
- 01:25–02:05: đo hồi quy 6 bộ đề so với lần trước: không câu nào mới sai; RT003, DG060 từ sai thành đúng.
- Kho câu trả lời: duyệt mục `mat-so-bhxh-cap-lai` (mất sổ bảo hiểm xã hội).
- 08:09: máy thiếu bộ nhớ. Lúc 23:48 ngày 29/11, `systemd-oomd` đã ngắt `emily-rag` rồi `emily-tts`, vì áp lực bộ nhớ
  của phiên người dùng lên 90% (ngưỡng 50%). Hai dịch vụ tự chạy lại sau khoảng 1 phút. Nguyên nhân: một script phân
  tích nặng chạy cùng lúc với trình duyệt và ứng dụng desktop. Đã thêm `ManagedOOMPreference=avoid` cho 5 dịch vụ Emily
  và `astrobot-tunnel` (drop-in `oom.conf`, chỉ trên máy), để `oomd` ngắt ứng dụng khác trước. Kiểm tra cgroup có
  `user.oomd_avoid=1`; `emily-status.sh` toàn OK.
- Commit trên máy, chưa push.

## Kết quả thử khởi động lại máy

**29/11/2026, khởi động lúc 23:13:23.** Linger bật (`loginctl show-user` → `Linger=yes`), nên trình quản lý
dịch vụ của người dùng chạy từ 23:13:32, trước khi đăng nhập màn hình lúc 23:14:20:

| Dịch vụ | Chạy lúc |
|---|---|
| `astrobot-tunnel`, `emily-tts` | 23:13:33 |
| `emily-rag`, `emily-web` | 23:13:43 |
| `emily-ai`, `emily-gateway` | 23:14:09 |

Sau đó `emily-status.sh` toàn OK và robot kết nối lại. Lần này vẫn đăng nhập sau đó nên chưa phải thử trọn
vẹn kiểu **không đăng nhập**. Cách thử trọn vẹn: khởi động lại PC, không đăng nhập, đợi 3 phút, từ điện thoại
mở `https://app.ragbhxh.bond` và đăng nhập trang quản trị để xem robot có đang kết nối không.

