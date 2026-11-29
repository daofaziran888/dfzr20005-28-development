<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button v-if="meta.creatable !== false" class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <form class="filter-bar operator-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>当前值班审核人</span>
        <input v-model="operator" list="operator-options" data-testid="operator" placeholder="选择或输入审核人" />
        <datalist id="operator-options">
          <option v-for="name in operatorOptions" :key="name" :value="name" />
        </datalist>
      </label>
      <label class="filter-item">
        <span>动作/授权时刻</span>
        <input v-model="actionAt" type="datetime-local" step="1" data-testid="action-at" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button
        v-if="meta.key === 'label_design'"
        class="btn ghost"
        data-testid="toggle-inbox"
        type="button"
        @click="toggleInbox"
      >
        {{ inboxOnly ? '查看全部标签' : '只看我的待签' }}
      </button>
    </form>

    <p v-if="meta.key === 'label_design' && inboxOnly" class="status-legend">
      待签收件箱按授权时段、瓶型规格和负责批次过滤，仅显示当前审核人能办的待签方案。
    </p>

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
      <button class="btn" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ formatCell(row[column]) }}</td>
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
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}{{ isRequired(field) ? ' *' : '' }}</span>
          <input
            v-model="createValues[field]"
            :data-testid="`create-${field}`"
            :type="isTimeField(field) ? 'datetime-local' : 'text'"
            :required="isRequired(field)"
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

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
  listEntries,
  listPendingInbox,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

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
const operator = ref('标签审核-陈工')
const actionAt = ref('')
const inboxOnly = ref(false)
const operatorOptions = ['标签审核-陈工', '临时审核-周敏', '产线长-周工']

const requiredSet = new Set(meta.requiredFields ?? meta.fields)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.pending).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => String(row.status) === meta.statuses[meta.statuses.length - 2]
      || (meta.key === 'print_certificate' && row.status === '已核销')
      || (meta.key === 'label_design' && row.status === '已印出')).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function isRequired(field: string): boolean {
  return requiredSet.has(field)
}

function isTimeField(field: string): boolean {
  return field.includes('时间') || field.includes('授权开始') || field.includes('授权结束')
}

function formatCell(value: unknown): string {
  if (Array.isArray(value)) return value.join('、')
  return value === undefined || value === null || value === '' ? '—' : String(value)
}

function resetFilters() {
  filters.value = {}
  void reload()
}

function toggleInbox() {
  inboxOnly.value = !inboxOnly.value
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
    const values: Record<string, string | string[]> = { ...createValues.value }
    // 负责批次支持逗号分隔的多个灌装批次
    if (typeof values['负责批次'] === 'string') {
      values['负责批次'] = String(values['负责批次'])
        .split(/[,，]/)
        .map((item) => item.trim())
        .filter(Boolean)
    }
    const result = await createEntry(meta.key, values)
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
  try {
    const options: { operator: string; at: string; values?: Record<string, string> } = {
      operator: operator.value,
      at: actionAt.value ? actionAt.value.replace('T', ' ') : '',
    }
    if (action === '下发印签') {
      const sealNo = window.prompt('请输入本次下发的印签编号', `SEAL-${row.id}-${Date.now() % 100000}`)
      if (sealNo === null) return
      options.values = { 印签编号: sealNo.trim() }
    }
    const result = await applyAction(meta.key, Number(row.id), action, options)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    if (inboxOnly.value && meta.key === 'label_design') {
      if (!operator.value.trim()) {
        errorMessage.value = '查看待签收件箱前请先选择当前值班审核人'
        rows.value = []
        total.value = 0
        return
      }
      const at = actionAt.value ? actionAt.value.replace('T', ' ') : undefined
      const payload = await listPendingInbox(operator.value.trim(), at)
      rows.value = payload.items
      total.value = payload.total
      return
    }
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
