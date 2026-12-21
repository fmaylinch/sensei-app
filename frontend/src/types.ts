export type Tab = "practice" | "words" | "grammar" | "settings";
export type DirectionMode = "alternating" | "jp_to_en" | "en_to_jp";
export type PracticeDirection = "jp_to_en" | "en_to_jp";
export type PolitenessStyle = "mixed" | "polite" | "plain";
export type Politeness = "plain" | "polite";
export type GenerationMode = "auto" | "queue_only" | "live_api";

export interface Word {
  id: number;
  surface: string;
  reading: string;
  meaning: string;
  pos: string;
  practice_count: number;
  last_practiced_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface GrammarPoint {
  id: number;
  name: string;
  pattern: string;
  notes: string;
  example: string;
  active: boolean;
  practice_count: number;
  last_practiced_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Settings {
  furigana_default: boolean;
  politeness_hint_default: boolean;
  grammar_hint_default: boolean;
  direction_mode: DirectionMode;
  politeness_style: PolitenessStyle;
  new_words_min: number;
  new_words_max: number;
  llm_model_override: string | null;
  llm_model: string;
  effective_llm_model: string;
  database: string;
  generation_mode: GenerationMode;
  queue_count: number;
  llm_configured: boolean;
}

export interface Token {
  surface: string;
  reading?: string | null;
  is_new?: boolean;
  meaning?: string | null;
  pos?: string | null;
  dict_form?: string | null;
  dict_reading?: string | null;
}

export interface PracticeCard {
  id: string;
  direction: PracticeDirection;
  politeness: Politeness;
  japanese: string;
  english: string;
  tokens: Token[];
  new_words: Token[];
  grammar_id: number | null;
  grammar_name: string | null;
  grammar_pattern: string | null;
  note: string | null;
  focus_words: string[];
}

export interface WordImportResult {
  added: Word[];
  skipped: string[];
  message: string;
}

export interface QueueWriteResult {
  added: number;
  queue_count: number;
}

export interface ApiToken {
  id: number;
  name: string;
  token_prefix: string;
  created_at: string;
  last_used_at: string | null;
}

export interface ApiTokenCreated extends ApiToken {
  token: string;
}

export interface SessionUser {
  email?: string | null;
  name?: string | null;
}
