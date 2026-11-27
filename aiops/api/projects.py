"""Projects workspace API, mounted at /api/projects inside the protected router of
aiops/api/main.py: every route needs a signed-in user; writes need the global
role `engineer` + CSRF header (require_engineer) and an owner/editor project role
(aiops/projects/service.access).

Uploads are sent as the raw request body (one file per request, name in the
X-File-Name header, percent-encoded) and streamed to disk with a size limit;
see aiops/projects/storage.py.
"""
from __future__ import annotations

import logging
import os
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, HTTPException, Path as PathParam, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from starlette.requests import ClientDisconnect

from aiops import config
from aiops.api.security import ID_PATTERN, current_user, require_engineer
from aiops.auth.service import CurrentUser
from aiops.db.models import IncidentRow
from aiops.db.session import session_scope
from aiops.projects import analysis as an
from aiops.projects import service as svc
from aiops.projects import storage
from aiops.projects.service import ProjectError
from aiops.projects.storage import UploadError

log = logging.getLogger("aiops.projects")
router = APIRouter(prefix="/projects", tags=["projects"])
Id = lambda: PathParam(pattern=ID_PATTERN)      # noqa: E731  validated path id


# ------------------------------------------------------------------ request bodies
class ProjectIn(BaseModel):
    name: str | None = Field(None, max_length=300)
    description: str | None = Field(None, max_length=6000)
    objective: str | None = Field(None, max_length=6000)
    scope: str | None = Field(None, max_length=6000)
    notes: str | None = Field(None, max_length=6000)
    category: str | None = Field(None, max_length=200)
    status: str | None = Field(None, max_length=32)
    start_date: str | None = Field(None, max_length=32)
    end_date: str | None = Field(None, max_length=32)
    technologies: list[str] | None = Field(None, max_length=50)


class PurgeIn(BaseModel):
    confirm_name: str = Field("", max_length=300)


class MemberIn(BaseModel):
    email: str = Field(max_length=254)
    role: str = Field("viewer", max_length=16)


class RoleIn(BaseModel):
    role: str = Field(max_length=16)


class CategoryIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    description: str | None = Field(None, max_length=2000)


class FileMetaIn(BaseModel):
    name: str | None = Field(None, max_length=300)
    description: str | None = Field(None, max_length=4000)
    labels: list[str] | None = Field(None, max_length=50)
    category_id: str | None = Field(None, max_length=32)
    resource_type: str | None = Field(None, max_length=32)
    url: str | None = Field(None, max_length=1000)


class LinkIn(BaseModel):
    title: str = Field(max_length=300)
    url: str = Field(max_length=1000)
    resource_type: str | None = Field(None, max_length=32)
    description: str | None = Field(None, max_length=4000)
    labels: list[str] | None = Field(None, max_length=50)


class TechIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    category: str | None = Field(None, max_length=60)
    version: str | None = Field(None, max_length=80)
    purpose: str | None = Field(None, max_length=2000)


class TaskIn(BaseModel):
    title: str | None = Field(None, max_length=400)
    description: str | None = Field(None, max_length=8000)
    kind: str | None = Field(None, max_length=16)
    priority: str | None = Field(None, max_length=16)
    status: str | None = Field(None, max_length=16)
    due_date: str | None = Field(None, max_length=32)


class DocIn(BaseModel):
    title: str | None = Field(None, max_length=400)
    content: str | None = None          # size checked by the body limit + service (1,000,000 characters)
    base_version: int | None = None


def _set(body: BaseModel) -> dict:
    """Only the fields the client actually sent (PATCH semantics)."""
    return body.model_dump(exclude_unset=True)


# ------------------------------------------------------------------ projects
@router.get("")
def list_projects(trash: bool = False, user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        return svc.list_projects(s, user, trash=trash)


@router.post("", status_code=201)
def create_project(body: ProjectIn, user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p = svc.create_project(s, user, _set(body))
        pid = p.id
    with session_scope() as s:
        return svc.get_project(s, user, pid)


@router.get("/options")
def options(user: CurrentUser = Depends(current_user)):
    """Allowed values for selects in the dashboard (single source of truth)."""
    return {"statuses": svc.STATUSES, "project_roles": svc.PROJECT_ROLES, "task_statuses": svc.TASK_STATUSES,
            "priorities": svc.PRIORITIES, "task_kinds": svc.TASK_KINDS, "resource_types": svc.RESOURCE_TYPES,
            "tech_categories": svc.TECH_CATEGORIES, "dataset_extensions": storage.DATASET_EXTS,
            "resource_extensions": storage.RESOURCE_EXTS, "upload_max_bytes": config.UPLOAD_MAX_BYTES,
            "image_max_bytes": config.IMAGE_MAX_BYTES}


@router.get("/{project_id}")
def get_project(project_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        return svc.get_project(s, user, project_id)


@router.patch("/{project_id}")
def update_project(body: ProjectIn, project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    data = _set(body)
    data.pop("technologies", None)        # managed in the Technology section
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        svc.update_project(s, user, p, data)
    with session_scope() as s:
        return svc.get_project(s, user, project_id)


@router.delete("/{project_id}")
def trash_project(project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "owner")
        svc.trash_project(s, user, p)
    return {"id": project_id, "status": "in_trash"}


@router.post("/{project_id}/restore")
def restore_project(project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "owner", trash=True)
        svc.restore_project(s, user, p)
    with session_scope() as s:
        return svc.get_project(s, user, project_id)


@router.post("/{project_id}/purge")
def purge_project(body: PurgeIn, project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "owner", trash=True)
        svc.purge_project(s, user, p, body.confirm_name)
    warnings = []
    try:                                   # database rows are gone; now the files
        storage.remove_project_dir(project_id)
    except OSError as e:
        log.error("project %s purged but its folder could not be removed: %s", project_id, e)
        warnings.append("The project was deleted, but some of its files could not be removed from disk. "
                        "An administrator can delete them from the server.")
    return {"id": project_id, "status": "deleted", "warnings": warnings}


# ------------------------------------------------------------------ cover image
@router.get("/{project_id}/image")
def get_image(project_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        mime = p.image_mime
    path = storage.image_path(project_id)
    if not mime or not path.exists():
        raise HTTPException(404, "This project has no image.")
    return FileResponse(path, media_type=mime, content_disposition_type="inline",
                        headers={"Cache-Control": "private, no-cache"})


@router.put("/{project_id}/image")
async def put_image(request: Request, project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    name = storage.safe_display_name(unquote(request.headers.get("x-file-name", "")))
    ext = storage.ext_of(name)
    await run_in_threadpool(_access, user, project_id, "edit")
    rec = storage.Receiver(project_id, config.IMAGE_MAX_BYTES)
    try:
        await _receive(request, rec)
        rec.finish()
        mime = await run_in_threadpool(storage.validate_image, rec.path, ext)
        os.replace(rec.path, storage.image_path(project_id))
    finally:
        rec.cleanup()

    def save():
        with session_scope() as s:
            p, _ = svc.access(s, user, project_id, "edit")
            p.image_mime = mime
            svc.touch(p)
    await run_in_threadpool(save)
    return {"has_image": True}


@router.delete("/{project_id}/image")
def delete_image(project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        p.image_mime = None
        svc.touch(p)
    storage.image_path(project_id).unlink(missing_ok=True)
    return {"has_image": False}


# ------------------------------------------------------------------ members
@router.get("/{project_id}/members")
def list_members(project_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return svc.members(s, p)


@router.post("/{project_id}/members", status_code=201)
def add_member(body: MemberIn, project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "owner")
        svc.add_member(s, user, p, body.email, body.role)
    with session_scope() as s:
        return svc.members(s, svc.access(s, user, project_id)[0])


@router.patch("/{project_id}/members/{user_id}")
def change_member(body: RoleIn, project_id: str = Id(), user_id: int = PathParam(ge=1),
                  user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "owner")
        svc.change_member(s, user, p, user_id, body.role)
    with session_scope() as s:
        return svc.members(s, svc.access(s, user, project_id)[0])


@router.delete("/{project_id}/members/{user_id}")
def remove_member(project_id: str = Id(), user_id: int = PathParam(ge=1), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "owner")
        svc.remove_member(s, user, p, user_id)
    return {"removed": user_id}


# ------------------------------------------------------------------ dataset categories
@router.get("/{project_id}/categories")
def list_categories(project_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return svc.categories(s, p)


@router.post("/{project_id}/categories", status_code=201)
def add_category(body: CategoryIn, project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        c = svc.add_category(s, user, p, _set(body))
        return svc.category_out(c)


@router.patch("/{project_id}/categories/{category_id}")
def update_category(body: CategoryIn, project_id: str = Id(), category_id: str = Id(),
                    user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        c = svc.get_category(s, p, category_id)
        svc.update_category(s, user, p, c, _set(body))
        return svc.category_out(c)


@router.delete("/{project_id}/categories/{category_id}")
def delete_category(project_id: str = Id(), category_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        svc.delete_category(s, user, p, svc.get_category(s, p, category_id))
    return {"deleted": category_id}


# ------------------------------------------------------------------ files
def _access(user: CurrentUser, project_id: str, need: str) -> None:
    with session_scope() as s:
        svc.access(s, user, project_id, need)


async def _receive(request: Request, rec: storage.Receiver) -> None:
    try:
        async for chunk in request.stream():
            rec.write(chunk)
    except ClientDisconnect:
        raise UploadError(400, "The upload was interrupted before it finished; nothing was saved.")


@router.get("/{project_id}/files")
def list_files(project_id: str = Id(), kind: str | None = Query(None, pattern="^(dataset|resource)$"),
               trash: bool = False, user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return svc.list_files(s, p, kind, trash=trash)


@router.post("/{project_id}/files", status_code=201)
async def upload_file(request: Request, project_id: str = Id(),
                      kind: str = Query(..., pattern="^(dataset|resource)$"),
                      category_id: str | None = Query(None, pattern=ID_PATTERN),
                      resource_type: str | None = Query(None, max_length=32),
                      allow_duplicate: bool = False, user: CurrentUser = Depends(require_engineer)):
    """Body = the file's bytes. Header X-File-Name = percent-encoded original name."""
    name = storage.safe_display_name(unquote(request.headers.get("x-file-name", "")))
    ext = storage.check_extension(name, kind)

    def precheck():
        with session_scope() as s:
            p, _ = svc.access(s, user, project_id, "edit")
            svc.check_upload_target(s, p, kind, category_id, resource_type)
    await run_in_threadpool(precheck)

    rec = storage.Receiver(project_id, config.UPLOAD_MAX_BYTES)
    try:
        await _receive(request, rec)
        sha = rec.finish()
        profile, warnings = await run_in_threadpool(storage.validate_and_profile, rec.path, ext, rec.size)
        file_id = svc.new_id("FIL")
        dest = storage.blob_path(project_id, file_id)

        def save():
            moved = False
            try:
                with session_scope() as s:
                    p, _ = svc.access(s, user, project_id, "edit")
                    svc.check_upload_target(s, p, kind, category_id, resource_type)
                    dup = None if allow_duplicate else svc.find_duplicate(s, p, sha)
                    if dup is not None:
                        raise ProjectError(409, f'This file has exactly the same content as "{dup.display_name}", '
                                                "which is already in this project. Upload it anyway to keep both copies.")
                    f, more = svc.add_file(s, user, p, file_id, kind, name, ext, rec.size, sha, profile,
                                           category_id, resource_type)
                    s.flush()
                    storage.commit(rec.path, dest)
                    moved = True
                    out = svc.file_out(f, svc.category_names(s, p))
                return out, more
            except Exception:
                if moved:                  # the database write failed after the file was moved
                    dest.unlink(missing_ok=True)
                raise
        out, more = await run_in_threadpool(save)
    finally:
        rec.cleanup()
    return {"file": out, "warnings": warnings + more}


@router.post("/{project_id}/links", status_code=201)
def add_link(body: LinkIn, project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        f = svc.add_link(s, user, p, _set(body))
        return svc.file_out(f)


@router.get("/{project_id}/files/{file_id}")
def get_file(project_id: str = Id(), file_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return svc.file_out(svc.get_file(s, p, file_id, deleted=None), svc.category_names(s, p))


@router.patch("/{project_id}/files/{file_id}")
def update_file(body: FileMetaIn, project_id: str = Id(), file_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        f = svc.get_file(s, p, file_id)
        warnings = svc.update_file(s, user, p, f, _set(body))
        return {"file": svc.file_out(f, svc.category_names(s, p)), "warnings": warnings}


@router.put("/{project_id}/files/{file_id}/content")
async def replace_file(request: Request, project_id: str = Id(), file_id: str = Id(),
                       user: CurrentUser = Depends(require_engineer)):
    """Replaces the content; the previous version is kept as a restorable copy in the trash."""
    def precheck():
        with session_scope() as s:
            p, _ = svc.access(s, user, project_id, "edit")
            f = svc.get_file(s, p, file_id)
            if f.kind == "link":
                raise ProjectError(422, "Links have no file content to replace.")
            return f.ext, f.kind
    ext, kind = await run_in_threadpool(precheck)
    sent = request.headers.get("x-file-name")
    if sent:
        new_ext = storage.ext_of(storage.safe_display_name(unquote(sent)))
        if new_ext != ext:
            raise UploadError(415, f"The replacement must be a .{ext} file, like the original (got .{new_ext or 'nothing'}).")

    rec = storage.Receiver(project_id, config.UPLOAD_MAX_BYTES)
    try:
        await _receive(request, rec)
        sha = rec.finish()
        profile, warnings = await run_in_threadpool(storage.validate_and_profile, rec.path, ext, rec.size)
        current = storage.blob_path(project_id, file_id)

        def save():
            old_moved = new_moved = False
            keep_path = None
            try:
                with session_scope() as s:
                    p, _ = svc.access(s, user, project_id, "edit")
                    f = svc.get_file(s, p, file_id)
                    if f.sha256 == sha:
                        raise ProjectError(409, "The new file is identical to the current version; nothing changed.")
                    keep_id = svc.replace_file(s, user, p, f, rec.size, sha, profile)
                    keep_path = storage.blob_path(project_id, keep_id)
                    s.flush()
                    if current.exists():
                        os.replace(current, keep_path)
                        old_moved = True
                    storage.commit(rec.path, current)
                    new_moved = True
                    out = svc.file_out(f, svc.category_names(s, p))
                return out
            except Exception:              # undo the file moves if the database write failed
                if new_moved:
                    current.unlink(missing_ok=True)
                if old_moved and keep_path is not None:
                    os.replace(keep_path, current)
                raise
        out = await run_in_threadpool(save)
    finally:
        rec.cleanup()
    return {"file": out, "warnings": warnings + ["The previous version was kept in the trash."]}


@router.delete("/{project_id}/files/{file_id}")
def trash_file(project_id: str = Id(), file_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        svc.trash_file(s, user, p, svc.get_file(s, p, file_id))
    return {"id": file_id, "status": "in_trash"}


@router.post("/{project_id}/files/{file_id}/restore")
def restore_file(project_id: str = Id(), file_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        f = svc.get_file(s, p, file_id, deleted=True)
        warnings = svc.restore_file(s, user, p, f)
        return {"file": svc.file_out(f, svc.category_names(s, p)), "warnings": warnings}


@router.delete("/{project_id}/files/{file_id}/permanent")
def purge_file(project_id: str = Id(), file_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        f = svc.get_file(s, p, file_id, deleted=True)
        svc.purge_file(s, user, p, f)
    storage.blob_path(project_id, file_id).unlink(missing_ok=True)
    return {"id": file_id, "status": "deleted"}


def _stored(project_id: str, f):
    if f.kind == "link":
        raise ProjectError(422, "Links have no file to download; open the link instead.")
    path = storage.blob_path(project_id, f.id)
    if not path.exists():
        log.error("file %s of project %s is missing on disk", f.id, project_id)
        raise ProjectError(404, "The stored file is missing on the server. Upload it again.")
    return path


@router.get("/{project_id}/files/{file_id}/download")
def download_file(project_id: str = Id(), file_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        f = svc.get_file(s, p, file_id, deleted=None)
        path, name = _stored(project_id, f), f.display_name
    # attachment + octet-stream: the browser saves the file and never renders it on our origin
    return FileResponse(path, media_type="application/octet-stream", filename=name)


@router.get("/{project_id}/files/{file_id}/raw")
def raw_image(project_id: str = Id(), file_id: str = Id(), user: CurrentUser = Depends(current_user)):
    """Inline display, for PNG/JPEG/GIF/WebP images only (checked at upload)."""
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        f = svc.get_file(s, p, file_id, deleted=None)
        if f.ext not in storage.IMAGE_EXTS:
            raise ProjectError(415, "Only images can be shown inline; download other files.")
        path, mime, name = _stored(project_id, f), storage.FORMATS[f.ext].mime, f.display_name
    return FileResponse(path, media_type=mime, filename=name, content_disposition_type="inline")


@router.get("/{project_id}/files/{file_id}/preview")
def preview_file(project_id: str = Id(), file_id: str = Id(), rows: int = Query(50, ge=1, le=storage.PREVIEW_MAX_ROWS),
                 sheet: str | None = Query(None, max_length=100), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        f = svc.get_file(s, p, file_id, deleted=None)
        path, ext, profile = _stored(project_id, f), f.ext, dict(f.profile or {})
    try:
        return storage.preview(path, ext, profile, rows=rows, sheet=sheet)
    except Exception as e:                 # e.g. the file was damaged on disk after upload
        log.exception("preview failed for %s/%s", project_id, file_id)
        raise ProjectError(422, f"The preview could not be generated ({type(e).__name__}). Download the file instead.")


# ------------------------------------------------------------------ technologies
@router.get("/{project_id}/technologies")
def list_technologies(project_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return svc.technologies(s, p)


@router.post("/{project_id}/technologies", status_code=201)
def add_technology(body: TechIn, project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        return svc.tech_out(svc.add_technology(s, p, _set(body), user=user))


@router.patch("/{project_id}/technologies/{tech_id}")
def update_technology(body: TechIn, project_id: str = Id(), tech_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        t = svc.get_technology(s, p, tech_id)
        svc.update_technology(s, p, t, _set(body))
        return svc.tech_out(t)


@router.delete("/{project_id}/technologies/{tech_id}")
def delete_technology(project_id: str = Id(), tech_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        s.delete(svc.get_technology(s, p, tech_id))
        svc.touch(p)
    return {"deleted": tech_id}


# ------------------------------------------------------------------ tasks
@router.get("/{project_id}/tasks")
def list_tasks(project_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return svc.tasks(s, p)


@router.post("/{project_id}/tasks", status_code=201)
def add_task(body: TaskIn, project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        return svc.task_out(svc.add_task(s, user, p, _set(body)))


@router.patch("/{project_id}/tasks/{task_id}")
def update_task(body: TaskIn, project_id: str = Id(), task_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        t = svc.get_task(s, p, task_id)
        svc.update_task(s, user, p, t, _set(body))
        return svc.task_out(t)


@router.delete("/{project_id}/tasks/{task_id}")
def delete_task(project_id: str = Id(), task_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        s.delete(svc.get_task(s, p, task_id))
        svc.touch(p)
    return {"deleted": task_id}


# ------------------------------------------------------------------ documentation
@router.get("/{project_id}/docs")
def list_docs(project_id: str = Id(), trash: bool = False, user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return svc.docs(s, p, trash=trash)


@router.post("/{project_id}/docs", status_code=201)
def add_doc(body: DocIn, project_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        return svc.doc_out(svc.add_doc(s, user, p, _set(body)), content=True)


@router.get("/{project_id}/docs/{doc_id}")
def get_doc(project_id: str = Id(), doc_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return svc.doc_out(svc.get_doc(s, p, doc_id, deleted=None), content=True)


@router.patch("/{project_id}/docs/{doc_id}")
def update_doc(body: DocIn, project_id: str = Id(), doc_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        d = svc.get_doc(s, p, doc_id)
        svc.update_doc(s, user, p, d, _set(body))
        return svc.doc_out(d, content=True)


@router.delete("/{project_id}/docs/{doc_id}")
def trash_doc(project_id: str = Id(), doc_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        svc.trash_doc(s, user, p, svc.get_doc(s, p, doc_id))
    return {"id": doc_id, "status": "in_trash"}


@router.post("/{project_id}/docs/{doc_id}/restore")
def restore_doc(project_id: str = Id(), doc_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        d = svc.get_doc(s, p, doc_id, deleted=True)
        svc.restore_doc(s, user, p, d)
        return svc.doc_out(d)


@router.get("/{project_id}/docs/{doc_id}/revisions")
def doc_revisions(project_id: str = Id(), doc_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return svc.revisions(s, svc.get_doc(s, p, doc_id, deleted=None))


@router.post("/{project_id}/docs/{doc_id}/revisions/{revision_id}/restore")
def restore_revision(project_id: str = Id(), doc_id: str = Id(), revision_id: str = Id(),
                     user: CurrentUser = Depends(require_engineer)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id, "edit")
        d = svc.get_doc(s, p, doc_id)
        svc.restore_revision(s, user, p, d, revision_id)
        return svc.doc_out(d, content=True)


@router.get("/{project_id}/docs/{doc_id}/download")
def download_doc(project_id: str = Id(), doc_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        d = svc.get_doc(s, p, doc_id, deleted=None)
        title, content = d.title, d.content
    name = storage.safe_display_name(title, "document") + ".md"
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
    return Response(content, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"})


# ------------------------------------------------------------------ P14: dataset-variant analysis
@router.get("/{project_id}/analysis")
def project_analysis(project_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return an.project_cases(s, p)


@router.post("/{project_id}/analysis/cases/{case_id}/replay")
def project_replay(project_id: str = Id(), case_id: str = Id(), user: CurrentUser = Depends(require_engineer)):
    return an.replay_case(user, project_id, case_id)


@router.get("/{project_id}/topology")
def project_topology(project_id: str = Id(), application: str = Query("online-boutique", max_length=32),
                     user: CurrentUser = Depends(current_user)):
    """Project-specific dependency graph + an overlay of this project's incidents per service
    (how often a service was the probable root cause / affected)."""
    from aiops.incidents import views as V
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        g = an.original_topology(application) if p.kind == "original" else an.topology(s, p)
        scope = V.Scope(s, user, project_id)
        rows = [r for r in s.scalars(select(IncidentRow).where(scope.condition())) if r.application == g["application"]]
        root, hit = {}, {}
        for r in rows:
            top = r.rca.candidates[0].service if r.rca and r.rca.candidates and r.rca.status == "completed" else None
            if top:
                root[top] = root.get(top, 0) + 1
            for x in r.affected_services:
                hit[x] = hit.get(x, 0) + 1
        for n in g["nodes"]:
            n["root_cause_count"], n["affected_count"] = root.get(n["id"], 0), hit.get(n["id"], 0)
            n["affected"] = n["affected_count"] > 0
            n["rank"] = 1 if n["root_cause_count"] and n["root_cause_count"] == max(root.values()) else (2 if n["root_cause_count"] else None)
        g["incidents"] = len(rows)
        return g


@router.get("/{project_id}/knowledge")
def project_knowledge(project_id: str = Id(), q: str = Query(..., min_length=2, max_length=300),
                      k: int = Query(5, ge=1, le=10), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
    return an.knowledge_search(p, q, k)


@router.get("/{project_id}/history")
def project_history(project_id: str = Id(), user: CurrentUser = Depends(current_user)):
    with session_scope() as s:
        p, _ = svc.access(s, user, project_id)
        return an.history(s, p)
