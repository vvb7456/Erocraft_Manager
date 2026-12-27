<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { BarChart, PieChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

import { useApiFetch } from '@/composables/useApiFetch'
import { apiErrorMessage } from '@/composables/apiClient'
import { useToast } from '@/composables/useToast'

import PageHeader from '@/components/layout/PageHeader.vue'
import KpiTile from '@/components/dashboard/KpiTile.vue'
import BaseCard from '@/components/ui/BaseCard.vue'
import BaseButton from '@/components/ui/BaseButton.vue'
import BaseSelect from '@/components/form/BaseSelect.vue'
import BaseInput from '@/components/form/BaseInput.vue'
import DataTable from '@/components/ui/DataTable.vue'
import CardKV from '@/components/ui/CardKV.vue'
import Badge from '@/components/ui/Badge.vue'
import MsIcon from '@/components/ui/MsIcon.vue'
import Spinner from '@/components/ui/Spinner.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import AlertBanner from '@/components/ui/AlertBanner.vue'

use([BarChart, PieChart, GridComponent, TooltipComponent, CanvasRenderer])

defineOptions({ name: 'AdminRevenuePage' })

type Granularity = 'hour' | 'day' | 'week' | 'month'
type PresetKey = 'today' | '7d' | '30d' | 'thisMonth' | 'lastMonth' | '365d' | 'custom'

interface RevenueSummary {
  received_fen: number
  refunded_fen: number
  net_fen: number
  order_count: number
  refund_count: number
  paying_user_count: number
  avg_order_fen: number
}

interface RevenueBucket {
  key: string
  start_date: string
  end_date: string
  received_fen: number
  refunded_fen: number
  net_fen: number
  order_count: number
  refund_count: number
}

interface RevenueBreakdownItem {
  key: string
  label: string | null
  plan_id: number | null
  received_fen: number
  refunded_fen: number
  net_fen: number
  order_count: number
  refund_count: number
}

interface RevenueReport {
  timezone: string
  date_from: string
  date_to: string
  granularity: Granularity
  summary: RevenueSummary
  series: RevenueBucket[]
  by_channel: RevenueBreakdownItem[]
  by_plan: RevenueBreakdownItem[]
  by_kind: RevenueBreakdownItem[]
}

const { t, locale } = useI18n({ useScope: 'global' })
const { get, raw, handleError } = useApiFetch()
const { toast } = useToast()

// ── Filters ──
const preset = ref<PresetKey>('30d')
const dateFrom = ref('')
const dateTo = ref('')

const serverToday = ref('')
const report = ref<RevenueReport | null>(null)
const loading = ref(true)
const errorMsg = ref<string | null>(null)

const presetOptions = computed(() => [
  { value: 'today',     label: t('billing.admin.revenue.presets.today') },
  { value: '7d',        label: t('billing.admin.revenue.presets.7d') },
  { value: '30d',       label: t('billing.admin.revenue.presets.30d') },
  { value: 'thisMonth', label: t('billing.admin.revenue.presets.thisMonth') },
  { value: 'lastMonth', label: t('billing.admin.revenue.presets.lastMonth') },
  { value: '365d',      label: t('billing.admin.revenue.presets.365d') },
  { value: 'custom',    label: t('billing.admin.revenue.presets.custom') },
])

function autoGranularity(from: string, to: string): Granularity {
  if (!from || !to) return 'day'
  const diffDays = Math.round((parseYmd(to).getTime() - parseYmd(from).getTime()) / 86_400_000) + 1
  if (diffDays <= 1) return 'hour'
  if (diffDays <= 60) return 'day'
  if (diffDays <= 180) return 'week'
  return 'month'
}

const activeGranularity = computed<Granularity>(() =>
  report.value?.granularity ?? autoGranularity(dateFrom.value, dateTo.value),
)

// ── Date math (pure calendar arithmetic on YYYY-MM-DD strings) ──
function localTodayStr(): string {
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function parseYmd(ymd: string): Date {
  const [y, m, d] = ymd.split('-').map(Number)
  return new Date(Date.UTC(y || 1970, (m || 1) - 1, d || 1))
}

function formatUtcYmd(dt: Date): string {
  const y = dt.getUTCFullYear()
  const m = String(dt.getUTCMonth() + 1).padStart(2, '0')
  const d = String(dt.getUTCDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function shiftDays(ymd: string, delta: number): string {
  const dt = parseYmd(ymd)
  dt.setUTCDate(dt.getUTCDate() + delta)
  return formatUtcYmd(dt)
}

function resolvePresetRange(p: Exclude<PresetKey, 'custom'>, anchorToday: string): [string, string] {
  if (p === 'today') return [anchorToday, anchorToday]
  if (p === '7d') return [shiftDays(anchorToday, -6), anchorToday]
  if (p === '30d') return [shiftDays(anchorToday, -29), anchorToday]
  if (p === '365d') return [shiftDays(anchorToday, -364), anchorToday]
  const dt = parseYmd(anchorToday)
  if (p === 'thisMonth') {
    const first = new Date(Date.UTC(dt.getUTCFullYear(), dt.getUTCMonth(), 1))
    return [formatUtcYmd(first), anchorToday]
  }
  const prevEnd = new Date(Date.UTC(dt.getUTCFullYear(), dt.getUTCMonth(), 0))
  const prevStart = new Date(Date.UTC(prevEnd.getUTCFullYear(), prevEnd.getUTCMonth(), 1))
  return [formatUtcYmd(prevStart), formatUtcYmd(prevEnd)]
}

let syncingPreset = false
function onPresetChange(next: string | number | boolean | (string | number | boolean)[]) {
  if (Array.isArray(next)) return
  const key = String(next) as PresetKey
  preset.value = key
  if (key === 'custom') return
  const anchor = serverToday.value || localTodayStr()
  const [from, to] = resolvePresetRange(key, anchor)
  syncingPreset = true
  dateFrom.value = from
  dateTo.value = to
  syncingPreset = false
  void loadReport()
}

function onCustomDateChange() {
  if (syncingPreset) return
  preset.value = 'custom'
  if (!dateFrom.value || !dateTo.value) return
  if (dateFrom.value > dateTo.value) {
    errorMsg.value = t('billing.admin.revenue.invalidRange')
    return
  }
  void loadReport()
}

// ── Fetching ──
let reqSeq = 0
async function loadReport(opts?: { initial?: boolean }) {
  const seq = ++reqSeq
  loading.value = true
  errorMsg.value = null
  const params = new URLSearchParams()
  const gran: Granularity = opts?.initial ? 'day' : autoGranularity(dateFrom.value, dateTo.value)
  params.set('granularity', gran)
  if (!opts?.initial) {
    if (dateFrom.value) params.set('date_from', dateFrom.value)
    if (dateTo.value) params.set('date_to', dateTo.value)
  }
  try {
    const res = await get<RevenueReport>(`/api/admin/billing/revenue?${params}`, { silent: true })
    if (seq !== reqSeq) return
    report.value = res
    if (opts?.initial) {
      serverToday.value = res.date_to
      syncingPreset = true
      dateFrom.value = res.date_from
      dateTo.value = res.date_to
      syncingPreset = false
    }
  } catch (err) {
    if (seq !== reqSeq) return
    errorMsg.value = apiErrorMessage(err) || t('billing.admin.revenue.loadFailed')
  } finally {
    if (seq === reqSeq) loading.value = false
  }
}

// ── Formatting helpers ──
function formatYuan(fen: number): string {
  const sign = fen < 0 ? '-' : ''
  const abs = Math.abs(fen) / 100
  return `${sign}¥${abs.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function formatShare(part: number, total: number): string {
  if (total <= 0) return '—'
  const pct = Math.round((Math.max(0, part) / total) * 1000) / 10
  return `${pct}%`
}

function channelLabel(key: string): string {
  if (['alipay', 'wechat', 'taobao', 'xianyu', 'other'].includes(key)) {
    return t(`billing.channel.${key}`)
  }
  return key
}

// Shared channel palette for both the donut slices and the table badges so
// left chart and right table match 1:1.
function channelBadgeColor(key: string): string {
  switch (key) {
    case 'alipay': return 'var(--blue)'
    case 'wechat': return 'var(--green)'
    case 'taobao': return 'var(--amber)'
    case 'xianyu': return 'var(--ac)'
    default:       return 'var(--t3)'
  }
}

function kindLabel(key: string): string {
  if (key === 'new_purchase') return t('billing.admin.orders.kindNewPurchase')
  if (key === 'upgrade') return t('billing.admin.orders.kindUpgrade')
  if (key === 'convert') return t('billing.admin.orders.kindConvert')
  return t('billing.admin.orders.kindRenew')
}

function kindColor(key: string): string {
  switch (key) {
    case 'new_purchase': return 'var(--blue)'
    case 'renew':        return 'var(--green)'
    case 'upgrade':      return 'var(--amber)'
    case 'convert':      return 'var(--ac)'
    default:             return 'var(--t3)'
  }
}

function bucketLabel(b: RevenueBucket): string {
  if (activeGranularity.value === 'hour') {
    return `${b.start_date} ${b.key}`
  }
  if (activeGranularity.value === 'week') {
    return `${b.start_date} ~ ${b.end_date}`
  }
  if (activeGranularity.value === 'month') {
    const [y, m] = b.key.split('-').map(Number)
    const lastDay = new Date(Date.UTC(y || 1970, m || 1, 0)).getUTCDate()
    const fullStart = `${b.key}-01`
    const fullEnd = `${b.key}-${String(lastDay).padStart(2, '0')}`
    if (b.start_date !== fullStart || b.end_date !== fullEnd) {
      return `${b.key} (${b.start_date} ~ ${b.end_date})`
    }
  }
  return b.key
}

// ── Theme tokens (mirrors DashboardPage / DashboardTrendsChart) ──
type Tokens = {
  bg2: string; bd: string; t1: string; t2: string; t3: string
  ac: string; green: string; blue: string; amber: string; red: string
}
const DEFAULT_TOKENS: Tokens = {
  bg2: '#182020', bd: '#263434', t1: '#e4ece8', t2: '#94a8a0', t3: '#5a706a',
  ac: '#14b8a6', green: '#34d399', blue: '#60a5fa', amber: '#f59e0b', red: '#ef6060',
}
const tokens = ref<Tokens>({ ...DEFAULT_TOKENS })
let themeObserver: MutationObserver | null = null
function readTokens() {
  if (typeof document === 'undefined') return
  const cs = getComputedStyle(document.documentElement)
  const pick = (n: string, fb: string) => cs.getPropertyValue(n).trim() || fb
  tokens.value = {
    bg2: pick('--bg2', DEFAULT_TOKENS.bg2),
    bd: pick('--bd', DEFAULT_TOKENS.bd),
    t1: pick('--t1', DEFAULT_TOKENS.t1),
    t2: pick('--t2', DEFAULT_TOKENS.t2),
    t3: pick('--t3', DEFAULT_TOKENS.t3),
    ac: pick('--ac', DEFAULT_TOKENS.ac),
    green: pick('--green', DEFAULT_TOKENS.green),
    blue: pick('--blue', DEFAULT_TOKENS.blue),
    amber: pick('--amber', DEFAULT_TOKENS.amber),
    red: pick('--red', DEFAULT_TOKENS.red),
  }
}

onMounted(() => {
  readTokens()
  if (typeof MutationObserver !== 'undefined') {
    themeObserver = new MutationObserver(readTokens)
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'class'] })
  }
  void loadReport({ initial: true })
})
onUnmounted(() => {
  themeObserver?.disconnect()
  themeObserver = null
})

// ── Derived views ──
const hasAnyActivity = computed(() => {
  const s = report.value?.summary
  return !!s && (s.order_count > 0 || s.refund_count > 0)
})

const refundRateText = computed(() => {
  const s = report.value?.summary
  if (!s) return '0%'
  if (s.received_fen <= 0) return s.refunded_fen > 0 ? '—' : '0%'
  return `${((s.refunded_fen / s.received_fen) * 100).toFixed(1)}%`
})

const hasPositiveNetChannels = computed(() =>
  (report.value?.by_channel ?? []).some(i => i.net_fen > 0),
)

const channelColorMap = computed<Record<string, string>>(() => {
  const tk = tokens.value
  return {
    alipay: tk.blue,
    wechat: tk.green,
    taobao: tk.amber,
    xianyu: tk.ac,
    other: tk.t3,
  }
})

// ── Charts ──
const trendChartOption = computed(() => {
  const list = report.value?.series ?? []
  const tk = tokens.value
  const labels = list.map(b => b.key)
  const netData = list.map(b => Math.max(0, Number((b.net_fen / 100).toFixed(2))))

  return {
    backgroundColor: 'transparent',
    grid: { left: 8, right: 8, top: 14, bottom: 24 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: tk.bg2,
      borderColor: tk.bd,
      textStyle: { color: tk.t1, fontSize: 12 },
      axisPointer: { type: 'shadow' },
      formatter: (params: unknown) => {
        const items = Array.isArray(params) ? params : []
        const idx = typeof items[0]?.dataIndex === 'number' ? items[0].dataIndex : -1
        const b = idx >= 0 ? list[idx] : undefined
        if (!b) return ''
        const title = bucketLabel(b)
        const lines = [
          `<div style="font-weight:600;margin-bottom:4px">${title}</div>`,
          `<div>${t('billing.admin.revenue.col.net')}: <b>${formatYuan(b.net_fen)}</b></div>`,
          `<div>${t('billing.admin.revenue.col.orders')}: <b>${b.order_count}</b></div>`,
        ]
        if (b.refunded_fen > 0) {
          lines.push(`<div>${t('billing.admin.revenue.col.received')}: <b>${formatYuan(b.received_fen)}</b></div>`)
          lines.push(`<div>${t('billing.admin.revenue.col.refunded')}: <b>${formatYuan(b.refunded_fen)}</b></div>`)
        }
        return lines.join('')
      },
    },
    xAxis: {
      type: 'category',
      data: labels,
      axisLine: { lineStyle: { color: tk.bd } },
      axisTick: { show: false },
      axisLabel: {
        color: tk.t3,
        fontSize: 11,
        hideOverlap: true,
        formatter: (v: string) => (v.length === 10 ? v.slice(5) : v),
      },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      min: 0,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { show: false },
      splitLine: { lineStyle: { color: tk.bd, type: 'dashed' as const, opacity: 0.4 } },
    },
    series: [
      {
        name: t('billing.admin.revenue.col.net'),
        type: 'bar',
        barMaxWidth: 28,
        itemStyle: { color: tk.ac, borderRadius: [4, 4, 0, 0] },
        data: netData,
      },
    ],
  }
})

const sourceDonutOption = computed(() => {
  const items = (report.value?.by_channel ?? []).filter(i => i.net_fen > 0)
  const total = report.value?.summary.net_fen ?? 0
  const tk = tokens.value
  const cmap = channelColorMap.value
  return {
    backgroundColor: 'transparent',
    tooltip: {
      trigger: 'item',
      backgroundColor: tk.bg2,
      borderColor: tk.bd,
      textStyle: { color: tk.t1, fontSize: 12 },
      formatter: (p: { name?: string; value?: number; percent?: number }) => {
        const fen = Math.round(Number(p.value ?? 0) * 100)
        return `${p.name ?? ''}: ${formatYuan(fen)} (${p.percent ?? 0}%)`
      },
    },
    legend: { show: false },
    series: [{
      type: 'pie',
      radius: ['62%', '82%'],
      center: ['50%', '50%'],
      avoidLabelOverlap: false,
      label: {
        show: true,
        position: 'center',
        formatter: () => `{total|${formatYuan(total)}}\n{sub|${t('billing.admin.revenue.kpi.net')}}`,
        rich: {
          total: { fontSize: 20, fontWeight: 700, color: tk.t1, lineHeight: 28 },
          sub: { fontSize: 11, color: tk.t3, lineHeight: 16 },
        },
      },
      labelLine: { show: false },
      itemStyle: { borderRadius: 4, borderColor: tk.bg2, borderWidth: 2 },
      emphasis: { scale: true, scaleSize: 4 },
      data: items.map(item => ({
        name: channelLabel(item.key),
        value: Number((item.net_fen / 100).toFixed(2)),
        itemStyle: { color: cmap[item.key] || tk.ac },
      })),
    }],
  }
})

// ── CSV Export (full order & payment details from backend) ──
const exporting = ref(false)
async function exportCsv() {
  if (!report.value || exporting.value) return
  exporting.value = true
  try {
    const params = new URLSearchParams()
    params.set('date_from', report.value.date_from)
    params.set('date_to', report.value.date_to)
    params.set('lang', String(locale.value).startsWith('en') ? 'en' : 'zh')
    const res = await raw(`/api/admin/billing/revenue/export?${params}`)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `revenue-orders-${report.value.date_from}_${report.value.date_to}.csv`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    toast(t('billing.admin.revenue.exportDone'), 'success')
  } catch (err) {
    handleError(err)
  } finally {
    exporting.value = false
  }
}
</script>

<template>
  <PageHeader icon="monitoring" :title="t('billing.admin.revenue.pageTitle')">
    <template #controls>
      <BaseButton variant="primary" size="sm" :loading="exporting" :disabled="!report || !hasAnyActivity" @click="exportCsv">
        <MsIcon name="download" size="xs" /> {{ t('billing.admin.revenue.exportCsv') }}
      </BaseButton>
    </template>
  </PageHeader>

  <div class="page-body">
    <AlertBanner v-if="errorMsg" tone="danger">
      <div class="error-banner-row">
        <span>{{ errorMsg }}</span>
        <BaseButton size="sm" variant="ghost" :loading="loading" @click="loadReport({ initial: !report })">
          {{ t('billing.admin.revenue.retry') }}
        </BaseButton>
      </div>
    </AlertBanner>

    <div v-if="loading && !report" class="rev-loading">
      <Spinner size="lg" />
    </div>

    <template v-else-if="report">
      <!-- ── KPI Row ── -->
      <div class="kpi-row">
        <KpiTile
          icon="account_balance_wallet"
          :label="t('billing.admin.revenue.kpi.net')"
          :value="formatYuan(report.summary.net_fen)"
          :sub-items="[
            { label: t('billing.admin.revenue.kpi.orders'), value: report.summary.order_count },
            { label: t('billing.admin.revenue.kpi.payingUsers'), value: report.summary.paying_user_count },
          ]"
        />
        <KpiTile
          icon="payments"
          :label="t('billing.admin.revenue.kpi.received')"
          :value="formatYuan(report.summary.received_fen)"
          :sub-items="[
            { label: t('billing.admin.revenue.kpi.avgOrder'), value: formatYuan(report.summary.avg_order_fen) },
          ]"
        />
        <KpiTile
          icon="undo"
          :label="t('billing.admin.revenue.kpi.refunded')"
          :value="formatYuan(report.summary.refunded_fen)"
          :sub-items="[
            { label: t('billing.admin.revenue.kpi.refundCount'), value: report.summary.refund_count },
            { label: t('billing.admin.revenue.kpi.refundRate'), value: refundRateText },
          ]"
        />
      </div>

      <!-- ── Trend Chart ── -->
      <section class="rev-section">
        <header class="sec-head">
          <div class="sec-title">
            <MsIcon name="trending_up" size="sm" />
            <h3>{{ t('billing.admin.revenue.section.trend') }}</h3>
          </div>
          <div class="rev-filters" :class="{ 'rev-filters--custom': preset === 'custom' }">
            <div v-if="preset === 'custom'" class="date-range-inputs">
              <BaseInput
                v-model="dateFrom"
                type="date"
                class="date-input"
                :aria-label="t('billing.admin.revenue.dateFrom')"
                @update:model-value="onCustomDateChange"
              />
              <span class="date-sep">—</span>
              <BaseInput
                v-model="dateTo"
                type="date"
                class="date-input"
                :aria-label="t('billing.admin.revenue.dateTo')"
                @update:model-value="onCustomDateChange"
              />
            </div>
            <BaseSelect
              class="preset-select"
              :model-value="preset"
              :options="presetOptions"
              :prefix="t('billing.admin.revenue.presetPrefix') + ': '"
              size="sm"
              @update:model-value="onPresetChange"
            />
          </div>
        </header>

        <BaseCard variant="bg2" class="trend-card">
          <div v-if="!hasAnyActivity" class="card-empty">
            <EmptyState
              icon="receipt_long"
              :title="t('billing.admin.revenue.empty')"
              density="compact"
            />
          </div>
          <div v-else class="trend-chart-wrap" :aria-busy="loading ? 'true' : undefined">
            <VChart class="trend-chart" :option="trendChartOption" autoresize />
          </div>
        </BaseCard>
      </section>

      <!-- ── By Channel ── -->
      <section class="rev-section">
        <header class="sec-head">
          <div class="sec-title">
            <MsIcon name="pie_chart" size="sm" />
            <h3>{{ t('billing.admin.revenue.section.source') }}</h3>
          </div>
        </header>

        <BaseCard variant="bg2">
          <div v-if="!report.by_channel.length" class="card-empty">
            <EmptyState
              icon="pie_chart"
              :title="t('billing.admin.revenue.empty')"
              density="compact"
            />
          </div>
          <div v-else class="source-grid" :class="{ 'source-grid--table-only': !hasPositiveNetChannels }">
            <div v-if="hasPositiveNetChannels" class="source-chart-wrap">
              <VChart class="donut-chart" :option="sourceDonutOption" autoresize />
            </div>
            <div class="source-table-wrap">
              <DataTable
                :items="report.by_channel"
                :loading="loading"
                hide-pagination
                row-key="key"
              >
                <template #header>
                  <th class="col-name">{{ t('billing.admin.revenue.col.source') }}</th>
                  <th class="col-num">{{ t('billing.admin.revenue.col.received') }}</th>
                  <th class="col-num">{{ t('billing.admin.revenue.col.refunded') }}</th>
                  <th class="col-num">{{ t('billing.admin.revenue.col.net') }}</th>
                  <th class="col-count">{{ t('billing.admin.revenue.col.orders') }}</th>
                  <th class="col-share">{{ t('billing.admin.revenue.col.share') }}</th>
                </template>
                <template #row="{ item }">
                  <td class="col-name">
                    <Badge :color="channelBadgeColor(item.key)">
                      {{ channelLabel(item.key) }}
                    </Badge>
                  </td>
                  <td class="col-num mono">{{ formatYuan(item.received_fen) }}</td>
                  <td class="col-num mono" :class="{ 'text-amber': item.refunded_fen > 0 }">
                    {{ formatYuan(item.refunded_fen) }}
                  </td>
                  <td class="col-num mono text-strong">{{ formatYuan(item.net_fen) }}</td>
                  <td class="col-count mono">{{ item.order_count }}</td>
                  <td class="col-share mono">
                    {{ formatShare(item.net_fen, report.summary.net_fen) }}
                  </td>
                </template>
                <template #card="{ item }">
                  <div class="m-card-body">
                    <div class="card-row--main">
                      <Badge size="sm" :color="channelBadgeColor(item.key)">
                        {{ channelLabel(item.key) }}
                      </Badge>
                      <span class="card-amount mono">{{ formatYuan(item.net_fen) }}</span>
                    </div>
                    <div class="card-detail">
                      <CardKV :label="t('billing.admin.revenue.col.received')">
                        <span class="mono">{{ formatYuan(item.received_fen) }}</span>
                      </CardKV>
                      <CardKV :label="t('billing.admin.revenue.col.refunded')">
                        <span class="mono" :class="{ 'text-amber': item.refunded_fen > 0 }">
                          {{ formatYuan(item.refunded_fen) }}
                        </span>
                      </CardKV>
                      <CardKV :label="t('billing.admin.revenue.col.orders')">
                        <span class="mono">{{ item.order_count }}</span>
                      </CardKV>
                      <CardKV :label="t('billing.admin.revenue.col.share')">
                        <span class="mono">{{ formatShare(item.net_fen, report.summary.net_fen) }}</span>
                      </CardKV>
                    </div>
                  </div>
                </template>
              </DataTable>
            </div>
          </div>
        </BaseCard>
      </section>

      <!-- ── By Plan & By Order Kind ── -->
      <div class="breakdown-row">
        <section class="rev-section">
          <header class="sec-head">
            <div class="sec-title">
              <MsIcon name="local_offer" size="sm" />
              <h3>{{ t('billing.admin.revenue.section.byPlan') }}</h3>
            </div>
          </header>
          <BaseCard
            variant="bg2"
            :padding="false"
            class="stretch-card table-card"
            :class="{ 'table-card--filled': report.by_plan.length > 0 }"
          >
            <DataTable
              :items="report.by_plan"
              :loading="loading"
              hide-pagination
              row-key="key"
            >
              <template #empty>
                <div class="card-empty">
                  <EmptyState
                    icon="local_offer"
                    :title="t('billing.admin.revenue.empty')"
                    density="compact"
                  />
                </div>
              </template>
              <template #header>
                <th class="col-plan-name">{{ t('billing.admin.revenue.col.plan') }}</th>
                <th class="col-num">{{ t('billing.admin.revenue.col.net') }}</th>
                <th class="col-count">{{ t('billing.admin.revenue.col.orders') }}</th>
                <th class="col-share">{{ t('billing.admin.revenue.col.share') }}</th>
              </template>
              <template #row="{ item }">
                <td class="col-plan-name">
                  <span class="plan-ellipsis">{{ item.label || item.key }}</span>
                </td>
                <td class="col-num mono text-strong">{{ formatYuan(item.net_fen) }}</td>
                <td class="col-count mono">{{ item.order_count }}</td>
                <td class="col-share mono">
                  {{ formatShare(item.net_fen, report.summary.net_fen) }}
                </td>
              </template>
              <template #card="{ item }">
                <div class="m-card-body">
                  <div class="card-row--main">
                    <span class="card-name">{{ item.label || item.key }}</span>
                    <span class="card-amount mono">{{ formatYuan(item.net_fen) }}</span>
                  </div>
                  <div class="card-detail">
                    <CardKV :label="t('billing.admin.revenue.col.orders')">
                      <span class="mono">{{ item.order_count }}</span>
                    </CardKV>
                    <CardKV :label="t('billing.admin.revenue.col.share')">
                      <span class="mono">{{ formatShare(item.net_fen, report.summary.net_fen) }}</span>
                    </CardKV>
                  </div>
                </div>
              </template>
            </DataTable>
          </BaseCard>
        </section>

        <section class="rev-section">
          <header class="sec-head">
            <div class="sec-title">
              <MsIcon name="receipt_long" size="sm" />
              <h3>{{ t('billing.admin.revenue.section.byKind') }}</h3>
            </div>
          </header>
          <BaseCard
            variant="bg2"
            :padding="false"
            class="stretch-card table-card"
            :class="{ 'table-card--filled': report.by_kind.length > 0 }"
          >
            <DataTable
              :items="report.by_kind"
              :loading="loading"
              hide-pagination
              row-key="key"
            >
              <template #empty>
                <div class="card-empty">
                  <EmptyState
                    icon="receipt_long"
                    :title="t('billing.admin.revenue.empty')"
                    density="compact"
                  />
                </div>
              </template>
              <template #header>
                <th class="col-kind-name">{{ t('billing.admin.revenue.col.kind') }}</th>
                <th class="col-num">{{ t('billing.admin.revenue.col.net') }}</th>
                <th class="col-count">{{ t('billing.admin.revenue.col.orders') }}</th>
                <th class="col-share">{{ t('billing.admin.revenue.col.share') }}</th>
              </template>
              <template #row="{ item }">
                <td class="col-kind-name">
                  <Badge :color="kindColor(item.key)">{{ kindLabel(item.key) }}</Badge>
                </td>
                <td class="col-num mono text-strong">{{ formatYuan(item.net_fen) }}</td>
                <td class="col-count mono">{{ item.order_count }}</td>
                <td class="col-share mono">
                  {{ formatShare(item.net_fen, report.summary.net_fen) }}
                </td>
              </template>
              <template #card="{ item }">
                <div class="m-card-body">
                  <div class="card-row--main">
                    <Badge size="sm" :color="kindColor(item.key)">{{ kindLabel(item.key) }}</Badge>
                    <span class="card-amount mono">{{ formatYuan(item.net_fen) }}</span>
                  </div>
                  <div class="card-detail">
                    <CardKV :label="t('billing.admin.revenue.col.orders')">
                      <span class="mono">{{ item.order_count }}</span>
                    </CardKV>
                    <CardKV :label="t('billing.admin.revenue.col.share')">
                      <span class="mono">{{ formatShare(item.net_fen, report.summary.net_fen) }}</span>
                    </CardKV>
                  </div>
                </div>
              </template>
            </DataTable>
          </BaseCard>
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-body {
  display: flex;
  flex-direction: column;
  gap: var(--sp-6);
  padding-bottom: var(--sp-8);
}

.rev-loading {
  display: flex;
  justify-content: center;
  padding: var(--sp-8);
}

.card-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--sp-6) var(--sp-4);
  flex: 1;
}

.error-banner-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3);
  flex-wrap: wrap;
}

.rev-filters {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: var(--sp-2);
}

.preset-select {
  --control-width: auto;
  min-width: 152px;
  flex-shrink: 0;
}

.date-range-inputs {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.date-input {
  width: 136px;
  height: 28px;
  padding: 0 8px;
  font-size: .82rem;
}

.date-sep {
  color: var(--t3);
  font-size: var(--text-xs);
}

/* ── KPI Row ── */
.kpi-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--sp-4);
}

/* ── Section header (mirrors DashboardPage) ── */
.rev-section {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3);
  margin-bottom: var(--sp-3);
  flex-wrap: wrap;
}

.sec-title {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  color: var(--t1);
}

.sec-title h3 {
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
}

.stretch-card {
  flex: 1;
  display: flex;
  flex-direction: column;
}

.table-card {
  overflow: hidden;
}

.table-card :deep(.dt-table) {
  table-layout: fixed;
}

/* ── Trend chart ── */
.trend-chart-wrap {
  width: 100%;
  height: 260px;
}

.trend-chart {
  width: 100%;
  height: 100%;
}

/* ── Source grid ── */
.source-grid {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
  gap: var(--sp-5);
  align-items: center;
}

.source-grid--table-only {
  grid-template-columns: 1fr;
}

.source-chart-wrap {
  height: 220px;
  width: 100%;
}

.donut-chart {
  width: 100%;
  height: 100%;
}

.source-table-wrap {
  min-width: 0;
}

/* ── Bottom two-column breakdown ── */
.breakdown-row {
  display: grid;
  grid-template-columns: 1.25fr 1fr;
  gap: var(--sp-5);
  align-items: start;
}

/* ── Table helpers ── */
.mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.text-strong {
  color: var(--t1);
  font-weight: 600;
}

.text-amber {
  color: var(--amber);
}

.plan-ellipsis {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.col-name { width: 22%; }
.col-plan-name { width: 42%; }
.col-kind-name { width: 32%; }
.col-num { white-space: nowrap; }
.col-count { width: 14%; white-space: nowrap; }
.col-share { width: 14%; white-space: nowrap; }

.card-row--main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
}

.card-name {
  font-weight: 600;
  font-size: .92rem;
  color: var(--t1);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
  min-width: 0;
}

.card-amount {
  font-weight: 600;
  font-size: .92rem;
  color: var(--t1);
  flex-shrink: 0;
}

.card-detail {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--sp-2) var(--sp-4);
  margin-top: var(--sp-2);
}

@media (max-width: 1024px) {
  .source-grid {
    grid-template-columns: 1fr;
  }
  .breakdown-row {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 900px) {
  .kpi-row {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 768px) {
  .page-body {
    gap: var(--sp-4);
    padding-bottom: var(--sp-6);
  }

  .rev-filters--custom {
    width: 100%;
    justify-content: flex-start;
  }

  .date-range-inputs {
    width: 100%;
    order: 2;
  }

  .date-input {
    flex: 1;
    width: auto;
    min-width: 0;
    height: 36px;
    font-size: 16px;
  }

  .trend-chart-wrap {
    height: 210px;
  }

  .source-chart-wrap {
    height: 190px;
  }

  /* Avoid card-inside-card double borders on mobile: render source rows as
     clean dividers inside the chart card, and let breakdown DataTables use
     their own standard mobile cards without an outer box. */
  .source-table-wrap :deep(.dt-card-list) {
    gap: 0;
    border-top: 1px solid var(--bd);
  }

  .source-grid--table-only .source-table-wrap :deep(.dt-card-list) {
    border-top: 0;
  }

  .source-table-wrap :deep(.dt-card) {
    background: transparent;
    border: 0;
    border-bottom: 1px solid var(--bd);
    border-radius: 0;
    padding: var(--sp-3) 0;
  }

  .source-table-wrap :deep(.dt-card:last-child) {
    border-bottom: 0;
    padding-bottom: 0;
  }

  .base-card.table-card.table-card--filled {
    background: transparent;
    border: 0;
    border-radius: 0;
    overflow: visible;
  }
}
</style>
