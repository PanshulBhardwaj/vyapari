import httpx
from app.config import get_settings

s = get_settings()
model = s.llm_model or "gemini-2.5-flash-lite"
key = s.gemini_api_key or ""
print("provider:", s.llm_provider, "| model:", model, "| key starts:", key[:6] or "NONE")

r = httpx.post(
    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
    headers={"x-goog-api-key": key},
    json={"contents": [{"parts": [{"text": "Say hi"}]}]},
    timeout=30,
)
print(r.status_code)
print(r.text[:600])