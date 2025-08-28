# Pelican NSDF Data Catalog

This repository provides a simple data catalog and metadata service for managing, indexing, and serving scientific datasets via HTTP APIs. It uses FastAPI, SQLite, and SQLAlchemy.

## Table of Contents
- [Setup](#setup)
- [Metadata Service](#metadata-service)
	- [Add Datasets](#add-datasets)
	- [Add Products](#add-products)
	- [Search Products](#search-products)
	- [Validate Object](#validate-object)
- [Catalog Service](#catalog-service)
	- [Register Data](#register-data)
	- [Request Data](#request-data)
	- [Query Data Status](#query-data-status)
	- [List Jobs](#list-jobs)
- [API Reference](#api-reference)
- [Example Workflows](#example-workflows)

---

## Setup

Install dependencies:
```bash
pip install fastapi uvicorn sqlalchemy pydantic
```

Start the metadata service:
```bash
 uvicorn metadata_service_api:app --host 127.0.0.1 --port 8001 --reload
```

Start the catalog service:
```bash
export METADATA_BASE_URL=http://127.0.0.1:8001

uvicorn catalog_service_api:app --host 127.0.0.1 --port 8000 --reload
```

Open API docs in browser:
- Metadata: [http://127.0.0.1:8001/docs](http://127.0.0.1:8000/docs)
- Catalog: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

---

## Metadata Service
Tracks datasets, variables, and requestable products.

### Add Datasets
Adding datasets means registering metadata about a dataset and its variables.
```bash
curl -X POST "http://127.0.0.1:8001/datasets" \
	-H "Content-Type: application/json" \
	-d '{
		"dataset_key": "NEX-GDDP-CMIP6",
		"title": "NEX-GDDP-CMIP6 Dataset",
		"description": "Climate data",
		"variables": [{"name": "tas", "dtype": "float32", "units": "K"}]
	}'
```

### Add Products
Adding products means registering a specific data object that can be requested.

```bash
curl -X POST "http://127.0.0.1:8001/products" \
	-H "Content-Type: application/json" \
	-d '{
		"object_id": "ACCESS-CM2_tas_ssp245_global",
		"dataset_key": "NEX-GDDP-CMIP6",
		"variable_name": "tas",
		"valid": true
	}'
```

### Search Products
Search for products by dataset key and variable name.
```bash
curl "http://127.0.0.1:8001/search?dataset_key=NEX-GDDP-CMIP6&variable_name=tas"
```

### Validate Object
```bash
curl "http://127.0.0.1:8001/validate/ACCESS-CM2_tas_ssp245_global"
```

---

## Catalog Service
Manages data objects, their status, and conversion jobs.

### Register Data
Registers a data object with its metadata.
```bash
curl -X POST "http://127.0.0.1:8000/register" \
	-H "Content-Type: application/json" \
	-d '{
		"object_id": "ACCESS-CM2_tas_ssp245_global",
		"name": "ACCESS tas",
		"raw_uri": "s3://bucket/file.nc",
		"valid": true,
		"size_bytes_est": 123456789
	}'
```

### Request Data
Requests a data object. If available, returns a `pelican://` URL; otherwise, starts a conversion job.
```bash
curl -X POST "http://127.0.0.1:8000/request" \
	-H "Content-Type: application/json" \
	-d '{
		"object_id": "ACCESS-CM2_tas_ssp245_global"
	}'
```
- If available, returns `pelican://` URL.
- If not, starts a conversion job and returns job info.

### Query Data Status
Query the status of a data object.
```bash
curl "http://127.0.0.1:8000/status/ACCESS-CM2_tas_ssp245_global"
```

### List Jobs
List recent jobs with optional filters.
```bash
curl "http://127.0.0.1:8000/jobs"
```

---

## API Reference
See `/docs` for full OpenAPI documentation for both services.

---

## Example Workflows
1. **Add dataset and product to metadata service**
2. **Register object in catalog**
3. **Request object via catalog**
4. **Check status and job info**

---


---

## Advanced Usage Examples

### Seed a dataset + variable (METADATA)
```bash
curl -s -X POST http://127.0.0.1:8001/datasets -H 'content-type: application/json' -d '{
	"dataset_key":"NEX-GDDP-CMIP6","title":"NASA NEX-GDDP-CMIP6",
	"time_start":"1950-01-01","time_end":"2100-12-31","total_timesteps":55185,
	"variables":[{"name":"tas","dtype":"float32","units":"K","shape_y":600,"shape_x":1440}]
}'
```

### Register a product (METADATA)
```bash
curl -s -X POST http://127.0.0.1:8001/products -H 'content-type: application/json' -d '{
	"object_id":"ACCESS-CM2_tas_ssp245_global",
	"dataset_key":"NEX-GDDP-CMIP6","variable_name":"tas","valid":true,
	"model":"ACCESS-CM2","scenario":"ssp245","region":"global"
}'
```

### List latest 50 jobs
```bash
curl -s "http://127.0.0.1:8000/jobs" | jq
```

### Filter by state
```bash
curl -s "http://127.0.0.1:8000/jobs?state=running" | jq
```

### Filter by object_id
```bash
curl -s "http://127.0.0.1:8000/jobs?object_id=ACCESS-CM2_tas_ssp245_global" | jq
```

### Single job
```bash
curl -s "http://127.0.0.1:8000/jobs/<your-job-id>" | jq
```

### Search with multiple filters (METADATA)
```bash
curl -s "http://127.0.0.1:8001/search?dataset_key=NEX-GDDP-CMIP6&variable_name=tas&model=ACCESS-CM2&scenario=ssp245"
```
