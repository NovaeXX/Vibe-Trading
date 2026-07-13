import csv
import json
from datetime import datetime, timezone

import httpx

from novae_api.models.market import BoardKind, BoardSnapshot
from novae_api.providers.base import (
    MalformedProviderResponse,
    ProviderResult,
    SourceTimeout,
    SourceUnavailable,
)

SINA_BOARD_URL = "https://money.finance.sina.com.cn/q/view/newFLJK.php"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
)


def _number(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class SinaMarketProvider:
    name = "sina"

    def __init__(self, *, client: httpx.Client | None = None, timeout: float = 15.0) -> None:
        self._client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        self._owns_client = client is None
        self._timeout = timeout

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def fetch_boards(
        self,
        kind: BoardKind,
        *,
        limit: int = 12,
    ) -> ProviderResult[list[BoardSnapshot]]:
        if not 1 <= limit <= 100:
            raise ValueError("board limit must be between 1 and 100")
        try:
            response = self._client.get(
                SINA_BOARD_URL,
                params={"param": "industry" if kind is BoardKind.INDUSTRY else "class"},
                timeout=self._timeout,
            )
            response.raise_for_status()
        except httpx.TimeoutException as error:
            raise SourceTimeout("sina board request timed out") from error
        except httpx.HTTPError as error:
            raise SourceUnavailable(f"sina board request failed: {error}") from error

        try:
            source = response.content.decode("gb18030")
            raw_json = source.split("=", 1)[1].strip().rstrip(";")
            payload = json.loads(raw_json)
        except (UnicodeDecodeError, IndexError, json.JSONDecodeError) as error:
            raise MalformedProviderResponse("sina returned invalid board data") from error
        if not isinstance(payload, dict):
            raise MalformedProviderResponse("sina board payload must be an object")

        parsed: list[tuple[str, str, float | None, str | None, float | None]] = []
        skipped = 0
        for key, raw in payload.items():
            if not isinstance(raw, str):
                skipped += 1
                continue
            fields = next(csv.reader([raw]))
            if len(fields) < 13 or not fields[1].strip():
                skipped += 1
                continue
            parsed.append(
                (
                    fields[0].strip() or str(key),
                    fields[1].strip(),
                    _number(fields[5]),
                    fields[12].strip() or None,
                    _number(fields[9]),
                )
            )
        if not parsed:
            raise SourceUnavailable("sina returned no usable board rows")

        parsed.sort(key=lambda row: row[2] if row[2] is not None else float("-inf"), reverse=True)
        rows = [
            BoardSnapshot(
                rank=rank,
                kind=kind,
                code=code,
                name=name,
                pct=pct,
                leader=leader,
                leader_pct=leader_pct,
            )
            for rank, (code, name, pct, leader, leader_pct) in enumerate(
                parsed[:limit],
                start=1,
            )
        ]
        warnings = (f"sina skipped {skipped} malformed board rows",) if skipped else ()
        return ProviderResult(
            source=self.name,
            as_of=datetime.now(timezone.utc),
            data=rows,
            warnings=warnings,
        )
