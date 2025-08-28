#!/usr/bin/env python3
"""
Catalog Service (DB + HTTP API) with dummy generation.

Features
- SQLite DB auto-created (default: ./catalog.db)
- Object validation (only "registered + valid" objects are requestable)
- Request flow:
    1) If available -> return pelican:// URL
    2) If not valid -> "invalid query"
    3) If valid but not available:
          - if not processing -> start dummy conversion (2 minutes) and return job info
          - if processing     -> return processing status/job info
- After 30 seconds, conversion auto-completes and object becomes 'available'

"""

from __future__ import annotations
import os
import uuid
import time
import threading
import datetime as dt
from typing import Optional, List, Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import (
    create_engine, select, func, UniqueConstraint,
    String, Integer, DateTime, Text
)
from sqlalchemy.orm import declarative_base, Mapped, mapped_column, sessionmaker
import os
import requests

METADATA_BASE_URL = os.environ.get("METADATA_BASE_URL", "http://127.0.0.1:8001")
# -------------------------
# Config / DB bootstrap
# -------------------------
DB_PATH = os.environ.get("CATALOG_DB", "catalog.db")
ENGINE = create_engine(f"sqlite:///{DB_PATH}", echo=False, future=True, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=ENGINE, expire_on_commit=False, future=True)
Base = declarative_base()

# -------------------------
# DB Models
# -------------------------
# Object status values:
#   'available'  : streamable present; pelican_url populated
#   'processing' : a conversion job is currently running
#   'missing'    : valid object but not yet generated
#   'invalid'    : not requestable (not in catalog or explicitly invalid)
class CatalogObject(Base):
    __tablename__ = "objects"
    object_id: Mapped[str] = mapped_column(String, primary_key=True)          # logical id (e.g., "foo")
    name:      Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_valid:  Mapped[int] = mapped_column(Integer, default=1)                # 1=true, 0=false
    status:    Mapped[str] = mapped_column(String, default="missing")         # missing|processing|available|invalid

    raw_uri:   Mapped[Optional[str]] = mapped_column(String, nullable=True)   # where raw lives (optional)
    pelican_url: Mapped[Optional[str]] = mapped_column(String, nullable=True) # where to GET when available

    size_bytes_est: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    version:   Mapped[int] = mapped_column(Integer, default=0)
    last_generated: Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

class Job(Base):
    __tablename__ = "jobs"
    id:        Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id:    Mapped[str] = mapped_column(String, index=True, unique=True)   # public job id (uuid)
    object_id: Mapped[str] = mapped_column(String, index=True)
    state:     Mapped[str] = mapped_column(String, default="running")         # queued|running|success|failed|cancelled
    message:   Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    requested_ttl_s: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    lease_until:     Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)

    requested_at: Mapped[dt.datetime] = mapped_column(DateTime, default=func.now())
    started_at:   Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)
    finished_at:  Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)

    __table_args__ = (UniqueConstraint("object_id", "state", name="uq_object_active_state"),)

class JobItem(BaseModel):
    job_id: str
    object_id: str
    state: Literal["queued","running","success","failed","cancelled"]
    message: Optional[str] = None
    requested_ttl_s: Optional[int] = None
    lease_until: Optional[dt.datetime] = None
    requested_at: Optional[dt.datetime] = None
    started_at: Optional[dt.datetime] = None
    finished_at: Optional[dt.datetime] = None

class JobsList(BaseModel):
    total: int
    items: List[JobItem]

def init_db():
    Base.metadata.create_all(ENGINE)

#dummy generator duration (seconds)
GEN_DURATION_SEC = int(os.environ.get("GEN_DURATION_SEC", "30"))

def _finish_job_in_background(job_id: str):
    """Worker: sleep 2 min, then mark object available and job success."""
    time.sleep(GEN_DURATION_SEC)
    with SessionLocal.begin() as s:
        job = s.execute(select(Job).where(Job.job_id == job_id)).scalar_one_or_none()
        if not job:
            return
        # if someone cancelled, don't flip to success
        if job.state not in ("queued", "running"):
            return

        obj = s.get(CatalogObject, job.object_id)
        # finalize job
        job.state = "success"
        job.finished_at = dt.datetime.utcnow()
        job.message = f"Dummy generation finished in {GEN_DURATION_SEC}s"

        # finalize object
        # if obj:
        obj.status = "available"
        obj.pelican_url = obj.pelican_url or f"pelican://origin/{obj.object_id}"
        obj.last_generated = dt.datetime.utcnow()
        obj.version = (obj.version or 0) + 1

# API models
class RegisterReq(BaseModel):
    object_id: str
    name: Optional[str] = None
    raw_uri: Optional[str] = None
    valid: bool = True
    size_bytes_est: Optional[int] = None

class RequestReq(BaseModel):
    object_id: str
    # optional SLA fields you mentioned (TTL/lease)
    deliver_within_s: Optional[int] = Field(default=7200, ge=1)  # 2 hours default
    keep_available_s: Optional[int] = Field(default=86400, ge=1) # 1 day default

class RequestResp(BaseModel):
    outcome: Literal["ok","invalid","processing","scheduled"]
    object_id: str
    status: str
    pelican_url: Optional[str] = None
    job_id: Optional[str] = None
    message: Optional[str] = None

class StatusResp(BaseModel):
    object_id: str
    status: str
    pelican_url: Optional[str] = None
    job_id: Optional[str] = None
    job_state: Optional[str] = None
    version: int = 0
    last_generated: Optional[dt.datetime] = None

class ObjectInfo(BaseModel):
    object_id: str
    name: Optional[str]
    valid: bool
    status: str
    pelican_url: Optional[str]
    version: int
    last_generated: Optional[dt.datetime]
    raw_uri: Optional[str]
    size_bytes_est: Optional[int]

# FastAPI app
app = FastAPI(title="Catalog Service (Dummy Generator)")

@app.on_event("startup")
def _startup():
    init_db()
    if not os.path.exists(DB_PATH):
        # (create_all already ensures; this block is mostly informational)
        pass

# ---- Discovery API ----
@app.get("/discovery", response_model=List[ObjectInfo])
def discovery():
    with SessionLocal() as s:
        rows = s.query(CatalogObject).order_by(CatalogObject.object_id).all()
        return [
            ObjectInfo(
                object_id=r.object_id, name=r.name, valid=bool(r.is_valid),
                status=r.status, pelican_url=r.pelican_url, version=r.version or 0,
                last_generated=r.last_generated, raw_uri=r.raw_uri, size_bytes_est=r.size_bytes_est
            )
            for r in rows
        ]

# Register/Update an object (admin-ish)
@app.post("/register", response_model=ObjectInfo)
def register(req: RegisterReq):
    with SessionLocal.begin() as s:
        obj = s.get(CatalogObject, req.object_id)
        if obj is None:
            obj = CatalogObject(object_id=req.object_id)
            s.add(obj)
        obj.name = req.name or obj.name
        obj.raw_uri = req.raw_uri or obj.raw_uri
        obj.is_valid = 1 if req.valid else 0
        obj.size_bytes_est = req.size_bytes_est if req.size_bytes_est is not None else obj.size_bytes_est
        # adjust status if toggling validity
        if obj.is_valid == 0:
            obj.status = "invalid"
            obj.pelican_url = None
        elif obj.status == "invalid":
            obj.status = "missing"
    return ObjectInfo(
        object_id=obj.object_id, name=obj.name, valid=bool(obj.is_valid),
        status=obj.status, pelican_url=obj.pelican_url, version=obj.version or 0,
        last_generated=obj.last_generated, raw_uri=obj.raw_uri, size_bytes_est=obj.size_bytes_est
    )

# ---- Request data (main entry) ----
@app.post("/request", response_model=RequestResp)
def request_object(req: RequestReq):
    # --- 1) Validate against Metadata service ---
    try:
        r = requests.get(f"{METADATA_BASE_URL}/validate/{req.object_id}", timeout=5)
        if r.status_code != 200:
            return RequestResp(outcome="invalid", object_id=req.object_id, status="invalid",
                               message="metadata validation unavailable")
        v = r.json()
        if not v.get("valid"):
            return RequestResp(outcome="invalid", object_id=req.object_id, status="invalid",
                               message=v.get("reason", "invalid query"))
    except Exception as e:
        return RequestResp(outcome="invalid", object_id=req.object_id, status="invalid",
                           message=f"metadata error: {e}")

    with SessionLocal.begin() as s:
        obj = s.get(CatalogObject, req.object_id)
        if obj is None:
            obj = CatalogObject(object_id=req.object_id, name=req.object_id, is_valid=1, status="missing")
            s.add(obj)

        if obj.status == "available" and obj.pelican_url:
            return RequestResp(outcome="ok", object_id=req.object_id, status="available",
                               pelican_url=obj.pelican_url, message="object ready")

        # already processing
        if obj.status == "processing":
            job = s.execute(select(Job).where(
                Job.object_id == obj.object_id, Job.state.in_(("queued","running"))
            )).scalar_one_or_none()
            return RequestResp(
                outcome="processing",
                object_id=obj.object_id,
                status="processing",
                job_id=(job.job_id if job else None),
                message="generation already in progress"
            )

        # valid but not available -> start dummy job
        job_id = str(uuid.uuid4())
        now = dt.datetime.utcnow()
        lease_until = now + dt.timedelta(seconds=(req.keep_available_s or 86400))
        job = Job(job_id=job_id, object_id=obj.object_id, state="running",
                  requested_ttl_s=req.keep_available_s, lease_until=lease_until,
                  started_at=now, message=f"dummy generation scheduled (ETA {GEN_DURATION_SEC}s)")
        s.add(job)
        obj.status = "processing"

    threading.Thread(target=_finish_job_in_background, args=(job_id,), daemon=True).start()
    return RequestResp(
        outcome="scheduled",
        object_id=req.object_id,
        status="processing",
        job_id=job_id,
        message="generation started; check later via /status/{object_id}"
    )


@app.get("/jobs", response_model=JobsList)
def list_jobs(
    state: Optional[str] = Query(None, description="Filter by state: queued|running|success|failed|cancelled"),
    object_id: Optional[str] = Query(None, description="Filter by object_id"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    with SessionLocal() as s:
        q = s.query(Job)
        if state:
            q = q.filter(Job.state == state)
        if object_id:
            q = q.filter(Job.object_id == object_id)

        total = q.count()
        rows = q.order_by(Job.id.desc()).offset(offset).limit(limit).all()

        items = [
            JobItem(
                job_id=r.job_id,
                object_id=r.object_id,
                state=r.state,
                message=r.message,
                requested_ttl_s=r.requested_ttl_s,
                lease_until=r.lease_until,
                requested_at=r.requested_at,
                started_at=r.started_at,
                finished_at=r.finished_at,
            )
            for r in rows
        ]
        return JobsList(total=total, items=items)

@app.get("/jobs/{job_id}", response_model=JobItem)
def get_job(job_id: str):
    with SessionLocal() as s:
        r = s.query(Job).filter(Job.job_id == job_id).one_or_none()
        if not r:
            raise HTTPException(status_code=404, detail="job not found")
        return JobItem(
            job_id=r.job_id,
            object_id=r.object_id,
            state=r.state,
            message=r.message,
            requested_ttl_s=r.requested_ttl_s,
            lease_until=r.lease_until,
            requested_at=r.requested_at,
            started_at=r.started_at,
            finished_at=r.finished_at,
        )

@app.get("/status/{object_id}", response_model=StatusResp)
def status(object_id: str):
    with SessionLocal() as s:
        obj = s.get(CatalogObject, object_id)
        if obj is None:
            raise HTTPException(status_code=404, detail="object not found")

        job = s.execute(select(Job).where(
            Job.object_id == object_id
        ).order_by(Job.id.desc())).scalar_one_or_none()

        return StatusResp(
            object_id=object_id,
            status=obj.status,
            pelican_url=obj.pelican_url,
            job_id=(job.job_id if job else None),
            job_state=(job.state if job else None),
            version=obj.version or 0,
            last_generated=obj.last_generated
        )
