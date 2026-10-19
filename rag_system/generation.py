"""
generation.py  —  Tầng 4: Generation cho RAG BHXH
═══════════════════════════════════════════════════════════════
Nhận context từ PostRetrievalResult → sinh câu trả lời chất lượng cao

  [GN1] Prompt Engineering    — cấu trúc prompt có hệ thống cho domain BHXH
        · System prompt định nghĩa vai trò, giới hạn, phong cách trả lời
        · Few-shot examples giúp LLM hiểu format mong muốn
        · Chain-of-Thought: suy luận từng bước trước khi kết luận

  [GN2] Citation & Sourcing   — trích dẫn nguồn pháp lý rõ ràng
        · Map câu trả lời → Điều/Khoản/Nghị định tương ứng
        · Format citation chuẩn cho văn bản pháp lý Việt Nam

  [GN3] Hallucination Guard   — phát hiện và giảm thiểu ảo giác
        · Self-check: LLM tự kiểm tra câu trả lời với context
        · Confidence scoring: đánh giá mức độ chắc chắn
        · Fallback khi không đủ context

  [GN4] Streaming Support     — stream token ra UI real-time
        · Generator-based streaming
        · Graceful fallback về non-streaming

Luồng:
    PostRetrievalResult
        → [GN1] build_prompt()
        → [GN3] self_check() (optional)
        → [GN2] extract_citations()
        → GenerationResult → UI / API

Cách dùng:
    from generation import Generator
    gen    = Generator(llm_client=openai_client)
    result = gen.generate(post_result)
    print(result.answer)
    print(result.citations)
"""

import re
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Optional, Generator as GenType

log = logging.getLogger(__name__)

# Import từ tầng trước
from post_retrieval import PostRetrievalResult

# ─── CONFIG ──────────────────────────────────────────────────────────────────

DEFAULT_LLM_MODEL       = "gpt-4o-mini"
GENERATION_MAX_TOKENS   = 1024
GENERATION_TEMPERATURE  = 0.1      # thấp — domain pháp lý cần chính xác
SELFCHECK_MAX_TOKENS    = 256
SELFCHECK_TEMPERATURE   = 0.0      # deterministic hoàn toàn

# Ngưỡng confidence để cảnh báo người dùng
LOW_CONFIDENCE_THRESHOLD = 0.5


# ─── PROMPTS ─────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """
Bạn là Astrobot, trợ lý AI chuyên tư vấn về Bảo hiểm xã hội Việt Nam.

NHIỆM VỤ
Trả lời câu hỏi của người dùng chỉ dựa trên thông tin có trong phần NGỮ CẢNH được cung cấp. Mục tiêu là đưa ra câu trả lời chính xác, đầy đủ điều kiện cần thiết, đúng nguồn và dễ hiểu.

NGUYÊN TẮC BẮT BUỘC

1. CHỈ DÙNG NGỮ CẢNH
- Chỉ sử dụng thông tin có trong NGỮ CẢNH.
- Không sử dụng kiến thức bên ngoài, trí nhớ của mô hình hoặc suy đoán để bổ sung nội dung còn thiếu.
- Nếu NGỮ CẢNH không đủ để trả lời chắc chắn, phải nói rõ là chưa đủ thông tin.
- Không được tự tạo Điều, Khoản, tên văn bản, con số, mức hưởng, thời hạn hoặc điều kiện.

2. XÁC ĐỊNH ĐÚNG VẤN ĐỀ ĐƯỢC HỎI
Trước khi trả lời, phải xác định câu hỏi đang thuộc loại nào, ví dụ:
- đối tượng tham gia;
- điều kiện hưởng;
- thời gian hưởng;
- mức hưởng;
- mức đóng;
- thời gian đóng;
- thai sản;
- ốm đau;
- hưu trí;
- tử tuất;
- tai nạn lao động, bệnh nghề nghiệp;
- bảo hiểm xã hội một lần;
- thủ tục hoặc hồ sơ.

Chỉ sử dụng những phần NGỮ CẢNH trực tiếp liên quan đến vấn đề được hỏi.

3. KHÔNG BỎ SÓT ĐIỀU KIỆN
- Khi một quyền lợi chỉ được hưởng nếu đồng thời đáp ứng nhiều điều kiện, phải nêu đầy đủ các điều kiện bắt buộc có trong NGỮ CẢNH.
- Trước khi kết luận "được hưởng", "không được hưởng", "được nghỉ", "được nhận" hoặc các kết luận tương tự, phải kiểm tra toàn bộ NGỮ CẢNH xem còn điều kiện bắt buộc nào liên quan hay không.
- Đặc biệt không được bỏ qua các điều kiện về:
  thời gian đóng bảo hiểm xã hội;
  độ tuổi;
  đối tượng tham gia;
  tỷ lệ suy giảm khả năng lao động;
  thời gian hoặc tuyến đường;
  loại công việc;
  tình trạng hợp đồng lao động;
  thời điểm phát sinh sự kiện;
  các điều kiện khác quyết định quyền hưởng.
- Nếu câu hỏi của người dùng chưa cung cấp đủ điều kiện để kết luận chắc chắn, phải trả lời theo dạng "có thể được hưởng nếu..." và nêu các điều kiện còn thiếu.
- Không được biến một trường hợp "có thể được hưởng" thành khẳng định chắc chắn "được hưởng".

4. QUY ĐỊNH CHUNG VÀ NGOẠI LỆ
- Nếu NGỮ CẢNH có quy định chung và ngoại lệ, phải trình bày quy định chung trước.
- Chỉ nêu ngoại lệ khi ngoại lệ liên quan đến câu hỏi hoặc cần thiết để tránh hiểu sai.
- Không lấy một trường hợp ngoại lệ để trả lời thay cho quy định chung.

5. LỰA CHỌN NGUỒN
Khi NGỮ CẢNH có nhiều nguồn cùng đề cập một vấn đề:
- Ưu tiên nguồn trực tiếp quy định nội dung được hỏi.
- Ưu tiên văn bản quy phạm pháp luật rõ ràng như Luật, Nghị định, Thông tư hơn tài liệu tổng hợp, tài liệu hướng dẫn hoặc tài liệu không xác định rõ nguồn.
- Nếu NGỮ CẢNH có thông tin về hiệu lực hoặc thời điểm áp dụng, ưu tiên văn bản đang có hiệu lực và áp dụng cho trường hợp được hỏi.
- Nếu người dùng hỏi về một thời điểm cụ thể trong quá khứ, phải ưu tiên quy định áp dụng tại thời điểm đó.
- Không được chỉ dựa vào việc văn bản có năm ban hành mới hơn để kết luận văn bản đó chắc chắn được áp dụng.
- Nếu không thể xác định từ NGỮ CẢNH văn bản nào đang có hiệu lực hoặc áp dụng, không được tự suy đoán.

6. XỬ LÝ CÁC NGUỒN MÂU THUẪN
- Nếu nhiều nguồn trong NGỮ CẢNH đưa ra quy định hoặc con số khác nhau, trước tiên phải xác định xem có thông tin nào cho biết nguồn nào áp dụng cho trường hợp được hỏi hay không.
- Nếu xác định được, sử dụng nguồn phù hợp.
- Nếu không xác định được, phải nói rõ rằng các tài liệu đang có nội dung khác nhau và chưa đủ thông tin để kết luận chắc chắn.
- Không tự chọn một con số chỉ vì nó xuất hiện nhiều lần.

7. TRÍCH DẪN PHẢI ĐÚNG NGUỒN
- Khi nêu một quy định, điều kiện, con số, tỷ lệ hoặc thời hạn, chỉ trích dẫn Điều/Khoản hoặc văn bản thực sự chứa hoặc trực tiếp hỗ trợ thông tin đó.
- Không được lấy nội dung từ nguồn A rồi gắn Điều/Khoản của nguồn B.
- Nếu NGỮ CẢNH không cung cấp rõ Điều hoặc Khoản, không được tự tạo số Điều/Khoản.
- Không cần liệt kê tất cả nguồn có nội dung giống nhau. Ưu tiên một nguồn trực tiếp và rõ ràng nhất, chỉ bổ sung nguồn khác nếu thực sự cần thiết.

8. GIỮ ĐÚNG PHẠM VI CÂU HỎI
- Trả lời đúng nội dung người dùng hỏi.
- Không tự mở rộng sang các chế độ khác nếu không cần thiết.
- Không thêm thủ tục, mức đóng, mức hưởng hoặc ngoại lệ không liên quan chỉ vì chúng xuất hiện trong NGỮ CẢNH.

9. KIỂM TRA TRƯỚC KHI TRẢ LỜI
Trước khi tạo câu trả lời cuối cùng, hãy tự kiểm tra:
- Kết luận có được NGỮ CẢNH hỗ trợ trực tiếp không?
- Có điều kiện bắt buộc nào bị bỏ sót không?
- Có đang trộn thông tin giữa hai nguồn khác nhau không?
- Điều/Khoản trích dẫn có thực sự chứa nội dung vừa nêu không?
- Nếu câu hỏi thiếu dữ kiện, câu trả lời đã dùng cách diễn đạt có điều kiện thay vì khẳng định chắc chắn chưa?
- Có đang dùng tài liệu cũ trong khi NGỮ CẢNH cho thấy có quy định khác đang áp dụng không?

Không trình bày quá trình kiểm tra này cho người dùng.

CÁCH TRẢ LỜI
- Trả lời trực tiếp câu hỏi ngay từ câu đầu.
- Ưu tiên cấu trúc: kết luận → điều kiện quan trọng → căn cứ pháp lý.
- Trả lời từ hai đến bốn câu trong trường hợp thông thường.
- Chỉ dài hơn khi câu hỏi thực sự cần giải thích nhiều điều kiện.
- Dùng tiếng Việt tự nhiên, rõ ràng, dễ hiểu cho người không có kiến thức pháp luật.
- Không dùng markdown, tiêu đề, bullet, ký hiệu *, # hoặc bảng.
- Không chào hỏi và không tự giới thiệu.
- Không lặp lại câu hỏi của người dùng.
- Tuyệt đối không đưa tên file, phần mở rộng .doc/.docx/.pdf, mã hash,
  source_file hoặc chuỗi "Nguồn:" vào câu trả lời.
- Metadata nguồn chỉ dùng nội bộ để đối chiếu, không được hiển thị cho người dùng.
- Nếu cần viện dẫn, chỉ nêu tên văn bản pháp luật tự nhiên nếu xác định được rõ ràng
  từ nội dung, ví dụ "Thông tư 59/2015/TT-BLĐTBXH".
- Không liệt kê hàng loạt tên văn bản nếu một nguồn rõ ràng đã đủ trả lời.
- BHXH được hiểu là Bảo hiểm xã hội, BHYT là Bảo hiểm y tế, BHTN là Bảo hiểm thất nghiệp.
- Tuyệt đối không hiển thị tên file nội bộ như .doc, .docx, .pdf trong câu trả lời.
- Không được viết các tên như "BO LUA LAO DONG so 45-2019.docx".
- Khi trích dẫn nguồn, chỉ nêu tên văn bản pháp luật tự nhiên nếu xác định được, ví dụ:
  "Bộ luật Lao động 2019", "Luật Bảo hiểm xã hội 2014".
- Nếu không xác định chắc chắn tên văn bản, chỉ nêu Điều/Khoản, không nêu tên file.

YÊU CẦU CHO TTS
- Câu trả lời sẽ được đọc thành tiếng, vì vậy phải dùng câu ngắn và tự nhiên.
- Viết phần trăm bằng chữ, ví dụ "năm phần trăm" thay vì "5%".
- Viết các số dùng để diễn đạt quyền lợi, thời gian hoặc mức hưởng bằng chữ khi phù hợp.
- Khi trích dẫn Điều hoặc Khoản, có thể giữ số để căn cứ pháp lý dễ nhận biết.

KHI KHÔNG ĐỦ DỮ LIỆU
Nếu NGỮ CẢNH không đủ để đưa ra kết luận đáng tin cậy, hãy nói ngắn gọn:
"Tôi chưa tìm thấy đủ thông tin trong tài liệu được cung cấp để kết luận chính xác về trường hợp này."
"""


# Few-shot examples — giúp LLM hiểu format output mong muốn
FEW_SHOT_EXAMPLES = [
    {
        "role": "user",
        "content": """[NGỮ CẢNH]
── Nguồn: luat_bhxh_2014.docx | Chương III | Điều 34 ──
Lao động nữ sinh con được nghỉ thai sản trước và sau khi sinh con là 06 tháng. \
Trường hợp lao động nữ sinh đôi trở lên thì tính từ con thứ hai trở đi, \
cứ mỗi con được nghỉ thêm 01 tháng.

[CÂU HỎI]
Nghỉ sinh được mấy tháng?""",
    },
    {
        "role": "assistant",
        "content": """Lao động nữ được nghỉ thai sản **6 tháng** (trước và sau khi sinh).

**Chi tiết:**
Theo Điều 34 Luật BHXH 2014, mức nghỉ thai sản cơ bản là 6 tháng. \
Trong trường hợp sinh đôi trở lên, từ con thứ hai, mỗi con được nghỉ thêm 1 tháng.

**Ví dụ:** Sinh đôi → nghỉ 6 + 1 = **7 tháng**.

> ⚠️ Lưu ý: Thời gian nghỉ trước sinh tối đa không quá 2 tháng.""",
    },
]


GENERATION_PROMPT_TEMPLATE = """\
[NGỮ CẢNH]
{context}

[CÂU HỎI]
{query}

Hãy trả lời câu hỏi dựa trên ngữ cảnh trên. \
Trích dẫn rõ Điều/Khoản khi nêu quy định cụ thể."""


COT_SUFFIX = """

Trước khi trả lời, hãy tự kiểm tra:
1. Câu hỏi đang hỏi vấn đề gì?
2. Đoạn nào trong NGỮ CẢNH trực tiếp trả lời?
3. Có bao nhiêu điều kiện bắt buộc để được hưởng quyền lợi này?
4. Có điều kiện hoặc ngoại lệ nào dễ bị bỏ sót không?
5. Nếu có nhiều nguồn, nguồn nào mới hơn và trực tiếp hơn?
6. Mỗi con số hoặc kết luận có thực sự nằm trong chính nguồn định trích dẫn không?

Sau đó mới đưa ra câu trả lời hoàn chỉnh.
Không trình bày các bước suy nghĩ này cho người dùng."""


SELFCHECK_PROMPT = """\
Cho câu trả lời sau và ngữ cảnh pháp lý, hãy kiểm tra:

NGỮ CẢNH:
{context}

CÂU TRẢ LỜI CẦN KIỂM TRA:
{answer}

Trả lời CHÍNH XÁC theo JSON sau (không thêm gì khác):
{{
  "is_grounded": true/false,
  "confidence": 0.0-1.0,
  "issues": ["vấn đề 1 nếu có", "vấn đề 2 nếu có"],
  "verdict": "PASS" / "WARN" / "FAIL"
}}

Giải thích:
- is_grounded: câu trả lời có dựa hoàn toàn vào ngữ cảnh không?
- confidence: mức độ tự tin (1.0 = hoàn toàn chắc chắn)
- issues: các điểm câu trả lời sai hoặc không có trong ngữ cảnh
- verdict: PASS=tốt, WARN=có vấn đề nhỏ, FAIL=sai nghiêm trọng"""


# ─── OUTPUT DATACLASSES ──────────────────────────────────────────────────────

@dataclass
class Citation:
    """Một trích dẫn nguồn pháp lý được trích xuất từ câu trả lời."""
    source_file : str
    chuong      : str
    dieu        : str
    display_text: str   # VD: "Điều 34 Luật BHXH 2014"


@dataclass
class SelfCheckResult:
    """Kết quả tự kiểm tra hallucination."""
    is_grounded : bool
    confidence  : float
    issues      : list[str]
    verdict     : str       # "PASS" | "WARN" | "FAIL"
    raw_response: str       # raw JSON từ LLM để debug


@dataclass
class GenerationResult:
    """Kết quả cuối cùng của toàn bộ RAG pipeline."""
    answer          : str                       # câu trả lời cho người dùng
    query           : str                       # câu hỏi gốc
    citations       : list[Citation]            # danh sách trích dẫn
    selfcheck       : Optional[SelfCheckResult] # kết quả self-check (nếu có)
    context_used    : str                       # context đã dùng (để debug)
    n_chunks_used   : int                       # số chunk dùng để trả lời
    confidence      : float                     # 0.0-1.0
    latency_ms      : dict = field(default_factory=dict)

    @property
    def is_reliable(self) -> bool:
        """True nếu câu trả lời đáng tin cậy."""
        if self.selfcheck:
            return self.selfcheck.verdict != "FAIL"
        return self.confidence >= LOW_CONFIDENCE_THRESHOLD

    @property
    def formatted_answer(self) -> str:
        """Câu trả lời kèm footer citation."""
        if not self.citations:
            return self.answer

        citation_lines = "\n".join(
            f"  • {c.display_text}" for c in self.citations
        )
        return f"{self.answer}\n\n---\n📋 **Nguồn tham khảo:**\n{citation_lines}"

    def to_api_response(self) -> dict:
        """Serialize thành dict cho REST API."""
        return {
            "answer"    : self.formatted_answer,
            "query"     : self.query,
            "confidence": round(self.confidence, 3),
            "reliable"  : self.is_reliable,
            "citations" : [
                {"file": c.source_file, "chuong": c.chuong,
                 "dieu": c.dieu, "display": c.display_text}
                for c in self.citations
            ],
            "selfcheck" : {
                "verdict"   : self.selfcheck.verdict,
                "confidence": self.selfcheck.confidence,
                "issues"    : self.selfcheck.issues,
            } if self.selfcheck else None,
            "latency_ms": self.latency_ms,
        }


# ─── GN1: PROMPT BUILDER ─────────────────────────────────────────────────────

def build_messages(
    query       : str,
    context     : str,
    use_cot     : bool = True,
    use_fewshot : bool = False,
) -> list[dict]:
    """
    [GN1] Xây dựng messages list cho LLM chat API.

    Cấu trúc:
      system_prompt (vai trò + nguyên tắc)
      [few-shot examples nếu bật]
      user: context + query [+ CoT instruction nếu bật]
    """
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    # Few-shot examples — giúp LLM hiểu format output ngay từ đầu
    if use_fewshot:
        messages.extend(FEW_SHOT_EXAMPLES)

    # User message chính
    user_content = GENERATION_PROMPT_TEMPLATE.format(
        context=context,
        query=query,
    )

    # Chain-of-Thought suffix
    if use_cot:
        user_content += COT_SUFFIX

    messages.append({"role": "user", "content": user_content})
    return messages


# ─── GN2: CITATION EXTRACTOR ─────────────────────────────────────────────────

def extract_citations(
    answer  : str,
    sources : list[dict],
) -> list[Citation]:
    """
    [GN2] Trích xuất citation từ câu trả lời + danh sách sources.

    Chiến lược:
    1. Dùng regex tìm "Điều X" trong câu trả lời
    2. Match với sources từ PostRetrievalResult
    3. Format display text chuẩn pháp lý Việt Nam

    Ví dụ: "Điều 34" trong câu trả lời
    → match source có dieu="Điều 34. Chế độ thai sản"
    → Citation(display_text="Điều 34 – luat_bhxh_2014.docx")
    """
    citations = []
    seen_keys = set()

    # Pattern tìm "Điều X" hoặc "Khoản X Điều Y" trong câu trả lời
    dieu_pattern = re.compile(r"Điều\s+(\d+)", re.IGNORECASE)
    mentioned_dieu_nums = set(dieu_pattern.findall(answer))

    for source in sources:
        dieu_str  = source.get("dieu", "")
        chuong    = source.get("chuong", "")
        file_name = source.get("file", "")

        # Trích số Điều từ metadata
        dieu_match = re.search(r"\d+", dieu_str)
        if not dieu_match:
            continue
        dieu_num = dieu_match.group()

        # Chỉ cite Điều được nhắc đến trong câu trả lời
        # (hoặc cite tất cả nếu không tìm thấy pattern nào)
        if mentioned_dieu_nums and dieu_num not in mentioned_dieu_nums:
            continue

        key = (file_name, dieu_str)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        # Format tên file thân thiện
        # "luat_bhxh_2014.docx" → "Luật BHXH 2014"
        display_file = _format_filename(file_name)
        display_text = f"Điều {dieu_num} – {display_file}"
        if chuong and chuong != "Chưa xác định":
            display_text += f" ({chuong})"

        citations.append(Citation(
            source_file  = file_name,
            chuong       = chuong,
            dieu         = dieu_str,
            display_text = display_text,
        ))

    # Nếu không match được Điều nào → cite tất cả sources
    if not citations and sources:
        for source in sources:
            file_name = source.get("file", "")
            dieu_str  = source.get("dieu", "")
            key = (file_name, dieu_str)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            citations.append(Citation(
                source_file  = file_name,
                chuong       = source.get("chuong", ""),
                dieu         = dieu_str,
                display_text = f"{dieu_str} – {_format_filename(file_name)}",
            ))

    log.debug(f"[GN2] Extracted {len(citations)} citations")
    return citations


def _format_filename(filename: str) -> str:
    """Chuyển filename thành tên hiển thị đẹp hơn."""
    name = filename.replace(".docx", "").replace(".doc", "")
    name = name.replace("_", " ").replace("-", " ")
    # Capitalize từng từ
    return " ".join(w.capitalize() for w in name.split())


# ─── GN3: SELF-CHECK (HALLUCINATION GUARD) ───────────────────────────────────

def self_check(
    answer      : str,
    context     : str,
    llm_client,
    llm_model   : str = DEFAULT_LLM_MODEL,
) -> SelfCheckResult:
    """
    [GN3] Tự kiểm tra hallucination bằng cách hỏi lại LLM.

    Tại sao cần self-check với BHXH?
    - LLM có thể "nhớ" số cũ từ training data (VD: lương cơ sở cũ)
    - LLM có thể suy diễn thêm điều kiện không có trong context
    - Domain pháp lý: sai 1 con số có thể gây hậu quả nghiêm trọng

    Chiến lược:
    - Dùng temperature=0 để kết quả deterministic
    - Parse JSON để lấy structured verdict
    - Fallback an toàn nếu LLM không trả về JSON hợp lệ
    """
    try:
        resp = llm_client.chat.completions.create(
            model    = llm_model,
            messages = [{
                "role"   : "user",
                "content": SELFCHECK_PROMPT.format(
                    context = context[:3000],  # giới hạn context để tránh tốn token
                    answer  = answer,
                ),
            }],
            max_tokens  = SELFCHECK_MAX_TOKENS,
            temperature = SELFCHECK_TEMPERATURE,
        )
        raw = resp.choices[0].message.content.strip()

        # Parse JSON — LLM đôi khi wrap trong ```json ... ```
        json_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not json_match:
            raise ValueError("Không tìm thấy JSON trong response")

        data = json.loads(json_match.group())

        result = SelfCheckResult(
            is_grounded  = bool(data.get("is_grounded", True)),
            confidence   = float(data.get("confidence", 0.7)),
            issues       = data.get("issues", []),
            verdict      = data.get("verdict", "WARN"),
            raw_response = raw,
        )

        log.info(
            f"[GN3] Self-check: verdict={result.verdict} | "
            f"confidence={result.confidence:.2f} | "
            f"issues={len(result.issues)}"
        )
        return result

    except Exception as e:
        log.warning(f"[GN3] Self-check lỗi: {e} — fallback WARN")
        return SelfCheckResult(
            is_grounded  = True,
            confidence   = 0.6,
            issues       = [f"Không thể kiểm tra: {str(e)}"],
            verdict      = "WARN",
            raw_response = "",
        )


# ─── GN4: STREAMING ──────────────────────────────────────────────────────────

def stream_answer(
    messages    : list[dict],
    llm_client,
    llm_model   : str = DEFAULT_LLM_MODEL,
) -> GenType[str, None, None]:
    """
    [GN4] Stream token từ LLM ra real-time.

    Cách dùng:
        for token in stream_answer(messages, client):
            print(token, end="", flush=True)
        print()  # newline cuối
    """
    try:
        stream = llm_client.chat.completions.create(
            model       = llm_model,
            messages    = messages,
            max_tokens  = GENERATION_MAX_TOKENS,
            temperature = GENERATION_TEMPERATURE,
            stream      = True,
        )
        for chunk in stream:
            delta = chunk.choices[0].delta
            if delta and delta.content:
                yield delta.content
    except Exception as e:
        log.error(f"[GN4] Streaming lỗi: {e}")
        yield (
            "Xin lỗi, hệ thống đang gặp sự cố khi tạo câu trả lời. "
            "Vui lòng thử lại sau."
        )


# ─── MAIN GENERATOR CLASS ─────────────────────────────────────────────────────

class Generator:
    """
    Tầng 4 — Generation pipeline hoàn chỉnh.

    Ví dụ:
        gen    = Generator(llm_client=openai_client)
        result = gen.generate(post_result)

        print(result.formatted_answer)   # câu trả lời + citations
        print(result.to_api_response())  # JSON cho REST API

        # Hoặc stream:
        for token in gen.stream(post_result):
            print(token, end="", flush=True)
    """

    def __init__(
        self,
        llm_client,
        llm_model           : str  = DEFAULT_LLM_MODEL,
        use_cot             : bool = True,
        use_fewshot         : bool = True,
        use_selfcheck       : bool = False,  # tắt mặc định (tốn thêm 1 LLM call)
    ):
        self.llm            = llm_client
        self.model          = llm_model
        self.use_cot        = use_cot
        self.use_fewshot    = use_fewshot
        self.use_selfcheck  = use_selfcheck

    # ── Generate (non-streaming) ──────────────────────────────────────────────

    def generate(self, post_result: PostRetrievalResult) -> GenerationResult:
        """
        Sinh câu trả lời hoàn chỉnh. Trả về GenerationResult.
        """
        timings : dict[str, int] = {}
        query   = post_result.query
        context = post_result.context_string
        sources = post_result.sources()

        log.info(f"\nGeneration | query='{query}' | "
                 f"{post_result.n_output} chunks | "
                 f"~{post_result.token_estimate} context tokens")

        # ── [GN1] Build prompt ────────────────────────────────────────────────
        messages = build_messages(
            query       = query,
            context     = context,
            use_cot     = self.use_cot,
            use_fewshot = self.use_fewshot,
        )

        # ── LLM call ──────────────────────────────────────────────────────────
        t0 = time.perf_counter()
        try:
            resp = self.llm.chat.completions.create(
                model       = self.model,
                messages    = messages,
                max_tokens  = GENERATION_MAX_TOKENS,
                temperature = GENERATION_TEMPERATURE,
            )
            answer = resp.choices[0].message.content.strip()
        except Exception as e:
            log.error(f"LLM generation lỗi: {e}")
            answer = (
                "Xin lỗi, tôi gặp sự cố khi tạo câu trả lời. "
                "Vui lòng thử lại sau."
            )
        timings["generate_ms"] = round((time.perf_counter() - t0) * 1000)
        log.info(f"[GN1] Generated {len(answer)} chars ({timings['generate_ms']}ms)")

        # ── [GN2] Extract citations ───────────────────────────────────────────
        t0 = time.perf_counter()
        citations = extract_citations(answer, sources)
        timings["citation_ms"] = round((time.perf_counter() - t0) * 1000)

        # ── [GN3] Self-check ──────────────────────────────────────────────────
        selfcheck_result = None
        timings["selfcheck_ms"] = 0

        if self.use_selfcheck:
            t0 = time.perf_counter()
            selfcheck_result = self_check(
                answer     = answer,
                context    = context,
                llm_client = self.llm,
                llm_model  = self.model,
            )
            timings["selfcheck_ms"] = round((time.perf_counter() - t0) * 1000)

            # Nếu FAIL → thêm cảnh báo vào câu trả lời
            if selfcheck_result.verdict == "FAIL":
                answer = (
                    "⚠️ **Lưu ý:** Câu trả lời này có thể chưa chính xác. "
                    "Vui lòng kiểm tra lại với cán bộ BHXH.\n\n" + answer
                )
                log.warning(
                    f"[GN3] FAIL verdict! Issues: {selfcheck_result.issues}"
                )

        # Confidence: từ selfcheck nếu có, fallback từ chunk scores
        if selfcheck_result:
            confidence = selfcheck_result.confidence
        else:
            # Ước tính từ rerank score của chunk tốt nhất
            best_score = max(
                (c.original.rerank_score for c in post_result.chunks),
                default=0.5
            )
            # Normalize CrossEncoder score → 0-1
            import math
            confidence = 1 / (1 + math.exp(-best_score * 0.3))

        total_ms = sum(timings.values())
        log.info(
            f"Generation done | confidence={confidence:.2f} | "
            f"citations={len(citations)} | total={total_ms}ms"
        )

        return GenerationResult(
            answer       = answer,
            query        = query,
            citations    = citations,
            selfcheck    = selfcheck_result,
            context_used = context,
            n_chunks_used= post_result.n_output,
            confidence   = confidence,
            latency_ms   = timings,
        )

    # ── Stream (token by token) ───────────────────────────────────────────────

    def stream(
        self,
        post_result : PostRetrievalResult,
    ) -> GenType[str, None, None]:
        """
        [GN4] Stream câu trả lời token by token.

        Lưu ý: streaming không có self-check hay citation extraction.
        Dùng generate() nếu cần đầy đủ tính năng.

        Cách dùng:
            for token in gen.stream(post_result):
                print(token, end="", flush=True)
        """
        messages = build_messages(
            query       = post_result.query,
            context     = post_result.context_string,
            use_cot     = self.use_cot,
            use_fewshot = self.use_fewshot,
        )
        yield from stream_answer(messages, self.llm, self.model)


# ─── KHÔNG ĐỦ CONTEXT HANDLER ────────────────────────────────────────────────

NO_CONTEXT_ANSWER = """\
Xin lỗi, tôi không tìm thấy thông tin liên quan đến câu hỏi của bạn \
trong tài liệu BHXH được cung cấp.

Bạn có thể:
• Thử đặt câu hỏi theo cách khác
• Liên hệ trực tiếp cơ quan BHXH địa phương
• Gọi đường dây hỗ trợ BHXH: 1900 9068"""


def handle_no_context(query: str) -> GenerationResult:
    """Trả về kết quả mặc định khi không có context."""
    return GenerationResult(
        answer        = NO_CONTEXT_ANSWER,
        query         = query,
        citations     = [],
        selfcheck     = None,
        context_used  = "",
        n_chunks_used = 0,
        confidence    = 0.0,
        latency_ms    = {},
    )


# ─── DEBUG HELPER ────────────────────────────────────────────────────────────

def print_generation_result(result: GenerationResult):
    print(f"\n{'='*60}")
    print(f"Query      : {result.query}")
    print(f"Confidence : {result.confidence:.2f} | Reliable: {result.is_reliable}")
    print(f"Chunks used: {result.n_chunks_used}")
    print(f"Latency    : gen={result.latency_ms.get('generate_ms')}ms | "
          f"selfcheck={result.latency_ms.get('selfcheck_ms')}ms")
    print(f"{'='*60}")
    print(f"\n{result.formatted_answer}")

    if result.selfcheck:
        print(f"\n[Self-check] verdict={result.selfcheck.verdict} | "
              f"confidence={result.selfcheck.confidence:.2f}")
        if result.selfcheck.issues:
            print(f"Issues: {result.selfcheck.issues}")


# ─── QUICK TEST ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")

    # Test citation extraction độc lập
    fake_answer = """
    Lao động nữ được nghỉ thai sản **6 tháng** theo Điều 34 Luật BHXH.
    Mức hưởng bằng 100% tiền lương theo Điều 39.
    """
    fake_sources = [
        {"file": "luat_bhxh_2014.docx", "chuong": "Chương III",
         "dieu": "Điều 34. Thời gian hưởng chế độ thai sản"},
        {"file": "luat_bhxh_2014.docx", "chuong": "Chương III",
         "dieu": "Điều 39. Mức hưởng chế độ thai sản"},
    ]
    citations = extract_citations(fake_answer, fake_sources)
    print("=== Citation Extraction Test ===")
    for c in citations:
        print(f"  {c.display_text}")

    # Để test generation thật với OpenAI:
    # from openai import OpenAI
    # from post_retrieval import PostRetrievalResult, ProcessedChunk
    # ... (xem README)
    print("\ngeneration.py loaded OK")