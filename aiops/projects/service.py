"""Projects workspace: permissions, CRUD and serialisation (no web framework code).

Access model
  * A project is visible only to its members; anyone else gets "not found", so
    the existence of a project is not revealed.
  * Project roles: owner (everything, incl. delete and members), editor (content),
    viewer (read). Changing anything also needs the global role `engineer`.
  * Every child record (file, category, task, document, ...) is always looked up
    together with its project id, so an id from another project is "not found".
"""
from __future__ import annotations

import re
import secrets
import time
from datetime import date, timedelta

from sqlalchemy import func, select

from aiops.auth.service import CurrentUser, normalize_email
from aiops.db.audit import audit
from aiops.db.models import (ProjectCategoryRow, ProjectDocRevisionRow, ProjectDocRow, ProjectFileRow,
                             ProjectMemberRow, ProjectRow, ProjectTaskRow, ProjectTechnologyRow, UserRow)
from aiops.projects import storage

PROJECT_ROLES = ("owner", "editor", "viewer")
STATUSES = ("planning", "active", "on_hold", "completed")
TASK_STATUSES = ("pending", "in_progress", "completed")
PRIORITIES = ("low", "medium", "high", "critical")
TASK_KINDS = ("task", "milestone")
RESOURCE_TYPES = ("source_code", "dataset", "documentation", "research_paper", "diagram", "report", "presentation", "other")
TECH_CATEGORIES = ("Language", "Framework", "Library", "Machine learning", "Database", "Frontend", "Infrastructure",
                   "Tool", "Service", "Other")
REVISIONS_KEPT = 20
UPCOMING_DAYS = 14
MAX_DOC_CHARS = 1_000_000
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REPO_PATH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-/]{0,299}$")


class ProjectError(Exception):
    """Maps to an HTTP error response (status + user-facing message)."""
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def not_found(what: str = "Project") -> ProjectError:
    return ProjectError(404, f"{what} not found.")


def new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(5)}"


def check_date(value: str | None, field: str, required: bool = False) -> str | None:
    if value in (None, ""):
        if required:
            raise ProjectError(422, f"{field} is required.")
        return None
    if not _DATE.match(value):
        raise ProjectError(422, f"{field} must be a date like 2026-11-27.")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ProjectError(422, f"{field} is not a valid date.")
    return value


def clean_text(value: str | None, field: str, max_len: int, required: bool = False) -> str:
    v = (value or "").strip()
    if required and not v:
        raise ProjectError(422, f"{field} is required.")
    if len(v) > max_len:
        raise ProjectError(422, f"{field} must be at most {max_len} characters.")
    return v


# ------------------------------------------------------------------ access
def access(s, user: CurrentUser, project_id: str, need: str = "read", trash: bool = False) -> tuple[ProjectRow, str]:
    """(project, my role) or ProjectError. need: read | edit | owner. trash=True
    allows projects in the trash (restore / purge / trash listing)."""
    p = s.get(ProjectRow, project_id)
    m = s.scalar(select(ProjectMemberRow).where(ProjectMemberRow.project_id == project_id,
                                                ProjectMemberRow.user_id == user.id)) if p else None
    if p is None or m is None or (p.deleted_at is not None and not trash):
        raise not_found()
    if need != "read" and user.role != "engineer":
        raise ProjectError(403, f"Your account role ({user.role}) can view projects but cannot change them.")
    if need == "edit" and m.role not in ("owner", "editor"):
        raise ProjectError(403, "You can view this project but not edit it (project role: viewer).")
    if need == "owner" and m.role != "owner":
        raise ProjectError(403, "Only a project owner can do this.")
    return p, m.role


def touch(p: ProjectRow) -> None:
    p.updated_at = time.time()


# ------------------------------------------------------------------ serialisation
def _counts(s, project_ids: list[str]) -> dict[str, dict]:
    out = {pid: {"datasets": 0, "files": 0, "links": 0, "tasks": 0, "tasks_done": 0, "docs": 0} for pid in project_ids}
    if not project_ids:
        return out
    for pid, kind, n in s.execute(select(ProjectFileRow.project_id, ProjectFileRow.kind, func.count())
                                  .where(ProjectFileRow.project_id.in_(project_ids), ProjectFileRow.deleted_at.is_(None))
                                  .group_by(ProjectFileRow.project_id, ProjectFileRow.kind)):
        out[pid][{"dataset": "datasets", "resource": "files", "link": "links"}[kind]] = n
    for pid, st, n in s.execute(select(ProjectTaskRow.project_id, ProjectTaskRow.status, func.count())
                                .where(ProjectTaskRow.project_id.in_(project_ids))
                                .group_by(ProjectTaskRow.project_id, ProjectTaskRow.status)):
        out[pid]["tasks"] += n
        if st == "completed":
            out[pid]["tasks_done"] += n
    for pid, n in s.execute(select(ProjectDocRow.project_id, func.count())
                            .where(ProjectDocRow.project_id.in_(project_ids), ProjectDocRow.deleted_at.is_(None))
                            .group_by(ProjectDocRow.project_id)):
        out[pid]["docs"] = n
    return out


def project_out(p: ProjectRow, role: str, counts: dict, technologies: list[str], full: bool = False) -> dict:
    d = {"id": p.id, "name": p.name, "description": p.description, "category": p.category, "status": p.status,
         "start_date": p.start_date, "end_date": p.end_date, "has_image": p.image_mime is not None,
         "created_by": p.created_by, "created_at": p.created_at, "updated_at": p.updated_at,
         "deleted_at": p.deleted_at, "my_role": role, "technologies": technologies, "counts": counts,
         "progress": round(100 * counts["tasks_done"] / counts["tasks"]) if counts["tasks"] else None,
         "kind": p.kind or "general", "dataset_family": p.dataset_family, "dataset_variant": p.dataset_variant,
         "application": p.application, "modalities": p.modalities or [], "processing_status": p.processing_status,
         "dataset_stats": p.dataset_stats or {}}
    if full:
        d.update(objective=p.objective, scope=p.scope, notes=p.notes)
    return d


def _tech_names(s, project_ids: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {pid: [] for pid in project_ids}
    for pid, name in s.execute(select(ProjectTechnologyRow.project_id, ProjectTechnologyRow.name)
                               .where(ProjectTechnologyRow.project_id.in_(project_ids))
                               .order_by(ProjectTechnologyRow.created_at)):
        out[pid].append(name)
    return out


def file_out(f: ProjectFileRow, categories: dict[str, str] | None = None) -> dict:
    fmt = storage.FORMATS.get(f.ext)
    return {"id": f.id, "kind": f.kind, "name": f.display_name, "ext": f.ext, "format": fmt.label if fmt else (f.ext.upper() or "Link"),
            "size_bytes": f.size_bytes, "category_id": f.category_id,
            "category": (categories or {}).get(f.category_id) if f.category_id else None,
            "resource_type": f.resource_type, "url": f.url, "description": f.description, "labels": f.labels or [],
            "profile": f.profile or {}, "version": f.version, "uploaded_by": f.uploaded_by, "uploaded_at": f.uploaded_at,
            "updated_at": f.updated_at, "deleted_at": f.deleted_at,
            "previewable": f.kind != "link" and f.ext in storage.FORMATS and storage.FORMATS[f.ext].family not in ("pdf", "docx", "pptx"),
            "inline_image": f.ext in storage.IMAGE_EXTS}


def task_out(t: ProjectTaskRow) -> dict:
    return {"id": t.id, "title": t.title, "description": t.description, "kind": t.kind, "priority": t.priority,
            "status": t.status, "due_date": t.due_date, "completed_at": t.completed_at, "created_by": t.created_by,
            "created_at": t.created_at, "updated_at": t.updated_at}


def doc_out(d: ProjectDocRow, content: bool = False) -> dict:
    out = {"id": d.id, "title": d.title, "version": d.version, "created_by": d.created_by, "created_at": d.created_at,
           "updated_by": d.updated_by, "updated_at": d.updated_at, "deleted_at": d.deleted_at, "size": len(d.content or "")}
    if content:
        out["content"] = d.content
    return out


def tech_out(t: ProjectTechnologyRow) -> dict:
    return {"id": t.id, "name": t.name, "category": t.category, "version": t.version, "purpose": t.purpose}


def category_out(c: ProjectCategoryRow, n: int = 0) -> dict:
    return {"id": c.id, "name": c.name, "description": c.description, "file_count": n}


# ------------------------------------------------------------------ projects
def list_projects(s, user: CurrentUser, trash: bool = False) -> list[dict]:
    rows = s.execute(select(ProjectRow, ProjectMemberRow.role)
                     .join(ProjectMemberRow, ProjectMemberRow.project_id == ProjectRow.id)
                     .where(ProjectMemberRow.user_id == user.id,
                            ProjectRow.deleted_at.is_not(None) if trash else ProjectRow.deleted_at.is_(None))
                     .order_by(ProjectRow.updated_at.desc())).all()
    if trash:
        rows = [(p, r) for p, r in rows if r == "owner"]   # only owners can restore or purge
    ids = [p.id for p, _ in rows]
    counts, techs = _counts(s, ids), _tech_names(s, ids)
    return [project_out(p, r, counts[p.id], techs[p.id]) for p, r in rows]


def get_project(s, user: CurrentUser, project_id: str) -> dict:
    p, role = access(s, user, project_id)
    return project_out(p, role, _counts(s, [p.id])[p.id], _tech_names(s, [p.id])[p.id], full=True)


def _apply_fields(p: ProjectRow, data: dict, creating: bool) -> None:
    def has(k):
        return creating or k in data
    if has("name"):
        p.name = clean_text(data.get("name"), "Project name", 120, required=True)
    if has("description"):
        p.description = clean_text(data.get("description"), "Description", 2000, required=True)
    for k, label in (("objective", "Objective"), ("scope", "Scope"), ("notes", "Notes")):
        if has(k):
            setattr(p, k, clean_text(data.get(k), label, 5000))
    if has("category"):
        p.category = clean_text(data.get("category"), "Category", 60, required=True)
    if has("status"):
        st = data.get("status") or "planning"
        if st not in STATUSES:
            raise ProjectError(422, f"Status must be one of: {', '.join(STATUSES)}.")
        p.status = st
    if has("start_date"):
        p.start_date = check_date(data.get("start_date"), "Start date", required=True)
    if has("end_date"):
        p.end_date = check_date(data.get("end_date"), "End date")
    if p.end_date and p.start_date and p.end_date < p.start_date:
        raise ProjectError(422, "End date must not be before the start date.")


def _name_free(s, name: str, except_id: str | None = None) -> None:
    other = s.scalar(select(ProjectRow).where(ProjectRow.name_key == name.lower()))
    if other is not None and other.id != except_id:
        raise ProjectError(409, f'A project named "{other.name}" already exists. Choose a different name.')


def create_project(s, user: CurrentUser, data: dict) -> ProjectRow:
    now = time.time()
    p = ProjectRow(id=new_id("PRJ"), created_by=user.email, created_at=now, updated_at=now, objective="", scope="", notes="")
    _apply_fields(p, data, creating=True)
    _name_free(s, p.name)
    p.name_key = p.name.lower()
    s.add(p)
    s.add(ProjectMemberRow(project_id=p.id, user_id=user.id, role="owner", added_at=now))
    for name in (data.get("technologies") or [])[:50]:
        if str(name).strip():
            add_technology(s, p, {"name": str(name)}, quiet=True)
    s.flush()
    audit(s, None, user.email, "project_created", project_id=p.id, name=p.name)
    return p


def update_project(s, user: CurrentUser, p: ProjectRow, data: dict) -> None:
    _apply_fields(p, data, creating=False)
    if "name" in data:
        _name_free(s, p.name, except_id=p.id)
        p.name_key = p.name.lower()
    touch(p)
    audit(s, None, user.email, "project_updated", project_id=p.id, fields=sorted(data))


def trash_project(s, user: CurrentUser, p: ProjectRow) -> None:
    if p.kind == "original":
        raise ProjectError(403, "The original AI Incident Response project cannot be deleted from the dashboard.")
    p.deleted_at = time.time()
    p.name_key = None                     # frees the name while the project is in the trash
    audit(s, None, user.email, "project_trashed", project_id=p.id, name=p.name)


def restore_project(s, user: CurrentUser, p: ProjectRow) -> None:
    if p.deleted_at is None:
        raise ProjectError(409, "The project is not in the trash.")
    _name_free(s, p.name)
    p.name_key, p.deleted_at = p.name.lower(), None
    touch(p)
    audit(s, None, user.email, "project_restored", project_id=p.id)


def purge_project(s, user: CurrentUser, p: ProjectRow, confirm_name: str) -> None:
    """Permanently deletes the database rows. The caller deletes the folder after commit."""
    if p.deleted_at is None:
        raise ProjectError(409, "Move the project to the trash first; only projects in the trash can be deleted permanently.")
    if (confirm_name or "").strip().lower() != p.name.strip().lower():
        raise ProjectError(422, "Type the project name exactly to confirm permanent deletion.")
    n_files = len(p.files)
    # F1 (P15): the project's incidents go with it (ORM delete cascades to anomalies, RCA, investigation,
    # recommendations and approvals); their audit-log rows stay as history.
    from aiops.db.models import IncidentRow
    incidents = list(s.scalars(select(IncidentRow).where(IncidentRow.project_id == p.id)))
    for row in incidents:
        s.delete(row)
    s.flush()
    audit(s, None, user.email, "project_purged", project_id=p.id, name=p.name, files=n_files, incidents=len(incidents))
    s.delete(p)


# ------------------------------------------------------------------ members
def members(s, p: ProjectRow) -> list[dict]:
    rows = s.scalars(select(ProjectMemberRow).where(ProjectMemberRow.project_id == p.id).order_by(ProjectMemberRow.added_at))
    return [{"user_id": m.user_id, "email": m.user.email, "display_name": m.user.display_name, "role": m.role,
             "account_role": m.user.role, "added_at": m.added_at} for m in rows]


def _check_member_role(role: str, account_role: str) -> None:
    if role not in PROJECT_ROLES:
        raise ProjectError(422, f"Role must be one of: {', '.join(PROJECT_ROLES)}.")
    if account_role != "engineer" and role != "viewer":
        raise ProjectError(422, "This account has the viewer role, so it can only be a project viewer.")


def add_member(s, user: CurrentUser, p: ProjectRow, email: str, role: str) -> None:
    u = s.scalar(select(UserRow).where(UserRow.email == normalize_email(email or "")))
    if u is None or not u.is_active:
        raise ProjectError(404, "No active account with that e-mail address. Accounts are created by an administrator.")
    _check_member_role(role, u.role)
    if s.scalar(select(ProjectMemberRow).where(ProjectMemberRow.project_id == p.id, ProjectMemberRow.user_id == u.id)):
        raise ProjectError(409, f"{u.email} is already a member of this project.")
    s.add(ProjectMemberRow(project_id=p.id, user_id=u.id, role=role, added_at=time.time()))
    touch(p)
    audit(s, None, user.email, "project_member_added", project_id=p.id, member=u.email, role=role)


def _member(s, p: ProjectRow, user_id: int) -> ProjectMemberRow:
    m = s.scalar(select(ProjectMemberRow).where(ProjectMemberRow.project_id == p.id, ProjectMemberRow.user_id == user_id))
    if m is None:
        raise not_found("Member")
    return m


def _owners(s, p: ProjectRow) -> int:
    return s.scalar(select(func.count()).select_from(ProjectMemberRow)
                    .where(ProjectMemberRow.project_id == p.id, ProjectMemberRow.role == "owner")) or 0


def change_member(s, user: CurrentUser, p: ProjectRow, user_id: int, role: str) -> None:
    m = _member(s, p, user_id)
    _check_member_role(role, m.user.role)
    if m.role == "owner" and role != "owner" and _owners(s, p) == 1:
        raise ProjectError(409, "A project needs at least one owner. Make someone else an owner first.")
    m.role = role
    audit(s, None, user.email, "project_member_changed", project_id=p.id, member=m.user.email, role=role)


def remove_member(s, user: CurrentUser, p: ProjectRow, user_id: int) -> None:
    m = _member(s, p, user_id)
    if m.role == "owner" and _owners(s, p) == 1:
        raise ProjectError(409, "A project needs at least one owner. Make someone else an owner first.")
    audit(s, None, user.email, "project_member_removed", project_id=p.id, member=m.user.email)
    s.delete(m)


# ------------------------------------------------------------------ dataset categories
def categories(s, p: ProjectRow) -> list[dict]:
    counts = dict(s.execute(select(ProjectFileRow.category_id, func.count())
                            .where(ProjectFileRow.project_id == p.id, ProjectFileRow.deleted_at.is_(None))
                            .group_by(ProjectFileRow.category_id)).all())
    rows = s.scalars(select(ProjectCategoryRow).where(ProjectCategoryRow.project_id == p.id).order_by(ProjectCategoryRow.created_at))
    return [category_out(c, counts.get(c.id, 0)) for c in rows]


def category_names(s, p: ProjectRow) -> dict[str, str]:
    return dict(s.execute(select(ProjectCategoryRow.id, ProjectCategoryRow.name).where(ProjectCategoryRow.project_id == p.id)).all())


def get_category(s, p: ProjectRow, category_id: str) -> ProjectCategoryRow:
    c = s.get(ProjectCategoryRow, category_id)
    if c is None or c.project_id != p.id:
        raise not_found("Category")
    return c


def _category_name_free(s, p: ProjectRow, name: str, except_id: str | None = None) -> None:
    other = s.scalar(select(ProjectCategoryRow).where(ProjectCategoryRow.project_id == p.id,
                                                      ProjectCategoryRow.name_key == name.lower()))
    if other is not None and other.id != except_id:
        raise ProjectError(409, f'A category named "{other.name}" already exists in this project.')


def add_category(s, user: CurrentUser, p: ProjectRow, data: dict) -> ProjectCategoryRow:
    name = clean_text(data.get("name"), "Category name", 80, required=True)
    _category_name_free(s, p, name)
    c = ProjectCategoryRow(id=new_id("CAT"), project_id=p.id, name=name, name_key=name.lower(),
                           description=clean_text(data.get("description"), "Description", 1000), created_at=time.time())
    s.add(c)
    touch(p)
    audit(s, None, user.email, "project_category_added", project_id=p.id, category=name)
    return c


def update_category(s, user: CurrentUser, p: ProjectRow, c: ProjectCategoryRow, data: dict) -> None:
    if "name" in data:
        name = clean_text(data.get("name"), "Category name", 80, required=True)
        _category_name_free(s, p, name, except_id=c.id)
        c.name, c.name_key = name, name.lower()
    if "description" in data:
        c.description = clean_text(data.get("description"), "Description", 1000)
    touch(p)


def delete_category(s, user: CurrentUser, p: ProjectRow, c: ProjectCategoryRow) -> None:
    """Files keep existing; they become 'uncategorised'."""
    for f in s.scalars(select(ProjectFileRow).where(ProjectFileRow.category_id == c.id)):
        f.category_id = None
    audit(s, None, user.email, "project_category_deleted", project_id=p.id, category=c.name)
    s.delete(c)
    touch(p)


# ------------------------------------------------------------------ files
def get_file(s, p: ProjectRow, file_id: str, deleted: bool | None = False) -> ProjectFileRow:
    """deleted: False = active only, True = trash only, None = either."""
    f = s.get(ProjectFileRow, file_id)
    if f is None or f.project_id != p.id or (deleted is False and f.deleted_at is not None) or \
            (deleted is True and f.deleted_at is None):
        raise not_found("File")
    return f


def list_files(s, p: ProjectRow, kind: str | None, trash: bool = False) -> list[dict]:
    q = select(ProjectFileRow).where(ProjectFileRow.project_id == p.id,
                                     ProjectFileRow.deleted_at.is_not(None) if trash else ProjectFileRow.deleted_at.is_(None))
    if kind == "dataset":
        q = q.where(ProjectFileRow.kind == "dataset")
    elif kind == "resource":
        q = q.where(ProjectFileRow.kind.in_(("resource", "link")))
    names = category_names(s, p)
    return [file_out(f, names) for f in s.scalars(q.order_by(ProjectFileRow.uploaded_at.desc()))]


def _unique_display_name(s, p: ProjectRow, name: str, except_id: str | None = None) -> tuple[str, bool]:
    taken = {n.lower() for (n,) in s.execute(select(ProjectFileRow.display_name).where(
        ProjectFileRow.project_id == p.id, ProjectFileRow.deleted_at.is_(None),
        ProjectFileRow.id != (except_id or "")))}
    if name.lower() not in taken:
        return name, False
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    for i in range(2, 1000):
        cand = f"{stem} ({i})" + (f".{ext}" if ext else "")
        if cand.lower() not in taken:
            return cand, True
    raise ProjectError(409, "Too many files with this name.")


def check_upload_target(s, p: ProjectRow, kind: str, category_id: str | None, resource_type: str | None) -> None:
    if kind not in ("dataset", "resource"):
        raise ProjectError(422, "kind must be 'dataset' or 'resource'.")
    if category_id:
        get_category(s, p, category_id)
    if resource_type and resource_type not in RESOURCE_TYPES:
        raise ProjectError(422, f"Resource type must be one of: {', '.join(RESOURCE_TYPES)}.")


def find_duplicate(s, p: ProjectRow, sha256: str, except_id: str | None = None) -> ProjectFileRow | None:
    return s.scalar(select(ProjectFileRow).where(ProjectFileRow.project_id == p.id, ProjectFileRow.sha256 == sha256,
                                                 ProjectFileRow.deleted_at.is_(None), ProjectFileRow.id != (except_id or "")))


def add_file(s, user: CurrentUser, p: ProjectRow, file_id: str, kind: str, name: str, ext: str, size: int, sha256: str,
             profile: dict, category_id: str | None, resource_type: str | None) -> tuple[ProjectFileRow, list[str]]:
    display, renamed = _unique_display_name(s, p, name)
    now = time.time()
    f = ProjectFileRow(id=file_id, project_id=p.id, kind=kind, category_id=category_id or None,
                       resource_type=(resource_type or ("dataset" if kind == "dataset" else "other")),
                       display_name=display, ext=ext, size_bytes=size, sha256=sha256, profile=profile,
                       description="", labels=[], version=1, uploaded_by=user.email, uploaded_at=now, updated_at=now)
    s.add(f)
    touch(p)
    audit(s, None, user.email, "project_file_uploaded", project_id=p.id, file_id=file_id, name=display, kind=kind, size=size)
    return f, ([f'A file named "{name}" already exists, so this one was saved as "{display}".'] if renamed else [])


def replace_file(s, user: CurrentUser, p: ProjectRow, f: ProjectFileRow, size: int, sha256: str, profile: dict) -> str:
    """Updates the record for new content. Returns the id for a trashed copy that keeps
    the old content (the caller moves the old blob to that id)."""
    now = time.time()
    keep = ProjectFileRow(id=new_id("FIL"), project_id=p.id, kind=f.kind, category_id=f.category_id,
                          resource_type=f.resource_type,
                          display_name=f"{f.display_name} (version {f.version}, replaced {date.today().isoformat()})"[:160],
                          ext=f.ext, size_bytes=f.size_bytes, sha256=f.sha256, url=None, description=f.description,
                          labels=list(f.labels or []), profile=f.profile, version=f.version, uploaded_by=f.uploaded_by,
                          uploaded_at=f.uploaded_at, updated_at=now, deleted_at=now)
    s.add(keep)
    f.size_bytes, f.sha256, f.profile, f.version, f.updated_at = size, sha256, profile, f.version + 1, now
    touch(p)
    audit(s, None, user.email, "project_file_replaced", project_id=p.id, file_id=f.id, previous_copy=keep.id,
          version=f.version)
    return keep.id


def _check_url(value) -> str:
    """An http(s) link or a repository-relative path. Links are never fetched by the server."""
    url = clean_text(value, "Link or path", 500, required=True)
    if url.lower().startswith(("http://", "https://")):
        if re.search(r"\s", url):
            raise ProjectError(422, "A web link must not contain spaces.")
    elif not _REPO_PATH.match(url) or ".." in url.split("/"):
        raise ProjectError(422, "Enter an http(s) link, or a repository path such as aiops/detection/zscore.py.")
    return url


def add_link(s, user: CurrentUser, p: ProjectRow, data: dict) -> ProjectFileRow:
    title = clean_text(data.get("title"), "Title", 160, required=True)
    url = _check_url(data.get("url"))
    rtype = data.get("resource_type") or "source_code"
    if rtype not in RESOURCE_TYPES:
        raise ProjectError(422, f"Resource type must be one of: {', '.join(RESOURCE_TYPES)}.")
    now = time.time()
    f = ProjectFileRow(id=new_id("FIL"), project_id=p.id, kind="link", resource_type=rtype, display_name=title, ext="",
                       size_bytes=0, url=url, description=clean_text(data.get("description"), "Description", 2000),
                       labels=_labels(data.get("labels")), profile={}, version=1, uploaded_by=user.email,
                       uploaded_at=now, updated_at=now)
    s.add(f)
    touch(p)
    audit(s, None, user.email, "project_link_added", project_id=p.id, file_id=f.id, title=title)
    return f


def _labels(values) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, list):
        raise ProjectError(422, "Labels must be a list of words.")
    out = []
    for v in values:
        v = str(v).strip()
        if not v:
            continue
        if len(v) > 40:
            raise ProjectError(422, "Each label must be at most 40 characters.")
        if v.lower() not in (x.lower() for x in out):
            out.append(v)
    if len(out) > 20:
        raise ProjectError(422, "At most 20 labels per file.")
    return out


def update_file(s, user: CurrentUser, p: ProjectRow, f: ProjectFileRow, data: dict) -> list[str]:
    warnings = []
    if "name" in data:
        name = storage.safe_display_name(clean_text(data.get("name"), "File name", 160, required=True))
        if f.kind != "link":
            if storage.ext_of(name) != f.ext:
                name = f"{name}.{f.ext}"
            name, renamed = _unique_display_name(s, p, name, except_id=f.id)
            if renamed:
                warnings.append(f'That name is taken; the file is now called "{name}".')
        f.display_name = name
    if "description" in data:
        f.description = clean_text(data.get("description"), "Description", 2000)
    if "labels" in data:
        f.labels = _labels(data.get("labels"))
    if "category_id" in data:
        cid = data.get("category_id") or None
        if cid:
            get_category(s, p, cid)
        f.category_id = cid
    if "resource_type" in data:
        if data["resource_type"] not in RESOURCE_TYPES:
            raise ProjectError(422, f"Resource type must be one of: {', '.join(RESOURCE_TYPES)}.")
        f.resource_type = data["resource_type"]
    if "url" in data and f.kind == "link":
        f.url = _check_url(data.get("url"))
    f.updated_at = time.time()
    touch(p)
    return warnings


def trash_file(s, user: CurrentUser, p: ProjectRow, f: ProjectFileRow) -> None:
    f.deleted_at = time.time()
    touch(p)
    audit(s, None, user.email, "project_file_trashed", project_id=p.id, file_id=f.id, name=f.display_name)


def restore_file(s, user: CurrentUser, p: ProjectRow, f: ProjectFileRow) -> list[str]:
    name, renamed = _unique_display_name(s, p, f.display_name, except_id=f.id)
    f.display_name, f.deleted_at, f.updated_at = name, None, time.time()
    touch(p)
    audit(s, None, user.email, "project_file_restored", project_id=p.id, file_id=f.id)
    return [f'Restored as "{name}" because the original name is in use.'] if renamed else []


def purge_file(s, user: CurrentUser, p: ProjectRow, f: ProjectFileRow) -> None:
    audit(s, None, user.email, "project_file_purged", project_id=p.id, file_id=f.id, name=f.display_name)
    s.delete(f)


# ------------------------------------------------------------------ technologies
def technologies(s, p: ProjectRow) -> list[dict]:
    rows = s.scalars(select(ProjectTechnologyRow).where(ProjectTechnologyRow.project_id == p.id)
                     .order_by(ProjectTechnologyRow.category, ProjectTechnologyRow.name))
    return [tech_out(t) for t in rows]


def get_technology(s, p: ProjectRow, tech_id: str) -> ProjectTechnologyRow:
    t = s.get(ProjectTechnologyRow, tech_id)
    if t is None or t.project_id != p.id:
        raise not_found("Technology")
    return t


def _tech_fields(t: ProjectTechnologyRow, data: dict, creating: bool) -> None:
    if creating or "name" in data:
        t.name = clean_text(data.get("name"), "Technology name", 80, required=True)
        t.name_key = t.name.lower()
    if creating or "category" in data:
        cat = data.get("category") or "Other"
        if cat not in TECH_CATEGORIES:
            raise ProjectError(422, f"Category must be one of: {', '.join(TECH_CATEGORIES)}.")
        t.category = cat
    if creating or "version" in data:
        t.version = clean_text(data.get("version"), "Version", 40)
    if creating or "purpose" in data:
        t.purpose = clean_text(data.get("purpose"), "Purpose", 1000)


def add_technology(s, p: ProjectRow, data: dict, user: CurrentUser | None = None, quiet: bool = False) -> ProjectTechnologyRow:
    t = ProjectTechnologyRow(id=new_id("TEC"), project_id=p.id, created_at=time.time())
    _tech_fields(t, data, creating=True)
    if s.scalar(select(ProjectTechnologyRow).where(ProjectTechnologyRow.project_id == p.id,
                                                   ProjectTechnologyRow.name_key == t.name_key)):
        if quiet:
            return t
        raise ProjectError(409, f'"{t.name}" is already listed.')
    s.add(t)
    touch(p)
    if user:
        audit(s, None, user.email, "project_technology_added", project_id=p.id, name=t.name)
    return t


def update_technology(s, p: ProjectRow, t: ProjectTechnologyRow, data: dict) -> None:
    _tech_fields(t, data, creating=False)
    other = s.scalar(select(ProjectTechnologyRow).where(ProjectTechnologyRow.project_id == p.id,
                                                        ProjectTechnologyRow.name_key == t.name_key,
                                                        ProjectTechnologyRow.id != t.id))
    if other:
        raise ProjectError(409, f'"{t.name}" is already listed.')
    touch(p)


# ------------------------------------------------------------------ tasks
def _task_fields(t: ProjectTaskRow, data: dict, creating: bool) -> None:
    def has(k):
        return creating or k in data
    if has("title"):
        t.title = clean_text(data.get("title"), "Title", 200, required=True)
    if has("description"):
        t.description = clean_text(data.get("description"), "Description", 4000)
    if has("kind"):
        k = data.get("kind") or "task"
        if k not in TASK_KINDS:
            raise ProjectError(422, "Type must be task or milestone.")
        t.kind = k
    if has("priority"):
        pr = data.get("priority") or "medium"
        if pr not in PRIORITIES:
            raise ProjectError(422, f"Priority must be one of: {', '.join(PRIORITIES)}.")
        t.priority = pr
    if has("status"):
        st = data.get("status") or "pending"
        if st not in TASK_STATUSES:
            raise ProjectError(422, f"Status must be one of: {', '.join(TASK_STATUSES)}.")
        if st == "completed" and t.status != "completed":
            t.completed_at = time.time()
        elif st != "completed":
            t.completed_at = None
        t.status = st
    if has("due_date"):
        t.due_date = check_date(data.get("due_date"), "Due date")


def tasks(s, p: ProjectRow, today: date | None = None) -> dict:
    today = today or date.today()
    rows = list(s.scalars(select(ProjectTaskRow).where(ProjectTaskRow.project_id == p.id)
                          .order_by(ProjectTaskRow.due_date.is_(None), ProjectTaskRow.due_date, ProjectTaskRow.created_at)))
    open_ = [t for t in rows if t.status != "completed"]
    soon = (today + timedelta(days=UPCOMING_DAYS)).isoformat()
    by = {st: sum(t.status == st for t in rows) for st in TASK_STATUSES}
    milestones = [t for t in rows if t.kind == "milestone"]
    return {"tasks": [task_out(t) for t in rows],
            "summary": {"total": len(rows), **by,
                        "percent": round(100 * by["completed"] / len(rows)) if rows else 0,
                        "overdue": [t.id for t in open_ if t.due_date and t.due_date < today.isoformat()],
                        "upcoming": [t.id for t in open_ if t.due_date and today.isoformat() <= t.due_date <= soon],
                        "milestones": len(milestones),
                        "milestones_done": sum(t.status == "completed" for t in milestones),
                        "today": today.isoformat()}}


def get_task(s, p: ProjectRow, task_id: str) -> ProjectTaskRow:
    t = s.get(ProjectTaskRow, task_id)
    if t is None or t.project_id != p.id:
        raise not_found("Task")
    return t


def add_task(s, user: CurrentUser, p: ProjectRow, data: dict) -> ProjectTaskRow:
    now = time.time()
    t = ProjectTaskRow(id=new_id("TSK"), project_id=p.id, created_by=user.email, created_at=now, updated_at=now,
                       status="pending")
    _task_fields(t, data, creating=True)
    s.add(t)
    touch(p)
    audit(s, None, user.email, "project_task_added", project_id=p.id, task_id=t.id)
    return t


def update_task(s, user: CurrentUser, p: ProjectRow, t: ProjectTaskRow, data: dict) -> None:
    _task_fields(t, data, creating=False)
    t.updated_at = time.time()
    touch(p)


# ------------------------------------------------------------------ documentation
def docs(s, p: ProjectRow, trash: bool = False) -> list[dict]:
    rows = s.scalars(select(ProjectDocRow).where(ProjectDocRow.project_id == p.id,
                                                 ProjectDocRow.deleted_at.is_not(None) if trash else ProjectDocRow.deleted_at.is_(None))
                     .order_by(ProjectDocRow.created_at))
    return [doc_out(d) for d in rows]


def get_doc(s, p: ProjectRow, doc_id: str, deleted: bool | None = False) -> ProjectDocRow:
    d = s.get(ProjectDocRow, doc_id)
    if d is None or d.project_id != p.id or (deleted is False and d.deleted_at is not None) or \
            (deleted is True and d.deleted_at is None):
        raise not_found("Document")
    return d


def _doc_content(value) -> str:
    v = value if isinstance(value, str) else ""
    if len(v) > MAX_DOC_CHARS:
        raise ProjectError(413, f"The document is too long (limit {MAX_DOC_CHARS:,} characters).")
    return v


def add_doc(s, user: CurrentUser, p: ProjectRow, data: dict) -> ProjectDocRow:
    now = time.time()
    d = ProjectDocRow(id=new_id("DOC"), project_id=p.id, title=clean_text(data.get("title"), "Title", 200, required=True),
                      content=_doc_content(data.get("content")), version=1, created_by=user.email, created_at=now,
                      updated_by=user.email, updated_at=now)
    s.add(d)
    touch(p)
    audit(s, None, user.email, "project_doc_created", project_id=p.id, doc_id=d.id, title=d.title)
    return d


def _snapshot(s, d: ProjectDocRow) -> None:
    s.add(ProjectDocRevisionRow(id=new_id("REV"), doc_id=d.id, version=d.version, title=d.title, content=d.content,
                                saved_by=d.updated_by, saved_at=d.updated_at))
    s.flush()
    revs = list(s.scalars(select(ProjectDocRevisionRow).where(ProjectDocRevisionRow.doc_id == d.id)
                          .order_by(ProjectDocRevisionRow.version.desc())))
    for old in revs[REVISIONS_KEPT:]:
        s.delete(old)


def update_doc(s, user: CurrentUser, p: ProjectRow, d: ProjectDocRow, data: dict) -> None:
    base = data.get("base_version")
    if not isinstance(base, int) or isinstance(base, bool):
        raise ProjectError(422, "base_version (the version you edited) is required.")
    if base != d.version:
        raise ProjectError(409, f"This document was changed by {d.updated_by} after you opened it (now version "
                                f"{d.version}). Copy your changes, reload, and apply them again.")
    title = clean_text(data["title"], "Title", 200, required=True) if "title" in data else d.title
    content = _doc_content(data["content"]) if "content" in data else d.content
    if title == d.title and content == d.content:
        return
    _snapshot(s, d)
    d.title, d.content, d.version = title, content, d.version + 1
    d.updated_by, d.updated_at = user.email, time.time()
    touch(p)
    audit(s, None, user.email, "project_doc_saved", project_id=p.id, doc_id=d.id, version=d.version)


def revisions(s, d: ProjectDocRow) -> list[dict]:
    return [{"id": r.id, "version": r.version, "title": r.title, "saved_by": r.saved_by, "saved_at": r.saved_at,
             "size": len(r.content)} for r in sorted(d.revisions, key=lambda r: -r.version)]


def restore_revision(s, user: CurrentUser, p: ProjectRow, d: ProjectDocRow, rev_id: str) -> None:
    r = s.get(ProjectDocRevisionRow, rev_id)
    if r is None or r.doc_id != d.id:
        raise not_found("Revision")
    update_doc(s, user, p, d, {"base_version": d.version, "title": r.title, "content": r.content})


def trash_doc(s, user: CurrentUser, p: ProjectRow, d: ProjectDocRow) -> None:
    d.deleted_at = time.time()
    touch(p)
    audit(s, None, user.email, "project_doc_trashed", project_id=p.id, doc_id=d.id)


def restore_doc(s, user: CurrentUser, p: ProjectRow, d: ProjectDocRow) -> None:
    d.deleted_at = None
    touch(p)
    audit(s, None, user.email, "project_doc_restored", project_id=p.id, doc_id=d.id)


# ------------------------------------------------------------------ P14: dataset-variant projects
VARIANT_RE = re.compile(r"^(RE\d+)-([A-Z]{2,4})$")


def find_variant_project(s, variant: str) -> ProjectRow | None:
    return s.scalar(select(ProjectRow).where(ProjectRow.dataset_variant == variant))


def create_variant_project(s, user: CurrentUser, variant: str, application: str, data: dict) -> ProjectRow:
    """One project per dataset variant (RE1-OB, ...). A second project for the same variant is refused,
    also while the first is in the trash (restore it instead)."""
    m = VARIANT_RE.match(variant or "")
    if not m:
        raise ProjectError(422, f"'{variant}' is not a dataset variant name like RE1-OB.")
    existing = find_variant_project(s, variant)
    if existing is not None:
        where = " (in the trash; restore it)" if existing.deleted_at else ""
        raise ProjectError(409, f"A project for dataset variant {variant} already exists: {existing.name}{where}.")
    p = create_project(s, user, data)
    p.kind, p.dataset_family, p.dataset_variant, p.application = "dataset_variant", m.group(1), variant, application
    p.modalities, p.processing_status, p.dataset_stats = [], "not_prepared", {}
    s.flush()
    return p


def create_original_project(s, user: CurrentUser, data: dict) -> ProjectRow:
    existing = s.scalar(select(ProjectRow).where(ProjectRow.kind == "original"))
    if existing is not None:
        raise ProjectError(409, f"The original project already exists: {existing.name}.")
    p = create_project(s, user, data)
    p.kind, p.processing_status = "original", "analysed"
    s.flush()
    return p
