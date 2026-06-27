"""The single LLM gateway for the whole backend.

This is the ONLY module that imports the Gemini SDK or talks to the HuggingFace
Inference API. Every other service (extractor, noise_filter, synthesizer,
researcher, chat, vector) goes through ``get_llm_provider()`` and the uniform
``complete`` / ``embed`` / ``health_check`` interface.

Switch backends with a single env var::

    LLM_PROVIDER=huggingface   # local / testing (default)
    LLM_PROVIDER=gemini        # deployment

Fallback: when the active provider is ``huggingface`` and a *generation* call
fails transiently (timeout / 503 model-loading / 429 rate-limit) and a
``GEMINI_API_KEY`` is configured, the gateway transparently retries that call on
Gemini and logs ``fell_back_to=gemini``. Embeddings never cross-provider fall
back (the vector dimensions differ and would corrupt the FAISS index).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Any, Optional

import httpx

logger = logging.getLogger("llm_provider")

# The classic api-inference.huggingface.co host was retired; HF moved to the
# unified "Inference Providers" router. Override with HF_API_BASE if needed.
HF_ROUTER_DEFAULT = "https://router.huggingface.co"

# How many concurrent LLM calls we allow (free tiers have low RPM).
_MAX_CONCURRENCY = int(os.getenv("LLM_MAX_CONCURRENCY", "2"))
_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "4"))


# ---------------------------------------------------------------------------
# JSON helpers (shared by callers that expect structured output)
# ---------------------------------------------------------------------------


def extract_json(text: str) -> str:
    """Best-effort: strip markdown fences and isolate the JSON value."""
    if not text:
        return text
    cleaned = text.strip()
    # Remove ```json ... ``` or ``` ... ``` fences.
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    # If there is leading/trailing prose, grab the outermost {...} or [...].
    if not (cleaned.startswith("{") or cleaned.startswith("[")):
        obj = re.search(r"(\{.*\}|\[.*\])", cleaned, re.DOTALL)
        if obj:
            cleaned = obj.group(1).strip()
    return cleaned


def parse_json(text: str) -> Any:
    """Parse a JSON string that may be wrapped in prose/markdown."""
    return json.loads(extract_json(text))


def salvage_json(text: str) -> Optional[str]:
    """Best-effort recovery of a *truncated* JSON object/array.

    Trims to the last complete element, then closes any still-open brackets in
    correct nesting order. Returns a valid JSON string, or None if unsalvageable.
    Missing trailing fields are simply dropped (downstream Pydantic models default
    their lists to empty), so a truncated extraction still yields usable data.
    """
    s = extract_json(text)
    if not s:
        return None
    cut = max(s.rfind("}"), s.rfind("]"))
    if cut == -1:
        return None
    s = s[: cut + 1]
    stack: list[str] = []
    in_str = esc = False
    for ch in s:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in "}]" and stack:
            stack.pop()
    candidate = s + "".join(reversed(stack))
    try:
        json.loads(candidate)
        return candidate
    except json.JSONDecodeError:
        return None


class LLMError(Exception):
    pass


class LLMParseError(LLMError):
    """Raised when the model could not produce valid JSON after a repair retry."""


class LLMConfigError(LLMError):
    """Raised on startup when the provider configuration is invalid."""


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------


class LLMProvider:
    def __init__(self) -> None:
        self.provider = os.getenv("LLM_PROVIDER", "huggingface").strip().lower()
        self._sem = asyncio.Semaphore(_MAX_CONCURRENCY)

        # HuggingFace config
        self.hf_api_key = os.getenv("HF_API_KEY", "").strip()
        self.hf_llm_model = os.getenv("HF_LLM_MODEL", "meta-llama/Llama-3.1-8B-Instruct").strip()
        self.hf_embed_model = os.getenv(
            "HF_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
        ).strip()
        self.hf_base = os.getenv("HF_API_BASE", HF_ROUTER_DEFAULT).rstrip("/")
        self.max_tokens = int(os.getenv("LLM_MAX_TOKENS", "2048"))

        # Gemini config
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
        self.gemini_llm_model = os.getenv("GEMINI_LLM_MODEL", "gemini-2.0-flash").strip()
        self.gemini_embed_model = os.getenv(
            "GEMINI_EMBED_MODEL", "models/text-embedding-004"
        ).strip()

        self._genai = None  # lazily configured google.generativeai module
        self._http: Optional[httpx.AsyncClient] = None

        self._validate()

    # -- configuration -----------------------------------------------------

    def _validate(self) -> None:
        if self.provider not in ("huggingface", "gemini"):
            raise LLMConfigError(
                f"LLM_PROVIDER must be 'huggingface' or 'gemini' (got {self.provider!r}). "
                "Set it in your .env file."
            )
        if self.provider == "huggingface" and not self.hf_api_key:
            raise LLMConfigError(
                "LLM_PROVIDER=huggingface but HF_API_KEY is not set. Add a free HF token "
                "to .env, or set LLM_PROVIDER=gemini."
            )
        if self.provider == "gemini" and not self.gemini_api_key:
            raise LLMConfigError(
                "LLM_PROVIDER=gemini but GEMINI_API_KEY is not set. Add it to .env."
            )

    @property
    def active_model(self) -> str:
        return self.hf_llm_model if self.provider == "huggingface" else self.gemini_llm_model

    @property
    def active_embed_model(self) -> str:
        return self.hf_embed_model if self.provider == "huggingface" else self.gemini_embed_model

    def _genai_module(self):
        if self._genai is None:
            import google.generativeai as genai  # imported here only

            genai.configure(api_key=self.gemini_api_key)
            self._genai = genai
        return self._genai

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=httpx.Timeout(120.0))
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    # -- public API --------------------------------------------------------

    async def complete(
        self, prompt: str, system: Optional[str] = None, json_mode: bool = False
    ) -> str:
        """Single text completion. Returns the model output as a string.

        In ``json_mode`` the gateway asks for pure JSON, cleans the result, and
        does one repair retry if the output does not parse.
        """
        async with self._sem:
            text = await self._complete_with_fallback(prompt, system, json_mode)

        if json_mode:
            text = await self._ensure_json(text, prompt, system)
        return text

    async def embed(self, text: str) -> list[float]:
        vecs = await self.embed_batch([text])
        return vecs[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        async with self._sem:
            if self.provider == "huggingface":
                return await self._hf_embed(texts)
            return await self._gemini_embed(texts)

    async def health_check(self) -> dict:
        start = time.perf_counter()
        status = "ok"
        detail = None
        try:
            out = await self.complete("Reply with the single word: ok", json_mode=False)
            if not out:
                status = "degraded"
                detail = "empty response"
        except Exception as exc:  # noqa: BLE001 - health check must not raise
            status = "error"
            detail = str(exc)[:300]
        latency_ms = round((time.perf_counter() - start) * 1000, 1)
        return {
            "provider": self.provider,
            "model": self.active_model,
            "embed_model": self.active_embed_model,
            "status": status,
            "latency_ms": latency_ms,
            "detail": detail,
        }

    # -- generation internals ---------------------------------------------

    async def _complete_with_fallback(
        self, prompt: str, system: Optional[str], json_mode: bool
    ) -> str:
        try:
            if self.provider == "huggingface":
                return await self._hf_complete(prompt, system, json_mode)
            return await self._gemini_complete(prompt, system, json_mode)
        except Exception as exc:  # noqa: BLE001
            # Fallback only applies to generation, only from HF, only if Gemini is configured.
            if self.provider == "huggingface" and self.gemini_api_key:
                logger.warning("HF complete failed (%s); fell_back_to=gemini", exc)
                return await self._gemini_complete(prompt, system, json_mode)
            raise

    async def _ensure_json(self, text: str, prompt: str, system: Optional[str]) -> str:
        cleaned = extract_json(text)
        try:
            json.loads(cleaned)
            return cleaned
        except json.JSONDecodeError:
            pass
        # Recover a truncated response without spending another API call.
        salvaged = salvage_json(text)
        if salvaged is not None:
            logger.info("json_mode output was truncated; salvaged partial JSON")
            return salvaged
        # Last resort: one repair retry.
        logger.info("json_mode output did not parse; attempting one repair retry")
        repair_prompt = (
            "The following text was supposed to be valid JSON but is not. "
            "Return ONLY the corrected, valid JSON value with no commentary or markdown.\n\n"
            f"{text}"
        )
        repaired = await self._complete_with_fallback(repair_prompt, None, True)
        cleaned = extract_json(repaired)
        try:
            json.loads(cleaned)
            return cleaned
        except json.JSONDecodeError:
            pass
        salvaged = salvage_json(repaired)
        if salvaged is not None:
            return salvaged
        raise LLMParseError("Model did not return valid JSON after repair and salvage")

    # -- HuggingFace -------------------------------------------------------

    async def _hf_complete(self, prompt: str, system: Optional[str], json_mode: bool) -> str:
        # New HF Inference Providers router — OpenAI-compatible chat completions.
        url = f"{self.hf_base}/v1/chat/completions"
        headers = {"Authorization": f"Bearer {self.hf_api_key}"}
        sys_text = system or "You are a helpful, precise assistant."
        if json_mode:
            sys_text += " Respond with ONLY valid JSON. No markdown, no commentary."
        payload = {
            "model": self.hf_llm_model,
            "messages": [
                {"role": "system", "content": sys_text},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": self.max_tokens,
            "temperature": 0.3,
        }
        data = await self._hf_post(url, headers, payload)
        try:
            return (data["choices"][0]["message"]["content"] or "").strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected HF chat response: {str(data)[:200]}") from exc

    async def _hf_embed(self, texts: list[str]) -> list[list[float]]:
        # Feature-extraction via the hf-inference provider on the router.
        url = f"{self.hf_base}/hf-inference/models/{self.hf_embed_model}/pipeline/feature-extraction"
        headers = {"Authorization": f"Bearer {self.hf_api_key}"}
        payload = {"inputs": texts}
        data = await self._hf_post(url, headers, payload)
        return [self._coerce_embedding(v) for v in self._normalize_embed_shape(data, len(texts))]

    @staticmethod
    def _normalize_embed_shape(data: Any, n: int) -> list[Any]:
        """HF feature-extraction returns either a single vector (n==1) or a list."""
        if isinstance(data, list) and data and isinstance(data[0], (int, float)) and n == 1:
            return [data]
        if isinstance(data, list):
            return data
        raise LLMError(f"Unexpected HF embedding response: {str(data)[:200]}")

    @staticmethod
    def _coerce_embedding(vec: Any) -> list[float]:
        """Accept a flat vector, or token embeddings (mean-pool to sentence vector)."""
        if vec and isinstance(vec[0], (int, float)):
            return [float(x) for x in vec]
        if vec and isinstance(vec[0], list):
            # token-level embeddings -> mean pool
            cols = len(vec[0])
            sums = [0.0] * cols
            for row in vec:
                for i, x in enumerate(row):
                    sums[i] += float(x)
            return [s / len(vec) for s in sums]
        raise LLMError("Could not coerce HF embedding into a vector")

    async def _hf_post(self, url: str, headers: dict, payload: dict) -> Any:
        client = self._client()
        delay = 1.0
        last_exc: Optional[Exception] = None
        for attempt in range(_MAX_RETRIES):
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code == 503:
                    # model loading; honor estimated_time if present
                    wait = delay
                    try:
                        wait = float(resp.json().get("estimated_time", delay))
                    except Exception:  # noqa: BLE001
                        pass
                    await asyncio.sleep(min(wait, 20.0))
                    delay *= 2
                    last_exc = LLMError("HF 503 model loading")
                    continue
                if resp.status_code == 429:
                    await asyncio.sleep(delay)
                    delay *= 2
                    last_exc = LLMError("HF 429 rate limited")
                    continue
                resp.raise_for_status()
                return resp.json()
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                await asyncio.sleep(delay)
                delay *= 2
        raise LLMError(f"HF request failed after {_MAX_RETRIES} attempts: {last_exc}")

    # -- Gemini ------------------------------------------------------------

    async def _gemini_complete(self, prompt: str, system: Optional[str], json_mode: bool) -> str:
        genai = self._genai_module()
        gen_config: dict[str, Any] = {"temperature": 0.3, "max_output_tokens": self.max_tokens}
        if json_mode:
            gen_config["response_mime_type"] = "application/json"
        model = genai.GenerativeModel(
            model_name=self.gemini_llm_model,
            system_instruction=system,
        )

        async def _call() -> str:
            resp = await model.generate_content_async(prompt, generation_config=gen_config)
            return (getattr(resp, "text", None) or "").strip()

        return await self._gemini_retry(_call)

    async def _gemini_embed(self, texts: list[str]) -> list[list[float]]:
        genai = self._genai_module()

        async def _call() -> list[list[float]]:
            # embed_content is synchronous in the SDK; run off the event loop.
            def _do() -> list[list[float]]:
                out: list[list[float]] = []
                for t in texts:
                    r = genai.embed_content(
                        model=self.gemini_embed_model,
                        content=t,
                        task_type="retrieval_document",
                    )
                    out.append([float(x) for x in r["embedding"]])
                return out

            return await asyncio.to_thread(_do)

        return await self._gemini_retry(_call)

    async def _gemini_retry(self, coro_factory):
        delay = 1.0
        last_exc: Optional[Exception] = None
        for _attempt in range(_MAX_RETRIES):
            try:
                return await coro_factory()
            except Exception as exc:  # noqa: BLE001
                msg = str(exc).lower()
                transient = any(
                    k in msg
                    for k in ("429", "rate", "quota", "exhausted", "503", "unavailable", "timeout")
                )
                last_exc = exc
                if not transient:
                    raise
                await asyncio.sleep(delay)
                delay *= 2
        raise LLMError(f"Gemini request failed after {_MAX_RETRIES} attempts: {last_exc}")


# ---------------------------------------------------------------------------
# Singleton accessor
# ---------------------------------------------------------------------------

_provider: Optional[LLMProvider] = None


def init_llm_provider() -> LLMProvider:
    """Instantiate the singleton (called once in main.py lifespan)."""
    global _provider
    _provider = LLMProvider()
    return _provider


def get_llm_provider() -> LLMProvider:
    global _provider
    if _provider is None:
        _provider = LLMProvider()
    return _provider
