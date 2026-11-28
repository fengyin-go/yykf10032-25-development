<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in tableColumns" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in tableColumns" :key="column">{{ displayValue(row, column) }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="tableColumns.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <!-- 能耗分析：财务月账前结转资格检查，缺起读表段单列、不另计统计区间 -->
    <section v-if="meta.key === 'energy_usage'" class="finance-panel" data-testid="finance-panel">
      <header class="finance-head">
        <h3>财务结转资格检查（月账前核对）</h3>
        <div class="page-actions">
          <input v-model="financePeriod" placeholder="统计区间，如 2026-11" data-testid="finance-period" />
          <button class="btn" type="button" data-testid="finance-refresh" @click="loadFinanceCheck">刷新资格</button>
        </div>
      </header>
      <p v-if="financeCheck" class="finance-summary">
        可结转 {{ financeCheck.可结转条数 }} 条 · 待补起读 {{ financeCheck.待补起读条数 }} 条
      </p>
      <table v-if="financeCheck" class="data-table">
        <thead>
          <tr>
            <th>能耗记录</th><th>设备编号</th><th>统计区间</th><th>起读确认状态</th>
            <th>实用度数</th><th>结转资格</th><th>结转状态</th><th>说明</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in financeCheck.items" :key="String(item.id)" :data-eligible="String(item.可结转)">
            <td>{{ item.id }}</td>
            <td>{{ item.设备编号 }}</td>
            <td>{{ item.统计区间 }}</td>
            <td>{{ item.起读确认状态 }}</td>
            <td>{{ item.实用度数 === '' ? '待起读' : item.实用度数 }}</td>
            <td>{{ item.可结转 ? '可结转' : '不可结转' }}</td>
            <td>{{ item.结转状态 }}</td>
            <td>{{ item.说明 }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" />
        </label>
        <p class="form-hint">
          换表新表「上次读数」可留空表示起读未知；真实读数为 0 时请填写 0，系统不会用 0 代替未知起读。
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 动作补录弹窗：如换表凭据「补录起读」，空值不允许替代真实起读 -->
    <div v-if="actionModal.show" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitAction">
        <h3>{{ actionModal.action }} · {{ meta.entity }} {{ actionModal.rowId }}</h3>
        <label v-for="field in actionModal.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="actionModal.values[field]" :data-testid="`action-input-${field}`" />
        </label>
        <p class="form-hint">请填写真实读数（含 0）；留空表示未知，不能代替起读。</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="actionModal.show = false">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit" :disabled="creating">
            确认执行
          </button>
        </div>
      </form>
    </div>

    <!-- 跨模块数据流联动展示 -->
    <details v-if="dataFlows.length" class="data-flow-panel">
      <summary>
        跨模块数据流联动
        <span class="flow-badge">{{ dataFlows.length }}条</span>
      </summary>
      <ul class="flow-list">
        <li v-for="flow in dataFlows" :key="flow.key" class="flow-item">
          <span class="flow-direction">
            {{ flow.sourceLabel }} &#10132; {{ flow.targetLabel }}
          </span>
          <span class="flow-desc">{{ flow.desc }}</span>
        </li>
      </ul>
    </details>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  financeCarryoverCheck,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { MODULES } from '@/data/modules'
import type { EntryRow, FinanceCheckResult } from '@/data/types'

// 跨模块数据流定义
const DATA_FLOW_DEFS: Record<string, { key: string, name: string, desc: string, source: string, target: string }> = {
  'check_result_to_fault_report': { key: 'check_result_to_fault_report', name: '巡检记录→故障上报', desc: '审核通过且异常时自动创建故障上报草稿', source: 'check_result', target: 'fault_report' },
  'fault_to_repair_order': { key: 'fault_to_repair_order', name: '故障上报→维修派单', desc: '确认故障后自动生成维修派单草稿', source: 'fault_report', target: 'repair_order' },
  'repair_to_spare_part': { key: 'repair_to_spare_part', name: '维修派单→配件管理', desc: '完工时自动扣减配件数量', source: 'repair_order', target: 'spare_part' },
  'meter_to_energy_alarm': { key: 'meter_to_energy_alarm', name: '仪表抄录→能耗分析', desc: '异常标记自动联动能耗分析报警', source: 'meter_reading', target: 'energy_usage' },
  'safety_to_maintain_task': { key: 'safety_to_maintain_task', name: '安全检查→保养记录', desc: '隐患确认后自动创建整修保养任务', source: 'safety_check', target: 'maintain_record' },
  'calibration_to_maintain_status': { key: 'calibration_to_maintain_status', name: '设备校准→保养记录', desc: '校准过期时自动更新保养状态', source: 'calibration', target: 'maintain_record' },
  'check_result_to_patrol_task': { key: 'check_result_to_patrol_task', name: '巡检记录→巡检任务', desc: '审核通过后更新关联任务为已完成', source: 'check_result', target: 'patrol_task' },
  'repair_to_fault_fixed': { key: 'repair_to_fault_fixed', name: '维修派单→故障上报', desc: '完工后标记关联故障为已修复', source: 'repair_order', target: 'fault_report' },
}

const MODULE_NAME_MAP: Record<string, string> = Object.fromEntries(
  MODULES.map((m) => [m.key, m.name])
)

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const tableColumns = computed(() => [...meta.fields, ...(meta.computedFields ?? [])])
const financePeriod = ref('')
const financeCheck = ref<FinanceCheckResult | null>(null)
const actionModal = ref<{
  show: boolean
  action: string
  rowId: number
  fields: string[]
  values: Record<string, string>
}>({ show: false, action: '', rowId: 0, fields: [], values: {} })

function displayValue(row: EntryRow, column: string): string {
  const value = row[column]
  if (typeof value === 'boolean') {
    return value ? '是' : '否'
  }
  if (value === null || value === undefined || value === '') {
    // 起读未知等空值明确展示为「未知」，与真实 0 区分
    return column === '上次读数' || column === '新表起读' ? '未知' : '—'
  }
  return String(value)
}
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)
const dataFlows = computed(() =>
  Object.values(DATA_FLOW_DEFS)
    .filter((f) => f.source === meta.key || f.target === meta.key)
    .map((f) => ({
      ...f,
      sourceLabel: MODULE_NAME_MAP[f.source] || f.source,
      targetLabel: MODULE_NAME_MAP[f.target] || f.target,
    })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  const fields = meta.actionFields?.[action] ?? []
  if (fields.length) {
    actionModal.value = {
      show: true,
      action,
      rowId: Number(row.id),
      fields,
      values: Object.fromEntries(fields.map((field) => [field, ''])),
    }
    return
  }
  await executeAction(action, Number(row.id), {})
}

async function submitAction() {
  const { action, rowId, values } = actionModal.value
  await executeAction(action, rowId, values)
  actionModal.value.show = false
}

async function executeAction(action: string, id: number, values: Record<string, string>) {
  try {
    const result = await applyAction(meta.key, id, action, values)
    if (!result.ok) throw new Error(result.message)
    await reload()
    if (meta.key === 'energy_usage') {
      await loadFinanceCheck()
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function loadFinanceCheck() {
  try {
    financeCheck.value = await financeCarryoverCheck(financePeriod.value.trim() || undefined)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '财务结转资格检查失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(() => {
  void reload()
  if (meta.key === 'energy_usage') {
    void loadFinanceCheck()
  }
})
</script>

<style scoped>
.finance-panel {
  margin-top: 18px;
  background: #fff;
  border: 1px solid var(--border, #e2e8f0);
  border-radius: 10px;
  padding: 14px 16px;
}
.finance-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.finance-head h3 {
  margin: 0;
  font-size: 15px;
}
.finance-head input {
  padding: 6px 8px;
  border: 1px solid var(--border, #e2e8f0);
  border-radius: 6px;
}
.finance-summary {
  margin: 8px 0;
  font-size: 13px;
  color: #475569;
}
.form-hint {
  margin: 6px 0 10px;
  font-size: 12px;
  color: #b45309;
  line-height: 1.5;
}
</style>
