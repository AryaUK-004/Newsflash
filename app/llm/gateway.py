import os
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

import time
from typing import List, Optional, Tuple
import httpx
from app.config import Settings

try:
    import litellm
    litellm.suppress_debug_info = True
except ImportError:
    litellm = None


class LLMBudgetExceeded(RuntimeError):
    pass


class LLMGateway:
    def __init__(self, max_calls: int | None = None):
        self.settings = Settings()
        self.max_calls = max_calls or self.settings.max_llm_calls_per_run
        self.calls_used = 0
        self.last_provider = "extractive"
        self.provider_errors: List[str] = []
        self._last_call_ts = 0.0
        self._discovered_groq_models: List[str] | None = None

    def _discover_groq_models(self, api_key: str) -> List[str]:
        if self._discovered_groq_models is not None:
            return self._discovered_groq_models
        defaults = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
        try:
            r = httpx.get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=8.0,
            )
            if r.status_code == 200:
                ids = [
                    m["id"]
                    for m in r.json().get("data", [])
                    if not any(x in m["id"].lower() for x in ("whisper", "orpheus", "guard"))
                ]
                ordered = [m for m in defaults if m in ids] + [m for m in ids if m not in defaults]
                self._discovered_groq_models = ordered or defaults
                return self._discovered_groq_models
        except Exception:
            pass
        self._discovered_groq_models = defaults
        return defaults

    def _direct_groq(self, model_id: str, api_key: str, system_prompt: str, user_prompt: str, max_tokens: int) -> str:
        payload = {
            "model": model_id,
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            "max_completion_tokens": max(450, max_tokens),
            "temperature": 0.2,
        }
        if "gpt-oss" in model_id:
            payload["reasoning_effort"] = "low"
        resp = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=25.0,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"].get("content") or ""
        if not content.strip():
            raise ValueError(f"Empty content from {model_id}")
        return content.strip()

    def _candidate_models(self) -> List[Tuple[str, str, Optional[str]]]:
        candidates: List[Tuple[str, str, Optional[str]]] = []
        if self.settings.groq_api_key.strip():
            k = self.settings.groq_api_key.strip()
            for gm in self._discover_groq_models(k)[:3]:
                candidates.append((f"groq:{gm}", gm, k))
        return candidates

    def complete(self, system_prompt: str, user_prompt: str, max_tokens: int = 350) -> Optional[str]:
        if self.calls_used >= self.max_calls:
            raise LLMBudgetExceeded(f"Reached NFR-02 cap ({self.max_calls} LLM calls)")
        candidates = self._candidate_models()
        if not candidates:
            return None
        elapsed = time.time() - self._last_call_ts
        if elapsed < self.settings.llm_rpm_delay_seconds:
            time.sleep(self.settings.llm_rpm_delay_seconds - elapsed)

        for provider_name, model, api_key in candidates:
            try:
                if provider_name.startswith("groq:") and api_key:
                    out = self._direct_groq(model, api_key, system_prompt, user_prompt, max_tokens)
                elif litellm is not None:
                    out = litellm.completion(
                        model=model,
                        messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                        max_tokens=max_tokens,
                        temperature=0.2,
                        api_key=api_key,
                        timeout=20,
                    ).choices[0].message.content.strip()
                else:
                    continue
                self.calls_used += 1
                self._last_call_ts = time.time()
                self.last_provider = provider_name
                return out
            except Exception as exc:
                self.provider_errors.append(f"{provider_name}: {str(exc)[:180]}")
                continue
        return None
