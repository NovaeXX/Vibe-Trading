from typing import Any, Protocol


class AnalysisModelError(RuntimeError):
    pass


class AnalysisAuthenticationError(AnalysisModelError):
    pass


class AnalysisUnavailableError(AnalysisModelError):
    pass


class AnalysisResponseError(AnalysisModelError):
    pass


class AnalysisModel(Protocol):
    async def generate_json(
        self,
        *,
        system: str,
        payload: dict[str, Any],
        schema: dict[str, Any],
    ) -> dict[str, Any]: ...
