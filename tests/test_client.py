"""Tests del cliente HTTP resiliente, reintentos y escritura Bronze (sin internet)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from rd_procurement.config import Settings
from rd_procurement.extract.bronze import extract_to_bronze
from rd_procurement.extract.client import DGCPClient, PermanentAPIError


def _api_payload(rows: list[dict], page: int = 1, pages: int = 1) -> dict:
    return {
        "code": 200,
        "hasError": False,
        "payload": {"content": rows},
        "page": page,
        "limit": len(rows),
        "totalResults": len(rows) * pages,
        "pages": pages,
    }


@respx.mock
def test_retry_recovers_from_500_then_200() -> None:
    url = "https://mock.dgcp.test/procesos"
    route = respx.get(url).mock(
        side_effect=[
            httpx.Response(500, json={"code": 500, "hasError": True}),
            httpx.Response(500, json={"code": 500, "hasError": True}),
            httpx.Response(200, json=_api_payload([{"codigo_proceso": "PROC-1"}])),
        ]
    )
    settings = Settings(api_base_url="https://mock.dgcp.test", max_retries=4, throttle_s=0.0)
    with DGCPClient(settings) as client:
        rows, total_pages = client.fetch_page("procesos", page=1, limit=10)

    assert route.call_count == 3
    assert len(rows) == 1
    assert rows[0]["codigo_proceso"] == "PROC-1"
    assert total_pages == 1


@respx.mock
def test_permanent_400_does_not_retry() -> None:
    url = "https://mock.dgcp.test/procesos"
    route = respx.get(url).mock(return_value=httpx.Response(400, text="Bad Request"))
    settings = Settings(api_base_url="https://mock.dgcp.test", max_retries=4, throttle_s=0.0)
    with DGCPClient(settings) as client, pytest.raises(PermanentAPIError):
        client.fetch_page("procesos", page=1, limit=10)

    assert route.call_count == 1


@respx.mock
def test_extract_to_bronze_records_failed_page_and_continues(tmp_path: Path) -> None:
    respx.get("https://mock.dgcp.test/procesos", params={"page": "1", "limit": "2"}).mock(
        return_value=httpx.Response(
            200, json=_api_payload([{"codigo_proceso": "P-1"}], page=1, pages=3)
        )
    )
    respx.get("https://mock.dgcp.test/procesos", params={"page": "2", "limit": "2"}).mock(
        return_value=httpx.Response(500, text="Server error")
    )
    respx.get("https://mock.dgcp.test/procesos", params={"page": "3", "limit": "2"}).mock(
        return_value=httpx.Response(
            200, json=_api_payload([{"codigo_proceso": "P-3"}], page=3, pages=3)
        )
    )

    settings = Settings(
        api_base_url="https://mock.dgcp.test",
        data_dir=tmp_path,
        max_retries=2,
        throttle_s=0.0,
    )
    manifest = extract_to_bronze(
        settings,
        pages=3,
        limit=2,
        endpoints=("procesos",),
        run_id="20261202T000000Z",
    )

    ep = manifest.endpoints["procesos"]
    assert ep.pages_succeeded == 2
    assert ep.pages_failed == 1
    assert ep.failed_pages == [2]
    assert ep.rows_extracted == 2
    assert (tmp_path / "bronze" / "manifests" / "run_20261202T000000Z.json").exists()
    assert (
        tmp_path / "bronze" / "procesos" / "run_id=20261202T000000Z" / "page_0001.jsonl.gz"
    ).exists()
    assert (
        tmp_path / "bronze" / "procesos" / "run_id=20261202T000000Z" / "page_0003.jsonl.gz"
    ).exists()
