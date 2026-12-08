export interface User {
  id: number
  email: string
  username: string
  full_name?: string
  role: string
  is_active: boolean
  is_superuser: boolean
  organization_id?: number
  created_at: string
}

export interface Project {
  id: number
  name: string
  description?: string
  target_url?: string
  allowed_domains?: string[]
  status: string
  organization_id: number
  created_by_id: number
  created_at: string
  updated_at: string
}

export interface TestSession {
  id: number
  session_id: string
  project_id: number
  created_by_id: number
  target_url: string
  instruction?: string
  status: string
  execution_status: string
  current_step: number
  retry_count: number
  cancellation_requested: boolean
  started_at?: string
  completed_at?: string
  created_at: string
  updated_at: string
}

export interface TestCase {
  id: number
  test_case_id: string
  title: string
  description?: string
  preconditions?: string
  test_data?: string
  test_category: string
  priority: string
  expected_result?: string
  actual_result?: string
  status: string
  execution_duration_ms?: number
  evidence_references?: string
  project_id: number
  test_suite_id?: number
  created_by_id: number
  generated_by_ai: boolean
  created_at: string
  updated_at: string
}

export interface BugReport {
  id: number
  bug_id: string
  title: string
  description?: string
  severity: string
  priority: string
  affected_page_url?: string
  environment?: string
  browser?: string
  viewport?: string
  steps_to_reproduce?: string
  expected_behavior?: string
  actual_behavior?: string
  reproduction_status: string
  confidence_level: string
  suggested_fix?: string
  bug_type: string
  project_id: number
  test_session_id?: number
  test_case_id?: number
  reported_by_id?: number
  created_at: string
  updated_at: string
}

export interface Report {
  id: number
  report_id: string
  title: string
  report_type: string
  format: string
  project_id: number
  test_session_id?: number
  file_path?: string
  download_url?: string
  executive_summary?: string
  total_test_cases: number
  passed: number
  failed: number
  skipped: number
  blocked: number
  inconclusive: number
  pass_rate?: number
  execution_duration_ms?: number
  created_at: string
}

export interface AIProviderConfig {
  id: number
  name: string
  provider_type: string
  api_base_url?: string
  model_name?: string
  vision_model_name?: string
  max_tokens?: number
  temperature?: number
  request_timeout?: number
  retry_limit?: number
  token_budget?: number
  rate_limit_rpm?: number
  rate_limit_tpm?: number
  is_enabled: boolean
  is_fallback: boolean
  priority: number
  supports_structured_output: boolean
  supports_tool_calling: boolean
  supports_vision: boolean
  organization_id?: number
  created_at: string
  updated_at: string
}

export interface ExecutionEvent {
  id: number
  event_id: string
  test_session_id: number
  sequence_number: number
  event_type: string
  timestamp: string
  payload?: any
}

export interface DashboardStats {
  total_projects: number
  total_test_cases: number
  passed_tests: number
  failed_tests: number
  skipped_tests: number
  blocked_tests: number
  inconclusive_tests: number
  active_sessions: number
  total_bugs: number
  pass_rate: number
  avg_execution_duration: number
  ai_token_usage: number
  ai_estimated_cost: number
}
