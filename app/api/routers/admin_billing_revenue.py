"""Admin billing revenue report routes.

Mounted under ``/api`` (full prefix: ``/api/admin/billing/revenue``).
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps.auth import require_admin
from app.api.deps.db import get_db
from app.db.models.pterodactyl import PteroUser
from app.schemas.billing_revenue import RevenueGranularity, RevenueReportOut
from app.services.billing.revenue import (
    InvalidDateRange,
    export_revenue_csv,
    get_revenue_report,
)

router = APIRouter(prefix="/admin/billing/revenue", tags=["billing"])


@router.get("", response_model=RevenueReportOut)
async def get_revenue_report_endpoint(
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    granularity: RevenueGranularity = Query("day"),
    _: PteroUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> RevenueReportOut:
    try:
        return await get_revenue_report(
            db,
            date_from=date_from,
            date_to=date_to,
            granularity=granularity,
        )
    except InvalidDateRange as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.get("/export")
async def export_revenue_csv_endpoint(
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    lang: Literal["zh", "en"] = Query("zh"),
    _: PteroUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> Response:
    try:
        content, filename = await export_revenue_csv(
            db,
            date_from=date_from,
            date_to=date_to,
            lang=lang,
        )
    except InvalidDateRange as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
