"""Fixture FastAPI app exercising the full test-mode contract."""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .auth import TestModeContext, resolve_user
from .db import AuditLog, Request as RequestRow, make_engine

log = logging.getLogger("fixture_app")
engine = make_engine()


def _session() -> Session:
    return Session(engine, expire_on_commit=False)


def get_request_state(request: Request) -> tuple[Optional[dict], Optional[TestModeContext]]:
    return resolve_user(request)


def require_user(state=Depends(get_request_state)):
    user, ctx = state
    if not user:
        raise HTTPException(401, "not authenticated")
    return user, ctx


def require_admin(state=Depends(get_request_state)):
    user, ctx = state
    if not user:
        raise HTTPException(401, "not authenticated")
    if user["role"] != "admin":
        raise HTTPException(403, "admin only")
    return user, ctx


def send_email(to: str, subject: str, body: str, *, test_mode: bool) -> None:
    if test_mode:
        log.info("[suppressed-email] to=%s subject=%s", to, subject)
        return
    # Real apps would dispatch via SMTP here.
    log.info("EMAIL to=%s subject=%s body=%s", to, subject, body)


app = FastAPI()


@app.get("/")
def root():
    return {"message": "fixture app"}


@app.get("/login")
def login(as_: str, response: Response):
    # Fixture-only login. Real apps use real OAuth.
    if as_ not in {"u_applicant", "u_reviewer", "u_admin"}:
        raise HTTPException(400, "unknown persona")
    response.set_cookie("fixture_session", as_, httponly=True)
    return {"logged_in_as": as_}


@app.get("/me")
def me(state=Depends(require_user)):
    user, _ = state
    return user


class RequestIn(BaseModel):
    title: str
    body: str


@app.post("/requests")
def create_request(payload: RequestIn, state=Depends(require_user)):
    user, ctx = state
    is_test = ctx is not None
    with _session() as s:
        row = RequestRow(
            user_id=user["id"],
            title=payload.title,
            body=payload.body,
            is_test=is_test,
            test_run_id=ctx.run_id if ctx else None,
        )
        s.add(row)
        s.flush()
        audit = AuditLog(
            request_id=row.id,
            actor_user_id=user["id"],
            action="created",
            is_test=is_test,
            test_run_id=ctx.run_id if ctx else None,
        )
        s.add(audit)
        s.commit()
        rid = row.id
    send_email(
        to="reviewer@example.com",
        subject="New request",
        body=payload.title,
        test_mode=is_test,
    )
    return {"id": rid, "status": "pending"}


@app.get("/requests/{rid}")
def get_request(rid: int, state=Depends(require_user)):
    user, _ = state
    with _session() as s:
        row = s.get(RequestRow, rid)
        if not row:
            raise HTTPException(404)
        if user["role"] == "applicant" and row.user_id != user["id"]:
            raise HTTPException(403)
        return {
            "id": row.id, "title": row.title, "body": row.body,
            "status": row.status, "user_id": row.user_id,
        }


@app.get("/admin/queue")
def admin_queue(state=Depends(require_admin)):
    with _session() as s:
        rows = s.query(RequestRow).filter(RequestRow.status == "pending").all()
        return [{"id": r.id, "title": r.title, "user_id": r.user_id} for r in rows]


@app.post("/admin/test/cleanup")
def cleanup(request: Request):
    _, ctx = resolve_user(request)
    if not ctx:
        raise HTTPException(401, "test-mode required")
    with _session() as s:
        audits = s.query(AuditLog).filter(AuditLog.test_run_id == ctx.run_id).delete()
        reqs = s.query(RequestRow).filter(RequestRow.test_run_id == ctx.run_id).delete()
        s.commit()
    return {"deleted": {"audit_logs": audits, "requests": reqs}}


@app.get("/admin/test/status")
def status(request: Request):
    _, ctx = resolve_user(request)
    if not ctx:
        raise HTTPException(401, "test-mode required")
    with _session() as s:
        live = (
            s.query(RequestRow).filter(RequestRow.is_test == True).count()  # noqa: E712
            + s.query(AuditLog).filter(AuditLog.is_test == True).count()  # noqa: E712
        )
    return {"live_test_records": live}
