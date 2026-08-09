from typing import Any

from pydantic import ValidationError

from novae_api.models.news_report import (
    AnalysisStatus,
    ImpactDirection,
    ImpactTarget,
    NewsEvent,
    NewsEventAnalysis,
    NewsImpactAnalysisResult,
)
from novae_api.providers.ai.base import AnalysisModel, AnalysisModelError


SYSTEM_PROMPT = """你是 NOVAE 的新闻影响分析器。只分析输入事件，不补充外部事实。
必须为每个输入 event_id 返回且只返回一条结果。目标只能从该事件的 targets 中选择；
券商、媒体、分析师或发言机构只是消息来源，不是默认受影响对象。优先选择事件实际影响的 A 股公司；
summary 要概括影响路径和方向，不要复述标题，不得把信息发布方写成受益方或受损方。
证据只能引用输入 event_id。无法确定方向时使用 unknown，并将 strength 和 horizon 设为 null。
summary 与 caveat 必须使用中文。仅返回符合 JSON Schema 的 JSON 对象。"""


def _facts_only(
    events: tuple[NewsEvent, ...],
    warning: str,
) -> NewsImpactAnalysisResult:
    return NewsImpactAnalysisResult(
        status=AnalysisStatus.FACTS_ONLY,
        events=tuple(
            NewsEventAnalysis(
                event_id=event.event_id,
                title=event.title,
                category=event.category,
                published_at=event.published_at,
                source_names=list(event.source_names),
                content=event.summary,
                summary=event.summary,
                targets=list(event.targets),
                direction=ImpactDirection.UNKNOWN,
                strength=None,
                horizon=None,
                evidence_event_ids=[event.event_id],
                caveat="事实已收集，方向尚未完成分析。",
            )
            for event in events
        ),
        warnings=(warning,),
    )


class NewsImpactAnalyzer:
    def __init__(self, model: AnalysisModel | None, *, batch_size: int = 15) -> None:
        if batch_size < 1:
            raise ValueError("news analysis batch size must be positive")
        self._model = model
        self._batch_size = batch_size

    async def analyze(
        self,
        events: tuple[NewsEvent, ...],
    ) -> NewsImpactAnalysisResult:
        if self._model is None:
            return _facts_only(events, "未启用 AI 分析，已展示事实版")
        analyzed: list[NewsEventAnalysis] = []
        for start in range(0, len(events), self._batch_size):
            batch = events[start : start + self._batch_size]
            try:
                rows = await self._analyze_batch(batch)
            except AnalysisModelError:
                return _facts_only(events, "AI 分析服务不可用，已回退到事实版")
            if rows is None:
                return _facts_only(events, "AI 分析未通过证据校验，已回退到事实版")
            analyzed.extend(rows)
        return NewsImpactAnalysisResult(
            status=AnalysisStatus.COMPLETED,
            events=tuple(analyzed),
            warnings=(),
        )

    async def _analyze_batch(
        self,
        events: tuple[NewsEvent, ...],
    ) -> tuple[NewsEventAnalysis, ...] | None:
        payload = self._payload(events)
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["events"],
            "properties": {
                "events": {
                    "type": "array",
                    "items": NewsEventAnalysis.model_json_schema(),
                }
            },
        }
        validation_errors: list[str] = []
        for attempt in range(2):
            request_payload = dict(payload)
            if attempt and validation_errors:
                request_payload["validation_errors"] = validation_errors
            try:
                raw = await self._model.generate_json(
                    system=SYSTEM_PROMPT,
                    payload=request_payload,
                    schema=schema,
                )
                rows = self._validate(raw, events)
            except AnalysisModelError:
                raise
            except (TypeError, ValueError, ValidationError) as error:
                validation_errors = [self._safe_error(error)]
                continue
            return rows
        return None

    @staticmethod
    def _payload(events: tuple[NewsEvent, ...]) -> dict[str, Any]:
        return {
            "events": [event.model_dump(mode="json") for event in events],
            "rules": {
                "one_result_per_event": True,
                "targets_must_come_from_event": True,
                "evidence_must_reference_input_events": True,
                "unknown_has_no_strength_or_horizon": True,
            },
        }

    @staticmethod
    def _safe_error(error: Exception) -> str:
        if isinstance(error, ValidationError):
            locations = [
                ".".join(str(part) for part in issue.get("loc", ()))
                for issue in error.errors(include_url=False)
            ]
            return "响应结构无效: " + "、".join(filter(None, locations[:8]))
        return str(error)[:240]

    @staticmethod
    def _validate(
        raw: dict[str, Any],
        events: tuple[NewsEvent, ...],
    ) -> tuple[NewsEventAnalysis, ...]:
        raw_rows = raw.get("events")
        if not isinstance(raw_rows, list):
            raise ValueError("响应缺少 events 数组")
        parsed = tuple(NewsEventAnalysis.model_validate(row) for row in raw_rows)
        by_id = {event.event_id: event for event in events}
        parsed_ids = [row.event_id for row in parsed]
        if len(parsed_ids) != len(set(parsed_ids)):
            raise ValueError("同一 event_id 返回了多条结果")
        if set(parsed_ids) != set(by_id):
            raise ValueError("模型遗漏或增加了新闻事件")

        canonical_rows: list[NewsEventAnalysis] = []
        for row in parsed:
            source = by_id[row.event_id]
            if row.category is not source.category:
                raise ValueError(f"事件 {row.event_id} 的分类被改写")
            evidence = set(row.evidence_event_ids)
            if not evidence or not evidence <= set(by_id):
                raise ValueError(f"事件 {row.event_id} 引用了不存在的证据")

            allowed = {
                (target.kind, target.id): target for target in source.targets
            }
            canonical_targets: list[ImpactTarget] = []
            for target in row.targets:
                canonical = allowed.get((target.kind, target.id))
                if canonical is None:
                    raise ValueError(
                        f"事件 {row.event_id} 使用了未提供的目标 {target.id}"
                    )
                canonical_targets.append(canonical)
            if not canonical_targets:
                raise ValueError(f"事件 {row.event_id} 没有有效影响目标")

            canonical_rows.append(
                row.model_copy(
                    update={
                        "title": source.title,
                        "category": source.category,
                        "published_at": source.published_at,
                        "source_names": list(source.source_names),
                        "content": source.summary,
                        "targets": canonical_targets,
                    }
                )
            )
        canonical_rows.sort(
            key=lambda row: by_id[row.event_id].published_at,
            reverse=True,
        )
        return tuple(canonical_rows)
