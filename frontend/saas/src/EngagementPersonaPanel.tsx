import React, { useEffect, useMemo, useState } from "react";
import { apiRequest } from "./api";

export interface EngagementHolderAccount {
  account_id: string;
  display_name: string;
  handle: string;
  phone: string;
  group_name: string;
  live_connected: boolean;
  has_encrypted_session: boolean;
  permission: string;
  has_persona: boolean;
  persona_name: string;
  persona_occupation: string;
  persona_summary: string;
  ai_persona: Record<string, any>;
}

export interface EngagementTargetHoldersItem {
  link: string;
  canonical_link: string;
  norm_key: string;
  title: string;
  member_count: number;
  permission: string;
  holders: EngagementHolderAccount[];
}

export interface PersonaTemplateItem {
  id: string;
  name: string;
  occupation: string;
  summary: string;
  source_account: string;
  persona: Record<string, any>;
}

interface EngagementPersonaPanelProps {
  isMobile: boolean;
  targetItems: EngagementTargetHoldersItem[];
  groupAccountMap: Record<string, string>;
  personaTemplates: PersonaTemplateItem[];
  initialAccountId: string | null;
  fallbackPersona: string;
  onChangeFallbackPersona: (val: string) => void;
  renderKnowledgeBlock: () => React.ReactNode;
  onPersonaSaved: () => Promise<void> | void;
  notify: (text: string, tone?: "ok" | "warn" | "danger" | "brand") => void;
}

function listFieldToCsv(val: unknown): string {
  if (Array.isArray(val)) {
    return val.map((x) => String(x || "").trim()).filter(Boolean).join(", ");
  }
  const s = String(val || "").trim();
  if (!s) return "";
  if (s.startsWith("[")) {
    try {
      const parsed = JSON.parse(s);
      if (Array.isArray(parsed)) {
        return parsed.map((x) => String(x || "").trim()).filter(Boolean).join(", ");
      }
    } catch {
      // fall through
    }
  }
  return s;
}

function csvToJsonList(raw: string): string {
  const arr = raw
    .split(/[,，\r\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  return JSON.stringify(arr);
}

interface PersonaDraft {
  nickname: string;
  occupation: string;
  gender: string;
  age: string;
  city: string;
  languages: string;
  reply_length: string;
  emoji_frequency: string;
  expertise_csv: string;
  personality_csv: string;
  speaking_style: string;
  background: string;
  interaction_principles: string;
  lead_principles: string;
  allow_product_mention: boolean;
  prohibited_csv: string;
  special_restrictions: string;
}

function personaToDraft(p: Record<string, any> | null | undefined): PersonaDraft {
  const d = p && typeof p === "object" ? p : {};
  return {
    nickname: String(d.nickname || d.assistant_name || ""),
    occupation: String(d.occupation || d.identity_text || ""),
    gender: String(d.gender || ""),
    age: d.age !== undefined && d.age !== null && String(d.age).trim() !== "" ? String(d.age) : "",
    city: String(d.city || ""),
    languages: String(d.languages || "简体中文"),
    reply_length: String(d.reply_length || "short"),
    emoji_frequency: String(d.emoji_frequency || "occasionally"),
    expertise_csv: listFieldToCsv(d.expertise_tags ?? d.expertise),
    personality_csv: listFieldToCsv(d.personality_tags),
    speaking_style: String(d.speaking_style || d.tone || ""),
    background: String(d.background || ""),
    interaction_principles: String(d.interaction_principles || d.response_rules || ""),
    lead_principles: String(d.lead_principles || d.allowed_cta || ""),
    allow_product_mention: d.allow_product_mention !== undefined ? Boolean(d.allow_product_mention) : true,
    prohibited_csv: listFieldToCsv(d.prohibited_behaviors ?? d.prohibited_content),
    special_restrictions: String(d.special_restrictions || ""),
  };
}

function draftToPersonaPayload(base: Record<string, any> | undefined, draft: PersonaDraft): Record<string, any> {
  const ageNum = draft.age.trim() ? Number(draft.age.trim()) : undefined;
  return {
    ...(base && typeof base === "object" ? base : {}),
    nickname: draft.nickname.trim(),
    occupation: draft.occupation.trim(),
    gender: draft.gender.trim(),
    ...(ageNum && !Number.isNaN(ageNum) ? { age: ageNum } : {}),
    city: draft.city.trim(),
    languages: draft.languages.trim() || "简体中文",
    reply_length: draft.reply_length || "short",
    emoji_frequency: draft.emoji_frequency || "occasionally",
    expertise_tags: csvToJsonList(draft.expertise_csv),
    personality_tags: csvToJsonList(draft.personality_csv),
    speaking_style: draft.speaking_style.trim(),
    background: draft.background.trim(),
    interaction_principles: draft.interaction_principles.trim(),
    lead_principles: draft.lead_principles.trim(),
    allow_product_mention: draft.allow_product_mention ? 1 : 0,
    prohibited_behaviors: csvToJsonList(draft.prohibited_csv),
    special_restrictions: draft.special_restrictions.trim(),
  };
}

export const EngagementPersonaPanel: React.FC<EngagementPersonaPanelProps> = ({
  isMobile,
  targetItems,
  groupAccountMap,
  personaTemplates,
  initialAccountId,
  fallbackPersona,
  onChangeFallbackPersona,
  renderKnowledgeBlock,
  onPersonaSaved,
  notify,
}) => {
  const [subTab, setSubTab] = useState<"accounts" | "knowledge">("accounts");
  const [selectedAccId, setSelectedAccId] = useState<string>(initialAccountId || "");
  const [draft, setDraft] = useState<PersonaDraft>(() => personaToDraft(null));
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);

  // Collect all accounts involved in selected target groups (assigned accounts first, then other joined holders)
  const taskAccounts = useMemo(() => {
    const map = new Map<
      string,
      {
        holder: EngagementHolderAccount;
        assignedGroups: string[];
        joinedGroups: string[];
      }
    >();

    for (const item of targetItems) {
      const assignedId = groupAccountMap[item.link] || groupAccountMap[item.canonical_link] || "";
      for (const h of item.holders) {
        let entry = map.get(h.account_id);
        if (!entry) {
          entry = { holder: h, assignedGroups: [], joinedGroups: [] };
          map.set(h.account_id, entry);
        }
        entry.joinedGroups.push(item.title || item.canonical_link);
        if (assignedId === h.account_id) {
          entry.assignedGroups.push(item.title || item.canonical_link);
        }
      }
    }

    return Array.from(map.values()).sort((a, b) => {
      if (a.assignedGroups.length !== b.assignedGroups.length) {
        return b.assignedGroups.length - a.assignedGroups.length;
      }
      if (a.holder.has_persona !== b.holder.has_persona) {
        return a.holder.has_persona ? -1 : 1;
      }
      return b.joinedGroups.length - a.joinedGroups.length;
    });
  }, [targetItems, groupAccountMap]);

  // Sync initialAccountId jump from Targets tab
  useEffect(() => {
    if (initialAccountId && taskAccounts.some((x) => x.holder.account_id === initialAccountId)) {
      setSelectedAccId(initialAccountId);
      setSubTab("accounts");
    }
  }, [initialAccountId, taskAccounts]);

  // Default to first task account if none selected
  useEffect(() => {
    if (!taskAccounts.length) return;
    if (!selectedAccId || !taskAccounts.some((x) => x.holder.account_id === selectedAccId)) {
      setSelectedAccId(taskAccounts[0].holder.account_id);
    }
  }, [taskAccounts, selectedAccId]);

  const activeEntry = useMemo(
    () => taskAccounts.find((x) => x.holder.account_id === selectedAccId) || null,
    [taskAccounts, selectedAccId],
  );

  // Load draft whenever switching active account (or after save refresh)
  useEffect(() => {
    if (!activeEntry) return;
    setDraft(personaToDraft(activeEntry.holder.ai_persona));
    setDirty(false);
  }, [activeEntry?.holder.account_id, activeEntry?.holder.persona_summary]);

  const patchDraft = <K extends keyof PersonaDraft>(key: K, val: PersonaDraft[K]) => {
    setDraft((prev) => ({ ...prev, [key]: val }));
    setDirty(true);
  };

  const handleApplyTemplate = (tplId: string) => {
    if (!tplId) return;
    const tpl = personaTemplates.find((t) => t.id === tplId);
    if (!tpl) return;
    setDraft(personaToDraft(tpl.persona));
    setDirty(true);
    notify(`已套用模板「${tpl.name}」，可微调后点击保存`, "brand");
  };

  const handleSavePersona = async () => {
    if (!activeEntry) return;
    if (!draft.nickname.trim() && !draft.occupation.trim() && !draft.speaking_style.trim()) {
      notify("请至少填写「人设昵称」「职业身份」或「说话风格」", "warn");
      return;
    }
    setSaving(true);
    try {
      const payload = draftToPersonaPayload(activeEntry.holder.ai_persona, draft);
      await apiRequest(`/api/saas/accounts/${activeEntry.holder.account_id}/persona`, {
        method: "PUT",
        body: JSON.stringify({ persona: payload }),
      });
      setDirty(false);
      notify(`已保存 ${activeEntry.holder.display_name} 的互动人设`, "ok");
      await onPersonaSaved();
    } catch (err) {
      notify(err instanceof Error ? err.message : "保存人设失败", "danger");
    } finally {
      setSaving(false);
    }
  };

  const grid2: React.CSSProperties = {
    display: "grid",
    gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr",
    gap: 9,
  };
  const grid3: React.CSSProperties = {
    display: "grid",
    gridTemplateColumns: isMobile ? "1fr" : "repeat(3, minmax(0, 1fr))",
    gap: 8,
  };

  return (
    <div style={{ display: "grid", gap: 12 }}>
      {/* Clean 2-tab Segmented Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <div
          style={{
            display: "inline-flex",
            gap: 2,
            padding: 3,
            borderRadius: 8,
            background: "var(--surface-2)",
            border: "1px solid var(--border)",
          }}
        >
          <button
            type="button"
            onClick={() => setSubTab("accounts")}
            style={{
              height: 28,
              padding: "0 12px",
              borderRadius: 6,
              border: "none",
              fontSize: 12,
              fontWeight: subTab === "accounts" ? 600 : 500,
              background: subTab === "accounts" ? "var(--surface-1)" : "transparent",
              color: subTab === "accounts" ? "var(--ink-1)" : "var(--ink-3)",
              boxShadow: subTab === "accounts" ? "0 1px 2px rgba(15,23,42,0.08)" : "none",
              cursor: "pointer",
            }}
          >
            账号人设配置（{taskAccounts.length}）
          </button>
          <button
            type="button"
            onClick={() => setSubTab("knowledge")}
            style={{
              height: 28,
              padding: "0 12px",
              borderRadius: 6,
              border: "none",
              fontSize: 12,
              fontWeight: subTab === "knowledge" ? 600 : 500,
              background: subTab === "knowledge" ? "var(--surface-1)" : "transparent",
              color: subTab === "knowledge" ? "var(--ink-1)" : "var(--ink-3)",
              boxShadow: subTab === "knowledge" ? "0 1px 2px rgba(15,23,42,0.08)" : "none",
              cursor: "pointer",
            }}
          >
            业务知识库与兜底人设
          </button>
        </div>
        <span style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
          单号人设直接绑定到账号，保存即全局生效
        </span>
      </div>

      {subTab === "knowledge" ? (
        <div style={{ display: "grid", gap: 12 }}>
          {renderKnowledgeBlock()}
          <div>
            <label className="field-label">兜底互动人设描述（仅当某个互动小号未单独配置人设时生效）</label>
            <textarea
              className="textarea"
              rows={3}
              value={fallbackPersona}
              onChange={(e) => onChangeFallbackPersona(e.target.value)}
              placeholder="例如：专业克制的行业技术顾问，像真实老群友一样自然接话，不发硬广..."
            />
          </div>
        </div>
      ) : taskAccounts.length === 0 ? (
        <div
          style={{
            padding: "36px 18px",
            borderRadius: 10,
            border: "1px dashed var(--border)",
            background: "var(--surface-2)",
            textAlign: "center",
            display: "grid",
            gap: 6,
            justifyItems: "center",
          }}
        >
          <strong style={{ fontSize: 13, color: "var(--ink-2)" }}>请先在「目标群」中选择群组并确认有已加入的小号</strong>
          <span style={{ fontSize: 12, color: "var(--ink-3)" }}>
            选定目标群后，这里会自动列出已加入这些群的互动小号及其绑定人设，支持直接修改或套用已有模板。
          </span>
        </div>
      ) : (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: isMobile ? "1fr" : "225px minmax(0, 1fr)",
            gap: 12,
            alignItems: "start",
          }}
        >
          {/* Left Account Rail (PC) or Account Selector (Mobile) */}
          {isMobile ? (
            <div>
              <label className="field-label">选择要调整人设的小号</label>
              <select
                className="select"
                value={selectedAccId}
                onChange={(e) => setSelectedAccId(e.target.value)}
              >
                {taskAccounts.map(({ holder, assignedGroups }) => (
                  <option key={holder.account_id} value={holder.account_id}>
                    {holder.display_name} ({holder.handle || holder.phone}) · {holder.has_persona ? `人设：${holder.persona_name || "已配置"}` : "未配人设"}
                    {assignedGroups.length > 0 ? ` · 负责${assignedGroups.length}群` : ""}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <div
              style={{
                border: "1px solid var(--border)",
                borderRadius: 10,
                background: "var(--surface-2)",
                maxHeight: 430,
                overflowY: "auto",
                padding: 6,
                display: "grid",
                gap: 5,
              }}
            >
              {taskAccounts.map(({ holder, assignedGroups, joinedGroups }) => {
                const active = holder.account_id === selectedAccId;
                return (
                  <button
                    key={holder.account_id}
                    type="button"
                    onClick={() => setSelectedAccId(holder.account_id)}
                    style={{
                      textAlign: "left",
                      padding: "8px 9px",
                      borderRadius: 8,
                      border: active ? "1px solid var(--brand)" : "1px solid transparent",
                      background: active ? "var(--surface-1)" : "transparent",
                      boxShadow: active ? "0 1px 3px rgba(15,23,42,0.07)" : "none",
                      cursor: "pointer",
                      display: "grid",
                      gap: 4,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4 }}>
                      <strong style={{ fontSize: 12.5, color: "var(--ink-1)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {holder.display_name}
                      </strong>
                      <span
                        style={{
                          width: 7,
                          height: 7,
                          borderRadius: 99,
                          background: holder.live_connected ? "#10b981" : "#cbd5e1",
                          flexShrink: 0,
                        }}
                        title={holder.live_connected ? "实时在线" : "当前离线"}
                      />
                    </div>
                    <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {holder.handle || holder.phone}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 4, flexWrap: "wrap", marginTop: 1 }}>
                      {holder.has_persona ? (
                        <span className="pill brand" style={{ height: 18, fontSize: 10, maxWidth: 125, overflow: "hidden", textOverflow: "ellipsis" }}>
                          {holder.persona_name || "已配人设"}
                        </span>
                      ) : (
                        <span className="pill warn" style={{ height: 18, fontSize: 10 }}>未配人设</span>
                      )}
                      {assignedGroups.length > 0 ? (
                        <span style={{ fontSize: 10.5, color: "var(--ok)", fontWeight: 600 }}>负责 {assignedGroups.length} 群</span>
                      ) : (
                        <span style={{ fontSize: 10.5, color: "var(--ink-3)" }}>在 {joinedGroups.length} 群</span>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          {/* Right Single-Source Persona Editor */}
          {activeEntry && (
            <div
              style={{
                border: "1px solid var(--border)",
                borderRadius: 10,
                background: "var(--surface-1)",
                padding: "12px 14px",
                display: "grid",
                gap: 12,
              }}
            >
              {/* Editor Header: Current Account + Clone Template + Save */}
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 8,
                  flexWrap: "wrap",
                  paddingBottom: 9,
                  borderBottom: "1px solid var(--border)",
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <strong style={{ fontSize: 13.5 }}>{activeEntry.holder.display_name}</strong>
                    <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                      {activeEntry.holder.handle || activeEntry.holder.phone}
                    </span>
                    {dirty && (
                      <span className="pill warn" style={{ height: 18, fontSize: 10 }}>未保存</span>
                    )}
                  </div>
                  {activeEntry.assignedGroups.length > 0 && (
                    <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 2 }}>
                      负责互动群：{activeEntry.assignedGroups.slice(0, 3).join("、")}
                      {activeEntry.assignedGroups.length > 3 ? ` 等 ${activeEntry.assignedGroups.length} 群` : ""}
                    </div>
                  )}
                </div>
                <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                  {personaTemplates.length > 0 && (
                    <select
                      className="select select-sm"
                      style={{ width: 150, height: 28, fontSize: 11.5 }}
                      value=""
                      onChange={(e) => handleApplyTemplate(e.target.value)}
                    >
                      <option value="">套用已有模板 ({personaTemplates.length})...</option>
                      {personaTemplates.map((tpl) => (
                        <option key={tpl.id} value={tpl.id}>
                          {tpl.name}{tpl.occupation ? ` · ${tpl.occupation.slice(0, 14)}` : ""}
                        </option>
                      ))}
                    </select>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    disabled={saving}
                    style={{ height: 28, padding: "0 12px" }}
                    onClick={() => void handleSavePersona()}
                  >
                    {saving ? "保存中..." : "保存该号人设"}
                  </button>
                </div>
              </div>

              {/* Section 1: Core Identity Card */}
              <div style={{ display: "grid", gap: 8 }}>
                <div style={{ fontSize: 11.5, fontWeight: 600, color: "var(--ink-2)" }}>一、核心身份名片</div>
                <div style={grid2}>
                  <div>
                    <label className="field-label">人设昵称 / 称呼</label>
                    <input
                      className="input"
                      value={draft.nickname}
                      onChange={(e) => patchDraft("nickname", e.target.value)}
                      placeholder="例如：红衣大叔 / Alex Rivera"
                    />
                  </div>
                  <div>
                    <label className="field-label">职业与身份定位</label>
                    <input
                      className="input"
                      value={draft.occupation}
                      onChange={(e) => patchDraft("occupation", e.target.value)}
                      placeholder="例如：前大厂高级工程师，现独立开发者"
                    />
                  </div>
                </div>
                <div style={grid3}>
                  <div>
                    <label className="field-label">性别</label>
                    <input
                      className="input"
                      value={draft.gender}
                      onChange={(e) => patchDraft("gender", e.target.value)}
                      placeholder="男 / 女"
                    />
                  </div>
                  <div>
                    <label className="field-label">年龄</label>
                    <input
                      className="input mono"
                      type="number"
                      min={16}
                      max={80}
                      value={draft.age}
                      onChange={(e) => patchDraft("age", e.target.value)}
                      placeholder="34"
                    />
                  </div>
                  <div>
                    <label className="field-label">所在城市</label>
                    <input
                      className="input"
                      value={draft.city}
                      onChange={(e) => patchDraft("city", e.target.value)}
                      placeholder="例如：深圳 / Lisbon"
                    />
                  </div>
                </div>
                <div style={grid2}>
                  <div>
                    <label className="field-label">擅长领域（逗号分隔）</label>
                    <input
                      className="input"
                      value={draft.expertise_csv}
                      onChange={(e) => patchDraft("expertise_csv", e.target.value)}
                      placeholder="软件架构, AI 工程化, 独立开发"
                    />
                  </div>
                  <div>
                    <label className="field-label">性格标签（逗号分隔）</label>
                    <input
                      className="input"
                      value={draft.personality_csv}
                      onChange={(e) => patchDraft("personality_csv", e.target.value)}
                      placeholder="理性, 直爽, 乐于分享, 幽默"
                    />
                  </div>
                </div>
              </div>

              {/* Section 2: Speaking Style & Rhythm */}
              <div style={{ display: "grid", gap: 8, paddingTop: 4, borderTop: "1px solid var(--border)" }}>
                <div style={{ fontSize: 11.5, fontWeight: 600, color: "var(--ink-2)" }}>二、发言风格与节奏</div>
                <div style={grid3}>
                  <div>
                    <label className="field-label">回复长度</label>
                    <select className="select" value={draft.reply_length} onChange={(e) => patchDraft("reply_length", e.target.value)}>
                      <option value="short">简短自然（推荐，像真人）</option>
                      <option value="medium">适中详实</option>
                      <option value="long">深入详尽</option>
                    </select>
                  </div>
                  <div>
                    <label className="field-label">表情频率</label>
                    <select className="select" value={draft.emoji_frequency} onChange={(e) => patchDraft("emoji_frequency", e.target.value)}>
                      <option value="rarely">极少使用</option>
                      <option value="occasionally">偶尔点缀</option>
                      <option value="often">经常使用</option>
                    </select>
                  </div>
                  <div>
                    <label className="field-label">默认语言</label>
                    <input
                      className="input"
                      value={draft.languages}
                      onChange={(e) => patchDraft("languages", e.target.value)}
                      placeholder="简体中文 / English"
                    />
                  </div>
                </div>
                <div>
                  <label className="field-label">说话风格与口吻</label>
                  <textarea
                    className="textarea"
                    rows={3}
                    style={{ minHeight: 68 }}
                    value={draft.speaking_style}
                    onChange={(e) => patchDraft("speaking_style", e.target.value)}
                    placeholder="例如：口语自然、短句为主、略带幽默，避免官腔和硬推销..."
                  />
                </div>
              </div>

              {/* Section 3: Collapsible Advanced Principles & Guardrails */}
              <div style={{ paddingTop: 4, borderTop: "1px solid var(--border)" }}>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  style={{ padding: "2px 4px", fontSize: 12, color: "var(--brand)" }}
                  onClick={() => setShowAdvanced((v) => !v)}
                >
                  {showAdvanced ? "▾ 收起背景故事与互动边界" : "▸ 展开背景故事、互动原则与引流边界（可选）"}
                </button>
                {showAdvanced && (
                  <div style={{ display: "grid", gap: 9, marginTop: 8 }}>
                    <div>
                      <label className="field-label">人物背景故事</label>
                      <textarea
                        className="textarea"
                        rows={2}
                        style={{ minHeight: 54 }}
                        value={draft.background}
                        onChange={(e) => patchDraft("background", e.target.value)}
                        placeholder="简要描述从业经历、生活背景，让群聊更有真实感..."
                      />
                    </div>
                    <div>
                      <label className="field-label">互动原则（如何接话、面对质疑/广告如何处理）</label>
                      <textarea
                        className="textarea"
                        rows={2}
                        style={{ minHeight: 58 }}
                        value={draft.interaction_principles}
                        onChange={(e) => patchDraft("interaction_principles", e.target.value)}
                        placeholder="例如：先给实用观点，不回复明显广告，被质疑 AI 时幽默带过，单条不超过 120 字..."
                      />
                    </div>
                    <div style={grid2}>
                      <div>
                        <label className="field-label">引流 / 业务提及原则</label>
                        <input
                          className="input"
                          value={draft.lead_principles}
                          onChange={(e) => patchDraft("lead_principles", e.target.value)}
                          placeholder="例如：仅在群友主动询问时引导查看个人资料"
                        />
                      </div>
                      <div style={{ display: "flex", alignItems: "flex-end", paddingBottom: 6 }}>
                        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12, cursor: "pointer" }}>
                          <input
                            className="chk"
                            type="checkbox"
                            checked={draft.allow_product_mention}
                            onChange={(e) => patchDraft("allow_product_mention", e.target.checked)}
                          />
                          允许在合适时机自然提及业务或产品
                        </label>
                      </div>
                    </div>
                    <div style={grid2}>
                      <div>
                        <label className="field-label">禁止行为（逗号分隔）</label>
                        <input
                          className="input"
                          value={draft.prohibited_csv}
                          onChange={(e) => patchDraft("prohibited_csv", e.target.value)}
                          placeholder="不连续刷屏, 不人身攻击, 不长篇大论"
                        />
                      </div>
                      <div>
                        <label className="field-label">特殊合规限制</label>
                        <input
                          className="input"
                          value={draft.special_restrictions}
                          onChange={(e) => patchDraft("special_restrictions", e.target.value)}
                          placeholder="例如：不索取资金、私钥或验证码"
                        />
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
