# Pelican NSDF Catalog & Metadata Workflow

This document describes the complete workflow for managing, registering, and serving scientific data using the Pelican NSDF Metadata and Catalog services.

---

## Workflow Overview


1. **Prepare Data**
   - Obtain or generate your scientific dataset (e.g., climate data in NetCDF format).
   - This is your raw data, which you want to make discoverable and accessible.

2. **Register Dataset & Variables (Metadata Service)**
   - Add dataset metadata (title, description, time range, spatial bounds) to the metadata service.
   - Register all variables in the dataset (e.g., temperature, precipitation) with their types, units, and shapes.
   - This step makes your data collection and its structure discoverable and searchable.

3. **Register Products (Metadata Service)**
   - Define requestable products (object_id) that map to a specific dataset, variable, and qualifiers (model, scenario, region).
   - Mark products as valid/invalid for catalog requests.
   - This step specifies which combinations of dataset, variable, and qualifiers are available for users to request, controlling access and governance.

4. **Register Data Object (Catalog Service)**
   - Register the actual data object in the catalog, providing object_id, name, raw URI (location of the file), estimated size, and validity.
   - This links the metadata to the physical data and allows the catalog to track its status and manage its lifecycle.

5. **Request Data (Catalog Service)**
   - Request the object via the catalog API using its object_id.
   - The catalog validates the object with the metadata service to ensure it is registered and valid.
   - If available, returns a `pelican://` URL for direct access.
   - If not available, starts a dummy conversion job (simulating data preparation) and returns job info.
   - This step ensures only valid, registered objects are served and handles any necessary preparation.

6. **Monitor Job & Status (Catalog Service)**
   - Check job status and object status via catalog endpoints.
   - Once the job completes, the object becomes available for streaming or download.
   - This lets you track progress, troubleshoot issues, and know when data is ready for use.

---

## Step-by-Step Example

### 1. Register Dataset & Variable
```bash
curl -X POST http://127.0.0.1:8001/datasets -H 'content-type: application/json' -d '{
  "dataset_key":"NEX-GDDP-CMIP6","title":"NASA NEX-GDDP-CMIP6",
  "time_start":"1950-01-01","time_end":"2100-12-31","total_timesteps":55185,
  "variables":[{"name":"tas","dtype":"float32","units":"K","shape_y":600,"shape_x":1440}]
}'
```

### 2. Register Product
```bash
curl -X POST http://127.0.0.1:8001/products -H 'content-type: application/json' -d '{
  "object_id":"ACCESS-CM2_tas_ssp245_global",
  "dataset_key":"NEX-GDDP-CMIP6","variable_name":"tas","valid":true,
  "model":"ACCESS-CM2","scenario":"ssp245","region":"global"
}'
```

### 3. Register Data Object in Catalog
```bash
curl -X POST http://127.0.0.1:8000/register -H 'content-type: application/json' -d '{
  "object_id": "ACCESS-CM2_tas_ssp245_global",
  "name": "ACCESS tas",
  "raw_uri": "s3://bucket/file.nc",
  "valid": true,
  "size_bytes_est": 123456789
}'
```

### 4. Request Data
```bash
curl -X POST http://127.0.0.1:8000/request -H 'content-type: application/json' -d '{
  "object_id": "ACCESS-CM2_tas_ssp245_global"
}'
```
- If available, returns `pelican://` URL.
- If not, starts a conversion job and returns job info.

### 5. Monitor Job & Status
```bash
curl http://127.0.0.1:8000/status/ACCESS-CM2_tas_ssp245_global
curl http://127.0.0.1:8000/jobs?object_id=ACCESS-CM2_tas_ssp245_global
```

---

## Workflow Diagram

Below is a simple diagram illustrating the workflow:

```
+-------------------+         +-------------------+         +-------------------+
|   User/Data Prep  |  --->   | Metadata Service  |  --->   | Catalog Service   |
+-------------------+         +-------------------+         +-------------------+
        |                          |                              |
        | Register dataset/var     | Register product             |
        +------------------------->|----------------------------->|
        |                          |                              |
        |                          | Validate object              |
        |                          +----------------------------->|
        |                          |                              |
        |                          | Request object               |
        |                          +----------------------------->|
        |                          |                              |
        |                          | Monitor job/status           |
        |                          +----------------------------->|
        |                          |                              |
        |                          | Get pelican:// URL           |
        |                          +----------------------------->|
```

---

## Notes
- The metadata service tracks all datasets, variables, and products.
- The catalog service manages object status and conversion jobs.
- All endpoints return JSON.
- Dummy jobs simulate conversion and availability (default 30 seconds).

---
