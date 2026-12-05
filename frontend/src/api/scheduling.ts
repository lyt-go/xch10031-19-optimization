/** 调度资格核验接口：筛选、暂领/确认、改派、发单、退回与占用台账。 */
import { request } from './client'

export interface MemberHolder {
  经办号: string
  申请席位: string
  申请状态: string
  关联火情: string
}

export interface TeamMemberInfo {
  name: string
  available: boolean
  holder: MemberHolder | null
}

export interface TeamAvailability {
  team_id: number
  队伍编号: string
  所属林区: string
  可出勤时段: string
  status: string
  total_members: number
  occupied_members: number
  remaining_slots: number
  enough_for_request: boolean
  members: TeamMemberInfo[]
}

export interface ExcludedTeam {
  team_id: number
  队伍编号: string
  所属林区: string
  可出勤时段: string
  status: string
  reason: string
}

export interface ScreenResult {
  criteria: { 所属林区: string; 可出勤时段: string; 需求人数: number }
  available: TeamAvailability[]
  excluded: ExcludedTeam[]
}

export interface Blocker {
  member: string
  经办号: string
  申请席位: string
  申请状态: string
  关联火情?: string
}

export interface WaitingInfo {
  ok?: boolean
  can_keep_waiting: boolean
  reason: string
  blocked_members: Blocker[]
  free_members_in_team: string[]
  alternative_teams: { team_id: number; 队伍编号: string; remaining_slots: number }[]
  entry_status?: string
}

export interface RequestEntry {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  经办号: string
  关联火情: string
  所属林区: string
  可出勤时段: string
  需求人数: number
  申请席位: string
  候选队伍ID: number | null
  候选队伍: string
  候选队员: string[]
  申请状态: string
  占用归属: string
  原申请编号: string
  关联指令: string
  挂起原因: Blocker[]
  申请内容: Record<string, string>
  搜索条件: Record<string, string | number>
  备注说明: string
}

export interface SchedulingResult {
  ok: boolean
  message: string
  entry?: RequestEntry
  order?: Record<string, unknown>
  source_request?: RequestEntry
  team?: Record<string, unknown>
  suspended?: boolean
  blockers?: Blocker[]
  waiting?: WaitingInfo
  previous_status?: string
}

export interface OccupancyEntry {
  member: string
  team_id: number
  队伍编号: string
  period: string
  holder_id: number
  经办号: string
  申请席位: string
  关联火情: string
  申请状态: string
  占用归属: string
}

async function postJson<T>(path: string, body?: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
  return (await response.json()) as T
}

export function screenTeams(payload: {
  forest: string
  period: string
  required: number
  team_id?: number | null
}): Promise<ScreenResult> {
  return postJson('/api/scheduling/screen', payload)
}

export function listRequests(): Promise<{ items: RequestEntry[]; total: number }> {
  return request('/api/scheduling/requests').then((r) => r.json())
}

export function createRequest(payload: Record<string, unknown>): Promise<SchedulingResult> {
  return postJson('/api/scheduling/requests', payload)
}

export function holdRequest(
  id: number,
  payload: { 候选队伍ID: number; 候选队员: string[]; 可出勤时段?: string; 所属林区?: string; 需求人数?: number },
): Promise<SchedulingResult> {
  return postJson(`/api/scheduling/requests/${id}/hold`, payload)
}

export function confirmRequest(id: number): Promise<SchedulingResult> {
  return postJson(`/api/scheduling/requests/${id}/confirm`)
}

export function waitingFeasibility(
  id: number,
  params: { team_id?: number; members?: string[] } = {},
): Promise<WaitingInfo> {
  const query = new URLSearchParams()
  if (params.team_id != null) query.set('team_id', String(params.team_id))
  params.members?.forEach((name) => query.append('members', name))
  const suffix = query.toString()
  return request(`/api/scheduling/requests/${id}/waiting${suffix ? `?${suffix}` : ''}`).then((r) => r.json())
}

export function reselectRequest(
  id: number,
  payload: { 候选队伍ID: number; 候选队员: string[]; 可出勤时段?: string; 申请席位?: string },
): Promise<SchedulingResult> {
  return postJson(`/api/scheduling/requests/${id}/reselect`, payload)
}

export function issueOrder(id: number): Promise<SchedulingResult> {
  return postJson(`/api/scheduling/requests/${id}/issue-order`)
}

export function returnTeam(id: number, remark = ''): Promise<SchedulingResult> {
  return postJson(`/api/scheduling/requests/${id}/return`, { remark })
}

export function cancelRequest(id: number): Promise<SchedulingResult> {
  return postJson(`/api/scheduling/requests/${id}/cancel`)
}

export function endRest(teamId: number): Promise<SchedulingResult> {
  return postJson(`/api/scheduling/teams/${teamId}/end-rest`)
}

export function occupancyLedger(params: { team_id?: number; period?: string } = {}): Promise<{ total: number; entries: OccupancyEntry[] }> {
  const query = new URLSearchParams()
  if (params.team_id != null) query.set('team_id', String(params.team_id))
  if (params.period) query.set('period', params.period)
  const suffix = query.toString()
  return request(`/api/scheduling/occupancy${suffix ? `?${suffix}` : ''}`).then((r) => r.json())
}
