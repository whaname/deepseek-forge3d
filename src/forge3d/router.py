"""Intent routing: deterministic rules first, DeepSeek only for ambiguity.

The router answers one question: which of five task families is this? It also
extracts hard constraints (dimensions, tolerance, rig) from the text before any
LLM sees it. If the rules are confident, zero LLM calls are made.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from .llm.deepseek import DeepSeekClient
from .llm.prompts import ROUTER_SCHEMA, ROUTER_SYSTEM
from .reasoning.policy import ReasoningPolicy
from .schema import Constraints, Intent, Reference, RigKind, TaskKind

# Weighted keywords. Strong signals = 3, medium = 2, weak = 1.
KEYWORDS: dict[TaskKind, list[tuple[str, int]]] = {
    TaskKind.FACE: [
        ("头像", 3), ("人脸", 3), ("面部", 3), ("脸部", 3), ("表情", 3), ("口型", 3),
        ("数字人", 3), ("blendshape", 3), ("arkit", 3), ("portrait", 3), ("headshot", 3),
        ("face", 3), ("head", 2), ("头像模型", 3), ("虚拟主播", 2), ("avatar", 2),
        ("人物头像", 3), ("人脸重建", 3), ("face capture", 3), ("expression", 2),
    ],
    TaskKind.BODY: [
        ("全身", 3), ("人体", 3), ("人物", 2), ("角色", 2), ("姿势", 2), ("骨骼", 3),
        ("绑定", 2), ("体型", 3), ("身材", 3), ("模特", 2), ("站姿", 3), ("舞", 2),
        ("full body", 3), ("full-body", 3), ("fullbody", 3), ("character", 2),
        ("human", 2), ("person", 2), ("body", 2), ("pose", 2), ("skeleton", 3),
        ("smpl", 3), ("smplx", 3), ("mhr", 3), ("mixamo", 3), ("rig", 2),
        ("人物模型", 3), ("服装", 2), ("穿衣", 2), ("动作捕捉", 2),
    ],
    TaskKind.HARD_SURFACE: [
        ("支架", 3), ("零件", 3), ("齿轮", 3), ("外壳", 3), ("机械", 3), ("钣金", 3),
        ("公差", 3), ("螺纹", 3), ("轴承", 3), ("夹具", 3), ("模具", 3), ("机箱", 3),
        ("散热", 2), ("连接器", 2), ("铰链", 2), ("卡扣", 2), ("底板", 2), ("法兰", 3),
        ("step", 3), ("stp", 3), ("cad", 3), ("bracket", 3), ("gear", 3),
        ("enclosure", 3), ("mechanical", 3), ("tolerance", 3), ("bolt", 2),
        ("screw", 2), ("flange", 3), ("housing", 2), ("mount", 2), ("cnc", 3),
        ("cadquery", 3), ("openscad", 3), ("parametric", 2), ("injection mold", 3),
        ("3d print", 2), ("3d打印", 2), ("可打印", 2), ("pw", 1), ("公差", 3),
    ],
    TaskKind.SCENE: [
        ("场景", 3), ("房间", 3), ("室内", 3), ("客厅", 3), ("办公室", 2), ("街道", 2),
        ("建筑", 2), ("布局", 3), ("摆放", 2), ("环境", 2), ("场景搭建", 3), ("关卡", 3),
        ("scene", 3), ("room", 3), ("interior", 3), ("environment", 2), ("layout", 2),
        ("diorama", 3), ("level design", 3), ("furniture set", 2), ("沙盘", 3),
    ],
    TaskKind.GENERAL_OBJECT: [
        ("玩具", 2), ("摆件", 2), ("杯子", 2), ("花瓶", 2), ("道具", 2), ("雕塑", 2),
        ("鞋", 2), ("包", 1), ("椅子", 2), ("台灯", 2), ("手办", 2), ("潮玩", 2),
        ("toy", 2), ("prop", 2), ("decor", 2), ("mug", 2), ("vase", 2), ("sculpt", 2),
        ("shoe", 2), ("chair", 2), ("lamp", 2), ("figurine", 2), ("statue", 2),
        ("product", 2), ("产品", 2), ("模型", 1), ("object", 1),
    ],
}

COMPLEX_HINTS = [
    "装配", "装配体", "机构", "动画", "可动", "关节", "多零件", "爆炸图", "拆件",
    "assembly", "mechanism", "animated", "animation", "articulated", "multi-part",
    "multi part", "exploded", "rigged", "production", "量产", "可打印",
]

RIG_HINTS: list[tuple[re.Pattern[str], RigKind]] = [
    (re.compile(r"arkit|苹果|blendshape|表情|口型", re.I), RigKind.ARKIT),
    (re.compile(r"smplx|smpl-x|smpl", re.I), RigKind.SMPLX),
    (re.compile(r"\bmhr\b|momentum human", re.I), RigKind.MHR),
    (re.compile(r"flame|deca|emoca", re.I), RigKind.FLAME),
    (re.compile(r"mixamo|ue5|unreal|humanoid|骨骼|绑定|skeleton|\brig(?:ged|ging)?\b", re.I), RigKind.MIXAMO),
]

_DIM_TRIPLE = re.compile(
    r"(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)\s*(mm|cm|m)?",
    re.I,
)
_DIM_NAMED = re.compile(
    r"(宽|深|高|长|厚|width|depth|height|length|thickness|w|d|h)\s*[:=：]?\s*(\d+(?:\.\d+)?)\s*(mm|cm|m)?",
    re.I,
)
_TOLERANCE = re.compile(r"(?:公差|tolerance)\s*[:：±]?\s*(\d+(?:\.\d+)?)\s*(mm)?", re.I)
_TARGET_HEIGHT = re.compile(
    r"(?:身高|target\s*height|人物高度)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(cm|m|mm)", re.I
)
_MAX_TRIS = re.compile(r"(?:面数|三角面|triangles|tris|polycount)\s*(?:<=|≤|:|：)?\s*(\d[\d,]*)\s*(k)?", re.I)


def _unit_to_mm(value: float, unit: str | None) -> float:
    return value * {"mm": 1.0, "cm": 10.0, "m": 1000.0}.get((unit or "mm").lower(), 1.0)


def _unit_to_m(value: float, unit: str) -> float:
    return value * {"mm": 0.001, "cm": 0.01, "m": 1.0}[unit.lower()]


def parse_dimensions_mm(text: str) -> dict[str, float]:
    dims: dict[str, float] = {}
    triple = _DIM_TRIPLE.search(text)
    if triple:
        unit = triple.group(4)
        dims["width"] = _unit_to_mm(float(triple.group(1)), unit)
        dims["depth"] = _unit_to_mm(float(triple.group(2)), unit)
        dims["height"] = _unit_to_mm(float(triple.group(3)), unit)
        return dims

    alias = {
        "宽": "width", "width": "width", "w": "width",
        "深": "depth", "depth": "depth", "d": "depth",
        "高": "height", "height": "height", "h": "height",
        "长": "length", "length": "length",
        "厚": "thickness", "thickness": "thickness",
    }
    for match in _DIM_NAMED.finditer(text):
        key = alias.get(match.group(1).lower())
        if not key:
            continue
        dims[key] = _unit_to_mm(float(match.group(2)), match.group(3))
    return dims


def parse_constraints(text: str, base: Constraints | None = None) -> Constraints:
    data = (base or Constraints()).model_dump()
    dims = parse_dimensions_mm(text)
    if dims:
        data["dimensions_mm"] = {**data.get("dimensions_mm", {}), **dims}
        data["part_aware"] = True

    tolerance = _TOLERANCE.search(text)
    if tolerance and data.get("tolerance_mm") is None:
        unit = tolerance.group(2) or "mm"
        data["tolerance_mm"] = _unit_to_mm(float(tolerance.group(1)), unit)

    height = _TARGET_HEIGHT.search(text)
    if height and data.get("target_height_m") is None:
        data["target_height_m"] = _unit_to_m(float(height.group(1)), height.group(2))

    tris = _MAX_TRIS.search(text)
    if tris and data.get("max_triangles") is None:
        count = float(tris.group(1).replace(",", ""))
        data["max_triangles"] = int(count * (1000 if tris.group(2) else 1))

    rig = data.get("rig")
    if not rig:
        for pattern, kind in RIG_HINTS:
            if pattern.search(text):
                data["rig"] = kind
                break

    if re.search(r"step|stp|可编辑|cad\b", text, re.I):
        exports = set(data.get("exports") or [])
        exports.update({"step", "glb"})
        data["exports"] = sorted(exports)
    if re.search(r"3d\s*print|3d打印|可打印|stl\b", text, re.I):
        exports = set(data.get("exports") or [])
        exports.update({"stl", "glb"})
        data["exports"] = sorted(exports)

    return Constraints(**data)


class RouterOutput:
    """Tiny validator for the optional LLM routing JSON."""

    def __init__(self, kind: TaskKind, subject: str, style: str, confidence: float, rationale: str) -> None:
        self.kind = kind
        self.subject = subject
        self.style = style
        self.confidence = confidence
        self.rationale = rationale

    @classmethod
    def parse(cls, data: dict[str, Any]) -> "RouterOutput | None":
        try:
            kind = TaskKind(str(data.get("kind", "")).lower())
        except ValueError:
            return None
        return cls(
            kind=kind,
            subject=str(data.get("subject") or "")[:120],
            style=str(data.get("style") or "")[:80],
            confidence=max(0.0, min(1.0, float(data.get("confidence", 0.5)))),
            rationale=str(data.get("rationale") or "")[:160],
        )


class IntentRouter:
    def __init__(self, llm: DeepSeekClient | None = None) -> None:
        self.llm = llm

    # -- scoring ----------------------------------------------------------

    @staticmethod
    def _keyword_score(text: str, words: Iterable[tuple[str, int]]) -> tuple[float, list[str]]:
        score = 0.0
        hits: list[str] = []
        lowered = text.lower()
        for word, weight in words:
            if re.search(r"[a-z]", word):
                matched = re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", lowered) is not None
            else:
                matched = word in text
            if matched:
                score += weight
                hits.append(word)
        return score, hits

    def score(self, text: str, constraints: Constraints, references: list[Reference]) -> dict[TaskKind, float]:
        scores: dict[TaskKind, float] = {kind: 0.0 for kind in TaskKind}
        for kind, words in KEYWORDS.items():
            scores[kind], _ = self._keyword_score(text, words)

        # Constraint-driven nudges (these are hard evidence, not guesses).
        if constraints.dimensions_mm and len(constraints.dimensions_mm) >= 2:
            scores[TaskKind.HARD_SURFACE] += 4.0
        if constraints.tolerance_mm is not None:
            scores[TaskKind.HARD_SURFACE] += 3.0
        if "step" in constraints.exports or "stp" in constraints.exports:
            scores[TaskKind.HARD_SURFACE] += 4.0
        if constraints.part_aware:
            scores[TaskKind.HARD_SURFACE] += 1.5
        if constraints.rig in {RigKind.ARKIT, RigKind.FLAME}:
            scores[TaskKind.FACE] += 4.0
        if constraints.rig in {RigKind.SMPLX, RigKind.MHR, RigKind.MIXAMO}:
            scores[TaskKind.BODY] += 4.0
        if any(ref.kind in {"pointcloud", "mesh"} for ref in references):
            scores[TaskKind.HARD_SURFACE] += 1.5

        # Body wins over face when the request explicitly asks for a full body.
        if re.search(r"全身|full[\s-]?body|人物全身|whole body", text, re.I):
            scores[TaskKind.BODY] += 6.0
            scores[TaskKind.FACE] -= 2.0
        return scores

    @staticmethod
    def _complexity(text: str, kind: TaskKind, constraints: Constraints, references: list[Reference]) -> float:
        value = 0.15
        value += 0.05 * min(3, len(references))
        if constraints.part_aware:
            value += 0.20
        if constraints.rig is not None:
            value += 0.12
        if constraints.tolerance_mm is not None:
            value += 0.12
        if constraints.max_triangles is not None:
            value += 0.05
        if len(constraints.exports) > 1:
            value += 0.05
        if kind is TaskKind.SCENE:
            value += 0.20
        if any(hint in text.lower() for hint in COMPLEX_HINTS):
            value += 0.18
        if len(text) > 240:
            value += 0.05
        return round(max(0.0, min(1.0, value)), 3)

    # -- public API -------------------------------------------------------

    def route(
        self,
        text: str,
        *,
        references: list[Reference] | None = None,
        constraints: Constraints | None = None,
        policy: ReasoningPolicy | None = None,
        allow_llm: bool = True,
    ) -> Intent:
        references = references or []
        constraints = parse_constraints(text, constraints)
        scores = self.score(text, constraints, references)
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        top_kind, top = ranked[0]
        second_kind, second = ranked[1]
        margin = top - second

        if top <= 0:
            kind = TaskKind.GENERAL_OBJECT
            confidence = 0.35
            rationale = "no keyword hit; default general_object"
        else:
            kind = top_kind
            confidence = round(min(0.96, 0.55 + 0.08 * max(0.0, margin)), 3)
            rationale = f"keywords scored {top:.1f} vs {second:.1f}"

        ambiguity = 1.0 - confidence
        subject, style = _extract_subject(text)

        if (
            allow_llm
            and self.llm is not None
            and self.llm.available
            and ambiguity >= 0.6
            and policy is not None
        ):
            try:
                data = self.llm.complete_json(
                    stage="route",
                    system=ROUTER_SYSTEM,
                    user=text,
                    schema_hint=ROUTER_SCHEMA,
                    policy=policy,
                    effort=policy.effort_for("route", ambiguity=ambiguity),
                    max_tokens=200,
                    cache_key=self._cache_key(text),
                )
                parsed = RouterOutput.parse(data)
                if parsed is not None:
                    kind = parsed.kind
                    confidence = parsed.confidence
                    subject = parsed.subject or subject
                    style = parsed.style or style
                    rationale = "llm_route: " + (parsed.rationale or "ambiguous")
            except Exception as exc:  # budget exhausted / network / bad JSON -> rules stand
                rationale += f"; llm skipped ({type(exc).__name__})"

        complexity = self._complexity(text, kind, constraints, references)
        return Intent(
            raw=text,
            kind=kind,
            subject=subject,
            style=style,
            references=references,
            constraints=constraints,
            confidence=confidence,
            complexity=complexity,
            locale=_guess_locale(text),
            rationale=rationale,
        )

    @staticmethod
    def _cache_key(text: str) -> str:
        from .reasoning.cache import JsonCache

        return JsonCache.key("route", text.strip().lower())


def _extract_subject(text: str) -> tuple[str, str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if len(cleaned) > 90:
        cleaned = cleaned[:87].rstrip() + "..."
    subject = cleaned
    for prefix in ("帮我", "请帮我", "请", "生成一个", "生成", "做一个", "建模", "创建", "create ", "make ", "generate "):
        if subject.lower().startswith(prefix):
            subject = subject[len(prefix):].lstrip(" :：,，")
    style = ""
    style_match = re.search(r"(风格|style)\s*[:：]?\s*([^\s,，。;；]{1,20})", text, re.I)
    if style_match:
        style = style_match.group(2)[:24]
    return subject[:80], style


def _guess_locale(text: str) -> str:
    return "zh" if re.search(r"[\u4e00-\u9fff]", text) else "en"
