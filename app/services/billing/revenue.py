"""Lightweight admin revenue aggregation service.

Computes received / refunded / net revenue over a local-timezone date range
directly from existing ``BillingOrder``, ``BillingInvoice``, ``BillingRefund``,
and ``RedemptionCode`` rows — no extra tables or schema migrations required.
"""

from __future__ import annotations

from calendar import monthrange
from collections import defaultdict
import csv
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
import io
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time import get_runtime_timezone, local_today
from app.db.models.billing import (
    BillingInvoice,
    BillingInvoiceTransaction,
    BillingOrder,
    BillingPayment,
    BillingRefund,
    Coupon,
    RedemptionCode,
)
from app.db.models.pterodactyl import PteroServer, PteroUser
from app.schemas.billing_revenue import (
    RevenueBreakdownItemOut,
    RevenueBucketOut,
    RevenueGranularity,
    RevenueReportOut,
    RevenueSummaryOut,
)
from app.services.billing import payments

MAX_RANGE_DAYS = 1826  # 5 years inclusive guard
_KNOWN_CHANNELS = ("alipay", "wechat", "taobao", "xianyu", "other")
_KNOWN_KINDS = ("new_purchase", "renew", "upgrade", "convert")


class InvalidDateRange(ValueError):
    """Raised when the requested report date range is malformed or too wide."""


def resolve_zone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo("UTC")


def local_date_range_to_utc(
    date_from: date | None,
    date_to: date | None,
    tz_name: str,
) -> tuple[datetime | None, datetime | None]:
    """Convert inclusive local-timezone dates to a half-open UTC-naive window."""
    tz = resolve_zone(tz_name)
    utc_start: datetime | None = None
    utc_end: datetime | None = None
    if date_from is not None:
        local_start = datetime(
            date_from.year, date_from.month, date_from.day, 0, 0, 0, tzinfo=tz
        )
        utc_start = local_start.astimezone(UTC).replace(tzinfo=None)
    if date_to is not None:
        next_day = date_to + timedelta(days=1)
        local_end = datetime(
            next_day.year, next_day.month, next_day.day, 0, 0, 0, tzinfo=tz
        )
        utc_end = local_end.astimezone(UTC).replace(tzinfo=None)
    return utc_start, utc_end


def _utc_naive_to_local_dt(dt: datetime, tz: ZoneInfo) -> datetime:
    aware = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt
    return aware.astimezone(tz)


def _normalize_channel(raw: str | None) -> str:
    ch = (raw or "").strip()
    mapped = payments.PAYMENT_CHANNELS.get(ch, ch)
    return mapped if mapped in _KNOWN_CHANNELS else "other"


def _bucket_key_for_dt(local_dt: datetime, granularity: RevenueGranularity) -> str:
    if granularity == "hour":
        return f"{local_dt.hour:02d}:00"
    d = local_dt.date()
    if granularity == "day":
        return d.isoformat()
    if granularity == "week":
        monday = d - timedelta(days=d.weekday())
        return monday.isoformat()
    return f"{d.year:04d}-{d.month:02d}"


def _build_empty_buckets(
    date_from: date,
    date_to: date,
    granularity: RevenueGranularity,
) -> list[tuple[str, date, date]]:
    buckets: list[tuple[str, date, date]] = []
    if granularity == "hour":
        for hour in range(24):
            buckets.append((f"{hour:02d}:00", date_from, date_to))
        return buckets

    if granularity == "day":
        cur = date_from
        while cur <= date_to:
            buckets.append((cur.isoformat(), cur, cur))
            cur += timedelta(days=1)
        return buckets

    if granularity == "week":
        cur = date_from - timedelta(days=date_from.weekday())
        while cur <= date_to:
            start = max(cur, date_from)
            end = min(cur + timedelta(days=6), date_to)
            buckets.append((cur.isoformat(), start, end))
            cur += timedelta(days=7)
        return buckets

    year, month = date_from.year, date_from.month
    while True:
        first_day = date(year, month, 1)
        if first_day > date_to:
            break
        last_day = date(year, month, monthrange(year, month)[1])
        buckets.append(
            (f"{year:04d}-{month:02d}", max(first_day, date_from), min(last_day, date_to))
        )
        if month == 12:
            year += 1
            month = 1
        else:
            month += 1
    return buckets


@dataclass
class _Acc:
    received_fen: int = 0
    refunded_fen: int = 0
    order_count: int = 0
    refund_count: int = 0
    label: str | None = None
    plan_id: int | None = None


def _plan_key_and_label(
    plan_id: int | None,
    plan_snapshot: Any,
) -> tuple[str, str]:
    snap = plan_snapshot if isinstance(plan_snapshot, dict) else {}
    code = str(snap.get("plan_code") or "").strip()
    name = str(snap.get("plan_name") or code or (f"#{plan_id}" if plan_id else "-"))
    if plan_id is not None:
        return f"plan:{plan_id}", name
    if code:
        return f"code:{code}", name
    return f"name:{name}", name


async def get_revenue_report(
    db: AsyncSession,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    granularity: RevenueGranularity = "day",
) -> RevenueReportOut:
    tz_name = await get_runtime_timezone(db)
    tz = resolve_zone(tz_name)
    today = local_today(tz_name)

    if date_from is None and date_to is None:
        date_to = today
        date_from = today - timedelta(days=29)
    elif date_from is None and date_to is not None:
        date_from = date_to - timedelta(days=29)
    elif date_from is not None and date_to is None:
        date_to = max(today, date_from)

    assert date_from is not None and date_to is not None
    if date_from > date_to:
        raise InvalidDateRange("开始日期不能晚于结束日期")
    if (date_to - date_from).days > MAX_RANGE_DAYS:
        raise InvalidDateRange("查询时间跨度不能超过 5 年")

    effective_granularity: RevenueGranularity = (
        "day" if granularity == "hour" and date_from != date_to else granularity
    )

    utc_start, utc_end = local_date_range_to_utc(date_from, date_to, tz_name)
    assert utc_start is not None and utc_end is not None

    # Deduplicated paid invoice metadata so joins never multiply order rows.
    paid_inv_subq = (
        select(
            BillingInvoice.order_id.label("order_id"),
            func.min(BillingInvoice.paid_at).label("paid_at"),
            func.min(BillingInvoice.gateway_code).label("gateway_code"),
        )
        .where(BillingInvoice.paid_at.is_not(None))
        .group_by(BillingInvoice.order_id)
        .subquery()
    )

    effective_ts = func.coalesce(paid_inv_subq.c.paid_at, BillingOrder.created_at)

    # Single-date attribution: every paid order's received, refunded, and net
    # amounts belong to its payment/completion date so summary KPIs, series,
    # breakdowns, and CSV exports always reconcile to the exact fen.
    orders_stmt = (
        select(
            BillingOrder.user_id,
            BillingOrder.plan_id,
            BillingOrder.plan_snapshot,
            BillingOrder.kind,
            BillingOrder.channel,
            BillingOrder.received_fen,
            BillingOrder.refunded_fen,
            effective_ts.label("effective_ts"),
            paid_inv_subq.c.gateway_code.label("inv_gateway_code"),
        )
        .outerjoin(paid_inv_subq, paid_inv_subq.c.order_id == BillingOrder.id)
        .where(
            BillingOrder.received_fen > 0,
            effective_ts >= utc_start,
            effective_ts < utc_end,
        )
        .order_by(effective_ts.asc(), BillingOrder.id.asc())
    )
    order_rows = (await db.execute(orders_stmt)).all()

    bucket_defs = _build_empty_buckets(date_from, date_to, effective_granularity)
    bucket_acc: dict[str, _Acc] = {key: _Acc() for key, _, _ in bucket_defs}

    channel_acc: dict[str, _Acc] = defaultdict(_Acc)
    plan_acc: dict[str, _Acc] = defaultdict(_Acc)
    kind_acc: dict[str, _Acc] = defaultdict(_Acc)

    total_received = 0
    total_refunded = 0
    total_orders = 0
    total_refunds = 0
    paying_users: set[int] = set()

    for row in order_rows:
        received = int(row.received_fen)
        refunded = min(int(row.refunded_fen or 0), received)
        has_refund = 1 if refunded > 0 else 0
        local_dt = _utc_naive_to_local_dt(row.effective_ts, tz)
        bkey = _bucket_key_for_dt(local_dt, effective_granularity)
        ch = _normalize_channel(row.channel or row.inv_gateway_code)
        kind = str(row.kind)
        pkey, pname = _plan_key_and_label(row.plan_id, row.plan_snapshot)

        total_received += received
        total_refunded += refunded
        total_orders += 1
        total_refunds += has_refund
        paying_users.add(int(row.user_id))

        if bkey in bucket_acc:
            bucket_acc[bkey].received_fen += received
            bucket_acc[bkey].refunded_fen += refunded
            bucket_acc[bkey].order_count += 1
            bucket_acc[bkey].refund_count += has_refund

        channel_acc[ch].received_fen += received
        channel_acc[ch].refunded_fen += refunded
        channel_acc[ch].order_count += 1
        channel_acc[ch].refund_count += has_refund

        kind_acc[kind].received_fen += received
        kind_acc[kind].refunded_fen += refunded
        kind_acc[kind].order_count += 1
        kind_acc[kind].refund_count += has_refund

        plan_acc[pkey].received_fen += received
        plan_acc[pkey].refunded_fen += refunded
        plan_acc[pkey].order_count += 1
        plan_acc[pkey].refund_count += has_refund
        plan_acc[pkey].label = pname
        plan_acc[pkey].plan_id = int(row.plan_id) if row.plan_id is not None else None

    series = [
        RevenueBucketOut(
            key=key,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            received_fen=bucket_acc[key].received_fen,
            refunded_fen=bucket_acc[key].refunded_fen,
            net_fen=bucket_acc[key].received_fen - bucket_acc[key].refunded_fen,
            order_count=bucket_acc[key].order_count,
            refund_count=bucket_acc[key].refund_count,
        )
        for key, start, end in bucket_defs
    ]

    def _serialize_breakdown(
        acc_map: dict[str, _Acc],
        *,
        fixed_order: tuple[str, ...] | None = None,
    ) -> list[RevenueBreakdownItemOut]:
        items: list[RevenueBreakdownItemOut] = []
        keys = list(acc_map.keys())
        if fixed_order is not None:
            order_idx = {k: i for i, k in enumerate(fixed_order)}
            keys.sort(
                key=lambda k: (
                    -(acc_map[k].received_fen - acc_map[k].refunded_fen),
                    -acc_map[k].received_fen,
                    -acc_map[k].order_count,
                    order_idx.get(k, 999),
                )
            )
        else:
            keys.sort(
                key=lambda k: (
                    -(acc_map[k].received_fen - acc_map[k].refunded_fen),
                    -acc_map[k].received_fen,
                    -acc_map[k].order_count,
                    acc_map[k].label or k,
                )
            )
        for key in keys:
            a = acc_map[key]
            items.append(
                RevenueBreakdownItemOut(
                    key=key,
                    label=a.label,
                    plan_id=a.plan_id,
                    received_fen=a.received_fen,
                    refunded_fen=a.refunded_fen,
                    net_fen=a.received_fen - a.refunded_fen,
                    order_count=a.order_count,
                    refund_count=a.refund_count,
                )
            )
        return items

    avg_order_fen = round(total_received / total_orders) if total_orders > 0 else 0

    return RevenueReportOut(
        timezone=tz_name,
        date_from=date_from.isoformat(),
        date_to=date_to.isoformat(),
        granularity=effective_granularity,
        summary=RevenueSummaryOut(
            received_fen=total_received,
            refunded_fen=total_refunded,
            net_fen=total_received - total_refunded,
            order_count=total_orders,
            refund_count=total_refunds,
            paying_user_count=len(paying_users),
            avg_order_fen=avg_order_fen,
        ),
        series=series,
        by_channel=_serialize_breakdown(channel_acc, fixed_order=_KNOWN_CHANNELS),
        by_plan=_serialize_breakdown(plan_acc),
        by_kind=_serialize_breakdown(kind_acc, fixed_order=_KNOWN_KINDS),
    )


_CSV_LABELS: dict[str, dict[str, dict[str, str]]] = {
    "zh": {
        "channel": {
            "alipay": "支付宝",
            "wechat": "微信支付",
            "taobao": "淘宝",
            "xianyu": "闲鱼",
            "other": "其他",
        },
        "kind": {
            "new_purchase": "新购",
            "renew": "续费",
            "upgrade": "升级",
            "convert": "试用转正",
        },
        "status": {
            "pending": "待支付",
            "processing": "处理中",
            "applied": "已生效",
            "apply_failed": "开通失败",
            "manual_review": "人工审核",
            "refunding": "退款中",
            "refunded": "已退款",
            "closed": "已关闭",
            "cancelled": "已取消",
        },
    },
    "en": {
        "channel": {
            "alipay": "Alipay",
            "wechat": "WeChat Pay",
            "taobao": "Taobao",
            "xianyu": "Xianyu",
            "other": "Other",
        },
        "kind": {
            "new_purchase": "New",
            "renew": "Renew",
            "upgrade": "Upgrade",
            "convert": "Trial conversion",
        },
        "status": {
            "pending": "Pending",
            "processing": "Processing",
            "applied": "Applied",
            "apply_failed": "Apply Failed",
            "manual_review": "Manual Review",
            "refunding": "Refunding",
            "refunded": "Refunded",
            "closed": "Closed",
            "cancelled": "Cancelled",
        },
    },
}

_CSV_HEADERS: dict[str, list[str]] = {
    "zh": [
        "收款时间",
        "下单时间",
        "订单号",
        "订单状态",
        "来源渠道",
        "支付方式",
        "订单类型",
        "套餐代码",
        "套餐名称",
        "周期数",
        "周期折扣(%)",
        "购买天数",
        "应付金额(元)",
        "优惠券抵扣(元)",
        "实收金额(元)",
        "已退金额(元)",
        "净收款(元)",
        "退款完成时间",
        "退款单号",
        "退款原因",
        "用户名",
        "用户邮箱",
        "目标服务器",
        "发票号",
        "渠道交易号",
        "外部订单号",
        "兑换码",
        "优惠券码",
        "操作人",
        "备注",
    ],
    "en": [
        "Received At",
        "Created At",
        "Order No",
        "Status",
        "Channel",
        "Payment Method",
        "Order Type",
        "Plan Code",
        "Plan Name",
        "Periods",
        "Period Discount (%)",
        "Days",
        "Payable (CNY)",
        "Coupon Discount (CNY)",
        "Received (CNY)",
        "Refunded (CNY)",
        "Net (CNY)",
        "Refunded At",
        "Refund No",
        "Refund Reason",
        "Username",
        "User Email",
        "Target Server",
        "Invoice No",
        "Channel Transaction ID",
        "External Order ID",
        "Redemption Code",
        "Coupon Code",
        "Operator",
        "Note",
    ],
}


def _safe_csv_text(val: str | None) -> str:
    if not val:
        return ""
    # Neutralize Excel formula injection on free-text fields.
    if val[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + val
    return val


def _fmt_local_dt(dt: datetime | None, tz: ZoneInfo) -> str:
    if dt is None:
        return ""
    aware = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt
    return aware.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")


def _fmt_fen(fen: int) -> str:
    return f"{fen / 100:.2f}"


async def export_revenue_csv(
    db: AsyncSession,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    lang: Literal["zh", "en"] = "zh",
) -> tuple[str, str]:
    """Build a UTF-8 BOM CSV with full received/refunded order details."""
    tz_name = await get_runtime_timezone(db)
    tz = resolve_zone(tz_name)
    today = local_today(tz_name)

    if date_from is None and date_to is None:
        date_to = today
        date_from = today - timedelta(days=29)
    elif date_from is None and date_to is not None:
        date_from = date_to - timedelta(days=29)
    elif date_from is not None and date_to is None:
        date_to = max(today, date_from)

    assert date_from is not None and date_to is not None
    if date_from > date_to:
        raise InvalidDateRange("开始日期不能晚于结束日期")
    if (date_to - date_from).days > MAX_RANGE_DAYS:
        raise InvalidDateRange("查询时间跨度不能超过 5 年")

    effective_granularity: RevenueGranularity = (
        "day" if granularity == "hour" and date_from != date_to else granularity
    )

    utc_start, utc_end = local_date_range_to_utc(date_from, date_to, tz_name)
    assert utc_start is not None and utc_end is not None

    paid_inv_subq = (
        select(
            BillingInvoice.order_id.label("order_id"),
            func.min(BillingInvoice.paid_at).label("paid_at"),
            func.min(BillingInvoice.gateway_code).label("gateway_code"),
        )
        .where(BillingInvoice.paid_at.is_not(None))
        .group_by(BillingInvoice.order_id)
        .subquery()
    )

    effective_ts = func.coalesce(paid_inv_subq.c.paid_at, BillingOrder.created_at)

    orders_stmt = (
        select(
            BillingOrder,
            effective_ts.label("effective_ts"),
            paid_inv_subq.c.gateway_code.label("inv_gateway_code"),
        )
        .outerjoin(paid_inv_subq, paid_inv_subq.c.order_id == BillingOrder.id)
        .where(
            BillingOrder.received_fen > 0,
            effective_ts >= utc_start,
            effective_ts < utc_end,
        )
        .order_by(effective_ts.desc(), BillingOrder.id.desc())
    )
    order_triples = (await db.execute(orders_stmt)).all()
    order_ids = [o.id for o, _, _ in order_triples]

    users_map: dict[int, tuple[str, str]] = {}
    servers_map: dict[int, str] = {}
    invoices_by_order: dict[int, list[BillingInvoice]] = defaultdict(list)
    txs_by_invoice: dict[int, list[BillingInvoiceTransaction]] = defaultdict(list)
    payments_by_order: dict[int, list[BillingPayment]] = defaultdict(list)
    refunds_by_order: dict[int, list[BillingRefund]] = defaultdict(list)
    redemption_by_order: dict[int, str] = {}
    coupons_map: dict[int, str] = {}

    if order_ids:
        user_ids = {o.user_id for o, _, _ in order_triples if o.user_id}
        if user_ids:
            u_rows = (
                await db.execute(
                    select(PteroUser.id, PteroUser.username, PteroUser.email).where(
                        PteroUser.id.in_(user_ids)
                    )
                )
            ).all()
            users_map = {int(uid): (str(uname), str(email or "")) for uid, uname, email in u_rows}

        server_ids = {o.target_server_id for o, _, _ in order_triples if o.target_server_id}
        if server_ids:
            s_rows = (
                await db.execute(
                    select(PteroServer.id, PteroServer.name).where(
                        PteroServer.id.in_(server_ids)
                    )
                )
            ).all()
            servers_map = {int(sid): str(sname) for sid, sname in s_rows}

        inv_rows = (
            await db.scalars(
                select(BillingInvoice)
                .where(BillingInvoice.order_id.in_(order_ids))
                .order_by(BillingInvoice.id.asc())
            )
        ).all()
        inv_ids: list[int] = []
        for inv in inv_rows:
            invoices_by_order[inv.order_id].append(inv)
            inv_ids.append(inv.id)

        if inv_ids:
            tx_rows = (
                await db.scalars(
                    select(BillingInvoiceTransaction)
                    .where(
                        BillingInvoiceTransaction.invoice_id.in_(inv_ids),
                        BillingInvoiceTransaction.status.in_(("succeeded", "refunded")),
                    )
                    .order_by(BillingInvoiceTransaction.id.asc())
                )
            ).all()
            for tx in tx_rows:
                txs_by_invoice[tx.invoice_id].append(tx)

        pay_rows = (
            await db.scalars(
                select(BillingPayment)
                .where(
                    BillingPayment.order_id.in_(order_ids),
                    BillingPayment.status == "paid",
                )
                .order_by(BillingPayment.id.asc())
            )
        ).all()
        for pay in pay_rows:
            payments_by_order[pay.order_id].append(pay)

        ref_rows = (
            await db.scalars(
                select(BillingRefund)
                .where(
                    BillingRefund.order_id.in_(order_ids),
                    BillingRefund.status == "succeeded",
                    BillingRefund.automatic.is_(False),
                )
                .order_by(BillingRefund.updated_at.asc(), BillingRefund.id.asc())
            )
        ).all()
        for ref in ref_rows:
            refunds_by_order[ref.order_id].append(ref)

        rc_rows = (
            await db.execute(
                select(RedemptionCode.order_id, RedemptionCode.code).where(
                    RedemptionCode.order_id.in_(order_ids)
                )
            )
        ).all()
        redemption_by_order = {
            int(oid): str(code) for oid, code in rc_rows if oid is not None
        }

        coupon_ids = {o.coupon_id for o, _, _ in order_triples if o.coupon_id}
        if coupon_ids:
            c_rows = (
                await db.execute(
                    select(Coupon.id, Coupon.code).where(Coupon.id.in_(coupon_ids))
                )
            ).all()
            coupons_map = {int(cid): str(code) for cid, code in c_rows}

    labels = _CSV_LABELS[lang]
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(_CSV_HEADERS[lang])

    for order, eff_ts, inv_gw in order_triples:
        snap = order.plan_snapshot if isinstance(order.plan_snapshot, dict) else {}
        plan_code = str(snap.get("plan_code") or "")
        plan_name = str(snap.get("plan_name") or plan_code)
        ch = _normalize_channel(order.channel or inv_gw)
        received = int(order.received_fen)
        refunded = min(int(order.refunded_fen or 0), received)

        invs = invoices_by_order.get(order.id, [])
        invoice_nos = " / ".join(inv.invoice_no for inv in invs)
        tx_ids: list[str] = []
        for inv in invs:
            for tx in txs_by_invoice.get(inv.id, []):
                if tx.transaction_id and tx.transaction_id not in tx_ids:
                    tx_ids.append(tx.transaction_id)

        pays = payments_by_order.get(order.id, [])
        methods: list[str] = []
        for pay in pays:
            if pay.method and pay.method not in methods:
                methods.append(pay.method)
            if pay.transaction_id and pay.transaction_id not in tx_ids:
                tx_ids.append(pay.transaction_id)

        refs = refunds_by_order.get(order.id, [])
        latest_refund_at = refs[-1].updated_at if refs else None
        refund_nos: list[str] = []
        refund_reasons: list[str] = []
        for r in refs:
            ref_tag = r.refund_no
            ext_tag = r.gateway_refund_id or r.external_refund_id
            if ext_tag:
                ref_tag = f"{ref_tag} ({ext_tag})"
            refund_nos.append(ref_tag)
            if r.reason:
                refund_reasons.append(r.reason)

        u_info = users_map.get(order.user_id)
        username = u_info[0] if u_info else (f"#{order.user_id}" if order.user_id else "")
        email = u_info[1] if u_info else ""
        server_name = (
            servers_map.get(order.target_server_id, f"#{order.target_server_id}")
            if order.target_server_id
            else ""
        )
        redemption_code = redemption_by_order.get(order.id, "")
        coupon_code = coupons_map.get(order.coupon_id, "") if order.coupon_id else ""

        writer.writerow(
            [
                _fmt_local_dt(eff_ts, tz),
                _fmt_local_dt(order.created_at, tz),
                order.order_no,
                labels["status"].get(str(order.status), str(order.status)),
                labels["channel"].get(ch, ch),
                " / ".join(methods),
                labels["kind"].get(str(order.kind), str(order.kind)),
                _safe_csv_text(plan_code),
                _safe_csv_text(plan_name),
                order.period_count,
                f"{order.discount_pct:g}",
                order.total_days,
                _fmt_fen(order.total_fen),
                _fmt_fen(order.coupon_discount_fen),
                _fmt_fen(received),
                _fmt_fen(refunded),
                _fmt_fen(received - refunded),
                _fmt_local_dt(latest_refund_at, tz),
                _safe_csv_text(" / ".join(refund_nos)),
                _safe_csv_text(" / ".join(refund_reasons)),
                _safe_csv_text(username),
                _safe_csv_text(email),
                _safe_csv_text(server_name),
                invoice_nos,
                _safe_csv_text(" / ".join(tx_ids)),
                _safe_csv_text(order.external_order_id),
                _safe_csv_text(redemption_code),
                _safe_csv_text(coupon_code),
                _safe_csv_text(order.operator),
                _safe_csv_text(order.channel_note),
            ]
        )

    filename = f"revenue-orders-{date_from.isoformat()}_{date_to.isoformat()}.csv"
    return buf.getvalue(), filename
