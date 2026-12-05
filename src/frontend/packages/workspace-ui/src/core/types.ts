export interface WorkspaceI18nProvider {
  locale?: () => string
  t: (key: string, params?: Record<string, unknown>) => string | undefined
}

export interface WorkspaceI18nContext {
  locale: () => string
  t: (key: string, fallback?: string, params?: Record<string, unknown>) => string
}

export interface TradingToolbarCapabilities {
  autoTrading: boolean
  locks: boolean
  startStop: boolean
  unitCrud: boolean
  importExport: boolean
  unitConfig: boolean
  positions: boolean
  chart: boolean
  report: boolean
  dailyStats: boolean
  groupLink: boolean
}

export interface WorkspaceSummaryItem {
  id: string
  name: string
  description?: string | null
  workspace_type?: string
  status?: string
  total_units?: number
  completed_count?: number
  created_at?: string
  updated_at?: string
}

export interface CreateWorkspacePayload {
  name: string
  description: string
}

export interface UnitDataConfig extends Record<string, unknown> {
  range_type?: 'date' | 'sample'
  sample_count?: number
  start_date?: string
  end_date?: string
  use_end_date?: boolean
  adjust_type?: string
  split_type?: string
  data_range?: string
}

export interface UnitSettingsConfig extends Record<string, unknown> {
  margin_rate_method?: string
  long_margin_rate?: number
  short_margin_rate?: number
  risk_free_rate?: number
  initial_cash?: number
  commission_method?: string
  open_commission_rate?: number
  close_commission_rate?: number
  close_today_commission_rate?: number
  slippage_unit?: string
  slippage_value?: number
}

export interface WorkspaceUnitRecord {
  unit: string
  display_name: string
  group_name: string
  linked_group: string
  sort_order: number
  notes: string
  pinned: boolean
  lock_trading: boolean
  lock_running: boolean
  state: string
  symbols: string[]
  exchanges: string[]
  timeframe?: string | null
  compression?: number
  data_config?: UnitDataConfig
  unit_settings?: UnitSettingsConfig
  strategy_params?: Record<string, unknown>
}

export interface ExportToWorkspacePayload {
  target_workspace_id: string
  create_new_name?: string
}

export interface ImportUnitsSubmitPayload {
  mode: 'workspace' | 'json'
  source_workspace_id?: string
  units?: string[]
  raw_items?: Array<Record<string, unknown>>
}

export interface RenamePayload {
  mode: string
  value: string
  search: string
  replace: string
}

export interface UnitRenameSubmitPayload extends RenamePayload {
  notes?: string
  pinned?: boolean
}

export interface AutoTradingSession {
  name: string
  open: string
  close: string
}

export interface AutoTradingConfig {
  enabled: boolean
  buffer_minutes: number
  scope: string
  sessions: AutoTradingSession[]
}

export interface ChangeSymbolPayload {
  symbol: string
  symbol_name: string
  timeframe: string
  apply_scope: 'single' | 'selected'
}

export interface OptimizationThreadConfig {
  n_workers: number
  mode: 'grid' | 'random'
  timeout: number
}

export interface ScheduledOptimizationConfig {
  enabled: boolean
  frequency: 'daily' | 'weekly'
  execution_time: string
  unit_scope: 'all' | 'selected'
  only_when_idle: boolean
}

export interface SummaryDailyStatsRow {
  trading_date: string
  daily_pnl: number
  trade_count: number
  cumulative_pnl: number
  max_drawdown: number
}

export interface SnapshotUnitDetailData {
  id: string
  name: string
  symbol?: string
  timeframe?: string
  trading_mode?: string
  status_label?: string
  gateway_summary?: string | null
  instance_id?: string | null
  updated_at?: string | null
  trading_day?: string | null
  long_position?: number | null
  short_position?: number | null
  today_pnl?: number | null
  cumulative_pnl?: number | null
  leverage?: number | null
  latest_price?: number | null
  started_at?: string | null
  stopped_at?: string | null
  error?: string | null
  trades: Array<Record<string, unknown>>
}

export interface UnitRuntimeFileEntry {
  name?: string
  relative_path: string
  size: number
  kind?: string
}

export interface UnitRuntimeFilesData {
  unit_id?: string
  runtime_dir?: string
  log_dir?: string | null
  files: UnitRuntimeFileEntry[]
}

export type SharedDataSourceType = 'csv' | 'mysql' | 'postgresql' | 'mongodb'

export interface WorkspaceDataSourceConfig {
  type: SharedDataSourceType
  csv: {
    directory_path: string
    delimiter: string
    encoding: string
    has_header: boolean
    file_path?: string
  }
  mysql: {
    host: string
    port: number
    database: string
    username: string
    password: string
    table: string
  }
  postgresql: {
    host: string
    port: number
    database: string
    schema: string
    username: string
    password: string
    table: string
  }
  mongodb: {
    uri: string
    database: string
    collection: string
    username: string
    password: string
    auth_source: string
  }
}
