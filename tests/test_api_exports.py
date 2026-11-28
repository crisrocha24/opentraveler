"""GET /drafts/{id}/exports/{kind}: FAI, traveler, QIF and quote over the API."""

import io

import pytest

from api_fakes import make_client, upload


@pytest.fixture
def ctx(tmp_path):
    client, svc, backend = make_client(tmp_path)
    with client:
        yield client, svc


def test_exports_over_api(ctx, tmp_path):
    client, _ = ctx
    did = upload(client, tmp_path, material="6061-T6", quantity="25")
    r = client.get(f"/drafts/{did}/exports/traveler?units=in")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf" and r.content[:5] == b"%PDF-"
    r = client.get(f"/api/drafts/{did}/exports/fai")
    assert r.status_code == 200 and r.content[:2] == b"PK"  # xlsx is a zip
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(r.content))
    assert "NOT APPROVED" in str(wb["Form 3"]["A2"].value)  # draft not approved yet
    r = client.get(f"/drafts/{did}/exports/qif")
    assert r.status_code == 200 and b"QIFDocument" in r.content
    r = client.get(f"/drafts/{did}/exports/quote")
    assert r.status_code == 200 and r.text.startswith("seq,work_center")


def test_exports_bad_kind_and_units(ctx, tmp_path):
    client, _ = ctx
    did = upload(client, tmp_path)
    assert client.get(f"/drafts/{did}/exports/nope").status_code == 404
    assert client.get(f"/drafts/{did}/exports/fai?units=ft").status_code == 422
    assert client.get("/drafts/missing/exports/fai").status_code == 404
