"""P13 Projects workspace: functional, integration, security and deliberate-failure tests.

No case store and no pandas needed: projects use the standard library, openpyxl
and (optionally) pyarrow only. Uploads go to a temp folder (conftest.py).
"""
import io
import json
import time
import zipfile
from datetime import date, timedelta
from urllib.parse import quote

import pytest

from aiops import config
from auth_helpers import ENGINEER, VIEWER, ensure_user, sign_in

OTHER = "other.engineer@test.local"

CSV = b"service,cpu,latency_ms,healthy,ts\ncheckout,0.52,120.5,true,2026-01-01T00:00:00\nfrontend,0.31,,false,2026-01-01T00:00:10\ncart,NA,98.1,true,2026-01-01T00:00:20\n"


def new_project(c, name=None, **extra) -> dict:
    body = {"name": name or f"Project {time.time_ns()}", "description": "Test project", "category": "Testing",
            "status": "active", "start_date": "2026-01-01", **extra}
    r = c.post("/api/projects", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def upload(c, pid, name, data: bytes, kind="dataset", **params):
    params = {"kind": kind, **params}
    return c.post(f"/api/projects/{pid}/files", params=params, content=data,
                  headers={"X-File-Name": quote(name), "Content-Type": "application/octet-stream"})


def make_xlsx() -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "metrics"
    ws.append(["service", "cpu", "when"])
    ws.append(["checkout", 0.5, date(2026, 1, 1)])
    ws.append(["frontend", None, date(2026, 1, 2)])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def make_zip(entries: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return b.getvalue()


@pytest.fixture
def eng(make_client):
    return make_client("engineer")


@pytest.fixture
def other(make_client):
    ensure_user(OTHER, "engineer")
    return sign_in(make_client(), OTHER)


@pytest.fixture
def viewer(make_client):
    return make_client("viewer")


def tmp_files_left(pid) -> list:
    d = config.PROJECTS_DIR / pid / "tmp"
    return list(d.iterdir()) if d.exists() else []


# ================================================================== projects CRUD
def test_create_list_get_update_project(eng):
    p = new_project(eng, "Alpha Project", technologies=["Python", "FastAPI", "python"], objective="Find root causes",
                    scope="Three apps", notes="Keep it simple", end_date="2026-12-31")
    assert p["id"].startswith("PRJ-") and p["my_role"] == "owner" and p["status"] == "active"
    assert p["technologies"] == ["Python", "FastAPI"]                 # duplicate (case-insensitive) dropped
    assert p["objective"] == "Find root causes" and p["counts"]["datasets"] == 0
    listed = eng.get("/api/projects").json()
    assert any(x["id"] == p["id"] for x in listed)
    r = eng.patch(f"/api/projects/{p['id']}", json={"status": "on_hold", "name": "Alpha Project v2"})
    assert r.status_code == 200 and r.json()["status"] == "on_hold" and r.json()["name"] == "Alpha Project v2"
    assert eng.get(f"/api/projects/{p['id']}").json()["description"] == "Test project"   # untouched field kept


@pytest.mark.parametrize("body,msg", [
    ({"name": ""}, "Project name is required"),
    ({"name": "   "}, "Project name is required"),
    ({"description": ""}, "Description is required"),
    ({"category": None}, "Category is required"),
    ({"start_date": ""}, "Start date is required"),
    ({"start_date": "27/11/2026"}, "Start date must be a date"),
    ({"start_date": "2026-02-30"}, "Start date is not a valid date"),
    ({"end_date": "2025-01-01"}, "End date must not be before"),
    ({"status": "done"}, "Status must be one of"),
    ({"name": "x" * 121}, "at most 120 characters"),
])
def test_project_validation(eng, body, msg):
    base = {"name": f"V {time.time_ns()}", "description": "d", "category": "c", "start_date": "2026-01-01"}
    r = eng.post("/api/projects", json={**base, **body})
    assert r.status_code == 422 and msg in r.text, r.text


def test_project_validation_rejects_huge_and_malformed_input(eng):
    assert eng.post("/api/projects", json={"name": "x" * 10_000}).status_code == 422          # pydantic limit
    r = eng.post("/api/projects", content=b'{"name": "broken"', headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert eng.post("/api/projects", json={"name": ["not", "a", "string"]}).status_code == 422
    assert eng.post("/api/projects", content=b"x" * 70_000, headers={"content-type": "application/json"}).status_code == 413


def test_duplicate_project_name_is_rejected_case_insensitively(eng):
    new_project(eng, "Unique Name")
    r = eng.post("/api/projects", json={"name": "unique name", "description": "d", "category": "c", "start_date": "2026-01-01"})
    assert r.status_code == 409 and "already exists" in r.json()["detail"]


def test_multiple_projects_are_independent(eng):
    a, b = new_project(eng), new_project(eng)
    assert upload(eng, a["id"], "a.csv", CSV).status_code == 201
    assert eng.get(f"/api/projects/{a['id']}").json()["counts"]["datasets"] == 1
    assert eng.get(f"/api/projects/{b['id']}").json()["counts"]["datasets"] == 0
    assert eng.get(f"/api/projects/{b['id']}/files").json() == []


def test_trash_restore_and_purge_project_with_files(eng):
    p = new_project(eng)
    pid = p["id"]
    f = upload(eng, pid, "data.csv", CSV).json()["file"]
    assert (config.PROJECTS_DIR / pid / "files" / f["id"]).exists()
    # purge is refused while the project is not in the trash
    assert eng.post(f"/api/projects/{pid}/purge", json={"confirm_name": p["name"]}).status_code == 409
    assert eng.delete(f"/api/projects/{pid}").status_code == 200
    assert eng.get(f"/api/projects/{pid}").status_code == 404                     # hidden while in the trash
    assert all(x["id"] != pid for x in eng.get("/api/projects").json())
    assert any(x["id"] == pid for x in eng.get("/api/projects?trash=true").json())
    assert (config.PROJECTS_DIR / pid / "files" / f["id"]).exists()              # files kept for recovery
    assert eng.post(f"/api/projects/{pid}/restore").status_code == 200
    assert eng.get(f"/api/projects/{pid}/files/{f['id']}/download").content == CSV
    eng.delete(f"/api/projects/{pid}")
    assert eng.post(f"/api/projects/{pid}/purge", json={"confirm_name": "wrong"}).status_code == 422
    r = eng.post(f"/api/projects/{pid}/purge", json={"confirm_name": p["name"].upper()})
    assert r.status_code == 200 and r.json()["warnings"] == []
    assert not (config.PROJECTS_DIR / pid).exists()
    assert eng.get(f"/api/projects/{pid}").status_code == 404
    assert eng.post(f"/api/projects/{pid}/restore").status_code == 404


def test_name_of_trashed_project_can_be_reused_but_blocks_restore(eng):
    p = new_project(eng, "Reusable")
    eng.delete(f"/api/projects/{p['id']}")
    new_project(eng, "Reusable")
    r = eng.post(f"/api/projects/{p['id']}/restore")
    assert r.status_code == 409 and "already exists" in r.json()["detail"]


def test_repeated_create_and_delete_are_safe(eng):
    """Double-clicks: the second create gets 409, the second delete 404 (already in the trash)."""
    body = {"name": f"Twice {time.time_ns()}", "description": "d", "category": "c", "start_date": "2026-01-01"}
    assert eng.post("/api/projects", json=body).status_code == 201
    assert eng.post("/api/projects", json=body).status_code == 409
    pid = [x for x in eng.get("/api/projects").json() if x["name"] == body["name"]][0]["id"]
    assert eng.delete(f"/api/projects/{pid}").status_code == 200
    assert eng.delete(f"/api/projects/{pid}").status_code == 404


# ================================================================== access control
def test_non_members_cannot_see_or_touch_a_project(eng, other):
    p = new_project(eng)
    f = upload(eng, p["id"], "secret.csv", CSV).json()["file"]
    for path in (f"/api/projects/{p['id']}", f"/api/projects/{p['id']}/files",
                 f"/api/projects/{p['id']}/files/{f['id']}/download", f"/api/projects/{p['id']}/files/{f['id']}/preview",
                 f"/api/projects/{p['id']}/docs", f"/api/projects/{p['id']}/tasks", f"/api/projects/{p['id']}/members"):
        assert other.get(path).status_code == 404, path                            # existence not revealed
    assert other.delete(f"/api/projects/{p['id']}").status_code == 404
    assert upload(other, p["id"], "x.csv", CSV).status_code == 404
    assert all(x["id"] != p["id"] for x in other.get("/api/projects").json())


def test_file_ids_cannot_cross_projects(eng):
    a, b = new_project(eng), new_project(eng)
    fa = upload(eng, a["id"], "a.csv", CSV).json()["file"]
    for method, suffix in (("GET", ""), ("GET", "/download"), ("GET", "/preview"), ("DELETE", ""), ("PATCH", "")):
        r = eng.request(method, f"/api/projects/{b['id']}/files/{fa['id']}{suffix}", json={} if method == "PATCH" else None)
        assert r.status_code == 404, (method, suffix)
    r = eng.put(f"/api/projects/{b['id']}/files/{fa['id']}/content", content=CSV, headers={"X-File-Name": "a.csv"})
    assert r.status_code == 404
    assert eng.get(f"/api/projects/{a['id']}/files/{fa['id']}/download").content == CSV     # untouched


def test_member_roles(eng, other, viewer):
    ensure_user(VIEWER, "viewer")
    p = new_project(eng)
    pid = p["id"]
    # global viewer accounts can only be project viewers
    r = eng.post(f"/api/projects/{pid}/members", json={"email": VIEWER, "role": "editor"})
    assert r.status_code == 422 and "viewer role" in r.json()["detail"]
    assert eng.post(f"/api/projects/{pid}/members", json={"email": VIEWER, "role": "viewer"}).status_code == 201
    assert eng.post(f"/api/projects/{pid}/members", json={"email": OTHER, "role": "viewer"}).status_code == 201
    assert eng.post(f"/api/projects/{pid}/members", json={"email": OTHER, "role": "viewer"}).status_code == 409
    assert eng.post(f"/api/projects/{pid}/members", json={"email": "ghost@test.local", "role": "viewer"}).status_code == 404
    # project viewer (engineer account) can read but not change
    assert other.get(f"/api/projects/{pid}").json()["my_role"] == "viewer"
    r = upload(other, pid, "x.csv", CSV)
    assert r.status_code == 403 and "viewer" in r.json()["detail"]
    assert other.post(f"/api/projects/{pid}/tasks", json={"title": "t"}).status_code == 403
    assert viewer.get(f"/api/projects/{pid}").status_code == 200
    assert viewer.post("/api/projects", json={"name": "v"}).status_code == 403   # global viewer cannot create
    # promote to editor: may upload, may not delete the project or manage members
    uid = [m for m in eng.get(f"/api/projects/{pid}/members").json() if m["email"] == OTHER][0]["user_id"]
    assert eng.patch(f"/api/projects/{pid}/members/{uid}", json={"role": "editor"}).status_code == 200
    assert upload(other, pid, "y.csv", CSV).status_code == 201
    assert other.delete(f"/api/projects/{pid}").status_code == 403
    assert other.post(f"/api/projects/{pid}/members", json={"email": VIEWER, "role": "viewer"}).status_code == 403
    # the last owner cannot be demoted or removed
    me = [m for m in eng.get(f"/api/projects/{pid}/members").json() if m["email"] == ENGINEER][0]["user_id"]
    assert eng.patch(f"/api/projects/{pid}/members/{me}", json={"role": "editor"}).status_code == 409
    assert eng.delete(f"/api/projects/{pid}/members/{me}").status_code == 409
    assert eng.delete(f"/api/projects/{pid}/members/{uid}").status_code == 200
    assert other.get(f"/api/projects/{pid}").status_code == 404


def test_project_writes_need_csrf(eng):
    p = new_project(eng)
    token = eng.headers.pop("X-CSRF-Token")
    assert eng.post("/api/projects", json={"name": "n"}).status_code == 403
    assert upload(eng, p["id"], "a.csv", CSV).status_code == 403
    assert eng.patch(f"/api/projects/{p['id']}", json={"status": "planning"}).status_code == 403
    eng.headers["X-CSRF-Token"] = token


@pytest.mark.parametrize("path", ["/api/projects/bad..id", "/api/projects/x%2F..%2Fy/files",
                                  "/api/projects/PRJ-0000000000", "/api/projects/PRJ-0000000000/files/FIL-0000000000"])
def test_invalid_project_and_file_ids(eng, path):
    assert eng.get(path).status_code in (404, 422)


# ================================================================== uploads: happy paths
def test_csv_upload_profile_preview_download(eng):
    p = new_project(eng)
    r = upload(eng, p["id"], "metrics.csv", CSV)
    assert r.status_code == 201, r.text
    f = r.json()["file"]
    prof = f["profile"]
    assert f["format"] == "CSV" and f["size_bytes"] == len(CSV) and f["kind"] == "dataset"
    assert prof["row_count"] == 3 and prof["row_count_exact"] and prof["column_count"] == 5
    types = {c["name"]: c["type"] for c in prof["columns"]}
    assert types == {"service": "text", "cpu": "number", "latency_ms": "number", "healthy": "boolean", "ts": "datetime"}
    nulls = {c["name"]: c["nulls_in_sample"] for c in prof["columns"]}
    assert nulls["cpu"] == 1 and nulls["latency_ms"] == 1
    pv = eng.get(f"/api/projects/{p['id']}/files/{f['id']}/preview", params={"rows": 2}).json()
    assert pv["columns"] == ["service", "cpu", "latency_ms", "healthy", "ts"] and len(pv["rows"]) == 2
    assert pv["rows"][1][2] is None                                              # empty cell -> null
    d = eng.get(f"/api/projects/{p['id']}/files/{f['id']}/download")
    assert d.content == CSV and d.headers["content-type"] == "application/octet-stream"
    assert d.headers["content-disposition"].startswith("attachment")
    assert "x-content-type-options" in d.headers
    assert str(config.PROJECTS_DIR) not in r.text and "artifacts" not in r.text   # no internal paths leaked
    assert tmp_files_left(p["id"]) == []


def test_other_formats_are_profiled(eng):
    p = new_project(eng)
    pid = p["id"]
    x = upload(eng, pid, "book.xlsx", make_xlsx()).json()
    assert x["file"]["profile"]["row_count"] == 2 and x["file"]["profile"]["sheets"][0]["name"] == "metrics"
    pv = eng.get(f"/api/projects/{pid}/files/{x['file']['id']}/preview").json()
    assert pv["columns"] == ["service", "cpu", "when"] and pv["rows"][0][2].startswith("2026-01-01")
    js = upload(eng, pid, "records.json", json.dumps([{"a": 1, "b": "x"}, {"a": 2, "b": None}]).encode()).json()
    assert js["file"]["profile"]["row_count"] == 2
    nested = upload(eng, pid, "wrapped.json", json.dumps({"data": [{"k": 1}], "meta": {}}).encode()).json()
    assert nested["file"]["profile"]["records_key"] == "data"
    jl = upload(eng, pid, "events.jsonl", b'{"t":1,"s":"a"}\n{"t":2,"s":"b"}\n').json()
    assert jl["file"]["profile"]["row_count"] == 2
    z = upload(eng, pid, "bundle.zip", make_zip({"a.csv": CSV, "docs/readme.txt": b"hi"})).json()
    assert z["file"]["profile"]["entries"] == 2
    assert eng.get(f"/api/projects/{pid}/files/{z['file']['id']}/preview").json()["listing"][0]["name"] == "a.csv"
    tsv = upload(eng, pid, "t.tsv", b"a\tb\n1\t2\n").json()
    assert [c["name"] for c in tsv["file"]["profile"]["columns"]] == ["a", "b"]
    semi = upload(eng, pid, "semicolon.csv", b"a;b;c\n1;2;3\n4;5;6\n").json()
    assert semi["file"]["profile"]["column_count"] == 3                         # delimiter sniffed


def test_parquet_upload_when_pyarrow_loads(eng):
    pa = pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq
    b = io.BytesIO()
    pq.write_table(pa.table({"x": [1, 2, 3], "y": ["a", "b", None]}), b)
    p = new_project(eng)
    r = upload(eng, p["id"], "t.parquet", b.getvalue())
    assert r.status_code == 201 and r.json()["file"]["profile"]["row_count"] == 3
    pv = eng.get(f"/api/projects/{p['id']}/files/{r.json()['file']['id']}/preview").json()
    assert pv["rows"][2] == ["3", None]


def test_resources_images_text_and_links(eng):
    p = new_project(eng)
    pid = p["id"]
    png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (64).to_bytes(4, "big") + (32).to_bytes(4, "big") + b"\x08\x02\x00\x00\x00" + b"\x00" * 20
    img = upload(eng, pid, "arch.png", png, kind="resource", resource_type="diagram").json()["file"]
    assert img["inline_image"] and img["profile"]["width"] == 64 and img["resource_type"] == "diagram"
    raw = eng.get(f"/api/projects/{pid}/files/{img['id']}/raw")
    assert raw.status_code == 200 and raw.headers["content-type"] == "image/png" and raw.headers["content-disposition"].startswith("inline")
    md = upload(eng, pid, "notes.md", "# Title\nçà ok".encode(), kind="resource").json()["file"]
    assert eng.get(f"/api/projects/{pid}/files/{md['id']}/preview").json()["text"].startswith("# Title")
    assert eng.get(f"/api/projects/{pid}/files/{md['id']}/raw").status_code == 415   # not an image
    pdf = upload(eng, pid, "paper.pdf", b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n", kind="resource")
    assert pdf.status_code == 201 and pdf.json()["file"]["previewable"] is False
    nb = upload(eng, pid, "a.ipynb", json.dumps({"cells": [], "metadata": {}}).encode(), kind="resource")
    assert nb.status_code == 201 and nb.json()["file"]["profile"]["cells"] == 0
    link = eng.post(f"/api/projects/{pid}/links", json={"title": "Detection code", "url": "aiops/detection/zscore.py"})
    assert link.status_code == 201 and link.json()["kind"] == "link"
    web = eng.post(f"/api/projects/{pid}/links", json={"title": "RCAEval", "url": "https://github.com/phamquiluan/RCAEval",
                                                        "resource_type": "research_paper"})
    assert web.status_code == 201
    for bad in ("javascript:alert(1)", "../../etc/passwd", "/etc/passwd", "C:\\Windows\\win.ini", "https://x y.com",
                "file:///etc/passwd", "aiops/../../secret"):
        r = eng.post(f"/api/projects/{pid}/links", json={"title": "bad", "url": bad})
        assert r.status_code == 422, bad
    assert eng.get(f"/api/projects/{pid}/files/{link.json()['id']}/download").status_code == 422
    kinds = {f["kind"] for f in eng.get(f"/api/projects/{pid}/files", params={"kind": "resource"}).json()}
    assert kinds == {"resource", "link"}
    assert eng.get(f"/api/projects/{pid}/files", params={"kind": "dataset"}).json() == []


# ================================================================== uploads: deliberate failures
@pytest.mark.parametrize("name,data,kind,status,msg", [
    ("empty.csv", b"", "dataset", 422, "empty"),
    ("blank.csv", b"\n\n  \n", "dataset", 422, "no header"),
    ("program.exe", b"MZ\x90\x00", "resource", 415, "not accepted"),
    ("old.xls", b"\xd0\xcf\x11\xe0", "dataset", 415, ".xlsx"),
    ("diagram.svg", b"<svg onload='alert(1)'/>", "resource", 415, "SVG"),
    ("page.html", b"<script>alert(1)</script>", "resource", 415, "HTML"),
    ("noext", b"a,b\n1,2\n", "dataset", 415, "no extension"),
    ("paper.pdf", b"%PDF-1.4 but cut", "dataset", 415, "not accepted for datasets"),
    ("binary.csv", b"a,b\n\x00\x01\x02", "dataset", 422, "binary"),
    ("fake.png", b"this is not an image", "resource", 422, "does not match"),
    ("fake.zip", b"PK but not really a zip file", "dataset", 422, "not a valid ZIP"),
    ("fake.xlsx", make_zip({"hello.txt": b"x"}), "dataset", 422, "missing xl/workbook.xml"),
    ("broken.json", b'{"a": 1,', "dataset", 422, "not valid JSON"),
    ("broken.jsonl", b"not json\n{\"a\":1}\n", "dataset", 422, "Line 1 is not valid JSON"),
    ("cut.pdf", b"%PDF-1.7\n1 0 obj<<>>", "resource", 422, "incomplete"),
    ("bad.ipynb", b'{"metadata": {}}', "resource", 422, "not a Jupyter notebook"),
])
def test_bad_uploads_are_rejected_and_leave_nothing_behind(eng, name, data, kind, status, msg):
    p = new_project(eng)
    r = upload(eng, p["id"], name, data, kind=kind)
    assert r.status_code == status and msg.lower() in r.json()["detail"].lower(), r.text
    assert eng.get(f"/api/projects/{p['id']}/files").json() == []
    assert tmp_files_left(p["id"]) == []
    files_dir = config.PROJECTS_DIR / p["id"] / "files"
    assert not files_dir.exists() or list(files_dir.iterdir()) == []


def test_corrupted_zip_is_rejected(eng):
    good = make_zip({"a.csv": CSV * 50})
    damaged = bytearray(good)
    damaged[60] ^= 0xFF                                  # flip a byte inside the compressed data
    r = upload(eng, new_project(eng)["id"], "damaged.zip", bytes(damaged))
    assert r.status_code == 422 and "damaged" in r.json()["detail"]
    r = upload(eng, new_project(eng)["id"], "truncated.zip", good[: len(good) // 2])
    assert r.status_code == 422


def test_oversized_upload(eng, monkeypatch):
    p = new_project(eng)
    monkeypatch.setattr(config, "UPLOAD_MAX_BYTES", 1000)
    r = upload(eng, p["id"], "big.csv", b"a,b\n" + b"1,2\n" * 1000)          # Content-Length checked before reading
    assert r.status_code == 413 and "too large" in r.json()["detail"].lower()

    def chunks():                                                             # no Content-Length: checked while streaming
        yield b"a,b\n"
        for _ in range(500):
            yield b"1,2\n"
    r = eng.post(f"/api/projects/{p['id']}/files", params={"kind": "dataset"}, content=chunks(),
                 headers={"X-File-Name": "stream.csv"})
    assert r.status_code == 413 and "larger than the limit" in r.json()["detail"]
    assert tmp_files_left(p["id"]) == []


def test_messy_csvs_are_accepted_with_warnings(eng):
    p = new_project(eng)
    r = upload(eng, p["id"], "header_only.csv", b"a,b,c\n")
    assert r.status_code == 201 and r.json()["file"]["profile"]["row_count"] == 0
    assert any("no data rows" in w for w in r.json()["warnings"])
    r = upload(eng, p["id"], "ragged.csv", b"a,b,c\n1,2,3\n4,5\n6,7,8,9\n,,\nnull,NULL,N/A\n")
    w, prof = r.json()["warnings"], r.json()["file"]["profile"]
    assert r.status_code == 201 and prof["inconsistent_rows"] == 2 and any("different number of fields" in x for x in w)
    assert all(c["nulls_in_sample"] >= 1 for c in prof["columns"])
    pv = eng.get(f"/api/projects/{p['id']}/files/{r.json()['file']['id']}/preview").json()
    assert pv["columns"][-1].startswith("(extra") and all(len(row) == len(pv["columns"]) for row in pv["rows"])
    r = upload(eng, p["id"], "dupcols.csv", b"x,x,\n1,2,3\n")
    assert any("Duplicate column" in x for x in r.json()["warnings"]) and any("no name" in x for x in r.json()["warnings"])
    r = upload(eng, p["id"], "latin1.csv", "name,city\nJosé,Zürich\n".encode("latin-1"))
    assert r.status_code == 201 and any("not UTF-8" in x for x in r.json()["warnings"])
    pv = eng.get(f"/api/projects/{p['id']}/files/{r.json()['file']['id']}/preview").json()
    assert pv["rows"][0] == ["José", "Zürich"]
    r = upload(eng, p["id"], "bom.csv", "\ufeffid,v\n1,2\n".encode("utf-8"))
    assert r.json()["file"]["profile"]["columns"][0]["name"] == "id"           # BOM stripped


def test_duplicate_uploads(eng):
    p = new_project(eng)
    first = upload(eng, p["id"], "m.csv", CSV).json()["file"]
    r = upload(eng, p["id"], "copy-of-m.csv", CSV)
    assert r.status_code == 409 and "same content" in r.json()["detail"] and "m.csv" in r.json()["detail"]
    r = upload(eng, p["id"], "copy-of-m.csv", CSV, allow_duplicate="true")
    assert r.status_code == 201
    other = upload(eng, p["id"], "m.csv", CSV + b"x,1,2,true,2026-01-01\n")      # same name, new content
    assert other.status_code == 201 and other.json()["file"]["name"] == "m (2).csv"
    assert any("saved as" in w for w in other.json()["warnings"])
    assert eng.get(f"/api/projects/{p['id']}/files/{first['id']}/download").content == CSV   # never overwritten
    # the same content in a different project is not a duplicate
    assert upload(eng, new_project(eng)["id"], "m.csv", CSV).status_code == 201


@pytest.mark.parametrize("raw,expected", [
    ("../../../etc/evil.csv", "evil.csv"),
    ("..\\..\\windows\\evil.csv", "evil.csv"),
    ("C:\\Users\\x\\data.csv", "data.csv"),
    ('a<b>:c|d?e*"f.csv', "a_b__c_d_e__f.csv"),
    ("données été 2026 (final) #1.csv", "données été 2026 (final) #1.csv"),
    ("   spaced   name .csv", "spaced name .csv"),
    ("\x00\x1fctrl.csv", "__ctrl.csv"),
])
def test_unsafe_file_names_are_neutralised(eng, raw, expected):
    p = new_project(eng)
    r = upload(eng, p["id"], raw, CSV)
    assert r.status_code == 201, r.text
    f = r.json()["file"]
    assert f["name"] == expected
    stored = list((config.PROJECTS_DIR / p["id"] / "files").iterdir())
    assert [x.name for x in stored] == [f["id"]]                               # stored under the id, inside the project
    d = eng.get(f"/api/projects/{p['id']}/files/{f['id']}/download")
    assert d.content == CSV and "attachment" in d.headers["content-disposition"]


def test_very_long_file_name_is_shortened(eng):
    r = upload(eng, new_project(eng)["id"], "x" * 400 + ".csv", CSV)
    assert r.status_code == 201 and len(r.json()["file"]["name"]) <= 150 and r.json()["file"]["name"].endswith(".csv")


def test_upload_to_category_of_another_project_is_refused(eng):
    a, b = new_project(eng), new_project(eng)
    cat = eng.post(f"/api/projects/{a['id']}/categories", json={"name": "Metrics"}).json()
    r = upload(eng, b["id"], "x.csv", CSV, category_id=cat["id"])
    assert r.status_code == 404 and "Category" in r.json()["detail"]


# ================================================================== file management
def test_categories_metadata_replace_trash_restore_purge(eng):
    p = new_project(eng)
    pid = p["id"]
    cat = eng.post(f"/api/projects/{pid}/categories", json={"name": "Combined metrics", "description": "10 s metrics"})
    assert cat.status_code == 201
    assert eng.post(f"/api/projects/{pid}/categories", json={"name": "combined METRICS"}).status_code == 409
    cid = cat.json()["id"]
    f = upload(eng, pid, "metrics.csv", CSV, category_id=cid).json()["file"]
    assert f["category"] == "Combined metrics"
    assert eng.get(f"/api/projects/{pid}/categories").json()[0]["file_count"] == 1
    r = eng.patch(f"/api/projects/{pid}/files/{f['id']}", json={"description": "All services", "labels": ["raw", "Raw", "v1"],
                                                                  "name": "renamed"})
    assert r.status_code == 200 and r.json()["file"]["labels"] == ["raw", "v1"] and r.json()["file"]["name"] == "renamed.csv"
    assert eng.patch(f"/api/projects/{pid}/files/{f['id']}", json={"labels": ["x" * 41]}).status_code == 422
    # replace keeps the old version in the trash
    new = CSV + b"extra,0.1,1,true,2026-01-02T00:00:00\n"
    r = eng.put(f"/api/projects/{pid}/files/{f['id']}/content", content=new, headers={"X-File-Name": "whatever.csv"})
    assert r.status_code == 200 and r.json()["file"]["version"] == 2 and r.json()["file"]["profile"]["row_count"] == 4
    assert eng.get(f"/api/projects/{pid}/files/{f['id']}/download").content == new
    trash = eng.get(f"/api/projects/{pid}/files", params={"trash": "true"}).json()
    assert len(trash) == 1 and "version 1" in trash[0]["name"]
    assert eng.get(f"/api/projects/{pid}/files/{trash[0]['id']}/download").content == CSV
    assert eng.put(f"/api/projects/{pid}/files/{f['id']}/content", content=new, headers={"X-File-Name": "a.csv"}).status_code == 409
    r = eng.put(f"/api/projects/{pid}/files/{f['id']}/content", content=b"{}", headers={"X-File-Name": "a.json"})
    assert r.status_code == 415 and ".csv" in r.json()["detail"]
    r = eng.put(f"/api/projects/{pid}/files/{f['id']}/content", content=b"\x00\x00", headers={"X-File-Name": "a.csv"})
    assert r.status_code == 422 and eng.get(f"/api/projects/{pid}/files/{f['id']}/download").content == new  # unchanged
    # trash, restore, permanent delete
    assert eng.delete(f"/api/projects/{pid}/files/{f['id']}").status_code == 200
    assert eng.get(f"/api/projects/{pid}/files/{f['id']}/preview").status_code == 200      # still readable from trash view
    assert eng.delete(f"/api/projects/{pid}/files/{f['id']}").status_code == 404           # already in the trash
    assert eng.post(f"/api/projects/{pid}/files/{f['id']}/restore").status_code == 200
    assert eng.delete(f"/api/projects/{pid}/files/{f['id']}/permanent").status_code == 404 # must be in the trash first
    eng.delete(f"/api/projects/{pid}/files/{f['id']}")
    assert eng.delete(f"/api/projects/{pid}/files/{f['id']}/permanent").status_code == 200
    assert not (config.PROJECTS_DIR / pid / "files" / f["id"]).exists()
    # deleting a category keeps its files (uncategorised)
    g = upload(eng, pid, "g.csv", b"a\n1\n", category_id=cid).json()["file"]
    assert eng.delete(f"/api/projects/{pid}/categories/{cid}").status_code == 200
    assert eng.get(f"/api/projects/{pid}/files/{g['id']}").json()["category_id"] is None


def test_stored_file_missing_on_disk(eng):
    p = new_project(eng)
    f = upload(eng, p["id"], "gone.csv", CSV).json()["file"]
    (config.PROJECTS_DIR / p["id"] / "files" / f["id"]).unlink()
    for suffix in ("/download", "/preview"):
        r = eng.get(f"/api/projects/{p['id']}/files/{f['id']}{suffix}")
        assert r.status_code == 404 and "missing" in r.json()["detail"]


def test_project_image(eng):
    p = new_project(eng)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
    r = eng.put(f"/api/projects/{p['id']}/image", content=png, headers={"X-File-Name": "logo.png"})
    assert r.status_code == 200 and eng.get(f"/api/projects/{p['id']}").json()["has_image"]
    g = eng.get(f"/api/projects/{p['id']}/image")
    assert g.content == png and g.headers["content-type"] == "image/png"
    assert eng.put(f"/api/projects/{p['id']}/image", content=b"<svg/>", headers={"X-File-Name": "x.svg"}).status_code == 415
    assert eng.put(f"/api/projects/{p['id']}/image", content=b"nope", headers={"X-File-Name": "x.png"}).status_code == 422
    big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (config.IMAGE_MAX_BYTES + 10)
    assert eng.put(f"/api/projects/{p['id']}/image", content=big, headers={"X-File-Name": "big.png"}).status_code == 413
    assert eng.get(f"/api/projects/{p['id']}/image").content == png                      # old image kept
    assert eng.delete(f"/api/projects/{p['id']}/image").status_code == 200
    assert eng.get(f"/api/projects/{p['id']}/image").status_code == 404


# ================================================================== technologies, tasks, documentation
def test_technologies(eng):
    pid = new_project(eng)["id"]
    r = eng.post(f"/api/projects/{pid}/technologies", json={"name": "FastAPI", "category": "Framework", "version": "0.143",
                                                            "purpose": "REST API"})
    assert r.status_code == 201
    assert eng.post(f"/api/projects/{pid}/technologies", json={"name": "fastapi"}).status_code == 409
    assert eng.post(f"/api/projects/{pid}/technologies", json={"name": "X", "category": "Magic"}).status_code == 422
    tid = r.json()["id"]
    assert eng.patch(f"/api/projects/{pid}/technologies/{tid}", json={"version": "0.144"}).json()["version"] == "0.144"
    assert eng.delete(f"/api/projects/{pid}/technologies/{tid}").status_code == 200
    assert eng.get(f"/api/projects/{pid}/technologies").json() == []


def test_tasks_progress_and_deadlines(eng):
    pid = new_project(eng)["id"]
    today = date.today()
    mk = lambda **kw: eng.post(f"/api/projects/{pid}/tasks", json=kw)  # noqa: E731
    a = mk(title="Overdue", due_date=(today - timedelta(days=2)).isoformat(), priority="high").json()
    b = mk(title="Soon", due_date=(today + timedelta(days=3)).isoformat(), kind="milestone").json()
    mk(title="Later", due_date=(today + timedelta(days=60)).isoformat())
    mk(title="No date")
    for bad in ({"title": ""}, {"title": "x", "priority": "urgent"}, {"title": "x", "status": "done"},
                {"title": "x", "due_date": "tomorrow"}, {"title": "x", "kind": "epic"}):
        assert mk(**bad).status_code == 422, bad
    t = eng.get(f"/api/projects/{pid}/tasks").json()
    sm = t["summary"]
    assert sm["total"] == 4 and sm["percent"] == 0 and sm["overdue"] == [a["id"]] and sm["upcoming"] == [b["id"]]
    r = eng.patch(f"/api/projects/{pid}/tasks/{a['id']}", json={"status": "completed"})
    assert r.json()["completed_at"] is not None
    assert eng.patch(f"/api/projects/{pid}/tasks/{a['id']}", json={"status": "in_progress"}).json()["completed_at"] is None
    eng.patch(f"/api/projects/{pid}/tasks/{a['id']}", json={"status": "completed"})
    sm = eng.get(f"/api/projects/{pid}/tasks").json()["summary"]
    assert sm["percent"] == 25 and sm["overdue"] == [] and sm["completed"] == 1
    assert eng.get(f"/api/projects/{pid}").json()["progress"] == 25
    assert eng.delete(f"/api/projects/{pid}/tasks/{b['id']}").status_code == 200


def test_documentation_versions_conflicts_and_download(eng):
    pid = new_project(eng)["id"]
    d = eng.post(f"/api/projects/{pid}/docs", json={"title": "Architecture", "content": "# v1"}).json()
    assert d["version"] == 1 and d["content"] == "# v1"
    r = eng.patch(f"/api/projects/{pid}/docs/{d['id']}", json={"content": "# v2", "base_version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2
    stale = eng.patch(f"/api/projects/{pid}/docs/{d['id']}", json={"content": "# lost?", "base_version": 1})
    assert stale.status_code == 409 and "changed by" in stale.json()["detail"]
    assert eng.patch(f"/api/projects/{pid}/docs/{d['id']}", json={"content": "x"}).status_code == 422   # base_version required
    revs = eng.get(f"/api/projects/{pid}/docs/{d['id']}/revisions").json()
    assert [r["version"] for r in revs] == [1]
    back = eng.post(f"/api/projects/{pid}/docs/{d['id']}/revisions/{revs[0]['id']}/restore").json()
    assert back["content"] == "# v1" and back["version"] == 3
    dl = eng.get(f"/api/projects/{pid}/docs/{d['id']}/download")
    assert dl.text == "# v1" and "Architecture.md" in dl.headers["content-disposition"]
    big = eng.post(f"/api/projects/{pid}/docs", json={"title": "Big", "content": "x" * 1_000_001})
    assert big.status_code == 413
    ok = eng.post(f"/api/projects/{pid}/docs", json={"title": "Long", "content": "y" * 900_000})  # > 64 kB body limit
    assert ok.status_code == 201
    assert eng.delete(f"/api/projects/{pid}/docs/{d['id']}").status_code == 200
    assert [x["id"] for x in eng.get(f"/api/projects/{pid}/docs", params={"trash": "true"}).json()] == [d["id"]]
    assert eng.post(f"/api/projects/{pid}/docs/{d['id']}/restore").status_code == 200
    unicode_title = eng.post(f"/api/projects/{pid}/docs", json={"title": "Résumé / notes: \"v2\"", "content": "é"}).json()
    dl = eng.get(f"/api/projects/{pid}/docs/{unicode_title['id']}/download")
    assert dl.status_code == 200 and "filename*=UTF-8''" in dl.headers["content-disposition"]


def test_null_values_in_bodies(eng):
    pid = new_project(eng)["id"]
    assert eng.post(f"/api/projects/{pid}/tasks", json={"title": None}).status_code == 422
    assert eng.post(f"/api/projects/{pid}/docs", json={"title": None, "content": None}).status_code == 422
    assert eng.patch(f"/api/projects/{pid}", json={"description": None}).status_code == 422
    assert eng.patch(f"/api/projects/{pid}", json={"end_date": None}).status_code == 200      # optional field cleared


# ================================================================== infrastructure failures
def test_database_unavailable_returns_503(eng, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from aiops.api import projects as api_mod

    def broken():
        raise OperationalError("SELECT 1", {}, Exception("database is locked"))
    monkeypatch.setattr(api_mod, "session_scope", broken)
    r = eng.get("/api/projects/PRJ-0000000000")
    assert r.status_code == 503 and "database" in r.json()["detail"].lower()


def test_api_runs_without_the_analysis_stack(eng, monkeypatch):
    """When pandas & co. cannot be loaded, incident routes answer 503 and the rest keeps working."""
    from aiops.api import main
    real = main.importlib.import_module

    def blocked(name, *a, **kw):
        if name.startswith("aiops.") and name not in ("aiops.api", "aiops.projects"):
            raise ImportError("DLL load failed: blocked by policy (simulated)")
        return real(name, *a, **kw)
    monkeypatch.setattr(main.importlib, "import_module", blocked)
    monkeypatch.setitem(main._ANALYSIS_ERR, "checked", 0.0)
    r = eng.get("/api/cases")
    assert r.status_code == 503 and "simulated" in r.json()["detail"]
    h = eng.get("/api/health").json()
    assert h["status"] == "degraded" and h["analysis"]["available"] is False
    assert eng.get("/api/incidents").status_code == 200                       # stored incidents still readable
    assert eng.get("/api/projects").status_code == 200
