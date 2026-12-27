"""Admin revenue summary & breakdown schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

RevenueGranularity = Literal["hour", "day", "week", "month"]


class RevenueSummaryOut(BaseModel):
    received_fen: int
    refunded_fen: int
    net_fen: int
    order_count: int
    refund_count: int
    paying_user_count: int
    avg_order_fen: int


class RevenueBucketOut(BaseModel):
    key: str
    start_date: str
    end_date: str
    received_fen: int
    refunded_fen: int
    net_fen: int
    order_count: int
    refund_count: int


class RevenueBreakdownItemOut(BaseModel):
    key: str
    label: str | None = None
    plan_id: int | None = None
    received_fen: int
    refunded_fen: int
    net_fen: int
    order_count: int
    refund_count: int


class RevenueReportOut(BaseModel):
    timezone: str
    date_from: str
    date_to: str
    granularity: RevenueGranularity
    summary: RevenueSummaryOut
    series: list[RevenueBucketOut]
    by_channel: list[RevenueBreakdownItemOut]
    by_plan: list[RevenueBreakdownItemOut]
    by_kind: list[RevenueBreakdownItemOut]
