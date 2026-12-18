"""Thin, dependency-light client for the DeepSeek API.

Why not the OpenAI SDK? The 2026 DeepSeek API added `thinking` and
`reasoning_effort` controls; raw HTTP keeps those visible and makes the
reasoning budget auditable. JSON mode uses `response_format={"type":
"json_object"}` and validates locally with Pydantic.

Docs: https://api-docs.deepseek.com/
- Current models: `deepseek-flash` (vision) and `deepseek-v4-pro` (no vision).
- Thinking is enabled by default. Send `thinking: {"type": "disabled"}` to
  turn it off; `reasoning_effort` is one of none/low/high/max.
- `temperature` has no effect while thinking is enabled.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from ..reasoning.cache import JsonCache
from ..reasoning.policy import BudgetExhausted, ReasoningPolicy
from ..schema import Effort


class DeepSeekError(RuntimeError):
    pass


@dataclass
class LLMResponse:
    content: str
    model: str
    reasoning_content: str = ""
    finish_reason: str = ""
    latency_s: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def reasoning_tokens(self) -> int:
        details = self.usage.get("completion_tokens_details") or {}
        if isinstance(details, dict) and details.get("reasoning_tokens"):
            return int(details["reasoning_tokens"])
        return int(self.usage.get("reasoning_tokens") or 0)


def extract_json(text: str) -> dict[str, Any]:
    """Parse a JSON object even if the model wrapped it in a code fence."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError:
        start, end = stripped.find("{"), stripped.rfind("}")
        if start < 0 or end <= start:
            raise DeepSeekError(f"model did not return a JSON object: {text[:200]!r}")
        try:
            value = json.loads(stripped[start : end + 1])
        except json.JSONDecodeError as exc:
            raise DeepSeekError(f"invalid JSON from model: {exc}") from exc
    if not isinstance(value, dict):
        raise DeepSeekError("model JSON output must be an object")
    return value


class DeepSeekClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-flash",
        vision_model: str | None = None,
        timeout_s: float = 90.0,
        cache: JsonCache | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.vision_model = vision_model or model
        self.timeout_s = timeout_s
        self.cache = cache
        self.last_response: LLMResponse | None = None

    @classmethod
    def from_config(cls, config: dict[str, Any], cache: JsonCache | None = None) -> "DeepSeekClient":
        import os

        api = config.get("api") or {}
        key_env = api.get("api_key_env", "DEEPSEEK_API_KEY")
        return cls(
            api_key=os.environ.get(key_env),
            base_url=os.environ.get("DEEPSEEK_BASE_URL", api.get("base_url", "https://api.deepseek.com")),
            model=os.environ.get("DEEPSEEK_MODEL", api.get("default_model", "deepseek-flash")),
            vision_model=os.environ.get("DEEPSEEK_VISION_MODEL", api.get("default_model", "deepseek-flash")),
            timeout_s=float(api.get("timeout_s", 90)),
            cache=cache,
        )

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    # -- raw transport ----------------------------------------------------

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise DeepSeekError("DEEPSEEK_API_KEY is not configured")
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def capabilities(self) -> dict[str, Any]:
        """GET /models; useful for update checks and CI probes."""
        with httpx.Client(timeout=30.0) as client:
            response = client.get(f"{self.base_url}/models", headers=self._headers())
        response.raise_for_status()
        return response.json()

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        effort: Effort = Effort.NONE,
        model: str | None = None,
        max_tokens: int = 800,
        json_mode: bool = False,
        temperature: float = 0.0,
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        body: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if effort is Effort.NONE:
            body["thinking"] = {"type": "disabled"}
        else:
            body["thinking"] = {"type": "enabled"}
            body["reasoning_effort"] = effort.value
        if effort is Effort.NONE:
            # Only meaningful without thinking; the API ignores it otherwise.
            body["temperature"] = temperature
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if tools:
            body["tools"] = tools

        started = time.monotonic()
        with httpx.Client(timeout=self.timeout_s) as client:
            response = client.post(
                f"{self.base_url}/chat/completions", headers=self._headers(), json=body
            )
        latency = time.monotonic() - started
        if response.status_code >= 400:
            raise DeepSeekError(f"DeepSeek HTTP {response.status_code}: {response.text[:400]}")
        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise DeepSeekError(f"DeepSeek returned no choices: {data}")
        message = choices[0].get("message") or {}
        result = LLMResponse(
            content=message.get("content") or "",
            reasoning_content=message.get("reasoning_content") or "",
            model=data.get("model") or body["model"],
            finish_reason=choices[0].get("finish_reason") or "",
            latency_s=latency,
            usage=data.get("usage") or {},
            raw=data,
        )
        self.last_response = result
        return result

    # -- structured helpers ----------------------------------------------

    def complete_json(
        self,
        *,
        stage: str,
        system: str,
        user: str,
        schema_hint: str,
        policy: ReasoningPolicy,
        failures: int = 0,
        effort: Effort | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
        cache_key: str | None = None,
    ) -> dict[str, Any]:
        """One structured call, gated by the reasoning policy.

        No free-form chat. The system prompt asks for JSON only, the response
        is validated by the caller, and the whole call is recorded in the trace.
        """
        chosen = effort or policy.effort_for(stage, failures=failures)
        chosen = policy.budget.capped(chosen)
        chosen_model = model or policy.model_for(stage, failures)

        if cache_key and self.cache is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                policy.record(
                    stage=stage,
                    effort=chosen,
                    model=chosen_model,
                    reason="cache_hit",
                    cached=True,
                )
                return cached

        if not self.allow_or_raise(policy, stage):
            raise BudgetExhausted(f"no budget for stage {stage!r}")

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": f"{user}\n\nReturn a JSON object with this shape:\n{schema_hint}"},
        ]
        response = self.chat(
            messages,
            effort=chosen,
            model=chosen_model,
            max_tokens=max_tokens or min(policy.budget.max_output_tokens, 1200),
            json_mode=True,
        )
        policy.record(
            stage=stage,
            effort=chosen,
            model=response.model,
            reason=f"effort={chosen.value}",
            latency_s=response.latency_s,
            input_tokens=int(response.usage.get("prompt_tokens") or 0),
            output_tokens=int(response.usage.get("completion_tokens") or 0),
            reasoning_tokens=response.reasoning_tokens,
        )
        value = extract_json(response.content)
        if cache_key and self.cache is not None:
            self.cache.set(cache_key, value)
        return value

    def allow_or_raise(self, policy: ReasoningPolicy, stage: str) -> bool:
        if not self.available:
            raise DeepSeekError("DEEPSEEK_API_KEY is not configured")
        if not policy.allow(stage):
            raise BudgetExhausted(
                f"reasoning budget exhausted before {stage!r} "
                f"(calls={policy.llm_calls}/{policy.budget.max_llm_calls})"
            )
        return True

    # -- vision -----------------------------------------------------------

    def vision_json(
        self,
        image_path: str | Path,
        *,
        prompt: str,
        policy: ReasoningPolicy,
        stage: str = "critic",
        max_tokens: int = 400,
    ) -> dict[str, Any]:
        """Image critique with thinking off. Only flash supports vision."""
        path = Path(image_path)
        if not path.exists():
            raise DeepSeekError(f"image not found: {path}")
        if not self.available:
            raise DeepSeekError("DEEPSEEK_API_KEY is not configured")
        if not policy.allow(stage):
            raise BudgetExhausted(f"no budget for stage {stage!r}")

        mime = mimetypes.guess_type(str(path))[0] or "image/png"
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a 3D asset QA inspector. Reply with JSON only. "
                    "Be specific about visible geometry defects. Do not speculate about hidden parts."
                ),
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
                ],
            },
        ]
        response = self.chat(
            messages,
            effort=Effort.NONE,
            model=self.vision_model,
            max_tokens=max_tokens,
            json_mode=True,
        )
        policy.record(
            stage=stage,
            effort=Effort.NONE,
            model=response.model,
            reason="vision_qa",
            latency_s=response.latency_s,
            input_tokens=int(response.usage.get("prompt_tokens") or 0),
            output_tokens=int(response.usage.get("completion_tokens") or 0),
            reasoning_tokens=response.reasoning_tokens,
        )
        return extract_json(response.content)
