"""File storage, content validation, profiling and preview for the Projects workspace.

Layout (never derived from user input):   artifacts/projects/<PRJ-id>/files/<FIL-id>
                                           artifacts/projects/<PRJ-id>/image
                                           artifacts/projects/<PRJ-id>/tmp/   (uploads in progress)

Only the standard library, openpyxl (pure Python) and, when it loads, pyarrow are
used here. pandas is deliberately not imported, so the workspace keeps working
when the analysis stack cannot be loaded.

Every upload is checked twice: its extension must be on the allow-list, and its
content must match that extension (magic bytes, ZIP structure, decodable text,
parseable JSON, a CSV header, ...). Files that fail are rejected with a message
the user can act on; nothing is stored.
"""
from __future__ import annotations

import codecs
import csv
import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass
from datetime import date, datetime, time as dtime
from pathlib import Path

from aiops import config

SAMPLE_ROWS = 1000          # rows used to infer column types and null counts
PREVIEW_MAX_ROWS = 200
TEXT_PREVIEW_BYTES = 200 * 1024
JSON_FULL_PARSE_MAX = 64 * 1024 * 1024
ZIP_LIST_MAX = 200
CELL_MAX_CHARS = 300
NULL_TOKENS = {"", "na", "n/a", "nan", "null", "none", "nil", "-"}

PROJECT_ID_RE = re.compile(r"^PRJ-[0-9a-f]{10}$")
FILE_ID_RE = re.compile(r"^FIL-[0-9a-f]{10}$")


class UploadError(Exception):
    """A user-facing rejection (status code + message)."""
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class Format:
    label: str
    family: str          # csv tsv json jsonl text ipynb xlsx parquet zip docx pptx pdf image
    dataset: bool        # allowed in the Datasets section (all formats are allowed as resources)
    mime: str = "application/octet-stream"


FORMATS: dict[str, Format] = {
    "csv": Format("CSV", "csv", True, "text/csv"),
    "tsv": Format("TSV", "tsv", True, "text/tab-separated-values"),
    "json": Format("JSON", "json", True, "application/json"),
    "jsonl": Format("JSON Lines", "jsonl", True),
    "ndjson": Format("JSON Lines", "jsonl", True),
    "xlsx": Format("Excel", "xlsx", True),
    "parquet": Format("Parquet", "parquet", True),
    "zip": Format("ZIP archive", "zip", True, "application/zip"),
    "txt": Format("Text", "text", True, "text/plain"),
    "log": Format("Log", "text", True, "text/plain"),
    "md": Format("Markdown", "text", False, "text/markdown"),
    "py": Format("Python", "text", False), "ipynb": Format("Jupyter notebook", "ipynb", False),
    "ts": Format("TypeScript", "text", False), "tsx": Format("TypeScript (React)", "text", False),
    "js": Format("JavaScript", "text", False), "java": Format("Java", "text", False),
    "sql": Format("SQL", "text", False), "yaml": Format("YAML", "text", False), "yml": Format("YAML", "text", False),
    "toml": Format("TOML", "text", False), "ini": Format("INI", "text", False), "cfg": Format("Config", "text", False),
    "xml": Format("XML", "text", False), "drawio": Format("draw.io diagram", "text", False),
    "pdf": Format("PDF", "pdf", False, "application/pdf"),
    "docx": Format("Word document", "docx", False),
    "pptx": Format("PowerPoint", "pptx", False),
    "png": Format("PNG image", "image", False, "image/png"),
    "jpg": Format("JPEG image", "image", False, "image/jpeg"),
    "jpeg": Format("JPEG image", "image", False, "image/jpeg"),
    "gif": Format("GIF image", "image", False, "image/gif"),
    "webp": Format("WebP image", "image", False, "image/webp"),
}
DATASET_EXTS = sorted(e for e, f in FORMATS.items() if f.dataset)
RESOURCE_EXTS = sorted(FORMATS)
IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp"}
_HINT = {"xls": "Save it as .xlsx (Excel Workbook) and upload again.",
         "csv.gz": "Extract the .gz file first, or put it in a .zip archive.",
         "svg": "SVG images can contain scripts; export the diagram as PNG or PDF.",
         "html": "HTML files are not accepted; export as PDF or Markdown."}


# ------------------------------------------------------------------ names and paths
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')


def safe_display_name(raw: str | None, fallback: str = "upload") -> str:
    """A file name that is safe to show and to use in Content-Disposition. Path
    components are dropped ("../../x.csv" -> "x.csv"); it is never used as a path."""
    name = unicodedata.normalize("NFC", raw or "")
    name = re.split(r"[\\/]", name)[-1]                  # keep the last path component only
    name = _BAD_CHARS.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name or set(name) <= {"_", "."}:
        name = fallback
    if len(name) > 150:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:150 - len(ext) - 1] + "." + ext) if dot and len(ext) <= 10 else name[:150]
    return name


def ext_of(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".csv.gz"):
        return "csv.gz"
    return lower.rpartition(".")[2] if "." in lower else ""


def check_extension(name: str, kind: str) -> str:
    ext = ext_of(name)
    allowed = DATASET_EXTS if kind == "dataset" else RESOURCE_EXTS
    if ext not in allowed:
        hint = _HINT.get(ext, f"Allowed here: {', '.join('.' + e for e in allowed)}.")
        shown = f".{ext}" if ext else "no extension"
        raise UploadError(415, f"File type {shown} is not accepted {'for datasets' if kind == 'dataset' else ''}. {hint}".replace("  ", " "))
    return ext


def project_dir(project_id: str) -> Path:
    if not PROJECT_ID_RE.match(project_id):
        raise ValueError("bad project id")
    return config.PROJECTS_DIR / project_id


def blob_path(project_id: str, file_id: str) -> Path:
    if not FILE_ID_RE.match(file_id):
        raise ValueError("bad file id")
    return project_dir(project_id) / "files" / file_id


def image_path(project_id: str) -> Path:
    return project_dir(project_id) / "image"


# ------------------------------------------------------------------ receiving
class Receiver:
    """Writes an incoming upload to a temp file inside the project folder while
    counting bytes (limit) and hashing. Call `cleanup()` on any failure."""

    def __init__(self, project_id: str, max_bytes: int):
        tmp = project_dir(project_id) / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=tmp, prefix="up-")
        self.path = Path(name)
        self._fh = os.fdopen(fd, "wb")
        self.size = 0
        self.max_bytes = max_bytes
        self._sha = hashlib.sha256()

    def write(self, chunk: bytes) -> None:
        self.size += len(chunk)
        if self.size > self.max_bytes:
            raise UploadError(413, f"The file is larger than the limit of {self.max_bytes // (1024 * 1024)} MB.")
        self._fh.write(chunk)
        self._sha.update(chunk)

    def finish(self) -> str:
        self._fh.close()
        if self.size == 0:
            raise UploadError(422, "The file is empty (0 bytes).")
        return self._sha.hexdigest()

    def cleanup(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass
        self.path.unlink(missing_ok=True)


def commit(tmp: Path, dest: Path) -> None:
    """Atomic move into place (same volume). Refuses to overwrite."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise UploadError(409, "Internal storage conflict; please retry.")
    os.replace(tmp, dest)


def remove_project_dir(project_id: str) -> None:
    d = project_dir(project_id)
    if d.exists():
        shutil.rmtree(d)


# ------------------------------------------------------------------ helpers
def _sniff_text_encoding(path: Path) -> tuple[str, list[str]]:
    """'utf-8-sig' / 'utf-8', or 'latin-1' with a warning. Raises for binary content."""
    with open(path, "rb") as f:
        head = f.read(1024 * 1024)
    if b"\x00" in head:
        raise UploadError(422, "The file contains binary data, not text. Check that the file type matches its extension.")
    enc = "utf-8-sig" if head.startswith(codecs.BOM_UTF8) else "utf-8"
    dec = codecs.getincrementaldecoder(enc)("strict")
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                dec.decode(chunk)
            dec.decode(b"", final=True)
        return enc, []
    except UnicodeDecodeError:
        return "latin-1", ["The file is not UTF-8; it was read as Latin-1 (Western European). Special characters may look wrong."]


def _cell(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, (datetime, date, dtime)):
        v = v.isoformat()
    elif isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return None
    elif isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    s = str(v)
    return s if len(s) <= CELL_MAX_CHARS else s[:CELL_MAX_CHARS] + "…"


_INT = re.compile(r"^[+-]?\d+$")
_FLOAT = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$")


def _value_type(v) -> str | None:
    """Type of one sample value; None = null."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return None if v != v else "number"
    if isinstance(v, (datetime, date)):
        return "datetime"
    if isinstance(v, (dict, list)):
        return "object"
    s = str(v).strip()
    if s.lower() in NULL_TOKENS:
        return None
    if _INT.match(s):
        return "integer"
    if _FLOAT.match(s):
        return "number"
    if s.lower() in ("true", "false"):
        return "boolean"
    if _DATE.match(s):
        return "datetime"
    return "text"


def _column_type(types: set[str]) -> str:
    if not types:
        return "empty"
    if len(types) == 1:
        return next(iter(types))
    if types <= {"integer", "number"}:
        return "number"
    return "mixed"


def _table_profile(header: list[str], rows: list[list], row_count: int | None, exact: bool, **extra) -> dict:
    cols = []
    for i, name in enumerate(header):
        types, nulls = set(), 0
        for r in rows:
            t = _value_type(r[i] if i < len(r) else None)
            if t is None:
                nulls += 1
            else:
                types.add(t)
        cols.append({"name": name, "type": _column_type(types), "nulls_in_sample": nulls})
    return {"type": "table", "columns": cols, "column_count": len(header), "row_count": row_count,
            "row_count_exact": exact, "sample_size": len(rows), **extra}


def _header_warnings(header: list[str]) -> list[str]:
    w = []
    if any(not h.strip() for h in header):
        w.append("Some columns have no name in the header row.")
    seen, dup = set(), set()
    for h in header:
        (dup if h in seen else seen).add(h)
    if dup:
        w.append(f"Duplicate column names: {', '.join(sorted(dup)[:5])}.")
    return w


# ------------------------------------------------------------------ validation + profile per family
def _profile_csv(path: Path, size: int, delimiter: str) -> tuple[dict, list[str]]:
    enc, warnings = _sniff_text_encoding(path)
    with open(path, encoding=enc, newline="") as f:
        head = f.read(64 * 1024)
    if delimiter == ",":
        try:
            delimiter = csv.Sniffer().sniff(head, delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    exact = size <= config.PROFILE_EXACT_MAX_BYTES
    sample, header, data_rows, bad_rows, empty = [], None, 0, 0, 0
    try:
        with open(path, encoding=enc, newline="") as f:
            reader = csv.reader(f, delimiter=delimiter)
            for row in reader:
                if header is None:
                    if not any(c.strip() for c in row):
                        continue                       # leading blank lines
                    header = [c.strip() for c in row]
                    continue
                if not any(c.strip() for c in row):
                    empty += 1
                    continue
                data_rows += 1
                if len(row) != len(header):
                    bad_rows += 1
                if len(sample) < SAMPLE_ROWS:
                    sample.append(row)
                if not exact and data_rows >= SAMPLE_ROWS:
                    break
    except csv.Error as e:
        raise UploadError(422, f"The CSV file could not be parsed: {e}.")
    if header is None:
        raise UploadError(422, "The CSV file has no header row (it is empty or contains only blank lines).")
    warnings += _header_warnings(header)
    if not exact:
        with open(path, "rb") as f:
            lines = sum(chunk.count(b"\n") for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""))
        data_rows = max(lines - 1, 0)
        warnings.append("Row count is estimated from the number of lines (file larger than "
                        f"{config.PROFILE_EXACT_MAX_BYTES // (1024 * 1024)} MB).")
    if data_rows == 0:
        warnings.append("The file has a header but no data rows.")
    if bad_rows:
        scope = "rows" if exact else f"of the first {SAMPLE_ROWS} rows"
        warnings.append(f"{bad_rows} {scope} have a different number of fields than the header ({len(header)}).")
    return _table_profile(header, sample, data_rows, exact, encoding=enc, delimiter=delimiter,
                          inconsistent_rows=bad_rows), warnings


def _records_profile(records: list, total: int, exact: bool = True) -> dict:
    header: list[str] = []
    for r in records[:SAMPLE_ROWS]:
        for k in r:
            if k not in header:
                header.append(str(k))
    rows = [[r.get(k) for k in header] for r in records[:SAMPLE_ROWS]]
    return _table_profile(header, rows, total, exact)


def _profile_json(path: Path, size: int) -> tuple[dict, list[str]]:
    enc, warnings = _sniff_text_encoding(path)
    if size > JSON_FULL_PARSE_MAX:
        with open(path, encoding=enc) as f:
            first = f.read(4096).lstrip()[:1]
        if first not in ("{", "["):
            raise UploadError(422, "The file is not valid JSON (it must start with { or [).")
        return {"type": "json", "note": "Large file: only the start was checked."}, warnings
    try:
        with open(path, encoding=enc) as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise UploadError(422, f"The file is not valid JSON: {e.msg} at line {e.lineno}, column {e.colno}.")
    if isinstance(data, list):
        recs = [r for r in data if isinstance(r, dict)]
        if data and len(recs) == len(data):
            return _records_profile(data, len(data)), warnings
        return {"type": "json", "top_level": "array", "items": len(data)}, warnings
    if isinstance(data, dict):
        for k, v in data.items():                    # {"data": [ {...}, ... ]}
            if isinstance(v, list) and v and all(isinstance(r, dict) for r in v[:50]):
                prof = _records_profile(v, len(v))
                prof["records_key"] = k
                return prof, warnings
        return {"type": "json", "top_level": "object", "keys": list(map(str, data))[:100]}, warnings
    return {"type": "json", "top_level": type(data).__name__}, warnings


def _iter_jsonl(path: Path, enc: str):
    with open(path, encoding=enc) as f:
        for no, line in enumerate(f, 1):
            if line.strip():
                yield no, line


def _profile_jsonl(path: Path, size: int) -> tuple[dict, list[str]]:
    enc, warnings = _sniff_text_encoding(path)
    records, total, bad, first_checked = [], 0, 0, False
    for no, line in _iter_jsonl(path, enc):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            if not first_checked:
                raise UploadError(422, f"Line {no} is not valid JSON ({e.msg}); expected one JSON object per line.")
            bad += 1
            continue
        first_checked = True
        total += 1
        if isinstance(obj, dict) and len(records) < SAMPLE_ROWS:
            records.append(obj)
    if total == 0:
        raise UploadError(422, "The file contains no JSON records.")
    if bad:
        warnings.append(f"{bad} lines are not valid JSON and were skipped in the profile.")
    return (_records_profile(records, total) if records else {"type": "json", "records": total}), warnings


def _open_zip(path: Path, what: str) -> zipfile.ZipFile:
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise UploadError(422, f"The file is not a valid {what} (damaged or not a ZIP-based file).")
    return z


def _test_zip(z: zipfile.ZipFile, what: str) -> None:
    try:
        bad = z.testzip()
    except (zipfile.BadZipFile, EOFError, OSError, zlib.error) as e:
        raise UploadError(422, f"The {what} is damaged: {e}.")
    except RuntimeError as e:                         # encrypted entries
        raise UploadError(422, f"The {what} cannot be checked: {e}.")
    if bad:
        raise UploadError(422, f"The {what} is damaged (checksum error in '{safe_display_name(bad)}').")


def _profile_zip(path: Path) -> tuple[dict, list[str]]:
    with _open_zip(path, "ZIP archive") as z:
        infos = z.infolist()
        if any(i.flag_bits & 0x1 for i in infos):
            raise UploadError(422, "Password-protected ZIP archives are not accepted.")
        _test_zip(z, "ZIP archive")
        warnings = []
        total = sum(i.file_size for i in infos)
        packed = sum(i.compress_size for i in infos) or 1
        if any(i.filename.startswith(("/", "\\")) or ".." in re.split(r"[\\/]", i.filename) for i in infos):
            warnings.append("Some entries have unsafe paths (absolute or '..'). The archive is stored as is and never extracted on the server.")
        if total > 1024 ** 3 and total / packed > 100:
            warnings.append("Very high compression ratio; extract with care.")
        if not infos:
            warnings.append("The archive is empty.")
        files = [i for i in infos if not i.is_dir()]
        return {"type": "archive", "entries": len(files), "uncompressed_bytes": total,
                "listing": [{"name": i.filename, "size": i.file_size} for i in files[:ZIP_LIST_MAX]]}, warnings


_OOXML = {"xlsx": ("xl/workbook.xml", "Excel workbook"), "docx": ("word/document.xml", "Word document"),
          "pptx": ("ppt/presentation.xml", "PowerPoint file")}


def _check_ooxml(path: Path, family: str) -> None:
    member, what = _OOXML[family]
    with _open_zip(path, what) as z:
        if member not in z.namelist():
            raise UploadError(422, f"The file is not a valid {what} (missing {member}).")
        _test_zip(z, what)


def _load_workbook(path: Path):
    """openpyxl checks the file *name* for .xlsx; stored files are named by id, so pass a handle."""
    import openpyxl
    fh = open(path, "rb")
    try:
        wb = openpyxl.load_workbook(fh, read_only=True, data_only=True)
    except Exception:
        fh.close()
        raise
    wb._aiops_handle = fh                             # closed together with the workbook (see _close_workbook)
    return wb


def _close_workbook(wb) -> None:
    wb.close()
    wb._aiops_handle.close()


def _profile_xlsx(path: Path) -> tuple[dict, list[str]]:
    _check_ooxml(path, "xlsx")
    try:
        wb = _load_workbook(path)
    except Exception as e:                            # openpyxl raises many types for broken files
        raise UploadError(422, f"The Excel workbook could not be read: {type(e).__name__}.")
    try:
        sheets = [{"name": ws.title, "rows": ws.max_row, "columns": ws.max_column} for ws in wb.worksheets]
        if not sheets:
            raise UploadError(422, "The workbook has no worksheets.")
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        header = None
        for row in it:
            if row and any(c is not None and str(c).strip() for c in row):
                header = [_cell(c) or "" for c in row]
                break
        warnings = []
        if header is None:
            return {"type": "table", "columns": [], "column_count": 0, "row_count": 0, "row_count_exact": True,
                    "sample_size": 0, "sheets": sheets}, ["The first worksheet is empty."]
        sample = []
        for row in it:
            if len(sample) >= SAMPLE_ROWS:
                break
            sample.append(list(row))
        data_rows = max((ws.max_row or 1) - 1, 0)
        warnings += _header_warnings(header)
        return _table_profile(header, sample, data_rows, True, sheets=sheets, sheet=ws.title), warnings
    finally:
        _close_workbook(wb)


def _pyarrow_parquet():
    try:
        import pyarrow.parquet as pq
        return pq
    except ImportError:
        return None


def _profile_parquet(path: Path, size: int) -> tuple[dict, list[str]]:
    with open(path, "rb") as f:
        head = f.read(4)
        f.seek(max(size - 4, 0))
        tail = f.read(4)
    if head != b"PAR1" or tail != b"PAR1":
        raise UploadError(422, "The file is not a valid Parquet file (missing PAR1 markers).")
    pq = _pyarrow_parquet()
    if pq is None:
        return {"type": "table", "note": "Parquet details unavailable: pyarrow could not be loaded on this server."}, []
    try:
        pf = pq.ParquetFile(path)
    except Exception as e:
        raise UploadError(422, f"The Parquet file could not be read: {type(e).__name__}.")
    header = list(pf.schema_arrow.names)
    rows = []
    for batch in pf.iter_batches(batch_size=SAMPLE_ROWS):
        rows = [[r.get(c) for c in header] for r in batch.to_pylist()]
        break
    prof = _table_profile(header, rows, pf.metadata.num_rows, True)
    for c, t in zip(prof["columns"], pf.schema_arrow.types):
        c["storage_type"] = str(t)
    return prof, []


_MAGIC = {"png": [b"\x89PNG\r\n\x1a\n"], "jpg": [b"\xff\xd8\xff"], "jpeg": [b"\xff\xd8\xff"],
          "gif": [b"GIF87a", b"GIF89a"]}


def _profile_image(path: Path, ext: str) -> tuple[dict, list[str]]:
    with open(path, "rb") as f:
        head = f.read(32)
    ok = head[:4] == b"RIFF" and head[8:12] == b"WEBP" if ext == "webp" else any(head.startswith(m) for m in _MAGIC[ext])
    if not ok:
        raise UploadError(422, f"The file is not a valid {FORMATS[ext].label} (content does not match the extension).")
    prof = {"type": "image", "mime": FORMATS[ext].mime}
    if ext == "png" and head[12:16] == b"IHDR":
        prof["width"], prof["height"] = struct.unpack(">II", head[16:24])
    return prof, []


def _profile_pdf(path: Path, size: int) -> tuple[dict, list[str]]:
    with open(path, "rb") as f:
        head = f.read(1024)
        f.seek(max(size - 2048, 0))
        tail = f.read()
    if b"%PDF-" not in head:
        raise UploadError(422, "The file is not a valid PDF (missing %PDF header).")
    if b"%%EOF" not in tail:
        raise UploadError(422, "The PDF is incomplete or damaged (missing end-of-file marker).")
    return {"type": "document"}, []


def _profile_text(path: Path, family: str) -> tuple[dict, list[str]]:
    enc, warnings = _sniff_text_encoding(path)
    lines = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            lines += chunk.count(b"\n")
    if family == "ipynb":
        try:
            with open(path, encoding=enc) as f:
                nb = json.load(f)
        except json.JSONDecodeError as e:
            raise UploadError(422, f"The notebook is not valid JSON: {e.msg} at line {e.lineno}.")
        if not isinstance(nb, dict) or not isinstance(nb.get("cells"), list):
            raise UploadError(422, "The file is not a Jupyter notebook (no 'cells' list).")
        return {"type": "notebook", "cells": len(nb["cells"]), "encoding": enc}, warnings
    return {"type": "text", "lines": lines + 1, "encoding": enc}, warnings


def validate_and_profile(path: Path, ext: str, size: int) -> tuple[dict, list[str]]:
    """Checks that the content matches the extension; returns (profile, warnings).
    Raises UploadError for anything that must not be stored."""
    fam = FORMATS[ext].family
    if fam == "csv":
        return _profile_csv(path, size, ",")
    if fam == "tsv":
        return _profile_csv(path, size, "\t")
    if fam == "json":
        return _profile_json(path, size)
    if fam == "jsonl":
        return _profile_jsonl(path, size)
    if fam == "xlsx":
        return _profile_xlsx(path)
    if fam in ("docx", "pptx"):
        _check_ooxml(path, fam)
        return {"type": "document"}, []
    if fam == "zip":
        return _profile_zip(path)
    if fam == "parquet":
        return _profile_parquet(path, size)
    if fam == "image":
        return _profile_image(path, ext)
    if fam == "pdf":
        return _profile_pdf(path, size)
    return _profile_text(path, fam)


def validate_image(path: Path, ext: str) -> str:
    """Cover images: PNG/JPEG/WebP/GIF only. Returns the MIME type."""
    if ext not in IMAGE_EXTS:
        raise UploadError(415, "Project images must be PNG, JPEG, GIF or WebP.")
    _profile_image(path, ext)
    return FORMATS[ext].mime


# ------------------------------------------------------------------ preview
def preview(path: Path, ext: str, profile: dict, rows: int = 50, sheet: str | None = None) -> dict:
    rows = max(1, min(rows, PREVIEW_MAX_ROWS))
    fam = FORMATS.get(ext, Format("", "other", False)).family
    if fam in ("csv", "tsv"):
        enc = profile.get("encoding", "utf-8")
        delim = profile.get("delimiter", "," if fam == "csv" else "\t")
        out, header = [], None
        with open(path, encoding=enc, errors="replace", newline="") as f:
            for row in csv.reader(f, delimiter=delim):
                if header is None:
                    if any(c.strip() for c in row):
                        header = [c.strip() for c in row]
                    continue
                if not any(c.strip() for c in row):
                    continue
                out.append([_cell(c if c.strip().lower() not in NULL_TOKENS else None) for c in row])
                if len(out) >= rows:
                    break
        return _table(header or [], out, profile)
    if fam in ("json", "jsonl"):
        if profile.get("type") == "table":
            header = [c["name"] for c in profile["columns"]]
            recs = []
            if fam == "jsonl":
                for _, line in _iter_jsonl(path, profile.get("encoding", "utf-8")):
                    try:
                        o = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(o, dict):
                        recs.append(o)
                    if len(recs) >= rows:
                        break
            else:
                with open(path, encoding="utf-8-sig", errors="replace") as f:
                    data = json.load(f)
                recs = data[profile["records_key"]] if "records_key" in profile else data
                recs = [r for r in recs[:rows] if isinstance(r, dict)]
            return _table(header, [[_cell(r.get(h)) for h in header] for r in recs], profile)
        return _text_preview(path, profile)
    if fam == "xlsx":
        wb = _load_workbook(path)
        try:
            ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb.worksheets[0]
            header, out = None, []
            for row in ws.iter_rows(values_only=True):
                if header is None:
                    if row and any(c is not None and str(c).strip() for c in row):
                        header = [_cell(c) or "" for c in row]
                    continue
                out.append([_cell(c) for c in row])
                if len(out) >= rows:
                    break
            res = _table(header or [], out, profile)
            res["sheet"], res["sheets"] = ws.title, wb.sheetnames
            return res
        finally:
            _close_workbook(wb)
    if fam == "parquet":
        pq = _pyarrow_parquet()
        if pq is None:
            return {"type": "none", "message": "Parquet preview is unavailable: pyarrow could not be loaded on this server."}
        pf = pq.ParquetFile(path)
        header = list(pf.schema_arrow.names)
        for batch in pf.iter_batches(batch_size=rows):
            return _table(header, [[_cell(r.get(c)) for c in header] for r in batch.to_pylist()], profile)
        return _table(header, [], profile)
    if fam == "zip":
        return {"type": "archive", "entries": profile.get("entries"), "uncompressed_bytes": profile.get("uncompressed_bytes"),
                "listing": profile.get("listing", [])}
    if fam == "image":
        return {"type": "image", "mime": FORMATS[ext].mime}
    if fam in ("text", "ipynb"):
        return _text_preview(path, profile)
    return {"type": "none", "message": "No preview for this file type. Download it to open it."}


def _table(header: list, rows: list, profile: dict) -> dict:
    width = max([len(header)] + [len(r) for r in rows]) if (header or rows) else 0
    header = list(header) + [f"(extra {i + 1})" for i in range(width - len(header))]
    return {"type": "table", "columns": header, "rows": [r + [None] * (width - len(r)) for r in rows],
            "column_info": profile.get("columns", []), "row_count": profile.get("row_count"),
            "row_count_exact": profile.get("row_count_exact", True)}


def _text_preview(path: Path, profile: dict) -> dict:
    with open(path, "rb") as f:
        raw = f.read(TEXT_PREVIEW_BYTES + 1)
    text = raw[:TEXT_PREVIEW_BYTES].decode(profile.get("encoding", "utf-8"), errors="replace")
    return {"type": "text", "text": text, "truncated": len(raw) > TEXT_PREVIEW_BYTES}
