<template>
  <section class="page scheduling-page">
    <header class="page-head">
      <div>
        <h2>调度资格核验</h2>
        <p class="page-desc">
          在队伍报名筛选与扑救指令发出之间接续资格核验：按林区与本班时段筛选可用名额，暂领保留候选、确认取得出发资格、发单与退回换队全链路留痕。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" @click="refreshAll">刷新数据</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
    <p v-if="infoMessage" class="info-text" role="status">{{ infoMessage }}</p>

    <!-- ① 筛选条件 -->
    <form class="filter-bar screen-form" @submit.prevent="runScreen">
      <label class="filter-item">
        <span>所属林区</span>
        <select v-model="filters.forest" data-testid="filter-forest">
          <option value="">全部林区</option>
          <option v-for="forest in forests" :key="forest" :value="forest">{{ forest }}</option>
        </select>
      </label>
      <label class="filter-item">
        <span>可出勤时段（本班）</span>
        <input v-model="filters.period" list="period-options" data-testid="filter-period" placeholder="如 白班 08:00-16:00" />
        <datalist id="period-options">
          <option v-for="period in PERIOD_PRESETS" :key="period" :value="period" />
        </datalist>
      </label>
      <label class="filter-item">
        <span>需求人数</span>
        <input v-model.number="filters.required" type="number" min="1" max="50" data-testid="filter-required" style="width: 90px" />
      </label>
      <button class="btn primary" data-testid="screen" type="submit">筛选可用队伍</button>
      <button class="btn ghost" type="button" @click="resetFilters">重置条件</button>
    </form>

    <!-- ② 可选队伍与本班剩余名额 -->
    <template v-if="screenResult">
      <h3 class="section-title">可用队伍（{{ screenResult.available.length }}）— 数字为本班仍可出勤名额</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>队伍编号</th><th>所属林区</th><th>可出勤时段</th><th>队伍状态</th>
              <th>名册人数</th><th>本班已占用</th><th>本班剩余名额</th><th>名额是否够</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="team in screenResult.available" :key="team.team_id" :data-testid="`team-${team.team_id}`">
              <td>{{ team.队伍编号 }}</td>
              <td>{{ team.所属林区 }}</td>
              <td>{{ team.可出勤时段 }}</td>
              <td>{{ team.status }}</td>
              <td>{{ team.total_members }}</td>
              <td>{{ team.occupied_members }}</td>
              <td><strong class="slot-count" :class="{ insufficient: !team.enough_for_request }">{{ team.remaining_slots }}</strong></td>
              <td>
                <span :class="team.enough_for_request ? 'tag ok' : 'tag warn'">
                  {{ team.enough_for_request ? '满足' : `缺${filters.required - team.remaining_slots}人` }}
                </span>
              </td>
              <td>
                <button class="link" type="button" data-testid="open-create" @click="openCreate(team)">选队登记申请</button>
              </td>
            </tr>
            <tr v-if="!screenResult.available.length">
              <td colspan="9" class="empty-state">当前条件下没有可用队伍，可放宽林区/时段或等待候补队休整结束</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h3 class="section-title">已剔除队伍（{{ screenResult.excluded.length }}）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr><th>队伍编号</th><th>所属林区</th><th>可出勤时段</th><th>当前状态</th><th>剔除原因</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="team in screenResult.excluded" :key="team.team_id">
              <td>{{ team.队伍编号 }}</td>
              <td>{{ team.所属林区 }}</td>
              <td>{{ team.可出勤时段 }}</td>
              <td>{{ team.status }}</td>
              <td><span class="tag warn">{{ team.reason }}</span></td>
              <td>
                <button v-if="team.status === '休整中'" class="link" type="button" @click="finishRest(team.team_id)">
                  办理休整结束
                </button>
                <span v-else class="muted">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- ③ 调度申请台账 -->
    <h3 class="section-title">调度申请（{{ requests.length }}）— 暂领不是出发资格，确认后才能发令</h3>
    <div class="table-scroll">
      <table class="data-table request-table">
        <thead>
          <tr>
            <th>经办号</th><th>关联火情</th><th>申请席位</th><th>候选队伍/队员</th><th>申请状态</th>
            <th>占用归属</th><th>关联指令</th><th>原申请</th><th>可办理动作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in requests" :key="row.id" :data-testid="`request-${row.id}`" :data-status="row.申请状态">
            <td>{{ row.经办号 }}</td>
            <td>{{ row.关联火情 }}</td>
            <td>{{ row.申请席位 }}</td>
            <td>
              <strong>{{ row.候选队伍 || '未选队' }}</strong>
              <small v-if="row.候选队员.length" class="member-line">（{{ row.候选队员.join('、') }}）</small>
            </td>
            <td><span class="tag" :class="statusClass(row.申请状态)">{{ row.申请状态 }}</span></td>
            <td class="ownership">{{ row.占用归属 || '—' }}</td>
            <td>{{ row.关联指令 || '—' }}</td>
            <td>{{ row.原申请编号 || '—' }}</td>
            <td class="row-actions">
              <template v-if="['草稿', '暂领'].includes(row.申请状态)">
                <button class="link" type="button" @click="openHold(row)">{{ row.申请状态 === '草稿' ? '选队暂领' : '调整候选' }}</button>
                <button class="link" type="button" @click="confirm(row)" v-if="row.申请状态 === '暂领'">确认资格</button>
              </template>
              <template v-if="row.申请状态 === '确认挂起'">
                <button class="link" type="button" @click="checkWaiting(row)">查明能否继续等</button>
                <button class="link" type="button" @click="confirm(row)">重新确认资格</button>
              </template>
              <template v-if="['暂领', '确认挂起', '已确认', '草稿'].includes(row.申请状态)">
                <button class="link" type="button" @click="openReselect(row)">凭原申请改派</button>
              </template>
              <button class="link" type="button" @click="issue(row)" v-if="row.申请状态 === '已确认'">办理发单</button>
              <button class="link" type="button" @click="returnBack(row)" v-if="['已确认', '已发单'].includes(row.申请状态)">
                队伍返回换队
              </button>
              <button class="link danger" type="button" @click="cancel(row)" v-if="['草稿', '暂领', '确认挂起'].includes(row.申请状态)">
                取消
              </button>
              <span v-if="['已退回', '已改派', '已取消'].includes(row.申请状态)" class="muted">已办结留痕</span>
            </td>
          </tr>
          <tr v-if="!requests.length">
            <td colspan="9" class="empty-state">暂无调度申请，先在上方筛选队伍并登记</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- ④ 人员占用台账 -->
    <h3 class="section-title">人员×时段占用台账（{{ occupancy.total }}）— 同一人员同一时段只归属一张有效申请</h3>
    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr><th>队员</th><th>所属队伍</th><th>时段</th><th>占用经办号</th><th>申请席位</th><th>关联火情</th><th>占用状态</th></tr>
        </thead>
        <tbody>
          <tr v-for="(entry, idx) in occupancy.entries" :key="`${entry.holder_id}-${entry.member}-${idx}`">
            <td>{{ entry.member }}</td>
            <td>{{ entry.队伍编号 }}</td>
            <td>{{ entry.period }}</td>
            <td>{{ entry.经办号 }}</td>
            <td>{{ entry.申请席位 }}</td>
            <td>{{ entry.关联火情 }}</td>
            <td><span class="tag" :class="statusClass(entry.申请状态)">{{ entry.申请状态 }}</span></td>
          </tr>
          <tr v-if="!occupancy.entries.length">
            <td colspan="7" class="empty-state">当前没有人力占用</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 候选队员选择弹窗（登记/暂领/改派共用） -->
    <div v-if="candidate.open" class="modal-backdrop" data-testid="candidate-modal">
      <form class="modal candidate-modal" @submit.prevent="submitCandidate">
        <h3>{{ candidateTitle }}</h3>
        <p class="modal-hint">
          需求 <strong>{{ candidate.required }}</strong> 人；灰色为已被其他申请占用的队员，勾选人数必须与需求一致。
          暂领只发经办号保留候选，确认后才具备正式出发资格。
        </p>
        <label class="create-field">
          <span>候选队伍</span>
          <select v-model="candidate.teamId" @change="loadCandidateTeam" :disabled="candidate.mode === 'create'">
            <option v-for="team in candidateTeams" :key="team.team_id" :value="team.team_id">
              {{ team.队伍编号 }}（剩余 {{ team.remaining_slots }} 人/{{ team.可出勤时段 }}）
            </option>
          </select>
        </label>
        <div v-if="candidate.team" class="member-grid">
          <label v-for="member in candidate.team.members" :key="member.name" class="member-chip"
                 :class="{ disabled: !member.available, picked: candidate.members.includes(member.name) }">
            <input
              type="checkbox"
              :value="member.name"
              :disabled="!member.available"
              v-model="candidate.members"
            />
            <span>{{ member.name }}</span>
            <small v-if="member.holder" class="holder-info">{{ member.holder.经办号 }}（{{ member.holder.申请状态 }}）</small>
          </label>
        </div>
        <p class="picker-summary">
          已选 {{ candidate.members.length }}/{{ candidate.required }} 人
          <span v-if="candidate.members.length !== candidate.required" class="warn-text">人数不符不能提交</span>
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="candidate.open = false">取消</button>
          <button class="btn primary" type="submit" :disabled="candidate.members.length !== candidate.required || busy">
            {{ busy ? '提交中…' : candidateSubmitText }}
          </button>
        </div>
      </form>
    </div>

    <!-- 新申请登记弹窗 -->
    <div v-if="create.open" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记调度申请（{{ create.team?.队伍编号 }}）</h3>
        <label class="create-field">
          <span>关联火情 *</span>
          <input v-model="create.form.关联火情" list="fire-options" required data-testid="create-fire" />
          <datalist id="fire-options">
            <option v-for="fire in fires" :key="fire.id" :value="fire.火点位置 ? `FR-${String(fire.id).padStart(3, '0')}（${fire.火点位置}）` : String(fire.id)" />
          </datalist>
        </label>
        <label class="create-field">
          <span>申请席位（指挥员）*</span>
          <input v-model="create.form.申请席位" required placeholder="如 第一席（东坡）" data-testid="create-seat" />
        </label>
        <label class="create-field">
          <span>需求人数 *</span>
          <input v-model.number="create.form.需求人数" type="number" min="1" required data-testid="create-required" />
        </label>
        <label class="create-field">
          <span>可出勤时段 *</span>
          <input v-model="create.form.可出勤时段" list="period-options" required />
        </label>
        <label class="create-field">
          <span>所属林区 *</span>
          <input v-model="create.form.所属林区" required />
        </label>
        <label class="create-field">
          <span>火点要求（随申请保留，改派不丢失）</span>
          <input v-model="create.content.火点要求" placeholder="如 西坡火线，携带风力灭火机" />
        </label>
        <label class="create-field">
          <span>集结点</span>
          <input v-model="create.content.集结点" placeholder="如 北山营房" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="create.open = false">取消</button>
          <button class="btn" type="button" :disabled="busy" @click="saveDraft">保存草稿</button>
          <button class="btn primary" type="submit" :disabled="busy">{{ busy ? '提交中…' : '下一步：勾选队员并暂领' }}</button>
        </div>
      </form>
    </div>

    <!-- 挂起/等待可行性弹窗 -->
    <div v-if="waiting.open && waiting.info" class="modal-backdrop" data-testid="waiting-modal">
      <div class="modal">
        <h3>等待可行性查明 — {{ waiting.request?.经办号 }}</h3>
        <p :class="waiting.info.can_keep_waiting ? 'ok-text' : 'warn-text'" class="verdict">
          {{ waiting.info.can_keep_waiting ? '可以继续等待同一候选' : '不建议继续等待同一候选' }}
        </p>
        <p class="modal-hint">{{ waiting.info.reason }}</p>
        <h4 class="sub-title">被占用队员</h4>
        <ul class="plain-list">
          <li v-for="blocker in waiting.info.blocked_members" :key="blocker.member">
            {{ blocker.member }} → {{ blocker.经办号 }}（{{ blocker.申请席位 }}，{{ blocker.申请状态 }}）
          </li>
          <li v-if="!waiting.info.blocked_members.length" class="muted">当前无阻塞，可直接确认或改派</li>
        </ul>
        <h4 class="sub-title">同队空闲队员</h4>
        <p class="modal-hint">{{ waiting.info.free_members_in_team.join('、') || '无' }}</p>
        <h4 class="sub-title">同林区候补队（满足需求人数）</h4>
        <div class="row-actions">
          <button
            v-for="alt in waiting.info.alternative_teams"
            :key="alt.team_id"
            class="btn"
            type="button"
            @click="reselectToAlternative(alt.team_id)"
          >
            改派 {{ alt.队伍编号 }}（剩 {{ alt.remaining_slots }} 人）
          </button>
          <span v-if="!waiting.info.alternative_teams.length" class="muted">暂无满足人数的候补队</span>
        </div>
        <div class="page-actions">
          <button v-if="waiting.info.can_keep_waiting && waiting.request" class="btn primary" type="button" @click="reconfirmWaiting">
            重新确认资格
          </button>
          <button class="btn" type="button" @click="waiting.open = false">知道了</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  cancelRequest,
  confirmRequest,
  createRequest,
  endRest,
  holdRequest,
  issueOrder,
  listRequests,
  occupancyLedger,
  reselectRequest,
  returnTeam,
  screenTeams,
  waitingFeasibility,
} from '@/api/scheduling'
import type {
  RequestEntry,
  ScreenResult,
  SchedulingResult,
  TeamAvailability,
  WaitingInfo,
} from '@/api/scheduling'

const PERIOD_PRESETS = ['白班 08:00-16:00', '夜班 22:00-次日06:00']

const filters = reactive({ forest: '北山林区', period: PERIOD_PRESETS[0], required: 3 })
const forests = ref<string[]>([])
const fires = ref<{ id: number; 火点位置?: string }[]>([])
const screenResult = ref<ScreenResult | null>(null)
const requests = ref<RequestEntry[]>([])
const occupancy = ref<{ total: number; entries: Awaited<ReturnType<typeof occupancyLedger>>['entries'] }>({ total: 0, entries: [] })
const errorMessage = ref('')
const infoMessage = ref('')
const busy = ref(false)

const candidate = reactive<{
  open: boolean
  mode: 'create' | 'hold' | 'reselect'
  requestId: number | null
  teamId: number | null
  team: TeamAvailability | null
  members: string[]
  required: number
  period: string
  forest: string
  seat: string
  fire: string
  content: Record<string, string>
  search: Record<string, string | number>
}>({
  open: false, mode: 'create', requestId: null, teamId: null, team: null,
  members: [], required: 3, period: '', forest: '', seat: '', fire: '', content: {}, search: {},
})

const create = reactive<{
  open: boolean
  team: TeamAvailability | null
  form: { 关联火情: string; 申请席位: string; 需求人数: number; 可出勤时段: string; 所属林区: string }
  content: { 火点要求: string; 集结点: string }
}>({
  open: false,
  team: null,
  form: { 关联火情: '', 申请席位: '', 需求人数: 3, 可出勤时段: PERIOD_PRESETS[0], 所属林区: '北山林区' },
  content: { 火点要求: '', 集结点: '' },
})

const waiting = reactive<{ open: boolean; request: RequestEntry | null; info: WaitingInfo | null }>({
  open: false, request: null, info: null,
})

const candidateTeams = ref<TeamAvailability[]>([])

const candidateTitle = computed(() => {
  if (candidate.mode === 'create') return '勾选候选队员并提交暂领'
  if (candidate.mode === 'reselect') return '从原申请重选队伍（改派）'
  return '调整候选队员并暂领'
})
const candidateSubmitText = computed(() => (candidate.mode === 'reselect' ? '确认改派' : '提交暂领'))

function statusClass(status: string): string {
  if (status === '已确认' || status === '已发单') return 'ok'
  if (status === '确认挂起') return 'danger'
  if (status === '暂领') return 'warn'
  if (['已退回', '已改派', '已取消'].includes(status)) return 'muted-tag'
  return 'info'
}

function notify(message: string, ok = true) {
  errorMessage.value = ok ? '' : message
  infoMessage.value = ok ? message : ''
}

async function refreshAll() {
  try {
    const [teamPage, firePage, requestPage] = await Promise.all([
      listEntries('patrol_team'),
      listEntries('fire_report'),
      listRequests(),
    ])
    forests.value = [...new Set(teamPage.items.map((row) => String(row['所属林区'] ?? '')).filter(Boolean))]
    fires.value = firePage.items as { id: number; 火点位置?: string }[]
    requests.value = requestPage.items
    occupancy.value = await occupancyLedger()
    notify('数据已刷新')
  } catch (error) {
    notify(error instanceof Error ? error.message : '数据刷新失败', false)
  }
}

async function runScreen() {
  if (!filters.period.trim()) {
    notify('请填写本班可出勤时段', false)
    return
  }
  try {
    screenResult.value = await screenTeams({
      forest: filters.forest,
      period: filters.period,
      required: Number(filters.required) || 0,
    })
    notify(`筛选完成：可用 ${screenResult.value.available.length} 队，剔除 ${screenResult.value.excluded.length} 队`)
  } catch (error) {
    notify(error instanceof Error ? error.message : '筛选失败', false)
  }
}

function resetFilters() {
  filters.forest = '北山林区'
  filters.period = PERIOD_PRESETS[0]
  filters.required = 3
  screenResult.value = null
}

// ------------------------------------------------------------- 登记 ---
function openCreate(team: TeamAvailability) {
  create.team = team
  create.form = {
    关联火情: '',
    申请席位: '',
    需求人数: Number(filters.required) || 3,
    可出勤时段: team.可出勤时段 || filters.period,
    所属林区: team.所属林区 || filters.forest,
  }
  create.content = { 火点要求: '', 集结点: '' }
  create.open = true
}

async function submitCreate() {
  if (!create.team) return
  create.open = false
  Object.assign(candidate, {
    open: true,
    mode: 'create',
    requestId: null,
    teamId: create.team.team_id,
    team: null,
    members: [],
    required: create.form.需求人数,
    period: create.form.可出勤时段,
    forest: create.form.所属林区,
    seat: create.form.申请席位,
    fire: create.form.关联火情,
    content: { ...create.content },
    search: { 所属林区: create.form.所属林区, 可出勤时段: create.form.可出勤时段, 需求人数: create.form.需求人数 },
  })
  candidateTeams.value = screenResult.value?.available ?? []
  await loadCandidateTeam()
}

async function saveDraft() {
  busy.value = true
  try {
    const result = await createRequest({
      关联火情: create.form.关联火情,
      所属林区: create.form.所属林区,
      可出勤时段: create.form.可出勤时段,
      需求人数: create.form.需求人数,
      申请席位: create.form.申请席位,
      申请内容: { ...create.content },
      搜索条件: { 所属林区: create.form.所属林区, 可出勤时段: create.form.可出勤时段, 需求人数: create.form.需求人数 },
    })
    notify(result.message, result.ok)
    if (result.ok) {
      create.open = false
      await refreshAll()
    }
  } finally {
    busy.value = false
  }
}

async function loadCandidateTeam() {
  if (candidate.teamId == null) return
  const result = await screenTeams({
    forest: candidate.forest,
    period: candidate.period,
    required: candidate.required,
    team_id: candidate.teamId,
  })
  candidate.team = result.available[0] ?? null
  candidate.members = candidate.members.filter((name) => candidate.team?.members.some((m) => m.name === name && m.available))
}

async function openHold(row: RequestEntry) {
  Object.assign(candidate, {
    open: true,
    mode: 'hold',
    requestId: row.id,
    teamId: row.候选队伍ID ?? (screenResult.value?.available[0]?.team_id ?? null),
    team: null,
    members: [...row.候选队员],
    required: row.需求人数,
    period: row.可出勤时段 || filters.period,
    forest: row.所属林区,
    seat: row.申请席位,
    fire: row.关联火情,
    content: { ...row.申请内容 },
    search: { ...row.搜索条件 },
  })
  const result = await screenTeams({
    forest: row.所属林区, period: candidate.period, required: row.需求人数,
  })
  candidateTeams.value = result.available
  await loadCandidateTeam()
}

async function openReselect(row: RequestEntry) {
  // 用原申请保存的搜索条件重新筛选，保证候补队休整结束后能被重新找到。
  const search = row.搜索条件 || {}
  const result = await screenTeams({
    forest: String(search['所属林区'] || row.所属林区 || ''),
    period: String(search['可出勤时段'] || row.可出勤时段 || filters.period),
    required: Number(search['需求人数'] || row.需求人数),
  })
  screenResult.value = result
  Object.assign(candidate, {
    open: true,
    mode: 'reselect',
    requestId: row.id,
    teamId: result.available[0]?.team_id ?? null,
    team: null,
    members: [],
    required: row.需求人数,
    period: String(search['可出勤时段'] || row.可出勤时段),
    forest: String(search['所属林区'] || row.所属林区),
    seat: row.申请席位,
    fire: row.关联火情,
    content: { ...row.申请内容 },
    search: { ...row.搜索条件 },
  })
  candidateTeams.value = result.available
  await loadCandidateTeam()
}

async function submitCandidate() {
  if (candidate.teamId == null) return
  busy.value = true
  try {
    let result: SchedulingResult
    const common = {
      候选队伍ID: candidate.teamId,
      候选队员: [...candidate.members],
      可出勤时段: candidate.period,
    }
    if (candidate.mode === 'create') {
      result = await createRequest({
        ...common,
        关联火情: candidate.fire,
        所属林区: candidate.forest,
        需求人数: candidate.required,
        申请席位: candidate.seat,
        申请内容: { ...candidate.content },
        搜索条件: { ...candidate.search },
      })
    } else if (candidate.mode === 'hold') {
      result = await holdRequest(candidate.requestId as number, {
        ...common,
        所属林区: candidate.forest,
        需求人数: candidate.required,
      })
    } else {
      result = await reselectRequest(candidate.requestId as number, {
        ...common,
        申请席位: candidate.seat,
      })
    }
    notify(result.message, result.ok)
    if (result.ok) {
      candidate.open = false
      await Promise.all([runScreen(), refreshAll()])
    }
  } finally {
    busy.value = false
  }
}

// ------------------------------------------------------------- 状态流转 ---
async function confirm(row: RequestEntry) {
  const result = await confirmRequest(row.id)
  if (result.suspended) {
    notify(result.message, false)
    waiting.open = true
    waiting.request = row
    waiting.info = (result.waiting as WaitingInfo) ?? null
  } else {
    notify(result.message, result.ok)
  }
  await refreshAll()
}

async function checkWaiting(row: RequestEntry) {
  try {
    waiting.info = await waitingFeasibility(row.id, {
      team_id: row.候选队伍ID ?? undefined,
      members: row.候选队员,
    })
    waiting.request = row
    waiting.open = true
  } catch (error) {
    notify(error instanceof Error ? error.message : '等待查明失败', false)
  }
}

async function reconfirmWaiting() {
  if (!waiting.request) return
  const row = waiting.request
  waiting.open = false
  await confirm(row)
}

async function reselectToAlternative(teamId: number) {
  if (!waiting.request) return
  const row = waiting.request
  waiting.open = false
  await openReselect(row)
  candidate.teamId = teamId
  await loadCandidateTeam()
}

async function issue(row: RequestEntry) {
  const result = await issueOrder(row.id)
  notify(result.message, result.ok)
  await Promise.all([runScreen(), refreshAll()])
}

async function returnBack(row: RequestEntry) {
  const result = await returnTeam(row.id, '指挥席办理队伍返回，释放人力占用')
  notify(result.message, result.ok)
  await Promise.all([runScreen(), refreshAll()])
}

async function cancel(row: RequestEntry) {
  const result = await cancelRequest(row.id)
  notify(result.message, result.ok)
  await refreshAll()
}

async function finishRest(teamId: number) {
  const result = await endRest(teamId)
  notify(result.message, result.ok)
  await Promise.all([runScreen(), refreshAll()])
}

onMounted(async () => {
  await refreshAll()
  await runScreen()
})
</script>

<style scoped>
.scheduling-page { display: flex; flex-direction: column; gap: 6px; }
.screen-form { align-items: flex-end; }
.section-title { font-size: 15px; margin: 18px 0 8px; color: #173c32; }
.slot-count { font-size: 17px; color: #175849; }
.slot-count.insufficient { color: #b42318; }
.tag { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.tag.ok { background: #e3f4e4; color: #1d6f2e; }
.tag.warn { background: #fdf1d7; color: #9a6700; }
.tag.danger { background: #fde2e1; color: #b42318; }
.tag.info { background: #e6f0fb; color: #1f6feb; }
.tag.muted-tag { background: #eef1ef; color: #66756d; }
.muted { color: #84938b; font-size: 12px; }
.ownership { max-width: 260px; font-size: 12px; color: #50665e; }
.member-line { display: block; color: #84938b; margin-top: 2px; }
.request-table td { vertical-align: top; }
.info-text { color: #1d6f2e; font-size: 13px; }
.warn-text { color: #b42318; margin-left: 8px; font-size: 12px; }
.ok-text { color: #1d6f2e; font-weight: 600; }
.danger { color: #b42318; }
.candidate-modal { width: min(720px, 100%); }
.modal-hint { font-size: 13px; color: #50665e; }
.member-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 10px; margin: 12px 0; }
.member-chip {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; cursor: pointer; background: #fafcfb;
}
.member-chip.picked { border-color: #175849; background: #eaf3ec; }
.member-chip.disabled { opacity: 0.55; cursor: not-allowed; background: #f4f5f4; }
.holder-info { width: 100%; color: #b42318; font-size: 11px; }
.picker-summary { font-size: 13px; margin: 6px 0 12px; }
.sub-title { font-size: 13px; margin: 12px 0 6px; }
.plain-list { margin: 0; padding-left: 18px; font-size: 13px; }
.verdict { font-size: 15px; }
</style>
