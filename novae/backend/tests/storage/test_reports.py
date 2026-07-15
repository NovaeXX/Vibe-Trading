from datetime import datetime, timezone

from novae_api.models.news_report import AnalysisStatus, DailyNewsReportContent
from novae_api.storage.database import Database
from novae_api.storage.reports import ReportStore
from novae_api.storage.schema import MIGRATIONS, SCHEMA_META_STATEMENT


NOW = datetime(2026, 7, 15, 4, 0, tzinfo=timezone.utc)


def content() -> DailyNewsReportContent:
    return DailyNewsReportContent(
        generated_at=NOW,
        window_start=NOW,
        window_end=NOW,
        source_news_count=0,
        retained_event_count=0,
        status=AnalysisStatus.FACTS_ONLY,
        events=[],
        warnings=["当前窗口没有可映射新闻"],
    )


def test_report_store_round_trips_structured_content(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    database.initialize()
    store = ReportStore(database)

    saved = store.save_succeeded(
        "owner",
        report_type="daily",
        content_hash="news-hash",
        content_markdown="# NOVAE A股新闻日报",
        content=content(),
        data_as_of=NOW,
        metadata={"news_fingerprint": "news-hash"},
        created_at=NOW,
    )

    restored = store.get("owner", saved.id)

    assert restored is not None
    assert restored.content == content()
    assert restored.metadata["news_fingerprint"] == "news-hash"


def test_schema_five_keeps_legacy_reports_without_structured_content(tmp_path) -> None:
    database = Database(tmp_path / "novae.db")
    with database.transaction(immediate=True) as connection:
        connection.execute(SCHEMA_META_STATEMENT)
        for version in (1, 2, 3, 4):
            for statement in MIGRATIONS[version]:
                connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', '4')"
        )
        connection.execute(
            """
            INSERT INTO report_versions (
                id, owner_id, report_type, content_hash, status,
                content_markdown, data_as_of, metadata_json, created_at
            ) VALUES (
                'legacy', 'owner', 'daily', 'legacy-hash', 'succeeded',
                '# legacy', ?, '{}', ?
            )
            """,
            (NOW.isoformat(), NOW.isoformat()),
        )

    database.initialize()
    restored = ReportStore(database).get("owner", "legacy")

    assert restored is not None
    assert restored.content is None
