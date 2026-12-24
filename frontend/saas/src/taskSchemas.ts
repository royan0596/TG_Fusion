import type { TaskGroupResultItem, TaskItem } from "./api";

export const SPEED_PROFILES: Record<
  string,
  {
    label: string;
    desc: string;
    batch_size: number;
    batch_interval_seconds: number;
    account_interval_seconds: number;
    repeat_interval_seconds: number;
  }
> = {
  safe: {
    label: "稳妥",
    desc: "低风控 · 5群/批 · 120s 间隔",
    batch_size: 5,
    batch_interval_seconds: 120,
    account_interval_seconds: 120,
    repeat_interval_seconds: 3600,
  },
  balanced: {
    label: "均衡",
    desc: "推荐 · 10群/批 · 60s 间隔",
    batch_size: 10,
    batch_interval_seconds: 60,
    account_interval_seconds: 60,
    repeat_interval_seconds: 1800,
  },
  fast: {
    label: "快速",
    desc: "高吞吐 · 20群/批 · 30s 间隔",
    batch_size: 20,
    batch_interval_seconds: 30,
    account_interval_seconds: 30,
    repeat_interval_seconds: 900,
  },
  custom: {
    label: "自定义",
    desc: "手动微调批次与冷却",
    batch_size: 5,
    batch_interval_seconds: 120,
    account_interval_seconds: 120,
    repeat_interval_seconds: 3600,
  },
};

export const NURTURE_PRESETS: Record<
  string,
  {
    label: string;
    desc: string;
    batch: number;
    duration: number;
    actionInterval: number;
    maxActions: number;
    actions: {
      read_messages: boolean;
      react_to_messages: boolean;
      send_message_to_group: boolean;
      reply_to_group_messages: boolean;
      join_group: boolean;
    };
  }
> = {
  conservative: {
    label: "保守模式",
    desc: "适合新号 · 纯浏览+表情点赞为主",
    batch: 8,
    duration: 30,
    actionInterval: 180,
    maxActions: 3,
    actions: { read_messages: true, react_to_messages: true, send_message_to_group: false, reply_to_group_messages: false, join_group: false },
  },
  moderate: {
    label: "适度模式",
    desc: "平衡活跃与安全 · 读赞+低频发言回复",
    batch: 15,
    duration: 45,
    actionInterval: 90,
    maxActions: 5,
    actions: { read_messages: true, react_to_messages: true, send_message_to_group: true, reply_to_group_messages: true, join_group: false },
  },
  aggressive: {
    label: "激进模式",
    desc: "适合老号 · 全拟人互动+错峰加新群",
    batch: 25,
    duration: 60,
    actionInterval: 45,
    maxActions: 8,
    actions: { read_messages: true, react_to_messages: true, send_message_to_group: true, reply_to_group_messages: true, join_group: true },
  },
};

export function createDefaultTaskConfig(kind: string): Record<string, any> {
  if (kind === "monitor") {
    return {
      behavior_mode: "dm",
      keywords: [],
      daily_user_trigger_limit: 1,
      monitor_collect_group_links: true,
      skip_join_monitor: true,
      poll_interval_seconds: 15,
      max_message_length: 35,
      auto_collect_customers: true,
      first_reply_templates: "",
      forward_as_original: false,
      forward_append_context: true,
      ai_prompt_enabled: true,
      enable_group_profile: false,
      ai_intent_enabled: true,
      ai_intent_match_action: "skip",
      ai_intent_prompt: "",
      ai_followup_enabled: true,
      ai_knowledge_base_source: "default",
      ai_knowledge_base_id: "",
      ai_knowledge_base: "",
      ai_followup_safety_mode: "balanced",
      ai_followup_auto_handoff_keywords: "",
      targets: [],
      account_ids: [],
    };
  }
  if (kind === "asset_group_message" || kind === "group_message") {
    return {
      description: "",
      account_group_ids: [],
      targets: [],
      follow_entire_list: false,
      asset_group_message_config: {
        execution_mode: "goal",
        exclude_unsendable: true,
        end_condition: "success_total",
        total_success_target: 100,
        per_group_send_limit: 1,
        unlimited_per_group: true,
        delivery_check_delay_seconds: 5,
        speed_profile: "safe",
        batch_size: 5,
        batch_interval_seconds: 120,
        account_interval_seconds: 120,
        repeat_interval_seconds: 3600,
        network_failure_strategy: "rotate_known_healthy",
        transient_retry_limit: 3,
        network_switch_limit: 3,
        per_account_send_limit: 0,
      },
      group_message_config: {
        schedule_mode: "immediate",
        scheduled_at: "",
        recurring_minutes: 60,
        active_window_start: "09:00",
        active_window_end: "22:00",
        delivery_mode: "direct",
        greeting_enabled: false,
        greeting_text: "",
        greeting_delay_seconds: 5,
        template_mode: "rotation",
        templates: ["大家好，欢迎了解 {task_name}"],
        ai_prompt: "请生成一条适合发送到 Telegram 群的自然营销消息。",
        enable_group_profile: false,
        forward_message_url: "",
        inline_bot_username: "",
        inline_query: "",
        inline_result_index: 1,
        enable_dm_reply: false,
        dm_reply_mode: "manual",
        ai_knowledge_base_source: "default",
        ai_knowledge_base_id: "",
        ai_knowledge_base: "",
      },
    };
  }
  if (kind === "group_engagement") {
    return {
      description: "",
      account_group_ids: [],
      targets: [],
      group_account_map: {},
      account_ids: [],
      persona: "",
      group_engagement_config: {
        detection_mode: "hybrid",
        trigger_keywords: "",
        engagement_level: "balanced",
        active_window_start: "09:00",
        active_window_end: "22:00",
        analysis_interval_seconds: 300,
        group_cooldown_seconds: 900,
        daily_auto_reply_limit: 6,
        daily_proactive_limit: 6,
        review_expiry_minutes: 30,
        context_message_limit: 20,
        dm_reply_mode: "manual",
        allow_reply_reference: true,
        allow_user_mention: false,
        mandatory_reply_on_mention_or_reply: true,
        proactive_enabled: false,
        auto_send_enabled: false,
        auto_send_confidence_threshold: 85,
        opportunity_retention_limit: 200,
        ai_knowledge_base_source: "default",
        ai_knowledge_base_id: "",
        ai_knowledge_base: "",
      },
    };
  }
  if (kind === "active_user_collect") {
    return {
      description: "",
      targets: [],
      account_ids: [],
      active_user_collect_config: {
        collection_mode: "activity",
        lookback_hours: 24,
        min_messages: 3,
        sampled_messages_per_user: 3,
        last_seen_within_hours: 24,
        exclude_bots: 1,
        require_username: 0,
        only_premium: 0,
        exclude_premium: 0,
        language_whitelist: "",
        exclude_existing_customers: 1,
        dedupe_pool: 1,
        pool_tag: "",
        max_users_per_group_per_run: 200,
        max_users_total: 0,
        schedule_mode: "continuous",
        recurring_minutes: 360,
      },
    };
  }
  if (kind === "bulk_invite") {
    return {
      description: "",
      target_kind: "group",
      group_link: "",
      group_name: "",
      creator_account_id: "",
      account_group_id: "",
      invites_per_account: 15,
      invite_interval_seconds: 45,
      max_concurrent_accounts: 5,
      enable_account_rotation: true,
      account_cooldown_hours: 6,
      rotation_check_interval_seconds: 1800,
      account_prepare_strategy: "smart_direct_join",
      join_interval_seconds: 5,
      admin_setup_interval_seconds: 3,
      contact_list: [],
      exclude_in_group: true,
      exclude_privacy_restricted: true,
      require_username: false,
    };
  }
  if (kind === "bulk_join_groups") {
    return {
      description: "",
      target_accounts_per_group: 3,
      join_interval_seconds: 60,
      max_concurrent_accounts: 3,
      account_group_ids: [],
      targets: [],
      enable_account_rotation: true,
      account_cooldown_hours: 6,
      rotation_check_interval_seconds: 1800,
    };
  }
  // account_nurture
  return {
    description: "",
    nurture_strategy: "moderate",
    nurture_online_batch_size: 15,
    nurture_rotation_interval_minutes: 45,
    nurture_online_duration_minutes: 45,
    nurture_group_source: "auto",
    account_group_ids: [],
    targets: [],
    nurture_actions_config: {
      send_message_to_group: true,
      read_messages: true,
      react_to_messages: true,
      reply_to_group_messages: true,
      join_group: false,
      action_interval_seconds: 90,
      max_actions_per_batch: 5,
      message_generation_mode: "ai",
      ai_prompt: "你是一个对该话题感兴趣的普通用户，用简短自然的语言参与讨论。",
      message_templates: "这个话题很有意思\n学习了\n感谢分享",
    },
  };
}

export function mergeWithDefaults(kind: string, existing?: Record<string, any> | null): Record<string, any> {
  const base = createDefaultTaskConfig(kind);
  if (!existing || typeof existing !== "object") return base;
  const out: Record<string, any> = { ...base, ...existing };
  for (const nestedKey of [
    "asset_group_message_config",
    "group_message_config",
    "group_engagement_config",
    "active_user_collect_config",
    "nurture_actions_config",
  ]) {
    if (base[nestedKey] && typeof base[nestedKey] === "object") {
      out[nestedKey] = {
        ...base[nestedKey],
        ...(existing[nestedKey] && typeof existing[nestedKey] === "object" ? existing[nestedKey] : {}),
      };
    }
  }
  // Normalize legacy message -> first_reply_templates / templates
  if (kind === "monitor") {
    out.skip_join_monitor = true;
    if (!out.first_reply_templates && typeof existing.message === "string" && existing.message) {
      out.first_reply_templates = existing.message;
    }
  }
  if (
    (kind === "asset_group_message" || kind === "group_message") &&
    (!Array.isArray(out.group_message_config?.templates) || !out.group_message_config.templates.length) &&
    typeof existing.message === "string" &&
    existing.message
  ) {
    out.group_message_config = { ...out.group_message_config, templates: [existing.message] };
  }
  return out;
}

export function describeTaskMeta(t: TaskItem): string {
  const cfg = (t.config || {}) as Record<string, any>;
  const m = (t.metrics || {}) as Record<string, any>;
  const targets = Array.isArray(cfg.targets) ? cfg.targets : [];
  if (t.kind === "monitor") {
    const isFwd = cfg.behavior_mode === "forward";
    const mode = isFwd ? "转发" : "私聊";
    const kws = Array.isArray(cfg.keywords) ? cfg.keywords.length : String(cfg.keywords || "").split(/[,，\s]+/).filter(Boolean).length;
    const maxLen = Number(cfg.max_message_length || 0);
    return `${mode}模式 · ${targets.length} 群 · ${kws} 关键词${maxLen > 0 ? ` · ≤${maxLen}字` : ""}${cfg.ai_intent_enabled ? " · AI意向过滤" : ""}${!isFwd && cfg.ai_prompt_enabled ? " · AI首句" : ""}`;
  }
  if (t.kind === "asset_group_message" || t.kind === "group_message") {
    const agm = cfg.asset_group_message_config || {};
    const gmc = cfg.group_message_config || {};
    const mode = agm.execution_mode === "one_pass" ? "一轮投递" : `目标 ${agm.total_success_target ?? 100} 条`;
    const speed = SPEED_PROFILES[agm.speed_profile || "safe"]?.label || "自定义";
    const deliv = gmc.delivery_mode === "forward" ? "频道转发" : gmc.delivery_mode === "inline" ? "Inline" : "直发";
    return `${mode} · ${deliv} · ${speed} · ${targets.length} 群`;
  }
  if (t.kind === "group_engagement") {
    const ge = cfg.group_engagement_config || {};
    const dmode = ge.detection_mode === "keywords" ? "关键词" : ge.detection_mode === "semantic" ? "自然互动" : "智能客服";
    return `${dmode} · ${targets.length} 群 · 待审核 ${m.pending_review ?? 0} · 已发 ${m.sent_total ?? 0}`;
  }
  if (t.kind === "active_user_collect") {
    const auc = cfg.active_user_collect_config || {};
    const sm = auc.schedule_mode === "once" ? "扫描一次" : auc.schedule_mode === "recurring" ? `每${auc.recurring_minutes ?? 360}分` : "持续监听";
    const cm = auc.collection_mode === "last_seen" ? `上线${auc.last_seen_within_hours ?? 24}h内` : `≥${auc.min_messages ?? 3}条发言`;
    return `${sm} · ${cm} · ${targets.length} 群`;
  }
  if (t.kind === "bulk_invite") {
    const contacts = Array.isArray(cfg.contact_list) ? cfg.contact_list.length : 0;
    const tk = cfg.target_kind === "channel" ? "频道" : "群组";
    return `${tk} ${cfg.group_link || "未设目标"} · 名单 ${contacts} 人 · 每号 ${cfg.invites_per_account ?? 15}`;
  }
  if (t.kind === "bulk_join_groups") {
    return `${targets.length} 个目标群 · 每群目标 ${cfg.target_accounts_per_group ?? 3} 号 · 间隔 ${cfg.join_interval_seconds ?? 60}s`;
  }
  if (t.kind === "account_nurture") {
    const st = NURTURE_PRESETS[cfg.nurture_strategy || "moderate"]?.label || "适度模式";
    const dur = cfg.nurture_online_duration_minutes ?? cfg.nurture_rotation_interval_minutes ?? 45;
    return `${st} · 每批 ${cfg.nurture_online_batch_size ?? 15} 号 / ${dur}m · 第 ${m.round ?? 0} 轮 · 动作 ${m.hits ?? 0}`;
  }
  return `${targets.length} 目标 · 附件 ${t.attachment_file_ids.length}`;
}

export function exportGroupResultsCsv(taskName: string, rows: TaskGroupResultItem[]): void {
  const header = ["群链接", "群名称", "尝试次数", "成功数", "二次确认数", "失败数", "跳过数", "最后错误", "最后时间"];
  const esc = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = [
    header.map(esc).join(","),
    ...rows.map((r) =>
      [r.target_ref, r.target_name, r.attempts, r.success, r.confirmed, r.failed, r.skipped, r.last_error, r.last_at]
        .map(esc)
        .join(","),
    ),
  ];
  const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${taskName || "task"}-results.csv`;
  a.click();
  URL.revokeObjectURL(url);
}
