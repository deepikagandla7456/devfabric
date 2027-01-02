/**
 * TypeScript interfaces matching the FastAPI Pydantic models in app.py.
 */

export type SupportedLanguage =
  | 'python'
  | 'javascript'
  | 'typescript'
  | 'java'
  | 'cpp'
  | 'go';

export type OperationId = 'explain' | 'generate-tests' | 'debug';

export interface ResponseMetadata {
  provider?: string;
  model?: string;
  fallback?: boolean;
  provider_error?: string;
  [key: string]: unknown;
}

/** Matches `CodeQuery` in app.py. */
export interface CodeQuery {
  code: string;
  query?: string;
  context?: string;
  language?: SupportedLanguage | string;
  local_only?: boolean;
  disabled_rules?: string[];
}

/** Matches `AIResponse` in app.py. */
export interface AIResponse {
  analysis: string;
  execution: string;
  suggestions: string[];
  revised_code?: string | null;
  metadata: ResponseMetadata;
}

/** Matches `RefactorResponse` in app.py. */
export interface RefactorResponse {
  suggestions: string[];
  refactored_code?: string | null;
  metadata: ResponseMetadata;
}

/** Matches `TestGeneration` in app.py. */
export interface TestGeneration {
  language?: SupportedLanguage | string;
  code: string;
  framework?: string | null;
  local_only?: boolean;
}

/** Matches `TestGenerationResponse` in app.py. */
export interface TestGenerationResponse {
  tests: string[];
  count: number;
  language: string;
  framework: string;
  metadata: ResponseMetadata;
}

/** Matches `DocstringRequest` in app.py. */
export interface DocstringRequest extends CodeQuery {
  style?: 'google' | 'numpy' | 'jsdoc' | string | null;
}

/** Matches `GeneratedDocstring` in app.py. */
export interface GeneratedDocstring {
  name: string;
  docstring: string;
}

/** Matches `DocstringResponse` in app.py. */
export interface DocstringResponse {
  docstrings: GeneratedDocstring[];
  count: number;
  language: string;
  style: string;
  metadata: ResponseMetadata;
}

/** Matches `DebugIssue` in app.py. */
export interface DebugIssue {
  rule_id?: string | null;
  severity: 'info' | 'warning' | 'error' | string;
  message: string;
  line?: number | null;
  suggestion: string;
  rule?: string | null;
}

/** Matches `DebugResponse` in app.py. */
export interface DebugResponse {
  issues: string[];
  details: DebugIssue[];
  count: number;
  metadata: ResponseMetadata;
}

/** Matches `ProjectFile` in app.py. */
export interface ProjectFile {
  path: string;
  content: string;
}

/** Matches `ProjectAnalysisRequest` in app.py. */
export interface ProjectAnalysisRequest {
  files: ProjectFile[];
  query?: string;
  context?: string;
}

/** Matches `ProjectFileSummary` in app.py. */
export interface ProjectFileSummary {
  path: string;
  language?: string | null;
  line_count: number;
  imports: string[];
  references: string[];
  unresolved_references: string[];
  finding_count: number;
  skipped: boolean;
  skip_reason?: string | null;
}

/** Matches `ProjectFinding` in app.py. */
export interface ProjectFinding {
  path: string;
  severity: 'info' | 'warning' | 'error' | string;
  message: string;
  line?: number | null;
  suggestion: string;
}

/** Matches `ProjectAnalysisResponse` in app.py. */
export interface ProjectAnalysisResponse {
  files: ProjectFileSummary[];
  findings: ProjectFinding[];
  count: number;
  metadata: ResponseMetadata;
}

/** Matches `OperationCapability` in app.py. */
export interface OperationCapability {
  id: string;
  method: string;
  endpoint: string;
  description: string;
}

/** Matches `CapabilitiesResponse` in app.py. */
export interface CapabilitiesResponse {
  languages: string[];
  operations: OperationCapability[];
  test_frameworks: Record<string, string[]>;
  max_code_length: number;
}

export interface ValidationErrorDetail {
  msg: string;
  [key: string]: unknown;
}

export interface ApiErrorResponse {
  detail?: string | ValidationErrorDetail[];
}

export type AnalysisResult =
  | { type: 'explain'; data: AIResponse }
  | { type: 'generate-tests'; data: TestGenerationResponse }
  | { type: 'debug'; data: DebugResponse };
