#!/usr/bin/env python3
"""
metadata_service_api.py
Tracks datasets, variables, timesteps, and requestable products.

Run:
  pip install fastapi uvicorn sqlalchemy pydantic
  uvicorn metadata_service_api:app --reload
"""

from __future__ import annotations
import os
import datetime as dt
from typing import Optional, List

from fastapi import FastAPI, HTTPException, Query

from pydantic import BaseModel, Field
from sqlalchemy import (
    create_engine, select, func, UniqueConstraint,
    String, Integer, DateTime, ForeignKey
)
from sqlalchemy.orm import declarative_base, Mapped, mapped_column, sessionmaker, relationship

#datbase setup
DB_PATH = os.environ.get("METADATA_DB", "metadata.db")
ENGINE = create_engine(f"sqlite:///{DB_PATH}", echo=False, future=True)
SessionLocal = sessionmaker(bind=ENGINE, expire_on_commit=False, future=True)
Base = declarative_base()


# Models
class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_key: Mapped[str] = mapped_column(String, unique=True, index=True)  # e.g., "NEX-GDDP-CMIP6"
    title: Mapped[str] = mapped_column(String)
    description: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # temporal/spatial summary
    time_start: Mapped[Optional[str]] = mapped_column(String, nullable=True)   # "1950-01-01"
    time_end:   Mapped[Optional[str]] = mapped_column(String, nullable=True)   # "2100-12-31"
    total_timesteps: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    lat_min: Mapped[Optional[float]] = mapped_column(Integer, nullable=True)
    lat_max: Mapped[Optional[float]] = mapped_column(Integer, nullable=True)
    lon_min: Mapped[Optional[float]] = mapped_column(Integer, nullable=True)
    lon_max: Mapped[Optional[float]] = mapped_column(Integer, nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

    variables = relationship("Variable", back_populates="dataset", cascade="all, delete-orphan")
    products  = relationship("Product",  back_populates="dataset", cascade="all, delete-orphan")

class Variable(Base):
    __tablename__ = "variables"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), index=True)
    name: Mapped[str] = mapped_column(String, index=True)       # e.g., "tas"
    dtype: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    units: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    shape_y: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    shape_x: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    dataset = relationship("Dataset", back_populates="variables")
    __table_args__ = (UniqueConstraint("dataset_id", "name", name="uq_var_per_dataset"),)

class Product(Base):
    """
    A 'product' is a requestable object id (what Catalog knows as object_id).
    You can map it to dataset, variable, and optional scenario/model/region if you want to expand later.
    """
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_id: Mapped[str] = mapped_column(String, unique=True, index=True)    # e.g., "ACCESS-CM2_tas_ssp245_global"
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), index=True)
    variable_name: Mapped[str] = mapped_column(String)                          # "tas"
    valid: Mapped[int] = mapped_column(Integer, default=1)                      # 1=true, 0=false

    # Optional qualifiers for future:
    model: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    scenario: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    region: Mapped[Optional[str]] = mapped_column(String, nullable=True)        # bbox key, etc.

    dataset = relationship("Dataset", back_populates="products")

def init_db():
    Base.metadata.create_all(ENGINE)

# Schemas
class VariableIn(BaseModel):
    name: str
    dtype: Optional[str] = None
    units: Optional[str] = None
    shape_y: Optional[int] = None
    shape_x: Optional[int] = None

class DatasetIn(BaseModel):
    dataset_key: str
    title: str
    description: Optional[str] = None
    time_start: Optional[str] = None
    time_end: Optional[str] = None
    total_timesteps: Optional[int] = None
    lat_min: Optional[float] = None
    lat_max: Optional[float] = None
    lon_min: Optional[float] = None
    lon_max: Optional[float] = None
    variables: List[VariableIn] = Field(default_factory=list)

class DatasetOut(BaseModel):
    dataset_key: str
    title: str
    description: Optional[str]
    time_start: Optional[str]
    time_end: Optional[str]
    total_timesteps: Optional[int]
    lat_min: Optional[float]
    lat_max: Optional[float]
    lon_min: Optional[float]
    lon_max: Optional[float]
    variables: List[VariableIn]

class ProductIn(BaseModel):
    object_id: str
    dataset_key: str
    variable_name: str
    valid: bool = True
    model: Optional[str] = None
    scenario: Optional[str] = None
    region: Optional[str] = None

class ProductOut(BaseModel):
    object_id: str
    dataset_key: str
    variable_name: str
    valid: bool
    model: Optional[str]
    scenario: Optional[str]
    region: Optional[str]

class ValidateResp(BaseModel):
    valid: bool
    reason: Optional[str] = None
    dataset_key: Optional[str] = None
    variable_name: Optional[str] = None
    total_timesteps: Optional[int] = None

# -------------------------
# API
# -------------------------
app = FastAPI(title="Metadata Service")

@app.on_event("startup")
def _startup():
    init_db()

@app.get("/search", response_model=List[ProductOut])
def search_products(
    dataset_key: Optional[str] = None,
    variable_name: Optional[str] = None,
    model: Optional[str] = None,
    scenario: Optional[str] = None,
    region: Optional[str] = None,
    valid: Optional[bool] = Query(None, description="true=only valid, false=only invalid"),
):
    """
    Flexible search: filter products by dataset_key, variable_name, model, scenario, region, valid.
    All filters are optional; multiple can be combined.
    """
    with SessionLocal() as s:
        q = s.query(Product)
        if dataset_key:
            ds = s.execute(select(Dataset).where(Dataset.dataset_key == dataset_key)).scalar_one_or_none()
            if not ds:
                return []
            q = q.filter(Product.dataset_id == ds.id)
        if variable_name:
            q = q.filter(Product.variable_name == variable_name)
        if model:
            q = q.filter(Product.model == model)
        if scenario:
            q = q.filter(Product.scenario == scenario)
        if region:
            q = q.filter(Product.region == region)
        if valid is not None:
            q = q.filter(Product.valid == (1 if valid else 0))

        rows = q.all()
        out = []
        for r in rows:
            ds = s.get(Dataset, r.dataset_id)
            out.append(ProductOut(
                object_id=r.object_id,
                dataset_key=ds.dataset_key if ds else None,
                variable_name=r.variable_name,
                valid=bool(r.valid),
                model=r.model,
                scenario=r.scenario,
                region=r.region
            ))
        return out

@app.post("/datasets", response_model=DatasetOut)
def create_or_update_dataset(d: DatasetIn):
    with SessionLocal.begin() as s:
        row = s.execute(select(Dataset).where(Dataset.dataset_key == d.dataset_key)).scalar_one_or_none()
        if row is None:
            row = Dataset(dataset_key=d.dataset_key, title=d.title)
            s.add(row)
        row.title = d.title
        row.description = d.description
        row.time_start = d.time_start
        row.time_end = d.time_end
        row.total_timesteps = d.total_timesteps
        row.lat_min, row.lat_max, row.lon_min, row.lon_max = d.lat_min, d.lat_max, d.lon_min, d.lon_max

        # upsert variables
        existing = {v.name: v for v in row.variables}
        for v in d.variables:
            vv = existing.get(v.name)
            if vv is None:
                vv = Variable(dataset=row, name=v.name)
                s.add(vv)
            vv.dtype = v.dtype
            vv.units = v.units
            vv.shape_y = v.shape_y
            vv.shape_x = v.shape_x

        out_vars = [VariableIn(**{
            "name": v.name, "dtype": v.dtype, "units": v.units, "shape_y": v.shape_y, "shape_x": v.shape_x
        }) for v in row.variables]
        return DatasetOut(
            dataset_key=row.dataset_key, title=row.title, description=row.description,
            time_start=row.time_start, time_end=row.time_end, total_timesteps=row.total_timesteps,
            lat_min=row.lat_min, lat_max=row.lat_max, lon_min=row.lon_min, lon_max=row.lon_max,
            variables=out_vars
        )

@app.get("/datasets", response_model=List[DatasetOut])
def list_datasets():
    with SessionLocal() as s:
        rows = s.query(Dataset).all()
        out = []
        for r in rows:
            out.append(DatasetOut(
                dataset_key=r.dataset_key, title=r.title, description=r.description,
                time_start=r.time_start, time_end=r.time_end, total_timesteps=r.total_timesteps,
                lat_min=r.lat_min, lat_max=r.lat_max, lon_min=r.lon_min, lon_max=r.lon_max,
                variables=[VariableIn(name=v.name, dtype=v.dtype, units=v.units, shape_y=v.shape_y, shape_x=v.shape_x) for v in r.variables]
            ))
        return out

@app.post("/products", response_model=ProductOut)
def upsert_product(p: ProductIn):
    with SessionLocal.begin() as s:
        ds = s.execute(select(Dataset).where(Dataset.dataset_key == p.dataset_key)).scalar_one_or_none()
        if ds is None:
            raise HTTPException(status_code=404, detail="dataset_key not found")
        # ensure variable exists
        var = s.execute(select(Variable).where(Variable.dataset_id == ds.id, Variable.name == p.variable_name)).scalar_one_or_none()
        if var is None:
            raise HTTPException(status_code=404, detail="variable not found in dataset")

        row = s.execute(select(Product).where(Product.object_id == p.object_id)).scalar_one_or_none()
        if row is None:
            row = Product(object_id=p.object_id, dataset=ds, variable_name=p.variable_name)
            s.add(row)
        row.dataset = ds
        row.variable_name = p.variable_name
        row.valid = 1 if p.valid else 0
        row.model = p.model
        row.scenario = p.scenario
        row.region = p.region
        return ProductOut(
            object_id=row.object_id, dataset_key=ds.dataset_key, variable_name=row.variable_name,
            valid=bool(row.valid), model=row.model, scenario=row.scenario, region=row.region
        )

@app.get("/products", response_model=List[ProductOut])
def list_products():
    with SessionLocal() as s:
        rows = s.query(Product).all()
        out = []
        for r in rows:
            ds = s.get(Dataset, r.dataset_id)
            out.append(ProductOut(
                object_id=r.object_id, dataset_key=ds.dataset_key if ds else None, variable_name=r.variable_name,
                valid=bool(r.valid), model=r.model, scenario=r.scenario, region=r.region
            ))
        return out

@app.get("/validate/{object_id}", response_model=ValidateResp)
def validate_object(object_id: str):
    with SessionLocal() as s:
        p = s.execute(select(Product).where(Product.object_id == object_id)).scalar_one_or_none()
        if p is None:
            return ValidateResp(valid=False, reason="unknown object_id")
        if p.valid == 0:
            return ValidateResp(valid=False, reason="object marked invalid")
        ds = s.get(Dataset, p.dataset_id)
        return ValidateResp(
            valid=True, dataset_key=(ds.dataset_key if ds else None),
            variable_name=p.variable_name,
            total_timesteps=(ds.total_timesteps if ds else None)
        )
