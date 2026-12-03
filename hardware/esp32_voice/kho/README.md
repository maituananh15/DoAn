# Kho câu trả lời đã duyệt của Emily

`answers.json` chứa các câu trả lời soạn sẵn. Emily **chỉ** dùng mục có `"trang_thai": "da_duyet"` và **đọc nguyên văn**, không gọi Gemini. Khi bạn sửa file, server tự đọc lại, không cần khởi động lại.

## Khi nào Emily dùng kho
1. Câu hỏi giống hệt một câu trong `cau_hoi_mau` (không phân biệt hoa thường, dấu câu, có dấu hay không dấu), **hoặc**
2. Giống nghĩa ≥ 0,92 **và** các con số trong câu hỏi khớp đúng với câu mẫu (hỏi "năm 2030" thì không lấy câu của "năm 2026").
3. Câu hỏi về hoàn cảnh riêng có số liệu ("Tôi 56 tuổi, đóng 16 năm…") **không bao giờ** lấy từ kho mà luôn chuyển cho Gemini.

Model embedding hiện tại phân biệt nghĩa kém (đo ngày 14/11: câu khác ý "sảy thai" đạt 0,88; câu cùng ý "nghỉ đẻ mấy tháng" chỉ 0,58). Vì vậy hãy **thêm nhiều cách hỏi** vào `cau_hoi_mau`, đừng trông vào khớp nghĩa.

## Quy trình duyệt
```bash
cd hardware/esp32_voice
.venv/bin/python kho_cli.py log                       # câu Gemini đã trả lời, hỏi nhiều nhất trước
.venv/bin/python kho_cli.py draft "Câu hỏi cần đưa vào kho"   # tạo nháp từ câu trả lời mới nhất
# Mở answers.json: sửa tra_loi, thêm cau_hoi_mau, ghi can_cu (văn bản + Điều còn hiệu lực)
.venv/bin/python kho_cli.py approve <id> --by "Tên người duyệt"
.venv/bin/python kho_cli.py check                     # kiểm tra file hợp lệ
```

Năm mục có sẵn đều là **bản nháp**: phải đối chiếu nội dung và số Điều với văn bản gốc trước khi duyệt.

Nhật ký câu hỏi nằm ở `.runtime/nhat_ky_cau_hoi.jsonl` (không commit). File này có nội dung câu hỏi của người dùng; xoá khi không cần.
