"""Client Gemini dùng chung cho RAG và trích dữ kiện."""
from google import genai
from google.genai import types


class GeminiClient:
    """
    Wrapper google-genai SDK để tương thích với interface
    PreRetrieval/PostRetriever (vốn thiết kế cho OpenAI-style API).
    """
    def __init__(self, api_key: str, model: str):
        self._client     = genai.Client(api_key=api_key)
        self.model_name  = model
        self.chat        = self
        self.completions = self

    def generate_structured(self, *, contents, system_instruction, schema):
        """Một request không stream qua đúng chuỗi client/khóa của phiên hiện tại."""
        config = types.GenerateContentConfig(
            system_instruction=system_instruction, response_mime_type="application/json",
            response_json_schema=schema, temperature=0, max_output_tokens=1600,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            # Gemini yêu cầu hạn phía server từ 10 giây. Robot chỉ đợi tối đa 6 giây.
            http_options=types.HttpOptions(timeout=6000, headers={"X-Server-Timeout": "10"},
                                           retry_options=types.HttpRetryOptions(attempts=1)),
        )
        return self._client.models.generate_content(model=self.model_name, contents=contents, config=config)

    def create(self, model=None, messages=None, max_tokens=1000,
               temperature=0.2, stream=False, **kwargs):
        """Giả lập OpenAI chat.completions.create() interface."""
        parts = []
        for msg in (messages or []):
            role    = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                parts.append(f"[System]\n{content}")
            elif role == "assistant":
                parts.append(f"[Assistant]\n{content}")
            else:
                parts.append(f"[User]\n{content}")
        prompt = "\n\n".join(parts)

        cfg = types.GenerateContentConfig(
            max_output_tokens = max_tokens,
            temperature       = temperature,
        )

        if stream:
            resp = self._client.models.generate_content_stream(
                model    = self.model_name,
                contents = prompt,
                config   = cfg,
            )
            return _GeminiStreamWrapper(resp)
        else:
            resp = self._client.models.generate_content(
                model    = self.model_name,
                contents = prompt,
                config   = cfg,
            )
            text = resp.text if hasattr(resp, "text") else ""
            return _GeminiResponseWrapper(text)


class _GeminiResponseWrapper:
    def __init__(self, text: str):
        self.choices = [type("C", (), {
            "message": type("M", (), {"content": text})()
        })()]


class _GeminiStreamWrapper:
    def __init__(self, stream):
        self._stream = stream

    def __iter__(self):
        for chunk in self._stream:
            text = chunk.text if hasattr(chunk, "text") else ""
            yield type("Chunk", (), {
                "choices": [type("C", (), {
                    "delta": type("D", (), {"content": text})()
                })()]
            })()
