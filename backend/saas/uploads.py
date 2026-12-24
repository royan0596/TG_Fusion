from __future__ import annotations

import csv
import hashlib
import io
import re
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from saas.config import MAX_UPLOAD_BYTES, UPLOAD_ROOT
from saas.database import get_db
from saas.deps import AuthContext, get_current_ctx, require_operator
from saas.models import (
    Account,
    ApiProfile,
    ContactCustomer,
    EventLog,
    KnowledgeBase,
    Plan,
    Subscription,
    TgResource,
    UploadedFile,
    new_uuid,
)
from saas.realtime import realtime_hub
from saas.security import encrypt_secret_bytes

router = APIRouter(prefix="/api/saas/uploads", tags=["uploads"])

ALLOWED_EXTENSIONS: dict[str, set[str]] = {
    "session": {".session"},
    "tdata_zip": {".zip"},
    "task_media": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".pdf", ".docx", ".xlsx", ".txt", ".csv"},
    "avatar": {".png", ".jpg", ".jpeg", ".webp"},
    "target_list": {".txt", ".csv"},
    "knowledge_doc": {".txt", ".md", ".json", ".csv"},
}


def _safe_ext(filename: str) -> str:
    return Path(filename or "").suffix.lower()


def _clean_filename(filename: str) -> str:
    base = Path(filename or "upload.bin").name
    return re.sub(r"[^\w.\-\u4e00-\u9fff ]+", "_", base)[:180] or "upload.bin"


async def _read_validated_bytes(upload: UploadFile, allowed_exts: set[str]) -> tuple[bytes, str, str]:
    orig = _clean_filename(upload.filename or "file.bin")
    ext = _safe_ext(orig)
    if ext not in allowed_exts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"不支持的文件格式 {ext or '(无后缀)'}，允许：{', '.join(sorted(allowed_exts))}",
        )
    data = await upload.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="上传文件为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"单文件超过限制（最大 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB）",
        )
    return data, orig, ext


def _serialize_upload(rec: UploadedFile) -> dict:
    return {
        "id": rec.id,
        "category": rec.category,
        "original_name": rec.original_name,
        "content_type": rec.content_type,
        "size_bytes": rec.size_bytes,
        "is_encrypted": rec.is_encrypted,
        "url": None if rec.is_encrypted else f"/api/saas/uploads/{rec.id}",
        "meta": rec.meta,
        "created_at": rec.created_at.isoformat(),
    }


@router.get("")
async def list_uploads(
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
    category: str | None = Query(default=None),
) -> dict:
    stmt = select(UploadedFile).where(UploadedFile.tenant_id == ctx.tenant_id)
    if category:
        stmt = stmt.where(UploadedFile.category == category)
    stmt = stmt.order_by(UploadedFile.created_at.desc()).limit(100)
    rows = (await db.scalars(stmt)).all()
    return {"items": [_serialize_upload(r) for r in rows]}


@router.post("/files")
async def upload_general_files(
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
    category: str = Form(default="task_media"),
    files: list[UploadFile] = File(...),
) -> dict:
    """Cloud upload replacing desktop local file/image directory pickers."""
    if category not in {"task_media", "avatar", "target_list", "knowledge_doc"}:
        raise HTTPException(status_code=400, detail="不支持的上传分类")

    allowed = ALLOWED_EXTENSIONS[category]
    saved_items: list[dict] = []
    tenant_dir = (UPLOAD_ROOT / ctx.tenant_id / category).resolve()
    tenant_dir.mkdir(parents=True, exist_ok=True)

    for up in files:
        data, orig, ext = await _read_validated_bytes(up, allowed)
        file_id = new_uuid()
        rel_key = f"{ctx.tenant_id}/{category}/{file_id}{ext}"
        dest = (UPLOAD_ROOT / rel_key).resolve()
        if not str(dest).startswith(str(UPLOAD_ROOT)):
            raise HTTPException(status_code=400, detail="非法存储路径")
        dest.write_bytes(data)

        rec = UploadedFile(
            id=file_id,
            tenant_id=ctx.tenant_id,
            uploaded_by=ctx.user_id,
            category=category,
            original_name=orig,
            content_type=up.content_type or "application/octet-stream",
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            storage_key=rel_key,
            is_encrypted=False,
        )
        db.add(rec)
        await db.flush()
        saved_items.append(_serialize_upload(rec))

    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="CLOUD_UPLOAD",
            message=f"已上传 {len(saved_items)} 个云端文件（分类：{category}）",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "upload_created", {"category": category, "count": len(saved_items)})
    return {"items": saved_items}


@router.post("/sessions")
async def upload_session_files(
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
    group_name: str = Form(default="默认分组"),
    proxy_id: str | None = Form(default=None),
    api_profile_id: str | None = Form(default=None),
    files: list[UploadFile] = File(...),
) -> dict:
    """
    Online upload for Telegram .session files or TData .zip archives.
    Replaces desktop local session_path / tdata_dir folder selection.
    Files are encrypted with AES-256-GCM in memory and stored in PostgreSQL BYTEA.
    """
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == ctx.tenant_id))
    plan = await db.get(Plan, sub.plan_code) if sub else None
    max_accounts = plan.max_accounts if plan else 5
    current_count = int(
        (await db.scalar(select(func.count(Account.id)).where(Account.tenant_id == ctx.tenant_id))) or 0
    )

    if current_count + len(files) > max_accounts:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"当前套餐上限 {max_accounts} 个托管账号（现有 {current_count} 个），请升级套餐后继续上传",
        )

    resolved_api_id: int | None = None
    resolved_api_hash: str | None = None
    if api_profile_id and api_profile_id.strip():
        prof = await db.scalar(
            select(ApiProfile).where(
                ApiProfile.id == api_profile_id.strip(),
                or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)),
            )
        )
        if prof is not None:
            resolved_api_id = int(prof.api_id)
            resolved_api_hash = prof.api_hash
    if resolved_api_id is None:
        default_prof = await db.scalar(
            select(ApiProfile)
            .where(or_(ApiProfile.tenant_id == ctx.tenant_id, ApiProfile.is_system.is_(True)))
            .order_by(ApiProfile.is_default.desc(), ApiProfile.sort_order.asc())
        )
        if default_prof is not None:
            resolved_api_id = int(default_prof.api_id)
            resolved_api_hash = default_prof.api_hash

    allowed = ALLOWED_EXTENSIONS["session"] | ALLOWED_EXTENSIONS["tdata_zip"]
    created_accounts: list[dict] = []

    for up in files:
        data, orig, ext = await _read_validated_bytes(up, allowed)
        encrypted_blob = encrypt_secret_bytes(data)
        category = "tdata_zip" if ext == ".zip" else "session"
        stem = Path(orig).stem
        digits = re.sub(r"[^\d+]", "", stem)
        phone = digits if len(digits) >= 7 else f"+852 {stem[:10]}"
        handle = "@" + re.sub(r"[^a-zA-Z0-9_]", "_", stem).strip("_")[:24].lower()

        up_rec = UploadedFile(
            id=new_uuid(),
            tenant_id=ctx.tenant_id,
            uploaded_by=ctx.user_id,
            category=category,
            original_name=orig,
            content_type=up.content_type or "application/octet-stream",
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            storage_key="pg://accounts.session_cipher",
            is_encrypted=True,
            meta={"cipher": "AES-256-GCM"},
        )
        db.add(up_rec)
        await db.flush()

        acc = Account(
            tenant_id=ctx.tenant_id,
            proxy_id=proxy_id or None,
            phone=phone,
            display_name=stem[:48] or "云端导入号",
            handle=handle if handle != "@" else f"@tg_{up_rec.id[:6]}",
            group_name=group_name.strip() or "默认分组",
            status="offline",
            joined_group_count=0,
            api_id=resolved_api_id or 2040,
            api_hash=resolved_api_hash or "b18441a1ff607e10a989891a5462e627",
            session_format="tdata_zip" if ext == ".zip" else "sqlite_file",
            session_cipher=encrypted_blob,
            session_source="tdata_zip" if ext == ".zip" else "session_upload",
            session_file_id=up_rec.id,
        )
        db.add(acc)
        await db.flush()
        created_accounts.append(
            {
                "id": acc.id,
                "phone": acc.phone,
                "name": acc.display_name,
                "handle": acc.handle,
                "group": acc.group_name,
                "status": acc.status,
                "session_source": acc.session_source,
            }
        )

    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="SESSION_UPLOAD",
            message=f"通过 Web 上传导入 {len(created_accounts)} 个加密 Telegram 会话至云端加密仓库",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "account_updated", {"imported": len(created_accounts)})
    return {"imported": len(created_accounts), "items": created_accounts}


@router.post("/import-list")
async def upload_target_list(
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
    target_kind: str = Form(default="groups"),  # groups | contacts
    file: UploadFile = File(...),
) -> dict:
    """Upload .txt or .csv list to batch-import Telegram groups or CRM contacts."""
    data, orig, ext = await _read_validated_bytes(file, ALLOWED_EXTENSIONS["target_list"])
    text_body = data.decode("utf-8-sig", errors="replace")

    entries: list[str] = []
    if ext == ".csv":
        reader = csv.reader(io.StringIO(text_body))
        for row in reader:
            if row and row[0].strip():
                val = row[0].strip()
                if val.lower() not in {"link", "url", "group", "handle", "username", "群链接", "用户名"}:
                    entries.append(val)
    else:
        for line in text_body.splitlines():
            val = line.strip()
            if val and not val.startswith("#"):
                entries.append(val)

    # Deduplicate preserving order
    seen: set[str] = set()
    unique_entries: list[str] = []
    for item in entries:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            unique_entries.append(item)

    if not unique_entries:
        raise HTTPException(status_code=400, detail="未在上传文件中解析出有效记录")

    up_rec = UploadedFile(
        tenant_id=ctx.tenant_id,
        uploaded_by=ctx.user_id,
        category="target_list",
        original_name=orig,
        content_type=file.content_type or "text/plain",
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key="inline://parsed",
        is_encrypted=False,
        meta={"target_kind": target_kind, "count": len(unique_entries)},
    )
    db.add(up_rec)

    added = 0
    if target_kind == "contacts":
        for raw in unique_entries[:500]:
            handle = raw if raw.startswith("@") else f"@{raw.lstrip('@')}"
            db.add(
                ContactCustomer(
                    tenant_id=ctx.tenant_id,
                    name=handle.lstrip("@"),
                    handle=handle,
                    kind="contact",
                    stage="待提升",
                    source=f"文件上传 ({orig})",
                )
            )
            added += 1
    else:
        for raw in unique_entries[:500]:
            link = raw if raw.startswith("t.me/") or raw.startswith("http") else f"t.me/{raw.lstrip('@')}"
            title = raw.rstrip("/").split("/")[-1].lstrip("@") or raw
            db.add(
                TgResource(
                    tenant_id=ctx.tenant_id,
                    title=title,
                    link=link,
                    member_count=0,
                    permission="待检测",
                    list_type=f"导入名单 · {Path(orig).stem[:16]}",
                    tags=["文件导入"],
                )
            )
            added += 1

    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="LIST_IMPORT",
            message=f"从上传文件 {orig} 解析去重导入 {added} 条{'联系人' if target_kind == 'contacts' else '群/频道'}",
        )
    )
    await db.commit()
    await realtime_hub.broadcast(ctx.tenant_id, "overview_refresh", {"source": "list_import"})
    return {"imported": added, "filename": orig, "target_kind": target_kind}


@router.post("/knowledge")
async def upload_knowledge_doc(
    ctx: Annotated[AuthContext, Depends(require_operator)],
    db: Annotated[AsyncSession, Depends(get_db)],
    name: str = Form(default=""),
    file: UploadFile = File(...),
) -> dict:
    """Upload .txt / .md / .json / .csv document into tenant AI Knowledge Base."""
    data, orig, _ = await _read_validated_bytes(file, ALLOWED_EXTENSIONS["knowledge_doc"])
    content = data.decode("utf-8-sig", errors="replace").strip()
    if not content:
        raise HTTPException(status_code=400, detail="知识库文档内容为空")

    up_rec = UploadedFile(
        id=new_uuid(),
        tenant_id=ctx.tenant_id,
        uploaded_by=ctx.user_id,
        category="knowledge_doc",
        original_name=orig,
        content_type=file.content_type or "text/plain",
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key="pg://knowledge_bases.content_text",
        is_encrypted=False,
    )
    db.add(up_rec)
    await db.flush()

    lines_count = max(1, len([ln for ln in content.splitlines() if ln.strip()]))
    kb = KnowledgeBase(
        tenant_id=ctx.tenant_id,
        name=(name.strip() or Path(orig).stem)[:160],
        items_count=lines_count,
        is_default=False,
        model_label="内置 AI · Pro",
        content_text=content[:200000],
        source_file_id=up_rec.id,
    )
    db.add(kb)
    db.add(
        EventLog(
            tenant_id=ctx.tenant_id,
            level="info",
            event_type="KB_UPLOAD",
            message=f"上传知识库文档「{kb.name}」（约 {lines_count} 条内容）",
        )
    )
    await db.commit()
    return {"id": kb.id, "name": kb.name, "items_count": kb.items_count, "source_file_id": up_rec.id}


@router.get("/{file_id}")
async def download_uploaded_file(
    file_id: str,
    ctx: Annotated[AuthContext, Depends(get_current_ctx)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    rec = await db.scalar(
        select(UploadedFile).where(
            UploadedFile.id == file_id,
            UploadedFile.tenant_id == ctx.tenant_id,
        )
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="文件不存在或无权访问")
    if rec.is_encrypted or rec.storage_key.startswith("pg://") or rec.storage_key.startswith("inline://"):
        raise HTTPException(status_code=403, detail="加密凭证文件不允许直接下载明文")

    target = (UPLOAD_ROOT / rec.storage_key).resolve()
    if not str(target).startswith(str(UPLOAD_ROOT)) or not target.is_file():
        raise HTTPException(status_code=404, detail="云端文件对象不存在")

    return FileResponse(
        path=target,
        media_type=rec.content_type,
        filename=rec.original_name,
        headers={"X-Content-Type-Options": "nosniff"},
    )
