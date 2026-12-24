import React, { useCallback, useEffect, useState } from "react";
import {
  apiRequest,
  type SupportGrantItem,
  type WorkspaceInviteItem,
  type WorkspaceMemberItem,
} from "./api";
import type { ConfirmDialogOptions } from "./GroupsManagerView";

interface WorkspaceTeamPanelProps {
  isMobile: boolean;
  myUserId: string;
  myRole: string;
  canManageMembers: boolean;
  isOwner: boolean;
  isSupportSession: boolean;
  notify: (msg: string, tone?: "ok" | "warn" | "danger") => void;
  askConfirm: (opts: ConfirmDialogOptions) => void;
  onRefreshMe: () => Promise<void> | void;
}

const ROLE_OPTIONS = [
  { value: "owner", label: "空间拥有者", desc: "全部权限（含席位、安全与清空空间）" },
  { value: "admin", label: "团队管理员", desc: "可管成员/代理/AI/任务，不可清空空间" },
  { value: "operator", label: "运营执行员", desc: "可建任务/管群/操号/客服，敏感操作可微调" },
  { value: "agent", label: "客服专员", desc: "专注实时私聊与客户库跟进" },
  { value: "viewer", label: "只读观察员", desc: "仅查看数据与日志，不可修改" },
];

const ROLE_LABEL_MAP: Record<string, string> = Object.fromEntries(ROLE_OPTIONS.map((r) => [r.value, r.label]));

export const WorkspaceTeamPanel: React.FC<WorkspaceTeamPanelProps> = ({
  isMobile,
  myUserId,
  myRole,
  canManageMembers,
  isOwner,
  isSupportSession,
  notify,
  askConfirm,
  onRefreshMe,
}) => {
  const [members, setMembers] = useState<WorkspaceMemberItem[]>([]);
  const [invites, setInvites] = useState<WorkspaceInviteItem[]>([]);
  const [maxMembers, setMaxMembers] = useState(1);
  const [grants, setGrants] = useState<SupportGrantItem[]>([]);
  const [loading, setLoading] = useState(false);

  // Add member modal
  const [addOpen, setAddOpen] = useState(false);
  const [addEmail, setAddEmail] = useState("");
  const [addDisplayName, setAddDisplayName] = useState("");
  const [addPassword, setAddPassword] = useState("");
  const [addRole, setAddRole] = useState("operator");
  const [addSaving, setAddSaving] = useState(false);

  // Edit member modal
  const [editMem, setEditMem] = useState<WorkspaceMemberItem | null>(null);
  const [editRole, setEditRole] = useState("operator");
  const [editPermDelAcc, setEditPermDelAcc] = useState(false);
  const [editPermProxies, setEditPermProxies] = useState(false);
  const [editPermAi, setEditPermAi] = useState(false);
  const [editSaving, setEditSaving] = useState(false);

  // Team invite modal
  const [invOpen, setInvOpen] = useState(false);
  const [invRole, setInvRole] = useState("agent");
  const [invMaxUses, setInvMaxUses] = useState(1);
  const [invHours, setInvHours] = useState(72);
  const [invNote, setInvNote] = useState("");
  const [invSaving, setInvSaving] = useState(false);

  // Support grant modal
  const [grantOpen, setGrantOpen] = useState(false);
  const [grantHours, setGrantHours] = useState(4);
  const [grantMode, setGrantMode] = useState<"readonly" | "assist">("readonly");
  const [grantReason, setGrantReason] = useState("");
  const [grantSaving, setGrantSaving] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [mRes, gRes] = await Promise.all([
        apiRequest<{ max_members: number; members: WorkspaceMemberItem[]; invites: WorkspaceInviteItem[] }>(
          "/api/saas/workspace/members",
        ),
        apiRequest<{ items: SupportGrantItem[] }>("/api/saas/workspace/support-grants"),
      ]);
      setMaxMembers(mRes.max_members || 1);
      setMembers(mRes.members || []);
      setInvites(mRes.invites || []);
      setGrants(gRes.items || []);
    } catch {
      // ignore
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const activeGrant = grants.find((g) => g.active) || null;
  const seatPct = Math.min(100, Math.round((members.length / Math.max(1, maxMembers)) * 100));

  const copyText = (txt: string, label = "已复制") => {
    void navigator.clipboard?.writeText(txt).then(() => notify(`${label}：${txt}`, "ok")).catch(() => notify(txt, "ok"));
  };

  const handleAddMember = async () => {
    if (!addEmail.trim()) {
      notify("请输入成员邮箱", "warn");
      return;
    }
    setAddSaving(true);
    try {
      const res = await apiRequest<{ created_new_user: boolean }>("/api/saas/workspace/members", {
        method: "POST",
        body: JSON.stringify({
          email: addEmail.trim(),
          display_name: addDisplayName.trim(),
          password: addPassword.trim(),
          role: addRole,
        }),
      });
      setAddOpen(false);
      setAddEmail("");
      setAddDisplayName("");
      setAddPassword("");
      notify(res.created_new_user ? "已开通子账号并加入工作空间" : "已将该用户加入当前工作空间", "ok");
      await loadData();
      await onRefreshMe();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setAddSaving(false);
    }
  };

  const openEditMember = (m: WorkspaceMemberItem) => {
    setEditMem(m);
    setEditRole(m.role);
    setEditPermDelAcc(Boolean(m.permissions_override?.["accounts.delete"]));
    setEditPermProxies(Boolean(m.permissions_override?.["proxies.write"]));
    setEditPermAi(Boolean(m.permissions_override?.["ai.config"]));
  };

  const handleSaveMember = async () => {
    if (!editMem) return;
    setEditSaving(true);
    try {
      await apiRequest(`/api/saas/workspace/members/${editMem.user_id}`, {
        method: "PATCH",
        body: JSON.stringify({
          role: editRole,
          permissions_override:
            editRole === "operator"
              ? {
                  "accounts.delete": editPermDelAcc,
                  "proxies.write": editPermProxies,
                  "ai.config": editPermAi,
                }
              : {},
        }),
      });
      setEditMem(null);
      notify("成员角色与权限已更新", "ok");
      await loadData();
      await onRefreshMe();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setEditSaving(false);
    }
  };

  const handleRemoveMember = (m: WorkspaceMemberItem) => {
    askConfirm({
      title: "确认移除团队成员",
      message: `确定将「${m.display_name}」（${m.email}）移出当前工作空间吗？`,
      detail: "移出后该成员将立即失去本空间访问权限。",
      confirmLabel: "确认移除",
      onConfirm: async () => {
        await apiRequest(`/api/saas/workspace/members/${m.user_id}`, { method: "DELETE" });
        notify("已移出该成员", "ok");
        await loadData();
        await onRefreshMe();
      },
    });
  };

  const handleCreateInvite = async () => {
    setInvSaving(true);
    try {
      const res = await apiRequest<{ code: string }>("/api/saas/workspace/invites", {
        method: "POST",
        body: JSON.stringify({
          role: invRole,
          max_uses: invMaxUses,
          expire_hours: invHours,
          note: invNote.trim(),
        }),
      });
      setInvOpen(false);
      setInvNote("");
      copyText(res.code, "已生成团队邀请码并复制");
      await loadData();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setInvSaving(false);
    }
  };

  const handleRevokeInvite = (inv: WorkspaceInviteItem) => {
    askConfirm({
      title: "确认作废团队邀请码",
      message: `确定作废邀请码 ${inv.code} 吗？`,
      confirmLabel: "作废邀请码",
      onConfirm: async () => {
        await apiRequest(`/api/saas/workspace/invites/${inv.id}`, { method: "DELETE" });
        notify("已作废邀请码", "ok");
        await loadData();
      },
    });
  };

  const handleCreateSupportGrant = async () => {
    setGrantSaving(true);
    try {
      await apiRequest("/api/saas/workspace/support-grants", {
        method: "POST",
        body: JSON.stringify({
          duration_hours: grantHours,
          mode: grantMode,
          reason: grantReason.trim(),
        }),
      });
      setGrantOpen(false);
      setGrantReason("");
      notify("已开启官方技术支持临时授权（随时可一键撤销）", "ok");
      await loadData();
      await onRefreshMe();
    } catch (e) {
      notify((e as Error).message, "danger");
    } finally {
      setGrantSaving(false);
    }
  };

  const handleRevokeGrant = (grant: SupportGrantItem) => {
    askConfirm({
      title: "确认立即撤销技术支持授权",
      message: "撤销后，任何正在进行的官方排障会话将立即断开失效。",
      confirmLabel: "立即撤销",
      onConfirm: async () => {
        await apiRequest(`/api/saas/workspace/support-grants/${grant.id}/revoke`, { method: "POST" });
        notify("已撤销技术支持授权", "ok");
        await loadData();
        await onRefreshMe();
      },
    });
  };

  return (
    <div style={{ display: "grid", gap: 12 }}>
      {/* Card 1: Team Members & RBAC + Seat Limit */}
      <div className="card" style={{ display: "grid", gap: 11 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <div>
            <strong>团队成员与角色权限（5 档 RBAC）</strong>
            <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>
              席位占用 {members.length} / {maxMembers} 人（受套餐上限控制，超管可单独提额）
            </div>
          </div>
          {canManageMembers && !isSupportSession && (
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button className="btn btn-sm" onClick={() => setInvOpen(true)}>
                生成邀请码
              </button>
              <button className="btn btn-sm btn-primary" onClick={() => setAddOpen(true)}>
                + 添加成员
              </button>
            </div>
          )}
        </div>

        <div className="progress-track">
          <div className={`progress-fill ${seatPct >= 100 ? "warn" : ""}`} style={{ width: `${seatPct}%` }} />
        </div>

        <div style={{ display: "grid", gap: 7 }}>
          {loading && members.length === 0 && (
            <div style={{ fontSize: 12, color: "var(--ink-3)" }}>加载成员列表中...</div>
          )}
          {members.map((m) => {
            const isSelf = m.user_id === myUserId;
            const canEditThis =
              canManageMembers && !isSupportSession && (myRole === "owner" || m.role !== "owner");
            const ov = m.permissions_override || {};
            const ovTags = [
              ov["accounts.delete"] ? "可删号" : "",
              ov["proxies.write"] ? "可管代理" : "",
              ov["ai.config"] ? "可改AI" : "",
            ].filter(Boolean);
            return (
              <div
                key={m.user_id}
                style={{
                  padding: "9px 11px",
                  borderRadius: 9,
                  background: "var(--surface-2)",
                  border: "1px solid var(--border)",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 8,
                  flexWrap: "wrap",
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <strong style={{ fontSize: 13 }}>{m.display_name}</strong>
                    <span className={`pill ${m.role === "owner" ? "brand" : m.role === "admin" ? "ok" : ""}`} style={{ height: 19, fontSize: 10.5 }}>
                      {ROLE_LABEL_MAP[m.role] || m.role}
                    </span>
                    {isSelf && <span className="pill" style={{ height: 18, fontSize: 10 }}>当前账号</span>}
                    {!m.is_active && <span className="pill danger" style={{ height: 18, fontSize: 10 }}>已停用</span>}
                    {ovTags.map((t) => (
                      <span key={t} className="pill ai" style={{ height: 18, fontSize: 10 }}>{t}</span>
                    ))}
                  </div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>{m.email}</div>
                </div>
                {canEditThis && (
                  <div style={{ display: "flex", gap: 5 }}>
                    <button className="btn btn-sm" onClick={() => openEditMember(m)}>
                      调权限
                    </button>
                    {!isSelf && (
                      <button className="btn btn-sm btn-danger" onClick={() => handleRemoveMember(m)}>
                        移除
                      </button>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {/* Active Team Invite Codes */}
        {invites.length > 0 && (
          <div style={{ paddingTop: 8, borderTop: "1px solid var(--border)", display: "grid", gap: 6 }}>
            <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-2)" }}>团队邀请码（同事注册时填入即可直入本空间）</div>
            {invites.slice(0, 8).map((inv) => {
              const dead = inv.revoked || inv.expired || inv.used_count >= inv.max_uses;
              return (
                <div
                  key={inv.id}
                  style={{
                    padding: "7px 10px",
                    borderRadius: 8,
                    background: "var(--surface-2)",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                    flexWrap: "wrap",
                    opacity: dead ? 0.55 : 1,
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 7, flexWrap: "wrap" }}>
                    <code className="mono" style={{ fontWeight: 700, color: "var(--brand)" }}>{inv.code}</code>
                    <span className="pill" style={{ height: 19 }}>{inv.role_label || inv.role}</span>
                    <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                      已用 {inv.used_count}/{inv.max_uses}
                    </span>
                    {inv.note && <span style={{ color: "var(--ink-3)" }}>{inv.note}</span>}
                    {inv.revoked && <span className="pill danger" style={{ height: 18 }}>已作废</span>}
                    {!inv.revoked && inv.expired && <span className="pill warn" style={{ height: 18 }}>已过期</span>}
                  </div>
                  {!dead && (
                    <div style={{ display: "flex", gap: 5 }}>
                      <button className="btn btn-sm" onClick={() => copyText(inv.code, "已复制邀请码")}>复制</button>
                      {canManageMembers && !isSupportSession && (
                        <button className="btn btn-sm btn-danger" onClick={() => handleRevokeInvite(inv)}>作废</button>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Card 2: Customer-Consented Official Technical Support Access */}
      <div className="card" style={{ display: "grid", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8, flexWrap: "wrap" }}>
          <div>
            <strong>官方技术支持临时授权（隐私保护）</strong>
            <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>
              平台管理员无法擅自进入您的工作空间。仅当您主动开启限时授权后，技术支持方可按授权范围协助排查，且双方操作全程留痕、您随时可一键撤销。
            </div>
          </div>
          {isOwner && !isSupportSession && !activeGrant && (
            <button className="btn btn-sm btn-primary" onClick={() => setGrantOpen(true)}>
              开启临时排障授权
            </button>
          )}
        </div>

        {activeGrant ? (
          <div
            style={{
              padding: "10px 12px",
              borderRadius: 9,
              background: "var(--warn-tint)",
              border: "1px solid var(--warn)",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 10,
              flexWrap: "wrap",
            }}
          >
            <div style={{ fontSize: 12.5, display: "grid", gap: 3 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span className="pill warn">授权生效中</span>
                <strong>{activeGrant.mode === "readonly" ? "仅只读排障" : "允许协助修改配置"}</strong>
                <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-2)" }}>
                  到期：{activeGrant.expires_at.slice(0, 16).replace("T", " ")} UTC
                </span>
              </div>
              {activeGrant.reason && <div style={{ fontSize: 12, color: "var(--ink-2)" }}>说明：{activeGrant.reason}</div>}
              {activeGrant.last_entered_by_email && (
                <div style={{ fontSize: 11.5, color: "var(--ink-2)" }}>
                  最近进入：{activeGrant.last_entered_by_email}（{activeGrant.last_entered_at?.slice(0, 16).replace("T", " ")}）
                </div>
              )}
            </div>
            {isOwner && !isSupportSession && (
              <button className="btn btn-sm btn-danger" onClick={() => handleRevokeGrant(activeGrant)}>
                立即撤销授权
              </button>
            )}
          </div>
        ) : (
          <div style={{ fontSize: 12, color: "var(--ok)", padding: "8px 10px", borderRadius: 8, background: "var(--ok-tint)" }}>
            ● 当前处于完全私密状态：未开启任何外部技术支持访问权限
          </div>
        )}

        {grants.length > 0 && (
          <div style={{ fontSize: 11.5, color: "var(--ink-3)", display: "grid", gap: 4 }}>
            <span>最近授权记录（最多 5 条）：</span>
            {grants.slice(0, 5).map((g) => (
              <div key={g.id} style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                <span>
                  {g.created_at.slice(0, 16).replace("T", " ")} · {g.mode === "readonly" ? "只读" : "协助"} ·{" "}
                  {g.active ? "生效中" : g.revoked_at ? "已撤销" : "已过期"}
                </span>
                <span className="mono">{g.last_entered_by_email ? `访问人：${g.last_entered_by_email}` : "无人访问"}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* MODAL: Add Member */}
      {addOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>添加团队成员（当前 {members.length}/{maxMembers}）</strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setAddOpen(false)}>✕</button>
            </div>
            <div className="modal-body">
              <div>
                <label className="field-label">成员邮箱</label>
                <input className="input" type="email" value={addEmail} onChange={(e) => setAddEmail(e.target.value)} placeholder="colleague@company.com" />
              </div>
              <div>
                <label className="field-label">分配角色</label>
                <select className="select" value={addRole} onChange={(e) => setAddRole(e.target.value)}>
                  {ROLE_OPTIONS.filter((r) => myRole === "owner" || r.value !== "owner").map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label} — {r.desc}
                    </option>
                  ))}
                </select>
              </div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr" }}>
                <div>
                  <label className="field-label">显示昵称（新号选填）</label>
                  <input className="input" value={addDisplayName} onChange={(e) => setAddDisplayName(e.target.value)} placeholder="例如 客服小王" />
                </div>
                <div>
                  <label className="field-label">初始密码（未注册邮箱必填≥8位）</label>
                  <input className="input" type="password" value={addPassword} onChange={(e) => setAddPassword(e.target.value)} placeholder="已注册用户可留空" />
                </div>
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setAddOpen(false)}>取消</button>
              <button className="btn btn-primary" disabled={addSaving} onClick={() => void handleAddMember()}>
                {addSaving ? "添加中..." : "确认添加"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Edit Member Role & Fine-grained Operator Permissions */}
      {editMem && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <div>
                <strong>调整成员角色与权限</strong>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{editMem.email}</div>
              </div>
              <button className="btn btn-sm btn-ghost" onClick={() => setEditMem(null)}>✕</button>
            </div>
            <div className="modal-body">
              <div>
                <label className="field-label">角色级别</label>
                <select className="select" value={editRole} onChange={(e) => setEditRole(e.target.value)}>
                  {ROLE_OPTIONS.filter((r) => myRole === "owner" || r.value !== "owner").map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label} — {r.desc}
                    </option>
                  ))}
                </select>
              </div>
              {editRole === "operator" && (
                <div style={{ padding: 10, borderRadius: 8, background: "var(--surface-2)", display: "grid", gap: 8 }}>
                  <strong style={{ fontSize: 12 }}>运营执行员敏感权限微调（默认均关闭）</strong>
                  <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12.5, cursor: "pointer" }}>
                    <input type="checkbox" checked={editPermDelAcc} onChange={(e) => setEditPermDelAcc(e.target.checked)} />
                    <span>允许删除 Telegram 账号</span>
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12.5, cursor: "pointer" }}>
                    <input type="checkbox" checked={editPermProxies} onChange={(e) => setEditPermProxies(e.target.checked)} />
                    <span>允许增删与启停代理/机场订阅</span>
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12.5, cursor: "pointer" }}>
                    <input type="checkbox" checked={editPermAi} onChange={(e) => setEditPermAi(e.target.checked)} />
                    <span>允许修改 AI 大模型密钥与全员固定回复</span>
                  </label>
                </div>
              )}
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setEditMem(null)}>取消</button>
              <button className="btn btn-primary" disabled={editSaving} onClick={() => void handleSaveMember()}>
                {editSaving ? "保存中..." : "保存权限"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Create Team Invite Code */}
      {invOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 460 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>生成团队成员邀请码</strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setInvOpen(false)}>✕</button>
            </div>
            <div className="modal-body">
              <div>
                <label className="field-label">受邀成员默认角色</label>
                <select className="select" value={invRole} onChange={(e) => setInvRole(e.target.value)}>
                  {ROLE_OPTIONS.filter((r) => r.value !== "owner").map((r) => (
                    <option key={r.value} value={r.value}>{r.label}</option>
                  ))}
                </select>
              </div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div>
                  <label className="field-label">最多使用次数</label>
                  <input className="input mono" type="number" min={1} max={50} value={invMaxUses} onChange={(e) => setInvMaxUses(Number(e.target.value) || 1)} />
                </div>
                <div>
                  <label className="field-label">有效期（小时）</label>
                  <input className="input mono" type="number" min={1} max={720} value={invHours} onChange={(e) => setInvHours(Number(e.target.value) || 72)} />
                </div>
              </div>
              <div>
                <label className="field-label">备注（可选）</label>
                <input className="input" value={invNote} onChange={(e) => setInvNote(e.target.value)} placeholder="例如：新入职夜班客服" />
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setInvOpen(false)}>取消</button>
              <button className="btn btn-primary" disabled={invSaving} onClick={() => void handleCreateInvite()}>
                {invSaving ? "生成中..." : "生成并复制"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Enable Customer-Consented Support Grant */}
      {grantOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>开启官方技术支持临时授权</strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setGrantOpen(false)}>✕</button>
            </div>
            <div className="modal-body">
              <div style={{ fontSize: 12.5, color: "var(--ink-2)", lineHeight: 1.55 }}>
                开启后，官方技术支持在有效期内可进入您的空间协助定位问题；进入与退出均会记录在您的运行日志中，且您随时可一键撤销。
              </div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr" }}>
                <div>
                  <label className="field-label">授权有效期</label>
                  <select className="select" value={grantHours} onChange={(e) => setGrantHours(Number(e.target.value))}>
                    <option value={1}>1 小时</option>
                    <option value={4}>4 小时（推荐）</option>
                    <option value={12}>12 小时</option>
                    <option value={24}>24 小时</option>
                  </select>
                </div>
                <div>
                  <label className="field-label">授权范围</label>
                  <select className="select" value={grantMode} onChange={(e) => setGrantMode(e.target.value as "readonly" | "assist")}>
                    <option value="readonly">仅只读排障（推荐）</option>
                    <option value="assist">允许协助修改配置</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="field-label">问题描述（可选，便于技术人员快速定位）</label>
                <textarea className="textarea" rows={2} value={grantReason} onChange={(e) => setGrantReason(e.target.value)} placeholder="例如：某机场订阅节点握手超时，请协助核查..." />
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setGrantOpen(false)}>取消</button>
              <button className="btn btn-primary" disabled={grantSaving} onClick={() => void handleCreateSupportGrant()}>
                {grantSaving ? "开启中..." : "确认开启临时授权"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
