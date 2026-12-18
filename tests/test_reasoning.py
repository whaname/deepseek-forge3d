from __future__ import annotations

from forge3d.llm.deepseek import DeepSeekClient, DeepSeekError, extract_json
from forge3d.reasoning.cache import JsonCache
from forge3d.reasoning.policy import BudgetExhausted, ReasoningPolicy
from forge3d.schema import Budget, Effort, QAReport


def _policy() -> ReasoningPolicy:
    return ReasoningPolicy.from_config(
        {
            "api": {"default_model": "deepseek-flash", "fallback_model": "deepseek-v4-pro"},
            "policy": {
                "stage_effort": {
                    "route": "none",
                    "compile": "none",
                    "plan": "none",
                    "repair_plan": "low",
                    "critic": "high",
                },
                "budgets": {
                    "max_llm_calls": 4,
                    "max_reasoning_tokens": 2048,
                    "max_output_tokens": 4096,
                    "deadline_s": 180,
                    "max_repair_rounds": 2,
                },
                "escalation": [
                    {"after_failures": 1, "effort": "low", "model": "deepseek-flash"},
                    {"after_failures": 2, "effort": "high", "model": "deepseek-v4-pro"},
                ],
            },
        }
    )


def test_effort_selection_turns_thinking_off_by_default():
    policy = _policy()
    assert policy.effort_for("route") is Effort.NONE
    assert policy.effort_for("compile") is Effort.NONE
    assert policy.effort_for("plan") is Effort.NONE
    assert policy.effort_for("plan", complexity=0.8) is Effort.LOW
    assert policy.effort_for("route", ambiguity=0.7) is Effort.LOW
    assert policy.effort_for("repair_plan", failures=0) is Effort.LOW
    assert policy.effort_for("repair_plan", failures=2) is Effort.HIGH
    assert policy.effort_for("critic") is Effort.HIGH
    assert policy.effort_for("critic", failures=2) is Effort.HIGH


def test_effort_cap_and_max_never_default():
    policy = _policy()
    assert policy.effort_for("repair_plan", failures=5) is Effort.HIGH
    capped = ReasoningPolicy(
        Budget(effort_cap=Effort.NONE),
        stage_effort={"critic": "high", "repair_plan": "low"},
    )
    assert capped.effort_for("critic") is Effort.NONE
    maxed = ReasoningPolicy(
        Budget(effort_cap=Effort.MAX),
        stage_effort={"critic": "high"},
    )
    assert maxed.effort_for("critic", failures=1) is Effort.HIGH
    assert maxed.effort_for("critic", failures=3) is Effort.MAX


def test_model_escalation():
    policy = _policy()
    assert policy.model_for("route") == "deepseek-flash"
    assert policy.model_for("repair_plan", failures=1) == "deepseek-flash"
    assert policy.model_for("repair_plan", failures=2) == "deepseek-v4-pro"


def test_budget_exhaustion_is_a_normal_state():
    policy = _policy()
    for _ in range(4):
        policy.begin("plan")
        policy.record(stage="plan", effort=Effort.NONE, model="deepseek-flash", reason="test")
    assert policy.llm_calls == 4
    assert policy.remaining_calls == 0
    assert not policy.allow("plan")
    try:
        policy.begin("plan")
    except BudgetExhausted as exc:
        assert "budget exhausted" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected BudgetExhausted")


def test_reasoning_token_budget():
    policy = _policy()
    policy.record(
        stage="critic", effort=Effort.HIGH, model="deepseek-flash", reason="test", reasoning_tokens=2048
    )
    assert not policy.allow("repair_plan")
    assert policy.summary()["reasoning_tokens"] == 2048


def test_cache_hits_do_not_spend_calls():
    policy = _policy()
    policy.record(stage="plan", effort=Effort.NONE, model="deepseek-flash", reason="x", cached=True)
    assert policy.llm_calls == 0
    assert policy.trace.entries[-1].cached is True


def test_stop_rules():
    policy = _policy()
    passed = QAReport(profile="general", score=1.0, passed=True, threshold=0.5)
    assert policy.should_stop(qa=passed, round_index=0, previous_score=0.2) == (True, "qa_passed")
    failed = QAReport(profile="general", score=0.4, passed=False, threshold=0.5)
    assert policy.should_stop(qa=failed, round_index=0, previous_score=0.38)[1] == "no_improvement"
    assert policy.should_stop(qa=failed, round_index=2, previous_score=0.1)[1] == "max_repair_rounds"
    assert policy.should_stop(qa=None, round_index=0, previous_score=None)[0] is False


def test_extract_json_handles_fences_and_trailing_text():
    assert extract_json('{"kind": "face"}') == {"kind": "face"}
    assert extract_json('```json\n{"kind": "body"}\n```') == {"kind": "body"}
    assert extract_json('Here you go: {"kind": "scene"} thanks') == {"kind": "scene"}
    for bad in ("not json", "[1, 2, 3]"):
        try:
            extract_json(bad)
        except DeepSeekError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"expected DeepSeekError for {bad!r}")


def test_json_cache_roundtrip(tmp_path):
    cache = JsonCache(tmp_path / "c", ttl_s=60)
    key = JsonCache.key("route", "hello")
    assert cache.get(key) is None
    cache.set(key, {"kind": "face"})
    assert cache.get(key) == {"kind": "face"}
    assert cache.clear() == 1
    disabled = JsonCache(tmp_path / "d", enabled=False)
    disabled.set("k", {"a": 1})
    assert disabled.get("k") is None


def test_deepseek_request_shape(monkeypatch):
    captured: dict = {}

    class FakeResponse:
        status_code = 200
        text = ""

        def json(self):
            return {
                "model": "deepseek-flash",
                "choices": [
                    {
                        "message": {"content": '{"kind": "face", "confidence": 0.9}', "reasoning_content": ""},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "completion_tokens_details": {"reasoning_tokens": 0}},
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["json"] = json
            return FakeResponse()

    import forge3d.llm.deepseek as mod

    monkeypatch.setattr(mod.httpx, "Client", FakeClient)
    client = DeepSeekClient(api_key="test-key", cache=JsonCache(__import__("pathlib").Path("/tmp/opencode/forge3d-cache-test")))
    policy = _policy()
    result = client.complete_json(
        stage="route",
        system="sys",
        user="user",
        schema_hint="{}",
        policy=policy,
    )
    assert result == {"kind": "face", "confidence": 0.9}
    assert captured["url"].endswith("/chat/completions")
    body = captured["json"]
    assert body["model"] == "deepseek-flash"
    assert body["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in body
    assert body["response_format"] == {"type": "json_object"}
    assert "temperature" in body
    # Thinking-enabled call carries reasoning_effort and drops temperature.
    client.chat([{"role": "user", "content": "x"}], effort=Effort.HIGH)
    body = captured["json"]
    assert body["thinking"] == {"type": "enabled"}
    assert body["reasoning_effort"] == "high"
    assert "temperature" not in body
