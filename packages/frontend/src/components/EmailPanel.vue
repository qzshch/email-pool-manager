<template>
  <div class="h-full flex flex-col overflow-hidden">
    <!-- 统计条 -->
    <div class="px-4 pt-3 pb-2 shrink-0">
      <div class="flex items-center gap-3 text-xs text-slate-400">
        <span>总计 <b class="text-slate-200">{{ stats.total }}</b></span>
        <span class="text-emerald-400">存活 <b>{{ stats.active }}</b></span>
        <span class="text-rose-400">死亡 <b>{{ stats.dead }}</b></span>
        <span class="text-amber-400">待检 <b>{{ stats.unknown }}</b></span>
        <span class="ml-auto text-[10px] text-slate-500">
          mail.tm {{ stats.by_provider?.mail_tm || 0 }} · tempmail {{ stats.by_provider?.tempmail_lol || 0 }} · 自有域名 {{ stats.by_provider?.corekiln || 0 }} · imap {{ stats.by_provider?.imap || 0 }}
        </span>
        <span
          class="text-[10px]"
          :class="wsConnected ? 'text-emerald-500' : 'text-slate-600'"
          :title="wsConnected ? 'WebSocket 实时推送已连接' : '实时连接断开，重连中…'"
        >
          ● 实时
        </span>
        <button
          class="text-slate-400 hover:text-indigo-400"
          title="刷新统计"
          @click="refreshAll"
        >
          <el-icon><Refresh /></el-icon>
        </button>
      </div>
    </div>

    <!-- 收藏邮箱卡片（置顶） -->
    <div v-if="pinnedItems.length" class="px-4 pb-2 shrink-0">
      <div class="flex items-center gap-1.5 mb-1.5 text-[11px] text-amber-300/90">
        <el-icon><StarFilled /></el-icon>
        <span class="font-medium">收藏邮箱</span>
        <span class="text-slate-500">{{ pinnedItems.length }}</span>
      </div>
      <div class="flex gap-2 overflow-x-auto pb-1">
        <div
          v-for="p in pinnedItems"
          :key="p.id"
          class="min-w-[240px] flex-1 rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2"
        >
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="text-xs text-slate-100 truncate" :title="p.address">{{ p.address }}</div>
              <div class="text-[10px] text-slate-500 mt-0.5 truncate">
                <span :class="statusClass(p.status)">{{ statusLabel(p.status) }}</span>
                <template v-if="p.purpose"> · {{ p.purpose }}</template>
              </div>
            </div>
            <button
              class="shrink-0 p-1 rounded text-amber-400 hover:text-amber-300 hover:bg-amber-500/10"
              title="取消收藏"
              @click="onTogglePin(p)"
            >
              <el-icon><StarFilled /></el-icon>
            </button>
          </div>
          <div
            class="text-[10px] text-slate-400 mt-1.5"
            :title="p.last_message_at ? fullTime(p.last_message_at) : ''"
          >
            {{ p.provider === 'corekiln' ? (p.last_message_at ? `最后一封 ${shortTime(p.last_message_at)}` : '没有任何邮件') : (p.status_detail || '-') }}
          </div>
          <div class="flex items-center gap-1.5 mt-1.5">
            <button
              v-if="p.provider === 'corekiln'"
              class="px-2 py-0.5 rounded border border-slate-600/80 text-slate-300 hover:text-white hover:bg-slate-800 text-[10px]"
              @click="openMessages(p)"
            >
              查看邮件
            </button>
            <button
              class="px-2 py-0.5 rounded border border-slate-600/80 text-slate-300 hover:text-white hover:bg-slate-800 text-[10px] disabled:opacity-40"
              :disabled="checkingId === p.id"
              @click="onCheckOne(p)"
            >
              探活
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 生成邮箱 -->
    <div class="px-4 pb-2 space-y-2 shrink-0">
      <div class="rounded-lg border border-indigo-500/30 bg-indigo-500/5 px-3 py-2.5 flex flex-wrap gap-2 items-center text-xs text-slate-300">
        <span class="flex items-center gap-1.5 text-indigo-300 font-medium">
          <el-icon><Promotion /></el-icon>
          生成邮箱
        </span>
        <el-select v-model="createProvider" class="!w-32" size="small">
          <el-option label="Mail.tm" value="mail_tm" />
          <el-option label="Tempmail.lol" value="tempmail_lol" />
          <el-option label="自有域名" value="corekiln" />
        </el-select>
        <el-select
          v-if="createProvider === 'corekiln'"
          v-model="createDomain"
          class="!w-48"
          size="small"
          placeholder="选择域名"
        >
          <el-option v-for="d in domainOptions" :key="d" :label="d" :value="d" />
        </el-select>
        <span class="text-slate-500">数量</span>
        <el-input-number v-model="createCount" :min="1" :max="50" size="small" class="!w-24" controls-position="right" />
        <el-input v-model="createPurpose" size="small" class="!w-40" placeholder="用途备注（可选）" />
        <button
          class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium transition-colors disabled:opacity-50"
          :disabled="taskRunning"
          @click="onBatchCreate"
        >
          生成邮箱
        </button>
        <button
          class="px-3 py-1.5 rounded-lg border border-slate-600/80 text-slate-300 hover:text-white hover:bg-slate-800 text-xs font-medium transition-colors disabled:opacity-50"
          :disabled="taskRunning"
          @click="onCheckAll"
        >
          全部探活
        </button>
        <button
          class="px-3 py-1.5 rounded-lg border border-slate-600/80 text-slate-300 hover:text-white hover:bg-slate-800 text-xs font-medium transition-colors"
          @click="importDialogVisible = true"
        >
          导入 IMAP
        </button>
        <button
          class="px-3 py-1.5 rounded-lg border border-slate-600/80 text-slate-300 hover:text-white hover:bg-slate-800 text-xs font-medium transition-colors"
          @click="onExport"
        >
          导出
        </button>
      </div>
      <!-- 筛选 -->
      <div class="flex gap-2 items-center">
        <el-input
          v-model="search"
          size="small"
          placeholder="搜索邮箱地址"
          clearable
          class="!w-48"
          :prefix-icon="Search"
        />
        <el-select v-model="statusFilter" size="small" class="!w-28" clearable placeholder="状态">
          <el-option label="存活" value="active" />
          <el-option label="死亡" value="dead" />
          <el-option label="待检" value="unknown" />
        </el-select>
        <el-select v-model="providerFilter" size="small" class="!w-32" clearable placeholder="类型">
          <el-option label="Mail.tm" value="mail_tm" />
          <el-option label="Tempmail.lol" value="tempmail_lol" />
          <el-option label="自有域名" value="corekiln" />
          <el-option label="IMAP" value="imap" />
        </el-select>
        <el-select v-model="domainFilter" size="small" class="!w-44" clearable placeholder="域名">
          <el-option v-for="d in allDomainOptions" :key="d" :label="d" :value="d" />
        </el-select>
        <span v-if="taskRunning" class="text-[10px] text-amber-400 ml-auto">
          {{ taskStatus.kind === 'batch_create' ? '批量创建中' : '探活中' }} {{ taskStatus.done }}/{{ taskStatus.total }}
        </span>
      </div>
    </div>

    <!-- 池设置 -->
    <div class="px-4 pb-2 shrink-0">
      <div class="rounded-lg border border-slate-800/60 bg-slate-900/20 px-3 py-2 flex flex-wrap gap-2 items-center text-xs text-slate-400">
        <span class="text-[10px] uppercase tracking-wider text-slate-500">池设置</span>
        <span>探活间隔</span>
        <el-input-number v-model="poolCfg.checkIntervalHours" :min="0" :max="720" size="small" class="!w-24" controls-position="right" />
        <span>小时(0=关)</span>
        <span>目标存活</span>
        <el-input-number v-model="poolCfg.targetSize" :min="0" :max="200" size="small" class="!w-24" controls-position="right" />
        <span>(0=关)</span>
        <span>死亡复检</span>
        <el-input-number v-model="poolCfg.deadRecheckDays" :min="0" :max="365" size="small" class="!w-24" controls-position="right" />
        <span>天(0=不复检)</span>
        <el-checkbox v-model="poolCfg.autoCapture" size="small">注册邮箱自动入池</el-checkbox>
        <button
          class="ml-auto px-2.5 py-1 rounded border border-slate-600/80 text-slate-300 hover:text-white hover:bg-slate-800 text-[11px]"
          :disabled="savingCfg"
          @click="savePoolCfg"
        >
          {{ savingCfg ? '保存中' : '保存设置' }}
        </button>
      </div>
      <div class="rounded-lg border border-slate-800/60 bg-slate-900/20 px-3 py-2 mt-2 flex flex-wrap gap-2 items-center text-xs text-slate-400">
        <span class="text-[10px] uppercase tracking-wider text-slate-500">自有域名</span>
        <span class="text-[10px] text-slate-500">默认 API</span>
        <el-input v-model="poolCfg.legacyBaseUrl" size="small" class="!w-52" placeholder="https://email-api.corekiln.com" />
        <span class="text-[10px] text-slate-500">默认 Token</span>
        <el-input v-model="poolCfg.legacyApiToken" size="small" class="!w-40" type="password" show-password placeholder="Worker Token" />
      </div>
      <div class="rounded-lg border border-slate-800/60 bg-slate-900/20 px-3 py-2 mt-2 text-xs text-slate-400">
        <div
          v-for="(item, idx) in domainRows"
          :key="idx"
          class="flex flex-wrap gap-2 items-center mb-2"
        >
          <el-input v-model="item.domain" size="small" class="!w-44" placeholder="example.com" />
          <el-input v-model="item.base_url" size="small" class="!w-52" placeholder="API 地址（留空=默认）" />
          <el-input v-model="item.api_token" size="small" class="!w-44" type="password" show-password placeholder="Token（留空=默认）" />
          <button
            class="px-2 py-1 rounded border border-slate-700 text-slate-400 hover:text-rose-400 hover:border-rose-500/40 text-[11px]"
            @click="removeDomain(idx)"
          >
            删除
          </button>
        </div>
        <div class="flex items-center gap-2">
          <button
            class="px-2.5 py-1 rounded border border-slate-600/80 text-slate-300 hover:text-white hover:bg-slate-800 text-[11px]"
            @click="addDomain"
          >
            + 添加域名
          </button>
          <span v-if="!domainRows.length" class="text-[10px] text-slate-500">
            还没有自有域名，点击「+ 添加域名」后保存
          </span>
        </div>
        <div class="text-[10px] text-slate-500 mt-1.5 leading-relaxed">
          新域名接入：① Cloudflare 添加该域名（NS 指向 Cloudflare）；② Email Routing 开启，Catch-all 转发到邮箱 Worker（email-pool-worker）；③ 在此添加域名并保存即可生成该域名邮箱。API 地址 / Token 留空则复用默认值。
        </div>
      </div>
    </div>

    <!-- 列表 -->
    <div class="flex-1 min-h-0 px-4">
      <el-table
        :data="emails"
        size="small"
        height="100%"
        :header-cell-style="tableHeaderCellStyle"
        class="dark-table"
      >
        <el-table-column label="邮箱" min-width="200">
          <template #default="{ row }">
            <div class="flex items-center gap-1 text-xs text-slate-200">
              <el-icon v-if="row.pinned" class="text-amber-400 shrink-0"><StarFilled /></el-icon>
              <span class="truncate">{{ row.address }}</span>
            </div>
            <div class="text-[10px] text-slate-500 truncate" :title="row.last_message_at ? fullTime(row.last_message_at) : ''">
              {{ row.status_detail || '-' }}<template v-if="lastMailLabel(row)"> · {{ lastMailLabel(row) }}</template>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="90">
          <template #default="{ row }">
            <span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">{{ providerLabel(row.provider) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="域名" width="150">
          <template #default="{ row }">
            <span class="text-[10px] text-slate-400">{{ addressDomain(row.address) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="70">
          <template #default="{ row }">
            <span :class="statusClass(row.status)">{{ statusLabel(row.status) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="用途" min-width="110">
          <template #default="{ row }">
            <span class="text-xs text-slate-400">{{ row.purpose || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="最近探活" width="95">
          <template #default="{ row }">
            <span class="text-[10px] text-slate-500">{{ shortTime(row.last_checked_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <div class="flex items-center gap-1">
              <el-tooltip :content="row.pinned ? '取消收藏' : '收藏（置顶卡片）'" placement="top">
                <button
                  class="p-1 rounded text-slate-400 hover:text-amber-400 hover:bg-slate-800"
                  @click="onTogglePin(row)"
                >
                  <el-icon><StarFilled v-if="row.pinned" /><Star v-else /></el-icon>
                </button>
              </el-tooltip>
              <el-tooltip content="探活" placement="top">
                <button
                  class="p-1 rounded text-slate-400 hover:text-indigo-400 hover:bg-slate-800 disabled:opacity-40"
                  :disabled="checkingId === row.id"
                  @click="onCheckOne(row)"
                >
                  <span v-if="checkingId === row.id" class="inline-block w-3 h-3 border-2 border-slate-500 border-t-transparent rounded-full animate-spin"></span>
                  <el-icon v-else><CircleCheck /></el-icon>
                </button>
              </el-tooltip>
              <el-tooltip v-if="row.provider === 'corekiln'" content="查看邮件" placement="top">
                <button
                  class="p-1 rounded text-slate-400 hover:text-sky-400 hover:bg-slate-800"
                  @click="openMessages(row)"
                >
                  <el-icon><Message /></el-icon>
                </button>
              </el-tooltip>
              <el-tooltip content="编辑用途" placement="top">
                <button
                  class="p-1 rounded text-slate-400 hover:text-amber-400 hover:bg-slate-800"
                  @click="openEdit(row)"
                >
                  <el-icon><Edit /></el-icon>
                </button>
              </el-tooltip>
              <el-popconfirm
                :title="row.provider === 'mail_tm' ? '删除（是否同时删除 mail.tm 远端账号？）' : '确认删除该邮箱？'"
                confirm-button-text="删除"
                cancel-button-text="取消"
                @confirm="onDelete(row)"
              >
                <template #reference>
                  <button class="p-1 rounded text-slate-400 hover:text-rose-400 hover:bg-slate-800">
                    <el-icon><Delete /></el-icon>
                  </button>
                </template>
              </el-popconfirm>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 分页 -->
    <div class="px-4 py-2 shrink-0 flex justify-center">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[20, 50, 100]"
        layout="prev, pager, next, sizes"
        small
        @current-change="fetchEmails"
        @size-change="fetchEmails"
      />
    </div>

    <!-- IMAP 导入对话框 -->
    <el-dialog v-model="importDialogVisible" title="导入 IMAP 邮箱" width="440px" append-to-body>
      <el-form label-width="90px" size="small">
        <el-form-item label="邮箱地址" required>
          <el-input v-model="importForm.address" placeholder="user@example.com" />
        </el-form-item>
        <el-form-item label="密码" required>
          <el-input v-model="importForm.password" type="password" show-password placeholder="授权码/密码" />
        </el-form-item>
        <el-form-item label="IMAP 主机" required>
          <el-input v-model="importForm.imapHost" placeholder="imap.qq.com" />
        </el-form-item>
        <el-form-item label="端口">
          <el-input-number v-model="importForm.imapPort" :min="1" :max="65535" controls-position="right" class="!w-32" />
        </el-form-item>
        <el-form-item label="用途">
          <el-input v-model="importForm.purpose" placeholder="备注用途（可选）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <button class="px-3 py-1.5 rounded-lg text-slate-400 hover:text-white text-xs" @click="importDialogVisible = false">取消</button>
        <button
          class="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs"
          :disabled="importing"
          @click="onImport"
        >
          {{ importing ? '导入中' : '导入' }}
        </button>
      </template>
    </el-dialog>

    <!-- 查看邮件对话框 -->
    <el-dialog v-model="msgDialogVisible" :title="`邮件 - ${msgAddress}`" width="760px" append-to-body>
      <div v-if="msgLoading" class="text-xs text-slate-400 py-4 text-center">加载中...</div>
      <div v-else-if="!messages.length" class="text-xs text-slate-500 py-4 text-center">暂无邮件</div>
      <div v-else class="space-y-2 max-h-[60vh] overflow-y-auto">
        <div
          v-for="m in messages"
          :key="m.id"
          class="rounded-lg border border-slate-800/60 bg-slate-900/30 p-3"
        >
          <div class="flex justify-between text-[10px] text-slate-500">
            <span class="truncate mr-2">{{ m.sender }}</span>
            <span class="shrink-0">{{ shortTime(m.received_at) }}</span>
          </div>
          <div class="text-xs text-slate-200 mt-1">{{ m.subject || '(无主题)' }}</div>
          <pre class="text-[10px] text-slate-400 mt-1 whitespace-pre-wrap max-h-40 overflow-y-auto">{{ m.preview }}</pre>
        </div>
      </div>
    </el-dialog>

    <!-- 编辑用途对话框 -->
    <el-dialog v-model="editDialogVisible" title="编辑用途" width="380px" append-to-body>
      <el-input v-model="editPurpose" placeholder="用途备注" />
      <template #footer>
        <button class="px-3 py-1.5 rounded-lg text-slate-400 hover:text-white text-xs" @click="editDialogVisible = false">取消</button>
        <button class="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs" @click="saveEdit">保存</button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { CircleCheck, Delete, Edit, Message, Promotion, Refresh, Search, Star, StarFilled } from '@element-plus/icons-vue'
import { emailApi, configApi, createEmailWebSocket } from '../api'
import { useAppStore } from '../stores/app'

const store = useAppStore()

const emails = ref<any[]>([])
const pinnedItems = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)
const search = ref('')
const statusFilter = ref('')
const providerFilter = ref('')
const domainFilter = ref('')

const stats = ref<any>({ total: 0, active: 0, dead: 0, unknown: 0, by_provider: {} })
const taskStatus = ref<any>({ running: false, kind: '', done: 0, total: 0, success: 0, fail: 0 })
const taskRunning = computed(() => taskStatus.value?.running === true)

const createProvider = ref('mail_tm')
const createCount = ref(3)
const createPurpose = ref('')
const createDomain = ref('')

const poolCfg = reactive({
  checkIntervalHours: 24,
  targetSize: 0,
  deadRecheckDays: 7,
  autoCapture: true,
  legacyBaseUrl: '',
  legacyApiToken: '',
})
const domainRows = ref<Array<{ domain: string; base_url: string; api_token: string }>>([])
const domainOptions = computed(() =>
  domainRows.value
    .map((d) => d.domain.trim().toLowerCase().replace(/^@/, ''))
    .filter((d) => !!d)
)
const allDomainOptions = computed(() => {
  const set = new Set<string>(domainOptions.value)
  for (const d of Object.keys(stats.value?.by_domain || {})) set.add(d)
  return Array.from(set)
})
const savingCfg = ref(false)
const wsConnected = ref(false)

const checkingId = ref<number | null>(null)
const importDialogVisible = ref(false)
const importing = ref(false)
const importForm = reactive({ address: '', password: '', imapHost: 'imap.qq.com', imapPort: 993, purpose: '' })

const editDialogVisible = ref(false)
const editPurpose = ref('')
let editId = 0

const msgDialogVisible = ref(false)
const msgLoading = ref(false)
const msgAddress = ref('')
const messages = ref<any[]>([])

async function openMessages(row: any) {
  msgAddress.value = row.address
  messages.value = []
  msgDialogVisible.value = true
  msgLoading.value = true
  try {
    const { data } = await emailApi.messages(row.id)
    messages.value = data.items || []
    if (!data.ok) ElMessage.warning(data.message || '读取邮件失败')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '读取邮件失败')
  } finally {
    msgLoading.value = false
  }
}

const tableHeaderCellStyle = computed(() => ({
  background: store.theme === 'dark' ? '#1e293b' : '#f1f5f9',
  color: store.theme === 'dark' ? '#94a3b8' : '#475569',
  fontSize: '10px',
}))

function providerLabel(p: string) {
  return p === 'mail_tm' ? 'Mail.tm' : p === 'tempmail_lol' ? 'Tempmail' : p === 'corekiln' ? '自有域名' : 'IMAP'
}
function addressDomain(address: string) {
  return (address || '').split('@')[1] || '-'
}
function addDomain() {
  domainRows.value.push({ domain: '', base_url: '', api_token: '' })
}
function removeDomain(idx: number) {
  domainRows.value.splice(idx, 1)
}
function statusLabel(s: string) {
  return s === 'active' ? '存活' : s === 'dead' ? '死亡' : '待检'
}
function statusClass(s: string) {
  return s === 'active'
    ? 'text-[10px] text-emerald-400'
    : s === 'dead'
      ? 'text-[10px] text-rose-400'
      : 'text-[10px] text-amber-400'
}
function shortTime(v?: string | null) {
  if (!v) return '-'
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return String(v).replace('T', ' ').slice(5, 16)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}
function fullTime(v?: string | null) {
  if (!v) return '-'
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleString()
}
function lastMailLabel(row: any) {
  if (row?.provider !== 'corekiln') return ''
  if (row.status === 'dead') return '探活失败'
  return row.last_message_at ? `最后一封 ${shortTime(row.last_message_at)}` : '没有任何邮件'
}

async function fetchEmails() {
  try {
    const { data } = await emailApi.list({
      provider: providerFilter.value || undefined,
      status: statusFilter.value || undefined,
      search: search.value || undefined,
      domain: domainFilter.value || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    emails.value = data.items || []
    total.value = data.total || 0
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '邮箱列表加载失败')
  }
}

async function fetchPinned() {
  try {
    const { data } = await emailApi.list({ pinned: true, page: 1, page_size: 200 })
    pinnedItems.value = data.items || []
  } catch {}
}

async function fetchStats() {
  try {
    const { data } = await emailApi.stats()
    stats.value = data
  } catch {}
}

function applyTaskStatus(t: any) {
  if (!t) return
  const wasRunning = taskRunning.value
  taskStatus.value = { ...taskStatus.value, ...t }
  if (wasRunning && t.running === false) {
    ElMessage.success(`池任务完成: 成功 ${t.success}, 失败 ${t.fail}`)
    scheduleRefresh()
  }
}

async function fetchTaskStatus() {
  try {
    const { data } = await emailApi.taskStatus()
    applyTaskStatus(data)
  } catch {}
}

function refreshAll() {
  fetchEmails()
  fetchPinned()
  fetchStats()
  fetchTaskStatus()
  store.fetchPlatforms()
}

async function onTogglePin(row: any) {
  const next = !row.pinned
  try {
    await emailApi.update(row.id, { pinned: next })
    ElMessage.success(next ? '已收藏，置顶卡片已更新' : '已取消收藏')
    refreshAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '操作失败')
  }
}

async function onBatchCreate() {
  if (createProvider.value === 'corekiln') {
    if (!createDomain.value && domainOptions.value.length) createDomain.value = domainOptions.value[0] ?? ""
    if (!createDomain.value) {
      ElMessage.warning('请先在「自有域名」中添加域名')
      return
    }
  }
  try {
    const domain = createProvider.value === 'corekiln' ? createDomain.value : ''
    const { data } = await emailApi.batchCreate(createProvider.value, createCount.value, createPurpose.value, domain)
    ElMessage.success(
      data?.message || `生成完成：${createProvider.value}${domain ? '@' + domain : ''} × ${createCount.value}`
    )
    createDomain.value = ''
    refreshAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '生成邮箱失败')
  }
}

async function onCheckAll() {
  try {
    await emailApi.checkAll()
    ElMessage.success('全量探活已启动')
    fetchTaskStatus()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '探活启动失败')
  }
}

async function onCheckOne(row: any) {
  checkingId.value = row.id
  try {
    const { data } = await emailApi.check(row.id)
    if (data.alive) ElMessage.success(`${row.address} 存活`)
    else if (data.unverified) ElMessage.warning(`${row.address} 未判死（网络/服务异常，保留原状态）: ${data.detail}`)
    else ElMessage.warning(`${row.address} 已死亡: ${data.detail}`)
    fetchEmails()
    fetchPinned()
    fetchStats()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '探活失败')
  } finally {
    checkingId.value = null
  }
}

async function onDelete(row: any) {
  try {
    const purgeRemote = row.provider === 'mail_tm'
    const { data } = await emailApi.remove(row.id, purgeRemote)
    ElMessage.success(data.message || '已删除')
    refreshAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  }
}

async function onImport() {
  importing.value = true
  try {
    await emailApi.import({
      provider: 'imap',
      address: importForm.address,
      password: importForm.password,
      imap_host: importForm.imapHost,
      imap_port: importForm.imapPort,
      purpose: importForm.purpose,
    })
    ElMessage.success('已导入，建议立即探活')
    importDialogVisible.value = false
    importForm.address = ''
    importForm.password = ''
    importForm.purpose = ''
    refreshAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '导入失败')
  } finally {
    importing.value = false
  }
}

function openEdit(row: any) {
  editId = row.id
  editPurpose.value = row.purpose || ''
  editDialogVisible.value = true
}

async function saveEdit() {
  try {
    await emailApi.update(editId, { purpose: editPurpose.value })
    ElMessage.success('已更新')
    editDialogVisible.value = false
    fetchEmails()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '更新失败')
  }
}

async function loadPoolCfg() {
  try {
    const { data } = await configApi.get()
    poolCfg.checkIntervalHours = data.email_pool_check_interval_hours ?? 24
    poolCfg.targetSize = data.email_pool_target_size ?? 0
    poolCfg.deadRecheckDays = data.email_pool_dead_recheck_days ?? 7
    poolCfg.autoCapture = data.email_pool_auto_capture !== false
    poolCfg.legacyBaseUrl = data.corekiln_base_url || ''
    poolCfg.legacyApiToken = data.corekiln_api_token || ''
    const rows = Array.isArray(data.corekiln_domains)
      ? data.corekiln_domains.map((d: any) => ({
          domain: d?.domain || '',
          base_url: d?.base_url || '',
          api_token: d?.api_token || '',
        }))
      : []
    if (!rows.length && data.corekiln_domain) {
      rows.push({ domain: data.corekiln_domain, base_url: data.corekiln_base_url || '', api_token: data.corekiln_api_token || '' })
    }
    domainRows.value = rows
    if (!createDomain.value && domainOptions.value.length) createDomain.value = domainOptions.value[0] ?? ""
  } catch {}
}

async function savePoolCfg() {
  savingCfg.value = true
  try {
    const { data } = await configApi.get()
    const cleanDomains = domainRows.value
      .map((d) => ({
        domain: (d.domain || '').trim().toLowerCase().replace(/^@/, ''),
        base_url: (d.base_url || '').trim(),
        api_token: (d.api_token || '').trim(),
      }))
      .filter((d) => !!d.domain)
    await configApi.update({
      ...data,
      email_pool_check_interval_hours: poolCfg.checkIntervalHours,
      email_pool_target_size: poolCfg.targetSize,
      email_pool_dead_recheck_days: poolCfg.deadRecheckDays,
      email_pool_auto_capture: poolCfg.autoCapture,
      corekiln_base_url: poolCfg.legacyBaseUrl || null,
      corekiln_api_token: poolCfg.legacyApiToken || null,
      corekiln_domain: cleanDomains[0]?.domain || 'corekiln.com',
      corekiln_domains: cleanDomains,
    })
    domainRows.value = cleanDomains
    ElMessage.success('池设置已保存')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存失败')
  } finally {
    savingCfg.value = false
  }
}

async function onExport() {
  try {
    const { data } = await emailApi.list({
      page: 1,
      page_size: 1000,
      include_secret: true,
      provider: providerFilter.value || undefined,
      status: statusFilter.value || undefined,
      domain: domainFilter.value || undefined,
    })
    const blob = new Blob([JSON.stringify(data.items ?? [], null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `email-pool-export-${new Date().toISOString().slice(0, 10)}.json`
    a.click()
    URL.revokeObjectURL(url)
  } catch (e: any) {
    ElMessage.error('导出失败')
  }
}

let searchDebounce: ReturnType<typeof setTimeout> | undefined
watch(search, () => {
  clearTimeout(searchDebounce)
  searchDebounce = setTimeout(() => {
    page.value = 1
    fetchEmails()
  }, 300)
})
watch([statusFilter, providerFilter, domainFilter], () => {
  page.value = 1
  fetchEmails()
})

let refreshTimer: ReturnType<typeof setTimeout> | null = null
function scheduleRefresh() {
  if (refreshTimer) clearTimeout(refreshTimer)
  refreshTimer = setTimeout(() => {
    refreshTimer = null
    refreshAll()
  }, 200)
}

function applyMailEvent(ev: any) {
  const ts = ev?.last_message_at
  if (!ts || !ev?.address) return
  const apply = (rows: any[]) => {
    for (const row of rows) {
      if (row.address !== ev.address) continue
      row.last_message_at = ts
      if (ev.status) row.status = ev.status
    }
  }
  apply(emails.value)
  apply(pinnedItems.value)
}

function handleEmailWsMessage(msg: any) {
  if (!msg || typeof msg !== 'object') return
  if (msg.type === 'mail') applyMailEvent(msg)
  else if (msg.type === 'task') applyTaskStatus(msg.task)
  else if (msg.type === 'refresh') scheduleRefresh()
}

let emailWs: WebSocket | null = null
let emailWsRetry: ReturnType<typeof setTimeout> | null = null
let emailWsDelay = 1500
let wsHasConnected = false
let wsClosedByUs = false

function connectEmailWs() {
  if (emailWs && (emailWs.readyState === WebSocket.OPEN || emailWs.readyState === WebSocket.CONNECTING)) return
  if (wsClosedByUs) return
  try {
    const ws = createEmailWebSocket(handleEmailWsMessage)
    emailWs = ws
    ws.onopen = () => {
      wsConnected.value = true
      emailWsDelay = 1500
      // 断线重连后补一次刷新，确保不漏事件
      if (wsHasConnected) scheduleRefresh()
      wsHasConnected = true
    }
    ws.onclose = () => {
      wsConnected.value = false
      if (emailWs === ws) emailWs = null
      if (wsClosedByUs) return
      if (emailWsRetry) clearTimeout(emailWsRetry)
      emailWsRetry = setTimeout(connectEmailWs, emailWsDelay)
      emailWsDelay = Math.min(emailWsDelay * 2, 15000)
    }
    ws.onerror = () => {
      try {
        ws.close()
      } catch {}
    }
  } catch {
    if (emailWsRetry) clearTimeout(emailWsRetry)
    emailWsRetry = setTimeout(connectEmailWs, emailWsDelay)
    emailWsDelay = Math.min(emailWsDelay * 2, 15000)
  }
}

function disconnectEmailWs() {
  wsClosedByUs = true
  if (emailWsRetry) {
    clearTimeout(emailWsRetry)
    emailWsRetry = null
  }
  if (emailWs) {
    try {
      emailWs.close()
    } catch {}
    emailWs = null
  }
}

onMounted(() => {
  loadPoolCfg()
  refreshAll()
  connectEmailWs()
})
onUnmounted(() => {
  if (refreshTimer) clearTimeout(refreshTimer)
  disconnectEmailWs()
})
</script>
