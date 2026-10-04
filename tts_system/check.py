import os
import torch
import torchaudio
from tqdm import tqdm
from underthesea import sent_tokenize
import re
import unicodedata
from huggingface_hub import snapshot_download
from TTS.tts.configs.xtts_config import XttsConfig
from TTS.tts.models.xtts import Xtts

# 1. Tải trọng số model từ Hugging Face (nếu chưa có)
print("Đang kiểm tra và tải model...")
snapshot_download(repo_id="anhnh2002/vnTTS", repo_type="model", local_dir="model/")

# 2. Khởi tạo cấu hình và load model
device = "cuda:0" if torch.cuda.is_available() else "cpu"
print(f"Đang load model lên {device}...")

xtts_checkpoint = "model/model.pth"
xtts_config = "model/config.json"
xtts_vocab = "model/vocab_xtts.json"

config = XttsConfig()
config.load_json(xtts_config)
XTTS_MODEL = Xtts.init_from_config(config)
XTTS_MODEL.load_checkpoint(config,
                            checkpoint_path=xtts_checkpoint,
                            vocab_path=xtts_vocab,
                            use_deepspeed=False)
XTTS_MODEL.to(device)

# 3. Hàm tiền xử lý và cắt câu (Chunking)
def normalize_vi_text(text: str):
    # chuẩn Unicode (rất quan trọng cho tiếng Việt)
    text = unicodedata.normalize("NFC", text)

    # bỏ khoảng trắng thừa
    text = re.sub(r"\s+", " ", text)

    # sửa khoảng trắng trước dấu câu
    text = re.sub(r"\s+([,.!?])", r"\1", text)

    # đảm bảo có space sau dấu câu
    text = re.sub(r"([,.!?])([^\s])", r"\1 \2", text)

    return text.strip()


def preprocess_text(text, language="vi"):
    if language == "vi":
        text = normalize_vi_text(text)

    # tách câu
    if language in ["ja", "zh-cn"]:
        sentences = text.split("。")
    else:
        sentences = sent_tokenize(text)

    chunks = []
    chunk_i = ""
    len_chunk_i = 0

    for sentence in sentences:
        chunk_i += " " + sentence
        len_chunk_i += len(sentence.split())

        if len_chunk_i > 30:
            chunks.append(chunk_i.strip())
            chunk_i = ""
            len_chunk_i = 0

    if chunk_i.strip():
        chunks.append(chunk_i.strip())

    return chunks

# 4. Trích xuất vector đặc trưng của giọng mẫu
speaker_audio_file = "model/voice_main.wav"
if not os.path.exists(speaker_audio_file):
    raise FileNotFoundError(f"Vui lòng đặt file âm thanh mẫu vào đường dẫn: {speaker_audio_file}")

print("Đang trích xuất đặc trưng giọng nói mẫu...")
gpt_cond_latent, speaker_embedding = XTTS_MODEL.get_conditioning_latents(
    audio_path=speaker_audio_file,
    gpt_cond_len=XTTS_MODEL.config.gpt_cond_len,
    max_ref_length=XTTS_MODEL.config.max_ref_len,
    sound_norm_refs=XTTS_MODEL.config.sound_norm_refs,
)

# 5. Hàm chạy suy luận (Inference)
def tts(model: Xtts, text: str, language: str, gpt_cond_latent: torch.Tensor, speaker_embedding: torch.Tensor):
    chunks = preprocess_text(text, language)
    wav_chunks = []
    
    print(f"Bắt đầu tổng hợp giọng nói cho {len(chunks)} chunks...")
    for text_chunk in tqdm(chunks):
        if text_chunk.strip() == "":
            continue
        wav_chunk = model.inference(
            text=text_chunk,
            language=language,
            gpt_cond_latent=gpt_cond_latent,
            speaker_embedding=speaker_embedding,
length_penalty=1.0,
            repetition_penalty=10.0,
            top_k=10,
            top_p=0.5,
        )
        wav_chunks.append(torch.tensor(wav_chunk["wav"]))

    # Ghép các đoạn audio nhỏ lại thành 1 file duy nhất
    out_wav = torch.cat(wav_chunks, dim=0).unsqueeze(0).cpu()
    return out_wav

# ==========================================
# THỰC THI CHƯƠNG TRÌNH
# ==========================================
input_text = "Xin chào, tôi đã tham gia bảo hiểm xã hội được 8 năm, trong đó có 3 năm đóng BHXH bắt buộc và 5 năm đóng BHXH tự nguyện. Nếu tôi tiếp tục đóng BHXH tự nguyện thì sau này khi đủ tuổi nghỉ hưu tôi có được hưởng lương hưu không? Thời gian đóng BHXH bắt buộc và tự nguyện có được cộng dồn với nhau không?"

audio_tensor = tts(
    model=XTTS_MODEL,
    text=input_text,
    language="vi",
    gpt_cond_latent=gpt_cond_latent,
    speaker_embedding=speaker_embedding,
)

# Lưu kết quả ra file WAV thay vì dùng IPython Display
output_filename = "ket_qua_tts.wav"
torchaudio.save(output_filename, audio_tensor, sample_rate=24000)
print(f"Hoàn thành! File âm thanh đã được lưu tại: {output_filename}")
