from datetime import datetime, timezone

import httpx

from novae_api.providers.astock.cninfo import Announcement
from novae_api.services.announcement_content import AnnouncementContentService


def simple_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    payload = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(payload))
        payload.extend(f"{index} 0 obj\n".encode("ascii"))
        payload.extend(body)
        payload.extend(b"\nendobj\n")
    xref_offset = len(payload)
    payload.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    payload.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        payload.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    payload.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(payload)


def announcement() -> Announcement:
    return Announcement(
        id="12345",
        code="600000",
        title="股东减持计划公告",
        published_at=datetime(2026, 7, 10, 8, tzinfo=timezone.utc),
        url="https://www.cninfo.com.cn/new/disclosure/detail?annoId=12345",
        pdf_url="https://static.cninfo.com.cn/finalpage/2026-07-10/12345.PDF",
    )


def test_extracts_text_pdf_and_reuses_disk_cache(tmp_path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=simple_pdf("reduction ratio 12.5 percent"))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        service = AnnouncementContentService(client=client, cache_dir=tmp_path)
        first = service.read(announcement())
        second = service.read(announcement())

    assert first.status == "ready"
    assert "reduction ratio 12.5 percent" in (first.text or "")
    assert second == first
    assert calls == 1


def test_image_only_pdf_keeps_source_link_without_ocr(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=simple_pdf(""))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = AnnouncementContentService(client=client, cache_dir=tmp_path).read(
            announcement()
        )

    assert result.status == "unparseable"
    assert result.text is None
    assert result.source_url == announcement().pdf_url
    assert result.error == "该公告未包含可提取文字，可能是扫描版 PDF"


def test_rejects_pdf_over_size_limit_before_parsing(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Length": "100"},
            content=b"x" * 100,
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = AnnouncementContentService(
            client=client,
            cache_dir=tmp_path,
            max_pdf_bytes=10,
        ).read(announcement())

    assert result.status == "failed"
    assert result.text is None
    assert result.error == "公告 PDF 超过 10 字节限制"


def test_content_length_limit_stops_before_response_body_is_read(tmp_path) -> None:
    class TrackingStream(httpx.SyncByteStream):
        def __init__(self) -> None:
            self.iterated = False

        def __iter__(self):
            self.iterated = True
            yield b"x" * 100

    stream = TrackingStream()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Length": "100"},
            stream=stream,
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = AnnouncementContentService(
            client=client,
            cache_dir=tmp_path,
            max_pdf_bytes=10,
        ).read(announcement())

    assert result.status == "failed"
    assert stream.iterated is False
