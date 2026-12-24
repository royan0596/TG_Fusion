import React, { useCallback, useEffect, useState } from "react";
import { apiRequest, type AdminPlanItem, type AdminTenantItem } from "./api";

type ToastKind = "ok" | "warn" | "danger";

const CARD_TYPE_LABELS: Record<string, string> = {
  register: "开户注册码",
  renew: "续费卡密",
  upgrade: "升级卡密",
  addon: "扩容叠加包",
};

const AGENT_MODE_LABELS: Record<string, string> = {
  both: "双模式（分佣+拿货）",
  commission: "仅推广分佣",
  wholesale: "仅预存拿货",
};

// =============================================================================
// 1. REAL-TIME SERVER HEALTH, TOP-10 TENANTS & EXPIRING-SOON MONITOR
// =============================================================================
export const AdminHealthMonitorBlock: React.FC<{
  isMobile: boolean;
  notify: (msg: string, tone?: ToastKind) => void;
  onEmergencyStop: (tenantId: string, tenantName: string) => void;
}> = ({ isMobile, notify, onEmergencyStop }) => {
  const [data, setData] = useState<any>(null);
  const [sweeping, setSweeping] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await apiRequest<any>("/api/saas/admin/system-health");
      setData(res);
    } catch {
      // ignore transient error
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSweep = async () => {
    setSweeping(true);
    try {
      const res = await apiRequest<{ paused_tasks: number; disconnected_accounts: number }>("/api/saas/admin/expiry-sweep", { method: "POST" });
      notify(`到期巡检完成：暂停 ${res.paused_tasks} 个过期任务，释放 ${res.disconnected_accounts} 个超期在线会话`, "ok");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "巡检失败", "danger");
    } finally {
      setSweeping(false);
    }
  };

  if (!data) return null;
  const h = data.host || {};
  const rt = data.runtime || {};
  const topTenants: any[] = data.top_tenants || [];
  const expSoon: any[] = data.expiring_soon || [];

  const bar = (pct: number) => (
    <div style={{ height: 6, width: "100%", borderRadius: 99, background: "var(--surface-2)", overflow: "hidden", marginTop: 4 }}>
      <div
        style={{
          height: "100%",
          width: `${Math.min(100, Math.max(2, pct))}%`,
          background: pct >= 85 ? "var(--danger)" : pct >= 65 ? "var(--warn)" : "var(--brand)",
          transition: "width 0.3s",
        }}
      />
    </div>
  );

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
          <strong style={{ fontSize: 14 }}>服务器实时资源与全局运行监控</strong>
          <div style={{ display: "flex", gap: 6 }}>
            <button className="btn btn-sm" onClick={() => void load()}>刷新监控</button>
            <button className="btn btn-sm" disabled={sweeping} onClick={() => void handleSweep()}>
              {sweeping ? "巡检中..." : "立即执行到期巡检"}
            </button>
          </div>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(4, minmax(0, 1fr))", gap: 10 }}>
          <div style={{ padding: 10, borderRadius: 8, background: "var(--surface-2)" }}>
            <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>CPU 负载（{h.cpu_cores || 1} 核）</div>
            <div className="mono" style={{ fontSize: 18, fontWeight: 700 }}>{Number(h.cpu_percent || 0).toFixed(1)}%</div>
            {bar(Number(h.cpu_percent || 0))}
          </div>
          <div style={{ padding: 10, borderRadius: 8, background: "var(--surface-2)" }}>
            <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>主机内存（进程 {h.process_rss_mb || 0}MB）</div>
            <div className="mono" style={{ fontSize: 18, fontWeight: 700 }}>{Number(h.ram_percent || 0).toFixed(1)}%</div>
            <div style={{ fontSize: 11, color: "var(--ink-3)" }}>{h.ram_used_mb || 0} / {h.ram_total_mb || 0} MB</div>
            {bar(Number(h.ram_percent || 0))}
          </div>
          <div style={{ padding: 10, borderRadius: 8, background: "var(--surface-2)" }}>
            <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>磁盘占用</div>
            <div className="mono" style={{ fontSize: 18, fontWeight: 700 }}>{Number(h.disk_percent || 0).toFixed(1)}%</div>
            <div style={{ fontSize: 11, color: "var(--ink-3)" }}>{h.disk_used_gb || 0} / {h.disk_total_gb || 0} GB</div>
            {bar(Number(h.disk_percent || 0))}
          </div>
          <div style={{ padding: 10, borderRadius: 8, background: "var(--surface-2)" }}>
            <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>全局实时并发</div>
            <div className="mono" style={{ fontSize: 18, fontWeight: 700, color: "var(--ok)" }}>{rt.live_tg_accounts || 0} 号在线</div>
            <div style={{ fontSize: 11, color: "var(--ink-3)" }}>运行任务 {rt.running_tasks || 0} · 活跃代理路由 {rt.active_proxy_routes || 0}</div>
          </div>
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr", gap: 12 }}>
        <div className="card" style={{ padding: 14, display: "grid", gap: 8, alignContent: "start" }}>
          <strong style={{ fontSize: 13.5 }}>耗资源空间 Top 10（防单户拖垮整机）</strong>
          {topTenants.length === 0 ? (
            <div style={{ color: "var(--ink-3)", fontSize: 12 }}>暂无空间</div>
          ) : (
            <div style={{ display: "grid", gap: 6 }}>
              {topTenants.map((t) => (
                <div key={t.tenant_id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "7px 9px", borderRadius: 8, background: "var(--surface-2)", fontSize: 12 }}>
                  <div style={{ minWidth: 0 }}>
                    <strong>{t.tenant_name}</strong>{" "}
                    <span className="pill" style={{ height: 18, fontSize: 10 }}>{t.plan_name}</span>
                    {t.agent_code && <span className="pill brand mono" style={{ height: 18, fontSize: 10, marginLeft: 4 }}>{t.agent_code}</span>}
                    <div className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>
                      在线 {t.live_accounts}/{t.total_accounts} 号 · 运行任务 {t.running_tasks}
                    </div>
                  </div>
                  {t.running_tasks > 0 && (
                    <button className="btn btn-sm btn-danger" onClick={() => onEmergencyStop(t.tenant_id, t.tenant_name)}>熔断</button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card" style={{ padding: 14, display: "grid", gap: 8, alignContent: "start" }}>
          <strong style={{ fontSize: 13.5 }}>7 天内即将到期 / 已到期空间（催续费清单）</strong>
          {expSoon.length === 0 ? (
            <div style={{ color: "var(--ink-3)", fontSize: 12 }}>近期暂无到期空间</div>
          ) : (
            <div style={{ display: "grid", gap: 6 }}>
              {expSoon.map((t) => (
                <div key={t.tenant_id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "7px 9px", borderRadius: 8, background: "var(--surface-2)", fontSize: 12 }}>
                  <div>
                    <strong>{t.tenant_name}</strong> <span className="pill" style={{ height: 18, fontSize: 10 }}>{t.plan_name}</span>
                    {t.agent_code && <span className="pill brand mono" style={{ height: 18, fontSize: 10, marginLeft: 4 }}>代理:{t.agent_code}</span>}
                    <div style={{ fontSize: 11, color: "var(--ink-3)" }}>到期日：{t.current_period_end ? new Date(t.current_period_end).toLocaleDateString() : "-"}</div>
                  </div>
                  <span className={`pill ${t.expired ? "danger" : "warn"}`}>
                    {t.expired ? `已过期 ${Math.abs(t.days_left)} 天` : `剩 ${t.days_left} 天`}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

// =============================================================================
// 2. CARDS & FINANCE ORDERS TAB
// =============================================================================
export const AdminCommerceTab: React.FC<{
  isMobile: boolean;
  plans: AdminPlanItem[];
  tenants: AdminTenantItem[];
  notify: (msg: string, tone?: ToastKind) => void;
}> = ({ isMobile, plans, tenants, notify }) => {
  const [subTab, setSubTab] = useState<"cards" | "orders">("cards");
  const [cards, setCards] = useState<any[]>([]);
  const [orders, setOrders] = useState<any[]>([]);
  const [summary, setSummary] = useState<any>({});
  const [agents, setAgents] = useState<any[]>([]);

  // Card generator form
  const [cardType, setCardType] = useState<"register" | "renew" | "upgrade" | "addon">("renew");
  const [planCode, setPlanCode] = useState("pro");
  const [grantDays, setGrantDays] = useState(30);
  const [addonAccounts, setAddonAccounts] = useState(50);
  const [addonTasks, setAddonTasks] = useState(0);
  const [addonMembers, setAddonMembers] = useState(0);
  const [faceUsdt, setFaceUsdt] = useState("");
  const [agentId, setAgentId] = useState("");
  const [count, setCount] = useState(5);
  const [note, setNote] = useState("");
  const [newCodes, setNewCodes] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  // Manual order form
  const [ordTenantId, setOrdTenantId] = useState("");
  const [ordType, setOrdType] = useState<"renew" | "upgrade" | "addon" | "register">("renew");
  const [ordPlan, setOrdPlan] = useState("pro");
  const [ordDays, setOrdDays] = useState(30);
  const [ordUsdt, setOrdUsdt] = useState("59");
  const [ordTx, setOrdTx] = useState("");
  const [ordFirst, setOrdFirst] = useState(false);
  const [ordNote, setOrdNote] = useState("");
  const [ordAddonAcc, setOrdAddonAcc] = useState(50);
  const [ordAddonTask, setOrdAddonTask] = useState(0);
  const [ordAddonMem, setOrdAddonMem] = useState(0);

  const load = useCallback(async () => {
    try {
      const [cRes, oRes, aRes] = await Promise.all([
        apiRequest<{ items: any[] }>("/api/saas/admin/cards"),
        apiRequest<{ items: any[]; summary: any }>("/api/saas/admin/orders"),
        apiRequest<{ items: any[] }>("/api/saas/admin/agents"),
      ]);
      setCards(cRes.items || []);
      setOrders(oRes.items || []);
      setSummary(oRes.summary || {});
      setAgents(aRes.items || []);
    } catch (err) {
      notify(err instanceof Error ? err.message : "加载卡密与财务数据失败", "danger");
    }
  }, [notify]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleGenCards = async () => {
    setBusy(true);
    try {
      const res = await apiRequest<{ items: any[] }>("/api/saas/admin/cards/generate", {
        method: "POST",
        body: JSON.stringify({
          card_type: cardType,
          plan_code: planCode,
          grant_days: grantDays,
          addon_accounts: cardType === "addon" ? addonAccounts : 0,
          addon_tasks: cardType === "addon" ? addonTasks : 0,
          addon_members: cardType === "addon" ? addonMembers : 0,
          face_value_usdt: faceUsdt.trim() ? Number(faceUsdt) : null,
          agent_id: agentId || null,
          count,
          note: note.trim(),
        }),
      });
      const codes = (res.items || []).map((x) => x.code);
      setNewCodes(codes);
      notify(`已批量生成 ${codes.length} 张卡密`, "ok");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "生成失败", "danger");
    } finally {
      setBusy(false);
    }
  };

  const handleRevoke = async (id: string) => {
    try {
      await apiRequest(`/api/saas/admin/cards/${id}/revoke`, { method: "POST" });
      notify("卡密已作废", "ok");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "作废失败", "danger");
    }
  };

  const handleManualOrder = async () => {
    if (!ordTenantId) {
      notify("请选择目标工作空间", "warn");
      return;
    }
    setBusy(true);
    try {
      const res = await apiRequest<{ order_no: string; commission_usdt: number }>("/api/saas/admin/orders/manual", {
        method: "POST",
        body: JSON.stringify({
          tenant_id: ordTenantId,
          order_type: ordType,
          plan_code: ordPlan,
          grant_days: ordDays,
          addon_accounts: ordType === "addon" ? ordAddonAcc : 0,
          addon_tasks: ordType === "addon" ? ordAddonTask : 0,
          addon_members: ordType === "addon" ? ordAddonMem : 0,
          amount_usdt: Number(ordUsdt) || 0,
          currency: "USDT",
          pay_method: "usdt_trc20",
          tx_hash: ordTx.trim(),
          is_first_order: ordFirst,
          note: ordNote.trim(),
        }),
      });
      notify(
        `入账成功（${res.order_no}）` + (res.commission_usdt > 0 ? `，已自动结算代理返佣 ${res.commission_usdt.toFixed(2)} USDT` : ""),
        "ok",
      );
      setOrdTx("");
      setOrdNote("");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "录单失败", "danger");
    } finally {
      setBusy(false);
    }
  };

  const copyAll = async (txt: string) => {
    try {
      await navigator.clipboard.writeText(txt);
      notify("已复制到剪贴板", "ok");
    } catch {
      notify("复制失败", "warn");
    }
  };

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <div className="kpi-grid">
        <div className="kpi-card"><span className="kpi-label">今日流水</span><div className="kpi-val mono">{Number(summary.today_usdt || 0).toFixed(2)} U</div></div>
        <div className="kpi-card"><span className="kpi-label">本月营收</span><div className="kpi-val mono" style={{ color: "var(--brand)" }}>{Number(summary.month_usdt || 0).toFixed(2)} U</div></div>
        <div className="kpi-card"><span className="kpi-label">累计净收入（扣佣）</span><div className="kpi-val mono" style={{ color: "var(--ok)" }}>{Number(summary.net_revenue_usdt || 0).toFixed(2)} U</div><div className="kpi-sub">累计佣金 {Number(summary.total_commission_usdt || 0).toFixed(2)} U</div></div>
        <div className="kpi-card"><span className="kpi-label">待审代理提现</span><div className="kpi-val mono" style={{ color: Number(summary.pending_withdrawals_usdt || 0) > 0 ? "var(--warn)" : undefined }}>{Number(summary.pending_withdrawals_usdt || 0).toFixed(2)} U</div></div>
      </div>

      <div style={{ display: "flex", gap: 6 }}>
        <button className={`btn btn-sm ${subTab === "cards" ? "btn-primary" : ""}`} onClick={() => setSubTab("cards")}>卡密管理 ({cards.length})</button>
        <button className={`btn btn-sm ${subTab === "orders" ? "btn-primary" : ""}`} onClick={() => setSubTab("orders")}>财务订单与手工入账 ({orders.length})</button>
      </div>

      {subTab === "cards" && (
        <>
          <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
            <strong style={{ fontSize: 14 }}>批量生成卡密（开户 / 续费 / 升级 / 扩容包）</strong>
            <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(5, minmax(0, 1fr))", gap: 8 }}>
              <div>
                <label className="field-label">卡密类型</label>
                <select className="select" value={cardType} onChange={(e) => setCardType(e.target.value as any)}>
                  <option value="register">开户注册码</option>
                  <option value="renew">续费卡密</option>
                  <option value="upgrade">升级卡密</option>
                  <option value="addon">扩容叠加包</option>
                </select>
              </div>
              {cardType !== "addon" ? (
                <div>
                  <label className="field-label">关联套餐</label>
                  <select className="select" value={planCode} onChange={(e) => setPlanCode(e.target.value)}>
                    {plans.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
                  </select>
                </div>
              ) : (
                <div>
                  <label className="field-label">+托管号</label>
                  <input className="input mono" type="number" min={0} value={addonAccounts} onChange={(e) => setAddonAccounts(Number(e.target.value) || 0)} />
                </div>
              )}
              <div>
                <label className="field-label">有效天数</label>
                <input className="input mono" type="number" min={1} value={grantDays} onChange={(e) => setGrantDays(Number(e.target.value) || 30)} />
              </div>
              <div>
                <label className="field-label">面值 (USDT，留空自动算)</label>
                <input className="input mono" type="number" step="0.01" value={faceUsdt} onChange={(e) => setFaceUsdt(e.target.value)} placeholder="自动" />
              </div>
              <div>
                <label className="field-label">数量</label>
                <input className="input mono" type="number" min={1} max={100} value={count} onChange={(e) => setCount(Math.max(1, Math.min(100, Number(e.target.value) || 1)))} />
              </div>
            </div>
            {cardType === "addon" && (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                <div><label className="field-label">+并行任务</label><input className="input mono" type="number" min={0} value={addonTasks} onChange={(e) => setAddonTasks(Number(e.target.value) || 0)} /></div>
                <div><label className="field-label">+团队席位</label><input className="input mono" type="number" min={0} value={addonMembers} onChange={(e) => setAddonMembers(Number(e.target.value) || 0)} /></div>
              </div>
            )}
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <select className="select" style={{ width: 200 }} value={agentId} onChange={(e) => setAgentId(e.target.value)}>
                <option value="">归属代理：平台直营</option>
                {agents.map((a) => <option key={a.id} value={a.id}>归属代理：{a.name} ({a.code})</option>)}
              </select>
              <input className="input" style={{ flex: 1, minWidth: 160 }} value={note} onChange={(e) => setNote(e.target.value)} placeholder="备注（如：活动月卡 / 某客户续费）" />
              <button className="btn btn-primary" disabled={busy} onClick={() => void handleGenCards()}>
                {busy ? "生成中..." : "立即生成"}
              </button>
            </div>
            {newCodes.length > 0 && (
              <div style={{ padding: 10, borderRadius: 8, background: "var(--ok-tint)", border: "1px solid rgba(16,185,129,0.3)", display: "grid", gap: 6 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 12, color: "var(--ok)" }}>新生成卡密（{newCodes.length} 张）</strong>
                  <button className="btn btn-sm" onClick={() => void copyAll(newCodes.join("\n"))}>一键复制全部</button>
                </div>
                <pre className="mono" style={{ margin: 0, fontSize: 12, whiteSpace: "pre-wrap" }}>{newCodes.join("\n")}</pre>
              </div>
            )}
          </div>

          <div className="card" style={{ padding: 14, display: "grid", gap: 8 }}>
            <strong style={{ fontSize: 14 }}>全平台卡密列表</strong>
            <div style={{ display: "grid", gap: 6 }}>
              {cards.map((c) => (
                <div key={c.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, padding: "8px 10px", borderRadius: 8, border: "1px solid var(--border)", fontSize: 12 }}>
                  <div>
                    <strong className="mono">{c.code}</strong>{" "}
                    <span className="pill">{CARD_TYPE_LABELS[c.card_type] || c.card_type}</span>{" "}
                    <span className="pill brand">{c.card_type === "addon" ? `+${c.addon_accounts}号/+${c.addon_tasks}任/+${c.addon_members}席` : `${c.plan_code.toUpperCase()} · ${c.grant_days}天`}</span>{" "}
                    {c.agent_code && <span className="pill mono">代理:{c.agent_code}</span>}{" "}
                    <span className={`pill ${c.status === "unused" ? "ok" : c.status === "redeemed" ? "brand" : "danger"}`}>
                      {c.status === "unused" ? "未核销" : c.status === "redeemed" ? "已核销" : "已作废"}
                    </span>
                    <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 2 }}>
                      面值 {Number(c.face_value_usdt).toFixed(2)} U{c.redeemed_by_email ? ` · 核销：${c.redeemed_by_email}` : ""}{c.note ? ` · ${c.note}` : ""}
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 5 }}>
                    <button className="btn btn-sm" onClick={() => void copyAll(c.code)}>复制</button>
                    {c.status === "unused" && <button className="btn btn-sm btn-danger" onClick={() => void handleRevoke(c.id)}>作废</button>}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}

      {subTab === "orders" && (
        <>
          <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
            <strong style={{ fontSize: 14 }}>手工收款入账（自动续期 / 升级 / 扩容 + 自动给归属代理发佣金）</strong>
            <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(5, minmax(0, 1fr))", gap: 8 }}>
              <div>
                <label className="field-label">目标工作空间</label>
                <select className="select" value={ordTenantId} onChange={(e) => setOrdTenantId(e.target.value)}>
                  <option value="">请选择空间</option>
                  {tenants.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.plan_code})</option>)}
                </select>
              </div>
              <div>
                <label className="field-label">订单类型</label>
                <select className="select" value={ordType} onChange={(e) => setOrdType(e.target.value as any)}>
                  <option value="renew">套餐续费</option>
                  <option value="upgrade">套餐升级</option>
                  <option value="addon">配额扩容包</option>
                  <option value="register">首单开户</option>
                </select>
              </div>
              <div>
                <label className="field-label">套餐</label>
                <select className="select" value={ordPlan} onChange={(e) => setOrdPlan(e.target.value)}>
                  {plans.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
                </select>
              </div>
              <div>
                <label className="field-label">增加天数</label>
                <input className="input mono" type="number" min={0} value={ordDays} onChange={(e) => setOrdDays(Number(e.target.value) || 0)} />
              </div>
              <div>
                <label className="field-label">实收金额 (USDT)</label>
                <input className="input mono" type="number" step="0.01" value={ordUsdt} onChange={(e) => setOrdUsdt(e.target.value)} />
              </div>
            </div>
            {ordType === "addon" && (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8 }}>
                <div><label className="field-label">+托管号</label><input className="input mono" type="number" min={0} value={ordAddonAcc} onChange={(e) => setOrdAddonAcc(Number(e.target.value) || 0)} /></div>
                <div><label className="field-label">+并行任务</label><input className="input mono" type="number" min={0} value={ordAddonTask} onChange={(e) => setOrdAddonTask(Number(e.target.value) || 0)} /></div>
                <div><label className="field-label">+团队席位</label><input className="input mono" type="number" min={0} value={ordAddonMem} onChange={(e) => setOrdAddonMem(Number(e.target.value) || 0)} /></div>
              </div>
            )}
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <input className="input mono" style={{ flex: 1, minWidth: 180 }} value={ordTx} onChange={(e) => setOrdTx(e.target.value)} placeholder="USDT 链上 TxHash（可选）" />
              <input className="input" style={{ flex: 1, minWidth: 140 }} value={ordNote} onChange={(e) => setOrdNote(e.target.value)} placeholder="入账备注" />
              <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12 }}>
                <input className="chk" type="checkbox" checked={ordFirst} onChange={(e) => setOrdFirst(e.target.checked)} />
                按首单比例返佣
              </label>
              <button className="btn btn-primary" disabled={busy} onClick={() => void handleManualOrder()}>确认入账</button>
            </div>
          </div>

          <div className="card" style={{ padding: 14, display: "grid", gap: 8 }}>
            <strong style={{ fontSize: 14 }}>财务订单流水</strong>
            <div style={{ display: "grid", gap: 6 }}>
              {orders.map((o) => (
                <div key={o.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, padding: "8px 10px", borderRadius: 8, border: "1px solid var(--border)", fontSize: 12 }}>
                  <div>
                    <strong className="mono">{o.order_no}</strong> · <strong>{o.tenant_name}</strong>{" "}
                    <span className="pill">{o.order_type}</span>
                    {o.agent_code && <span className="pill brand mono" style={{ marginLeft: 4 }}>代理:{o.agent_code}</span>}
                    <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 2 }}>
                      {o.note}{o.tx_hash ? ` · Tx: ${o.tx_hash}` : ""} · {o.created_at ? new Date(o.created_at).toLocaleString() : ""}
                    </div>
                  </div>
                  <div className="mono" style={{ textAlign: "right" }}>
                    <strong style={{ color: "var(--ok)" }}>+{Number(o.amount_usdt).toFixed(2)} USDT</strong>
                    {Number(o.commission_usdt) > 0 && <div style={{ fontSize: 11, color: "var(--warn)" }}>返佣 -{Number(o.commission_usdt).toFixed(2)} U</div>}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
};

// =============================================================================
// 3. AGENTS & WITHDRAWALS TAB
// =============================================================================
export const AdminAgentsTab: React.FC<{
  isMobile: boolean;
  notify: (msg: string, tone?: ToastKind) => void;
}> = ({ isMobile, notify }) => {
  const [subTab, setSubTab] = useState<"agents" | "withdrawals">("agents");
  const [agents, setAgents] = useState<any[]>([]);
  const [withdrawals, setWithdrawals] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);

  // Create agent form
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [mode, setMode] = useState<"both" | "commission" | "wholesale">("both");
  const [firstRate, setFirstRate] = useState("30");
  const [renewRate, setRenewRate] = useState("20");
  const [discount, setDiscount] = useState("65");
  const [supportContact, setSupportContact] = useState("");

  // Top-up inline state
  const [topupAgent, setTopupAgent] = useState<any>(null);
  const [topupAmt, setTopupAmt] = useState("200");
  const [topupTx, setTopupTx] = useState("");

  // Withdrawal process inline state
  const [wdTxMap, setWdTxMap] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try {
      const [aRes, wRes] = await Promise.all([
        apiRequest<{ items: any[] }>("/api/saas/admin/agents"),
        apiRequest<{ items: any[] }>("/api/saas/admin/withdrawals"),
      ]);
      setAgents(aRes.items || []);
      setWithdrawals(wRes.items || []);
    } catch (err) {
      notify(err instanceof Error ? err.message : "加载代理与提现数据失败", "danger");
    }
  }, [notify]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreateAgent = async () => {
    if (!email.trim() || !name.trim()) {
      notify("请填写代理邮箱与名称", "warn");
      return;
    }
    setBusy(true);
    try {
      const res = await apiRequest<{ code: string }>("/api/saas/admin/agents", {
        method: "POST",
        body: JSON.stringify({
          email: email.trim(),
          password: password.trim(),
          name: name.trim(),
          code: code.trim(),
          mode,
          first_order_rate: Math.max(0, Math.min(80, Number(firstRate) || 30)) / 100,
          renewal_rate: Math.max(0, Math.min(80, Number(renewRate) || 20)) / 100,
          wholesale_discount: Math.max(10, Math.min(100, Number(discount) || 65)) / 100,
          support_contact: supportContact.trim(),
        }),
      });
      notify(`代理开通成功！推广码：${res.code}`, "ok");
      setEmail("");
      setPassword("");
      setName("");
      setCode("");
      setSupportContact("");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "开通代理失败", "danger");
    } finally {
      setBusy(false);
    }
  };

  const handleToggleAgentStatus = async (a: any) => {
    const next = a.status === "active" ? "frozen" : "active";
    try {
      await apiRequest(`/api/saas/admin/agents/${a.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: next }),
      });
      notify(next === "active" ? "代理已恢复" : "代理已冻结", "ok");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "更新失败", "danger");
    }
  };

  const handleTopupSubmit = async () => {
    if (!topupAgent) return;
    setBusy(true);
    try {
      const res = await apiRequest<{ prepaid_balance_usdt: number }>(`/api/saas/admin/agents/${topupAgent.id}/topup`, {
        method: "POST",
        body: JSON.stringify({ amount_usdt: Number(topupAmt) || 0, tx_hash: topupTx.trim() }),
      });
      notify(`预存入账成功，当前余额 ${res.prepaid_balance_usdt.toFixed(2)} USDT`, "ok");
      setTopupAgent(null);
      setTopupTx("");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "预存入账失败", "danger");
    } finally {
      setBusy(false);
    }
  };

  const handleProcessWd = async (w: any, action: "approve" | "reject") => {
    try {
      await apiRequest(`/api/saas/admin/withdrawals/${w.id}/process`, {
        method: "POST",
        body: JSON.stringify({ action, tx_hash: (wdTxMap[w.id] || "").trim() }),
      });
      notify(action === "approve" ? "已确认打款" : "已驳回并退回代理佣金余额", "ok");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "处理提现失败", "danger");
    }
  };

  const pendingWdCnt = withdrawals.filter((w) => w.status === "pending").length;

  return (
    <div style={{ display: "grid", gap: 12 }}>
      <div style={{ display: "flex", gap: 6 }}>
        <button className={`btn btn-sm ${subTab === "agents" ? "btn-primary" : ""}`} onClick={() => setSubTab("agents")}>渠道代理管理 ({agents.length})</button>
        <button className={`btn btn-sm ${subTab === "withdrawals" ? "btn-primary" : ""}`} onClick={() => setSubTab("withdrawals")}>
          提现审核队列 {pendingWdCnt > 0 ? `(${pendingWdCnt} 待审)` : `(${withdrawals.length})`}
        </button>
      </div>

      {subTab === "agents" && (
        <>
          <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
            <strong style={{ fontSize: 14 }}>开通渠道代理（支持双模式 / 仅分佣 / 仅折扣拿货）</strong>
            <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(4, minmax(0, 1fr))", gap: 8 }}>
              <div><label className="field-label">代理登录邮箱（已有或新开）</label><input className="input" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="agent@example.com" /></div>
              <div><label className="field-label">初始密码（新邮箱必填）</label><input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="已有账号可留空" /></div>
              <div><label className="field-label">代理名称</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：老K号商渠道" /></div>
              <div><label className="field-label">专属推广码（留空自动）</label><input className="input mono" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="如 VIP88" /></div>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "1.4fr 0.8fr 0.8fr 0.8fr 1.2fr", gap: 8 }}>
              <div>
                <label className="field-label">合作模式</label>
                <select className="select" value={mode} onChange={(e) => setMode(e.target.value as any)}>
                  <option value="both">双模式（推广分佣 + 预存拿货）</option>
                  <option value="commission">仅推广分佣</option>
                  <option value="wholesale">仅预存折扣拿货</option>
                </select>
              </div>
              <div><label className="field-label">首单返佣 (%)</label><input className="input mono" type="number" value={firstRate} onChange={(e) => setFirstRate(e.target.value)} /></div>
              <div><label className="field-label">续费返佣 (%)</label><input className="input mono" type="number" value={renewRate} onChange={(e) => setRenewRate(e.target.value)} /></div>
              <div><label className="field-label">拿货折扣 (%)</label><input className="input mono" type="number" value={discount} onChange={(e) => setDiscount(e.target.value)} /></div>
              <div><label className="field-label">代理专属客服号</label><input className="input" value={supportContact} onChange={(e) => setSupportContact(e.target.value)} placeholder="@AgentTG" /></div>
            </div>
            <div>
              <button className="btn btn-primary" disabled={busy} onClick={() => void handleCreateAgent()}>
                {busy ? "开通中..." : "开通代理权限"}
              </button>
            </div>
          </div>

          {topupAgent && (
            <div className="card" style={{ padding: 12, borderColor: "var(--brand)", background: "var(--brand-tint)", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <strong>给代理「{topupAgent.name} ({topupAgent.code})」预存货款入账：</strong>
              <input className="input input-sm mono" style={{ width: 110 }} type="number" value={topupAmt} onChange={(e) => setTopupAmt(e.target.value)} placeholder="USDT" />
              <input className="input input-sm mono" style={{ flex: 1, minWidth: 160 }} value={topupTx} onChange={(e) => setTopupTx(e.target.value)} placeholder="USDT TxHash（可选）" />
              <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => void handleTopupSubmit()}>确认入账</button>
              <button className="btn btn-sm btn-ghost" onClick={() => setTopupAgent(null)}>取消</button>
            </div>
          )}

          <div className="card" style={{ padding: 14, display: "grid", gap: 8 }}>
            <strong style={{ fontSize: 14 }}>代理列表</strong>
            {agents.length === 0 ? (
              <div style={{ padding: 20, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>暂无渠道代理</div>
            ) : (
              <div style={{ display: "grid", gap: 8 }}>
                {agents.map((a) => (
                  <div key={a.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, padding: "10px 12px", borderRadius: 9, border: "1px solid var(--border)" }}>
                    <div style={{ display: "grid", gap: 3 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <strong>{a.name}</strong>
                        <span className="pill brand mono">{a.code}</span>
                        <span className="pill">{AGENT_MODE_LABELS[a.mode] || a.mode}</span>
                        <span className={`pill ${a.status === "active" ? "ok" : "danger"}`}>{a.status === "active" ? "正常" : "已冻结"}</span>
                      </div>
                      <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-2)" }}>
                        {a.email} · 客户 {a.customers_count} · 发卡 {a.cards_count} · 首单{Math.round(a.first_order_rate * 100)}%/续费{Math.round(a.renewal_rate * 100)}%/拿货{Math.round(a.wholesale_discount * 100)}%
                      </div>
                      <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
                        预存余额 <strong style={{ color: "var(--brand)" }}>{Number(a.prepaid_balance_usdt).toFixed(2)} U</strong> · 可提现佣金 <strong style={{ color: "var(--ok)" }}>{Number(a.commission_balance_usdt).toFixed(2)} U</strong> · 累计赚 {Number(a.total_earned_usdt).toFixed(2)} U
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button className="btn btn-sm btn-primary" onClick={() => { setTopupAgent(a); setTopupAmt("200"); }}>预存入账</button>
                      <button className={`btn btn-sm ${a.status === "active" ? "btn-danger" : ""}`} onClick={() => void handleToggleAgentStatus(a)}>
                        {a.status === "active" ? "冻结" : "解冻"}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {subTab === "withdrawals" && (
        <div className="card" style={{ padding: 14, display: "grid", gap: 8 }}>
          <strong style={{ fontSize: 14 }}>代理 USDT-TRC20 提现审核队列</strong>
          {withdrawals.length === 0 ? (
            <div style={{ padding: 20, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>暂无提现申请</div>
          ) : (
            <div style={{ display: "grid", gap: 8 }}>
              {withdrawals.map((w) => (
                <div key={w.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, padding: "10px 12px", borderRadius: 9, border: "1px solid var(--border)", fontSize: 12 }}>
                  <div>
                    <div>
                      <strong>{w.agent_name || w.agent_code}</strong> <span className="pill brand mono">{w.agent_code}</span>{" "}
                      <strong className="mono" style={{ color: "var(--ok)" }}>{Number(w.amount_usdt).toFixed(2)} USDT</strong>{" "}
                      <span className={`pill ${w.status === "paid" ? "ok" : w.status === "rejected" ? "danger" : "warn"}`}>
                        {w.status === "paid" ? "已打款" : w.status === "rejected" ? "已驳回" : "待审核"}
                      </span>
                    </div>
                    <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>
                      地址：{w.usdt_address}{w.tx_hash ? ` · Tx: ${w.tx_hash}` : ""}
                    </div>
                  </div>
                  {w.status === "pending" && (
                    <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                      <input
                        className="input input-sm mono"
                        style={{ width: 180 }}
                        value={wdTxMap[w.id] || ""}
                        onChange={(e) => setWdTxMap((prev) => ({ ...prev, [w.id]: e.target.value }))}
                        placeholder="打款后填 TxHash"
                      />
                      <button className="btn btn-sm btn-primary" onClick={() => void handleProcessWd(w, "approve")}>批准打款</button>
                      <button className="btn btn-sm btn-danger" onClick={() => void handleProcessWd(w, "reject")}>驳回退回</button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

// =============================================================================
// 4. ANNOUNCEMENTS & PLATFORM OPERATIONS SETTINGS TAB
// =============================================================================
export const AdminOpsTab: React.FC<{
  isMobile: boolean;
  notify: (msg: string, tone?: ToastKind) => void;
}> = ({ isMobile, notify }) => {
  const [anns, setAnns] = useState<any[]>([]);
  const [annTitle, setAnnTitle] = useState("");
  const [annContent, setAnnContent] = useState("");
  const [annLevel, setAnnLevel] = useState<"info" | "warn" | "danger">("info");
  const [annMode, setAnnMode] = useState<"banner" | "popup">("banner");

  const [supportContact, setSupportContact] = useState("");
  const [backupDomains, setBackupDomains] = useState("");
  const [usdtReceiver, setUsdtReceiver] = useState("");
  const [graceDays, setGraceDays] = useState("3");
  const [sleepDays, setSleepDays] = useState("7");
  const [maintNotice, setMaintNotice] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const [aRes, ops] = await Promise.all([
        apiRequest<{ items: any[] }>("/api/saas/admin/announcements"),
        apiRequest<any>("/api/saas/admin/operations-settings"),
      ]);
      setAnns(aRes.items || []);
      setSupportContact(ops.support_contact || "");
      setBackupDomains((ops.backup_domains || []).join("\n"));
      setUsdtReceiver(ops.usdt_trc20_receiver || "");
      setGraceDays(String(ops.grace_days ?? 3));
      setSleepDays(String(ops.sleep_after_expired_days ?? 7));
      setMaintNotice(ops.maintenance_notice || "");
    } catch (err) {
      notify(err instanceof Error ? err.message : "加载公告与运维设置失败", "danger");
    }
  }, [notify]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreateAnn = async () => {
    if (!annTitle.trim()) {
      notify("请填写公告标题", "warn");
      return;
    }
    try {
      await apiRequest("/api/saas/admin/announcements", {
        method: "POST",
        body: JSON.stringify({ title: annTitle.trim(), content: annContent.trim(), level: annLevel, display_mode: annMode, is_active: true }),
      });
      setAnnTitle("");
      setAnnContent("");
      notify("全站公告已发布", "ok");
      void load();
    } catch (err) {
      notify(err instanceof Error ? err.message : "发布失败", "danger");
    }
  };

  const handleToggleAnn = async (a: any) => {
    await apiRequest(`/api/saas/admin/announcements/${a.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: !a.is_active }),
    });
    void load();
  };

  const handleDeleteAnn = async (id: string) => {
    await apiRequest(`/api/saas/admin/announcements/${id}`, { method: "DELETE" });
    notify("公告已删除", "ok");
    void load();
  };

  const handleSaveOps = async () => {
    setSaving(true);
    try {
      await apiRequest("/api/saas/admin/operations-settings", {
        method: "PUT",
        body: JSON.stringify({
          support_contact: supportContact.trim(),
          backup_domains: backupDomains.split(/\r?\n/).map((s) => s.trim()).filter(Boolean),
          usdt_trc20_receiver: usdtReceiver.trim(),
          grace_days: Number(graceDays) || 3,
          sleep_after_expired_days: Number(sleepDays) || 7,
          maintenance_notice: maintNotice.trim(),
        }),
      });
      notify("平台客服、防失联备用域名与到期策略已保存", "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : "保存失败", "danger");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr", gap: 12, alignItems: "start" }}>
      <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
        <strong style={{ fontSize: 14 }}>全站公告 / 弹窗维护通知</strong>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 110px 110px", gap: 8 }}>
          <input className="input" value={annTitle} onChange={(e) => setAnnTitle(e.target.value)} placeholder="公告标题（如：今晚节点升级通知）" />
          <select className="select" value={annLevel} onChange={(e) => setAnnLevel(e.target.value as any)}>
            <option value="info">普通蓝</option>
            <option value="warn">提醒橙</option>
            <option value="danger">紧急红</option>
          </select>
          <select className="select" value={annMode} onChange={(e) => setAnnMode(e.target.value as any)}>
            <option value="banner">顶部横幅</option>
            <option value="popup">强提醒条</option>
          </select>
        </div>
        <textarea className="textarea" style={{ minHeight: 68 }} value={annContent} onChange={(e) => setAnnContent(e.target.value)} placeholder="公告正文内容（可选）" />
        <div><button className="btn btn-primary btn-sm" onClick={() => void handleCreateAnn()}>发布公告</button></div>

        <div style={{ display: "grid", gap: 6 }}>
          {anns.map((a) => (
            <div key={a.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "8px 10px", borderRadius: 8, border: "1px solid var(--border)", fontSize: 12 }}>
              <div>
                <strong>{a.title}</strong>{" "}
                <span className={`pill ${a.is_active ? "ok" : ""}`}>{a.is_active ? "展示中" : "已下线"}</span>
                {a.content && <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 2 }}>{a.content}</div>}
              </div>
              <div style={{ display: "flex", gap: 5 }}>
                <button className="btn btn-sm" onClick={() => void handleToggleAnn(a)}>{a.is_active ? "下线" : "启用"}</button>
                <button className="btn btn-sm btn-danger" onClick={() => void handleDeleteAnn(a.id)}>删</button>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
        <strong style={{ fontSize: 14 }}>平台客服、防失联备用域名与到期规则</strong>
        <div>
          <label className="field-label">平台默认 TG 客服联系方式（非代理直客展示）</label>
          <input className="input" value={supportContact} onChange={(e) => setSupportContact(e.target.value)} placeholder="@StarCoreSupport 或 https://t.me/..." />
        </div>
        <div>
          <label className="field-label">平台 USDT-TRC20 收款地址（展示在续费页）</label>
          <input className="input mono" value={usdtReceiver} onChange={(e) => setUsdtReceiver(e.target.value)} placeholder="Txxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" />
        </div>
        <div>
          <label className="field-label">防失联备用访问域名（每行一个）</label>
          <textarea className="textarea mono" style={{ minHeight: 70 }} value={backupDomains} onChange={(e) => setBackupDomains(e.target.value)} placeholder={"https://cloud2.example.com\nhttps://backup.example.com"} />
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
          <div><label className="field-label">到期宽限期（天）</label><input className="input mono" type="number" min={0} max={30} value={graceDays} onChange={(e) => setGraceDays(e.target.value)} /></div>
          <div><label className="field-label">超期自动休眠释放会话（天）</label><input className="input mono" type="number" min={1} max={90} value={sleepDays} onChange={(e) => setSleepDays(e.target.value)} /></div>
        </div>
        <div>
          <label className="field-label">维护预告文案（留空不显示）</label>
          <input className="input" value={maintNotice} onChange={(e) => setMaintNotice(e.target.value)} placeholder="例如：今晚 03:00 例行升级 3 分钟" />
        </div>
        <div>
          <button className="btn btn-primary" disabled={saving} onClick={() => void handleSaveOps()}>
            {saving ? "保存中..." : "保存运营配置"}
          </button>
        </div>
      </div>
    </div>
  );
};
