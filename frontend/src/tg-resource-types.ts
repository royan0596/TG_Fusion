export type TgResourceKind = "" | "group" | "supergroup" | "gigagroup" | "channel" | "other";

export type TgResourcePolicy = {
  id: number;
  resource_id: number;
  account_id?: number | null;
  rule_key: string;
  origin?: "auto" | "manual";
  action: string;
  params?: Record<string, unknown>;
  note?: string;
  expires_at?: string | null;
  enabled?: boolean;
};

export type TgResource = {
  id: number;
  kind: TgResourceKind;
  link: string;
  display_link: string;
  title: string;
  username: string;
  is_private: boolean;
  member_count: number;
  language: string;
  tag_ids?: number[];
  category_name?: string;
  category_color?: string;
  tags?: string[];
  note?: string;
  availability: string;
  can_send_messages: boolean;
  manual_policies?: TgResourcePolicy[];
  slow_mode_seconds: number;
  last_checked_at: string;
  channel_links_collected_at: string;
  channel_links_collect_count: number;
  channel_links_collect_error: string;
  source: string;
  created_at: string;
  updated_at: string;
  profile_style?: string;
  profile_tone?: string;
  profile_topics?: string[];
  profile_ad_tolerance?: string;
  profile_activity_level?: string;
  profile_summary?: string;
  profile_analyzed_at?: string;
  ai_suggested_category_name?: string;
  ai_classified_at?: string;
  ai_classification_reason?: string;
};

export type TgResourceCategory = {
  id: number;
  name: string;
  color: string;
  sort_order: number;
  note: string;
  is_system?: number | boolean;
  source_type?: string;
  resource_count?: number;
  created_at: string;
  updated_at: string;
};

export type TgResourceDraft = {
  link: string;
  title: string;
  language: string;
  kind: "" | "group" | "channel" | "other";
  tag_ids: string[];
};

export type TgResourceImportItem = TgResourceDraft & {
  display_link: string;
  source: string;
  status: "new" | "duplicate_in_db" | "duplicate_in_file" | "invalid";
  message?: string;
};
