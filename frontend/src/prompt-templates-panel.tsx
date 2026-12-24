import { useEffect, useMemo, useState } from "react";
import { Button, Input, Select, Textarea } from "@fluentui/react-components";

type PromptTemplate = {
  id: number;
  scenario_key: string;
  language: string;
  name: string;
  category: string;
  description: string;
  draft_template: string;
  published_template: string;
  published_version: number;
  variables: string[];
  output_contract: string;
  has_unpublished_changes: boolean;
  updated_at: string;
  published_at: string;
  runtime_context_schema?: RuntimeContextSchema;
};

type PersonaFieldSpec = {
  key: string;
  label: string;
  label_en: string;
  group: string;
  group_label: string;
  type: string;
  description?: string;
  options?: Record<string, string>;
};

type RuntimeContextSchema = {
  injection_variable: string;
  persona_fields: PersonaFieldSpec[];
  rules: string[];
};

type PromptVersion = {
  id: number;
  version: number;
  template_text: string;
  created_at: string;
};

type Props = {
  apiBase: string;
  onShowFeedback: (tone: "success" | "error", text: string) => void;
};

const VARIABLE_HELP: Record<string, { title: string; description: string; example: string; required: boolean }> = {
  base_prompt: {
    title: "本次调用的动态上下文",
    description: "系统在每次请求时自动填入当前群资料、账号人设、知识库、聊天记录和任务参数；不同场景注入的内容会不同。",
    example: "群：跨境物流交流群；客服：小A；近期消息：用户询问欧洲物流时效",
    required: true,
  },
  scenario: {
    title: "当前 AI 场景标识",
    description: "填入当前模板对应的内部场景名称，便于在提示词中明确任务来源。通常不需要手动使用。",
    example: "group_engagement",
    required: false,
  },
  language: {
    title: "当前模板语言",
    description: "填入本次选用模板的语言代码，可用于要求 AI 按当前模板语言输出。",
    example: "zh-CN 或 en-US",
    required: false,
  },
};

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const data = await response.json();
  if (!response.ok || data?.ok === false) throw new Error(data?.message || "请求失败");
  return data as T;
}

export function PromptTemplatesPanel({ apiBase, onShowFeedback }: Props) {
  const [language, setLanguage] = useState("zh-CN");
  const [templates, setTemplates] = useState<PromptTemplate[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [versions, setVersions] = useState<PromptVersion[]>([]);
  const [preview, setPreview] = useState("");

  const selected = templates.find((item) => item.id === selectedId) || null;
  const personaFieldGroups = useMemo(() => {
    const fields = selected?.runtime_context_schema?.persona_fields || [];
    return fields.reduce<Array<{ key: string; label: string; fields: PersonaFieldSpec[] }>>((groups, field) => {
      const existing = groups.find((group) => group.key === field.group);
      if (existing) existing.fields.push(field);
      else groups.push({ key: field.group, label: field.group_label, fields: [field] });
      return groups;
    }, []);
  }, [selected?.runtime_context_schema]);
  const categories = useMemo(() => Array.from(new Set(templates.map((item) => item.category))).sort(), [templates]);
  const visibleTemplates = useMemo(() => {
    const term = search.trim().toLowerCase();
    return templates.filter((item) => {
      if (category !== "all" && item.category !== category) return false;
      if (!term) return true;
      return `${item.name} ${item.scenario_key} ${item.description}`.toLowerCase().includes(term);
    });
  }, [templates, category, search]);

  useEffect(() => {
    void loadTemplates();
  }, [language]);

  useEffect(() => {
    if (!selected) return;
    setDraft(selected.draft_template);
    setPreview("");
    void loadVersions(selected.id);
  }, [selectedId, selected?.updated_at]);

  async function loadTemplates(preferredId?: number) {
    setLoading(true);
    try {
      const data = await requestJson<{ items: PromptTemplate[] }>(`${apiBase}/api/ai/prompt-templates?language=${encodeURIComponent(language)}`);
      setTemplates(data.items || []);
      const nextId = preferredId && data.items.some((item) => item.id === preferredId)
        ? preferredId
        : data.items[0]?.id || null;
      setSelectedId(nextId);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "提示词模板加载失败");
    } finally {
      setLoading(false);
    }
  }

  async function loadVersions(templateId: number) {
    try {
      const data = await requestJson<{ items: PromptVersion[] }>(`${apiBase}/api/ai/prompt-templates/${templateId}/versions`);
      setVersions(data.items || []);
    } catch {
      setVersions([]);
    }
  }

  async function saveDraft(showFeedback = true) {
    if (!selected) return false;
    setSaving(true);
    try {
      await requestJson(`${apiBase}/api/ai/prompt-templates/${selected.id}/draft`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ template_text: draft }),
      });
      await loadTemplates(selected.id);
      if (showFeedback) onShowFeedback("success", "提示词草稿已保存，尚未影响运行任务");
      return true;
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "提示词草稿保存失败");
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function publish() {
    if (!selected || !(await saveDraft(false))) return;
    setSaving(true);
    try {
      await requestJson(`${apiBase}/api/ai/prompt-templates/${selected.id}/publish`, { method: "POST" });
      await loadTemplates(selected.id);
      onShowFeedback("success", "提示词模板已发布，新 AI 请求将使用该版本");
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "提示词模板发布失败");
    } finally {
      setSaving(false);
    }
  }

  async function resetDraft() {
    if (!selected) return;
    setSaving(true);
    try {
      await requestJson(`${apiBase}/api/ai/prompt-templates/${selected.id}/reset`, { method: "POST" });
      await loadTemplates(selected.id);
      onShowFeedback("success", "草稿已恢复为系统默认，发布后才会生效");
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "恢复默认失败");
    } finally {
      setSaving(false);
    }
  }

  async function previewDraft() {
    if (!selected) return;
    if (!(await saveDraft(false))) return;
    try {
      const data = await requestJson<{ rendered_prompt: string }>(`${apiBase}/api/ai/prompt-templates/${selected.id}/preview`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ base_prompt: "[示例任务上下文]\n用户正在询问跨境物流时效，请按当前场景要求处理。" }),
      });
      setPreview(data.rendered_prompt || "");
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "模板预览失败");
    }
  }

  async function rollback(version: number) {
    if (!selected || !window.confirm(`确认将版本 v${version} 重新发布为最新版本？`)) return;
    setSaving(true);
    try {
      await requestJson(`${apiBase}/api/ai/prompt-templates/${selected.id}/rollback/${version}`, { method: "POST" });
      await loadTemplates(selected.id);
      onShowFeedback("success", `已回滚并发布版本 v${version} 的内容`);
    } catch (exc) {
      onShowFeedback("error", exc instanceof Error ? exc.message : "版本回滚失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="panel settings-panel prompt-template-panel">
      <div className="table-toolbar prompt-template-header">
        <div>
          <h2>AI 提示词模板</h2>
          <p>统一管理任务使用的 AI 角色与业务要求。保存草稿不会生效，发布后用于新的 AI 请求。</p>
        </div>
        <Select value={language} onChange={(_, data) => setLanguage(data.value)}>
          <option value="zh-CN">中文模板</option>
          <option value="en-US">English templates</option>
        </Select>
      </div>
      <div className="prompt-template-layout">
        <aside className="prompt-template-sidebar">
          <Input value={search} onChange={(_, data) => setSearch(data.value)} placeholder="搜索场景" />
          <Select value={category} onChange={(_, data) => setCategory(data.value)}>
            <option value="all">全部分类</option>
            {categories.map((item) => <option key={item} value={item}>{item}</option>)}
          </Select>
          <div className="prompt-template-list">
            {visibleTemplates.map((item) => (
              <button className={item.id === selectedId ? "active" : ""} key={item.id} onClick={() => setSelectedId(item.id)} type="button">
                <span><strong>{item.name}</strong>{item.has_unpublished_changes ? <i>草稿</i> : null}</span>
                <small>{item.scenario_key} · v{item.published_version}</small>
              </button>
            ))}
            {!loading && !visibleTemplates.length ? <div className="group-engagement-empty">没有匹配模板</div> : null}
          </div>
        </aside>
        <div className="prompt-template-editor">
          {selected ? <>
            <div className="prompt-template-title"><div><h3>{selected.name}</h3><p>{selected.description}</p></div><code>{selected.scenario_key}</code></div>
            <p className="prompt-template-help">
              下方内容就是 AI 实际使用的可编辑指令。<code>{"{{base_prompt}}"}</code> 仅代表每次调用时自动插入的群资料、人设、知识库、聊天记录和任务参数，请保留在合适的位置。
            </p>
            <div className="prompt-template-variables">
              <div className="prompt-template-variable-heading">
                <strong>可用变量</strong>
                <span>点击变量名可插入到编辑器末尾</span>
              </div>
              <div className="prompt-template-variable-list">
                {selected.variables.map((variable) => {
                  const help = VARIABLE_HELP[variable] || {
                    title: "系统变量",
                    description: "系统在发送 AI 请求时自动填入对应内容。",
                    example: variable,
                    required: false,
                  };
                  const example = variable === "scenario"
                    ? selected.scenario_key
                    : variable === "language"
                      ? selected.language
                      : help.example;
                  return (
                    <div className="prompt-template-variable-row" key={variable}>
                      <button
                        aria-label={`插入变量 {{${variable}}}`}
                        onClick={() => setDraft((current) => `${current}${current.endsWith("\n") ? "" : "\n"}{{${variable}}}`)}
                        type="button"
                      >
                        <code>{`{{${variable}}}`}</code>
                      </button>
                      <div>
                        <strong>{help.title}</strong>
                        <p>{help.description}</p>
                        <small>示例：<code>{example}</code></small>
                      </div>
                      <span className={help.required ? "required" : "optional"}>{help.required ? "必填" : "可选"}</span>
                    </div>
                  );
                })}
              </div>
            </div>
            {selected.runtime_context_schema ? (
              <details className="prompt-template-persona-reference">
                <summary>
                  <span>人设字段参考</span>
                  <small>{selected.runtime_context_schema.persona_fields.length} 项字段，通过 <code>{"{{base_prompt}}"}</code> 自动注入</small>
                </summary>
                <div className="prompt-template-persona-reference-body">
                  <p>这些字段不是独立模板变量。编辑模板时保留 <code>{"{{base_prompt}}"}</code>，系统会按当前客服账号自动填入完整人设。</p>
                  <dl className="prompt-template-persona-groups">
                    {personaFieldGroups.map((group) => (
                      <div key={group.key}>
                        <dt>{group.label}</dt>
                        <dd>
                          {group.fields.map((field) => (
                            <span key={field.key} title={field.description || field.label}>
                              {field.label}<code>{field.key}</code>
                            </span>
                          ))}
                        </dd>
                      </div>
                    ))}
                  </dl>
                  <div className="prompt-template-persona-enums">
                    {selected.runtime_context_schema.persona_fields.filter((field) => field.options).map((field) => (
                      <div key={field.key}>
                        <strong>{field.label}</strong>
                        <span>{Object.entries(field.options || {}).map(([value, label]) => `${value} = ${label}`).join("；")}</span>
                      </div>
                    ))}
                  </div>
                  <ul>
                    {selected.runtime_context_schema.rules.map((rule) => <li key={rule}>{rule}</li>)}
                  </ul>
                </div>
              </details>
            ) : null}
            <Textarea aria-label="提示词模板内容" className="prompt-template-textarea" resize="vertical" value={draft} onChange={(_, data) => setDraft(data.value)} />
            <div className="prompt-template-contract"><strong>系统保护协议</strong><p>{selected.output_contract || "无附加协议"}</p></div>
            <div className="prompt-template-actions">
              <Button disabled={saving} onClick={() => void resetDraft()}>恢复默认草稿</Button>
              <Button disabled={saving} onClick={() => void previewDraft()}>预览最终提示词</Button>
              <Button disabled={saving} onClick={() => void saveDraft()}>保存草稿</Button>
              <Button appearance="primary" disabled={saving} onClick={() => void publish()}>发布新版本</Button>
            </div>
            {preview ? <div className="prompt-template-preview"><strong>最终提示词预览</strong><pre>{preview}</pre></div> : null}
            <div className="prompt-template-history"><h4>版本历史</h4>{versions.map((version) => <div key={version.id}><span>v{version.version}</span><time>{version.created_at}</time><Button appearance="subtle" disabled={version.version === selected.published_version || saving} onClick={() => void rollback(version.version)}>回滚</Button></div>)}</div>
          </> : <div className="group-engagement-empty">请选择一个提示词场景</div>}
        </div>
      </div>
    </section>
  );
}
