from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status

from backend.app.schemas.api import (
    DatasetDeleteResponse,
    DatasetDetail,
    DatasetPreview,
    DatasetSummary,
    DatasetSyncResponse,
    DatasetUploadResponse,
    SchemaOverviewResponse,
)
from backend.app.security.file_validator import PayloadTooLargeError
from backend.app.services.ingestion import (
    delete_dataset,
    get_dataset_detail,
    get_schema_overview,
    ingest_uploaded_file,
    list_datasets,
    preview_dataset,
    register_existing_warehouse_tables,
)

router = APIRouter(prefix="/api/datasets", tags=["datasets"])


@router.get("", response_model=list[DatasetSummary])
def api_list_datasets() -> list[dict[str, object]]:
    return list_datasets()


@router.get("/schema", response_model=SchemaOverviewResponse)
def api_schema_overview() -> dict[str, object]:
    return {"tables": get_schema_overview()}


@router.post("/sync", response_model=DatasetSyncResponse)
def api_sync_datasets() -> dict[str, object]:
    registered = register_existing_warehouse_tables()
    total = len(list_datasets())
    return {"registered_tables": registered, "total_tables": total}


@router.post(
    "/upload",
    response_model=DatasetUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def api_upload_dataset(
    file: Annotated[UploadFile, File()],
    table_name: Annotated[str | None, Form()] = None,
    sheet_name: Annotated[str | None, Form()] = None,
) -> dict[str, object]:
    content = await file.read()
    try:
        dataset = ingest_uploaded_file(
            filename=file.filename or "",
            content=content,
            table_name_override=table_name,
            sheet_name=sheet_name,
        )
    except PayloadTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return {
        "dataset": dataset,
        "message": f"Ingested table '{dataset['table_name']}' ({dataset['row_count']} rows)",
    }


@router.get("/{table_name}", response_model=DatasetDetail)
def api_get_dataset(table_name: str) -> dict[str, object]:
    try:
        return get_dataset_detail(table_name)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dataset '{table_name}' not found",
        ) from exc


@router.get("/{table_name}/preview", response_model=DatasetPreview)
def api_preview_dataset(
    table_name: str,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
) -> dict[str, object]:
    try:
        return preview_dataset(table_name, limit=limit)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dataset '{table_name}' not found",
        ) from exc


@router.delete("/{table_name}", response_model=DatasetDeleteResponse)
def api_delete_dataset(table_name: str) -> dict[str, object]:
    try:
        deleted = delete_dataset(table_name)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dataset '{table_name}' not found",
        )
    return {
        "table_name": table_name.strip().lower(),
        "deleted": True,
        "message": f"Deleted dataset '{table_name.strip().lower()}'",
    }