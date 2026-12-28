export type Answer = {
  status: string
  value?: string | string[]
  note?: string
  custom_minutes?: number
}
export type Profile = { answers: Record<string, Answer>; confirmed?: boolean }
export type Question = {
  id: string
  text: string
  multi: boolean
  options: { value: string; label: string }[]
}
export type Schema = {
  dimension: string
  name: string
  questions: Question[]
}[]
export type Protocol = {
  status: string
  version: string
  day_modes: string[]
  state_scale: number
  state_labels: Record<string, string[]>
  late_report_minutes: number
  [key: string]: unknown
}
export type ParticipantProtocol = {
  status: string
  total_days: number
  state_scale: number
  state_labels: Record<string, string[]>
}
export type Task = {
  id: string
  title: string
  carried_over?: boolean
  remaining_minutes: number
  target_minutes: number
  deadline_at: string
  priority: number
  effort: number
  depends_on: string[]
}
export type Interval = { start_at: string; end_at: string; title?: string }
export type Setup = {
  tasks: Task[]
  availability: Interval[]
  fixed_events: Interval[]
  preferred_free?: Interval[]
}
export type PlanOutput = {
  blocks: (Interval & { task_id: string; locked?: boolean })[]
  breaks: Interval[]
  explanation: string
  unallocated?: unknown[]
}
export type Plan = {
  id: string
  output: PlanOutput
  status: string
  base_revision: number
  displayed_at?: string
  comparison_id?: string
}
export type Node = {
  id: string
  task_id: string
  start_at: string
  end_at: string
  status: string
  progress_status?: string
  action: string | null
  state_id?: string
  request_timing_rating: boolean
  timing_rating?: number
  displayed_at?: string
}
export type Comparison = {
  phase?: 'initial' | 'update'
  id: string
  options: Record<string, PlanOutput>
  ratings: Record<string, Record<string, number>>
  base_revision: number
  submitted_at?: string
  excluded_reason?: string
  displayed_at?: string
}
export type Day = {
  evening_test?: boolean
  morning_done?: boolean
  can_report_state?: boolean
  rate_plans?: boolean
  id: string
  revision: number
  date: string
  timezone: string
  status: string
  can_stop_evaluation: boolean
  review_question: string
  setup: Setup | null
  proposed_setup?: Setup
  protocol: ParticipantProtocol
  active_plan_id: string | null
  comparison_opt_out: boolean
  nodes: Node[]
  plans: Plan[]
  jobs: {
    id: string
    label: string
    can_retry: boolean
    status: string
    error?: string
  }[]
  comparisons: Comparison[]
  reminders: {
    id: string
    node_id: string
    due_at: string
    status: string
    error?: string
  }[]
  review_draft?: Record<string, unknown>
}
export type Bootstrap = {
  enrollment: {
    dates?: string[]
    revision: number
    status: string
    guided?: boolean
    background?: Record<string, unknown>
    instructions_at?: string
    participant_code: string
    profile_draft: Profile
    profile_id?: string
    protocol: ParticipantProtocol
    timezone: string
  } | null
  schema: Schema
  protocol: {
    revision: number
    value: ParticipantProtocol | { status: 'unassigned' }
  }
  researcher_protocol?: { revision: number; value: Protocol }
  researcher: boolean
  model_configured: boolean
  feishu_configured: boolean
  binding: { status: string; expires_at?: string } | null
  days: Day[]
}
export type Mutate = (
  path: string,
  body: Record<string, unknown>,
) => Promise<Record<string, unknown> | null>
