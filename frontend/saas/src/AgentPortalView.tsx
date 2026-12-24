import React, { useCallback, useEffect, useState } from "react";
import { apiRequest } from "./api";

type ToastKind = "ok" | "warn" | "danger";
type AgentTab = "overview" | "customers" | "cards" | "finance";

interface Props {
  isMobile: boolean;
  notify: (msg: string, tone?: ToastKind) => void;
  askConfirm: (opts: {
    title: string;
    message: string;
    detail?: string;
    confirmLabel?: string;
    tone?: "danger" | "warn";
    onConfirm: () => Promise<void> | void;
  }) => void;
}

const CARD_TYPE_LABELS: Record<string, string> = {
  register: "开户注册码",
  renew: "续费卡密",
  upgrade: "升级卡密",
  addon: "扩容叠加包",
};

const MODE_LABELS: Record<string, string> = {
  both: "双模式（推广分佣 + 预存折扣拿货）",
  commission: "推广分佣模式",
  wholesale: "预存折扣拿货模式",
};

const KIND_LABELS: Record<string, string> = {
  first_order: "首单返佣",
  renewal: "续费/升级返佣",
  wholesale_deduct: "自助拿货扣款",
  wholesale_refund: "作废卡密退款",
  topup: "预存货款入账",
  withdraw: "申请佣金提现",
  withdraw_refund: "提现驳回退回",
  adjust: "人工调整",
};

export const AgentPortalView: React.FC<Props> = ({ isMobile, notify, askConfirm }) => {
  const [tab, setTab] = useState<AgentTab>("overview");
  const [loading, setLoading] = useState(false);
  const [overview, setOverview] = useState<any>(null);
  const [customers, setCustomers] = useState<any[]>([]);
  const [cards, setCards] = useState<any[]>([]);
  const [commissions, setCommissions] = useState<any[]>([]);
  const [withdrawals, setWithdrawals] = useState<any[]>([]);

  // Self-service card generation state (wholesale / both mode)
  const [cardType, setCardType] = useState<"register" | "renew" | "upgrade" | "addon">("register");
  const [planCode, setPlanCode] = useState("pro");
  const [grantDays, setGrantDays] = useState(30);
  const [addonAccounts, setAddonAccounts] = useState(50);
  const [addonTasks, setAddonTasks] = useState(0);
  const [addonMembers, setAddonMembers] = useState(0);
  const [cardCount, setCardCount] = useState(1);
  const [cardNote, setCardNote] = useState("");
  const [cardBusy, setCardBusy] = useState(false);
  const [lastBatchCodes, setLastBatchCodes] = useState<string[]>([]);
  const [cardStatusFilter, setCardStatusFilter] = useState("all");

  // Profile & withdrawal state
  const [usdtAddr, setUsdtAddr] = useState("");
  const [supportContact, setSupportContact] = useState("");
  const [profSaving, setProfSaving] = useState(false);
  const [wdAmount, setWdAmount] = useState("");
  const [wdBusy, setWdBusy] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [ov, cust, cd, cm, wd] = await Promise.all([
        apiRequest<any>("/api/saas/agent/overview"),
        apiRequest<{ items: any[] }>("/api/saas/agent/customers"),
        apiRequest<{ items: any[] }>(`/api/saas/agent/cards?status=${encodeURIComponent(cardStatusFilter)}`),
        apiRequest<{ items: any[] }>("/api/saas/agent/commissions"),
        apiRequest<{ items: any[] }>("/api/saas/agent/withdrawals"),
      ]);
      setOverview(ov);
      setCustomers(cust.items || []);
      setCards(cd.items || []);
      setCommissions(cm.items || []);
      setWithdrawals(wd.items || []);
      if (ov?.agent) {
        setUsdtAddr((prev) => prev || ov.agent.usdt_trc20_address || "");
        setSupportContact((prev) => prev || ov.agent.support_contact || "");
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "加载代理工作台失败", "danger");
    } finally {
      setLoading(false);
    }
  }, [cardStatusFilter, notify]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const ag = overview?.agent;
  const kpis = overview?.kpis || {};
  const plans: any[] = overview?.plans || [];
  const refUrl = ag ? `${window.location.origin}/?ref=${encodeURIComponent(ag.code)}` : "";

  const copyText = async (txt: string, label = "已复制到剪贴板") => {
    try {
      await navigator.clipboard.writeText(txt);
      notify(label, "ok");
    } catch {
      notify("复制失败，请手动选中复制", "warn");
    }
  };

  const handleSaveProfile = async () => {
    setProfSaving(true);
    try {
      await apiRequest("/api/saas/agent/profile", {
        method: "PUT",
        body: JSON.stringify({
          usdt_trc20_address: usdtAddr.trim(),
          support_contact: supportContact.trim(),
        }),
      });
      notify("代理收款地址与专属客服号已更新（名下客户工作台将自动展示您的客服方式）", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "保存失败", "danger");
    } finally {
      setProfSaving(false);
    }
  };

  const handleGenerateCards = async () => {
    setCardBusy(true);
    try {
      const res = await apiRequest<{ items: any[]; total_cost_usdt: number }>("/api/saas/agent/cards/generate", {
        method: "POST",
        body: JSON.stringify({
          card_type: cardType,
          plan_code: planCode,
          grant_days: grantDays,
          addon_accounts: cardType === "addon" ? addonAccounts : 0,
          addon_tasks: cardType === "addon" ? addonTasks : 0,
          addon_members: cardType === "addon" ? addonMembers : 0,
          count: cardCount,
          note: cardNote.trim(),
        }),
      });
      const codes = (res.items || []).map((x) => x.code);
      setLastBatchCodes(codes);
      notify(`已生成 ${codes.length} 张卡密（扣款 ${Number(res.total_cost_usdt || 0).toFixed(2)} USDT）`, "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "生成卡密失败", "danger");
    } finally {
      setCardBusy(false);
    }
  };

  const handleRevokeCard = (c: any) => {
    askConfirm({
      title: "确认作废卡密",
      message: `确定作废未核销卡密 ${c.code} 吗？`,
      detail: c.wholesale_cost_usdt > 0 ? `作废后将自动退回 ${Number(c.wholesale_cost_usdt).toFixed(2)} USDT 至您的预存拿货余额。` : "作废后该卡密将无法兑换。",
      confirmLabel: "确认作废",
      tone: "warn",
      onConfirm: async () => {
        try {
          const res = await apiRequest<{ refund_usdt: number }>(`/api/saas/agent/cards/${c.id}/revoke`, { method: "POST" });
          notify(res.refund_usdt > 0 ? `已作废并退回 ${res.refund_usdt.toFixed(2)} USDT` : "卡密已作废", "ok");
          void loadAll();
        } catch (err) {
          notify(err instanceof Error ? err.message : "作废失败", "danger");
        }
      },
    });
  };

  const handleWithdraw = async () => {
    const amt = Number(wdAmount);
    if (!amt || amt <= 0) {
      notify("请输入有效的提现金额（USDT）", "warn");
      return;
    }
    setWdBusy(true);
    try {
      await apiRequest("/api/saas/agent/withdrawals", {
        method: "POST",
        body: JSON.stringify({ amount_usdt: amt, usdt_address: usdtAddr.trim() }),
      });
      setWdAmount("");
      notify("提现申请已提交，等待平台超管打款审核", "ok");
      void loadAll();
    } catch (err) {
      notify(err instanceof Error ? err.message : "提现申请失败", "danger");
    } finally {
      setWdBusy(false);
    }
  };

  if (!ag && loading) {
    return <div className="card" style={{ padding: 28, textAlign: "center", color: "var(--ink-3)" }}>正在加载代理工作台...</div>;
  }

  const canWholesale = ag && (ag.mode === "both" || ag.mode === "wholesale");
  const canCommission = ag && (ag.mode === "both" || ag.mode === "commission");

  return (
    <div style={{ display: "grid", gap: 14 }}>
      {/* Header Banner */}
      <div className="card" style={{ padding: "14px 16px", display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <strong style={{ fontSize: 16 }}>渠道合伙人 / 代理工作台</strong>
            {ag && <span className="pill brand mono">{ag.code}</span>}
            {ag && <span className="pill ok">{MODE_LABELS[ag.mode] || ag.mode}</span>}
          </div>
          <div style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 3 }}>
            数据与客户空间严格零信任隔离 · 仅展示您名下归属客户到期概览、卡密核销与佣金结算
          </div>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {(
            [
              ["overview", "概览与推广"],
              ["customers", `名下客户 (${kpis.customers_total ?? 0})`],
              ["cards", `自助发卡密 (${kpis.cards_total ?? 0})`],
              ["finance", "佣金与提现"],
            ] as Array<[AgentTab, string]>
          ).map(([id, label]) => (
            <button key={id} className={`btn btn-sm ${tab === id ? "btn-primary" : ""}`} onClick={() => setTab(id)}>
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* KPI Cards */}
      {ag && (
        <div className="kpi-grid">
          <div className="kpi-card">
            <span className="kpi-label">可提现佣金余额</span>
            <div className="kpi-val mono" style={{ color: "var(--ok)" }}>{Number(ag.commission_balance_usdt).toFixed(2)} <span style={{ fontSize: 12 }}>USDT</span></div>
            <div className="kpi-sub">累计赚取 {Number(ag.total_earned_usdt).toFixed(2)} U · 待审 {Number(ag.pending_withdrawal_usdt || 0).toFixed(2)} U</div>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">预存拿货余额</span>
            <div className="kpi-val mono" style={{ color: "var(--brand)" }}>{Number(ag.prepaid_balance_usdt).toFixed(2)} <span style={{ fontSize: 12 }}>USDT</span></div>
            <div className="kpi-sub">拿货折扣 {Math.round(ag.wholesale_discount * 100)}%（{canWholesale ? "可自助发卡密" : "未开通拿货"}）</div>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">名下归属客户</span>
            <div className="kpi-val mono">{kpis.customers_total ?? 0}</div>
            <div className="kpi-sub">有效 {kpis.customers_active ?? 0} · <span style={{ color: (kpis.customers_expiring_7d ?? 0) > 0 ? "var(--warn)" : undefined }}>7天内到期 {kpis.customers_expiring_7d ?? 0}</span></div>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">分佣比例</span>
            <div className="kpi-val mono">{Math.round(ag.first_order_rate * 100)}% / {Math.round(ag.renewal_rate * 100)}%</div>
            <div className="kpi-sub">首单返佣 / 续费持续返佣</div>
          </div>
        </div>
      )}

      {/* TAB 1: Overview & Promotion */}
      {tab === "overview" && ag && (
        <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "1.15fr 1fr", gap: 12 }}>
          <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
            <strong style={{ fontSize: 14 }}>专属推广链接与归属绑定</strong>
            <div style={{ fontSize: 12, color: "var(--ink-2)", lineHeight: 1.6 }}>
              客户通过您的专属链接注册、或使用您发放的开户卡密注册后，将<strong>永久锁定归属</strong>在您名下。后续该客户每次续费、升级或买扩容包，系统都会自动按比例结算返佣。
            </div>
            <div>
              <label className="field-label">专属推广链接</label>
              <div style={{ display: "flex", gap: 6 }}>
                <input className="input mono" readOnly value={refUrl} />
                <button className="btn btn-primary btn-sm" onClick={() => void copyText(refUrl, "专属推广链接已复制")}>复制链接</button>
              </div>
            </div>
            <div>
              <label className="field-label">专属推荐码</label>
              <div style={{ display: "flex", gap: 6 }}>
                <input className="input mono" readOnly value={ag.code} />
                <button className="btn btn-sm" onClick={() => void copyText(ag.code, "专属推荐码已复制")}>复制代码</button>
              </div>
            </div>
            {plans.length > 0 && (
              <div>
                <label className="field-label">套餐零售价 / 您的拿货折后价（USDT/月）</label>
                <div style={{ display: "grid", gap: 6 }}>
                  {plans.map((p) => (
                    <div key={p.code} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "7px 10px", borderRadius: 8, background: "var(--surface-2)", fontSize: 12.5 }}>
                      <span><strong>{p.name}</strong> <span style={{ color: "var(--ink-3)" }}>({p.max_accounts}号 · {p.max_running_tasks}任务 · {p.max_members}席)</span></span>
                      <span className="mono">
                        零售 <strong>{p.price_usdt}U</strong>
                        {canWholesale && <> · 拿货 <strong style={{ color: "var(--brand)" }}>{p.wholesale_price_usdt}U</strong></>}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="card" style={{ padding: 14, display: "grid", gap: 10, alignContent: "start" }}>
            <strong style={{ fontSize: 14 }}>代理专属配置（防飞单 & 收款地址）</strong>
            <div>
              <label className="field-label">专属 TG 客服联系方式（展示给您名下的客户）</label>
              <input
                className="input"
                value={supportContact}
                onChange={(e) => setSupportContact(e.target.value)}
                placeholder="例如：@YourSupportBot 或 https://t.me/YourChannel"
              />
              <div style={{ fontSize: 11, color: "var(--ink-3)", marginTop: 4 }}>
                填写后，您推广进来的客户在工作台点击「联系客服 / 续费」时将直接展示您的客服联系方式，保护老客户不流失。
              </div>
            </div>
            <div>
              <label className="field-label">默认 USDT-TRC20 提现收款地址</label>
              <input
                className="input mono"
                value={usdtAddr}
                onChange={(e) => setUsdtAddr(e.target.value)}
                placeholder="Txxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
              />
            </div>
            <div>
              <button className="btn btn-primary" disabled={profSaving} onClick={() => void handleSaveProfile()}>
                {profSaving ? "保存中..." : "保存代理设置"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: Referred Customers */}
      {tab === "customers" && (
        <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <strong style={{ fontSize: 14 }}>名下归属客户空间（共 {customers.length} 个）</strong>
            <button className="btn btn-sm" onClick={() => void loadAll()}>刷新</button>
          </div>
          {customers.length === 0 ? (
            <div style={{ padding: 28, textAlign: "center", color: "var(--ink-3)", fontSize: 13 }}>
              暂无归属客户，分享您的推广链接或发放开户卡密后即可在此实时跟踪到期与续费提醒
            </div>
          ) : (
            <div style={{ display: "grid", gap: 7 }}>
              {customers.map((c) => (
                <div key={c.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, padding: "10px 12px", borderRadius: 9, border: "1px solid var(--border)", background: "var(--surface-1)" }}>
                  <div>
                    <div style={{ display: "flex", alignItems: "center", gap: 7 }}>
                      <strong>{c.name}</strong>
                      <span className="pill brand">{c.plan_name}</span>
                      {c.expired ? (
                        <span className="pill danger">已到期</span>
                      ) : c.days_left <= 7 ? (
                        <span className="pill warn">剩 {c.days_left} 天（建议跟进续费）</span>
                      ) : (
                        <span className="pill ok">剩余 {c.days_left} 天</span>
                      )}
                    </div>
                    <div style={{ fontSize: 11.5, color: "var(--ink-3)", marginTop: 3 }}>
                      开通时间：{c.created_at ? new Date(c.created_at).toLocaleDateString() : "-"} · 到期日：{c.current_period_end ? new Date(c.current_period_end).toLocaleDateString() : "-"}
                    </div>
                  </div>
                  <span className={`pill ${c.status === "active" ? "ok" : "danger"}`}>{c.status === "active" ? "正常" : "已冻结"}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 3: Self-Service Wholesale Card Generator */}
      {tab === "cards" && (
        <div style={{ display: "grid", gap: 12 }}>
          <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
              <strong style={{ fontSize: 14 }}>自助折扣发卡密</strong>
              <span className="pill brand mono">预存余额：{Number(ag?.prepaid_balance_usdt || 0).toFixed(2)} USDT · 折扣 {Math.round((ag?.wholesale_discount || 1) * 100)}%</span>
            </div>
            {!canWholesale ? (
              <div style={{ padding: 14, borderRadius: 8, background: "var(--surface-2)", color: "var(--ink-2)", fontSize: 12.5 }}>
                您当前为「仅推广分佣」模式，如需开启预存余额折扣自助发卡密，请联系平台管理员升级为「双模式」。
              </div>
            ) : (
              <>
                <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(4, minmax(0, 1fr))", gap: 8 }}>
                  <div>
                    <label className="field-label">卡密类型</label>
                    <select className="select" value={cardType} onChange={(e) => setCardType(e.target.value as any)}>
                      <option value="register">开户注册码（新客户）</option>
                      <option value="renew">续费卡密（老客户延期）</option>
                      <option value="upgrade">升级卡密（升套餐）</option>
                      <option value="addon">扩容叠加包</option>
                    </select>
                  </div>
                  {cardType !== "addon" ? (
                    <div>
                      <label className="field-label">绑定套餐</label>
                      <select className="select" value={planCode} onChange={(e) => setPlanCode(e.target.value)}>
                        {plans.map((p) => (
                          <option key={p.code} value={p.code}>{p.name}（折后 {p.wholesale_price_usdt}U/月）</option>
                        ))}
                      </select>
                    </div>
                  ) : (
                    <div>
                      <label className="field-label">+托管号数</label>
                      <input className="input mono" type="number" min={0} value={addonAccounts} onChange={(e) => setAddonAccounts(Number(e.target.value) || 0)} />
                    </div>
                  )}
                  <div>
                    <label className="field-label">有效天数</label>
                    <input className="input mono" type="number" min={1} max={730} value={grantDays} onChange={(e) => setGrantDays(Number(e.target.value) || 30)} />
                  </div>
                  <div>
                    <label className="field-label">生成数量</label>
                    <input className="input mono" type="number" min={1} max={30} value={cardCount} onChange={(e) => setCardCount(Math.max(1, Math.min(30, Number(e.target.value) || 1)))} />
                  </div>
                </div>
                {cardType === "addon" && (
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                    <div><label className="field-label">+并行任务数</label><input className="input mono" type="number" min={0} value={addonTasks} onChange={(e) => setAddonTasks(Number(e.target.value) || 0)} /></div>
                    <div><label className="field-label">+团队席位数</label><input className="input mono" type="number" min={0} value={addonMembers} onChange={(e) => setAddonMembers(Number(e.target.value) || 0)} /></div>
                  </div>
                )}
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <input className="input" style={{ flex: 1, minWidth: 180 }} value={cardNote} onChange={(e) => setCardNote(e.target.value)} placeholder="备注（如：发给越南团队月卡）" />
                  <button className="btn btn-primary" disabled={cardBusy} onClick={() => void handleGenerateCards()}>
                    {cardBusy ? "扣款生成中..." : "扣预存余额生成卡密"}
                  </button>
                </div>
                {lastBatchCodes.length > 0 && (
                  <div style={{ padding: 10, borderRadius: 8, background: "var(--ok-tint)", border: "1px solid rgba(16,185,129,0.3)", display: "grid", gap: 6 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <strong style={{ fontSize: 12.5, color: "var(--ok)" }}>本次新生成卡密（{lastBatchCodes.length} 张）</strong>
                      <button className="btn btn-sm" onClick={() => void copyText(lastBatchCodes.join("\n"), "全部新卡密已复制")}>一键复制全部</button>
                    </div>
                    <pre className="mono" style={{ margin: 0, fontSize: 12, whiteSpace: "pre-wrap" }}>{lastBatchCodes.join("\n")}</pre>
                  </div>
                )}
              </>
            )}
          </div>

          <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
              <strong style={{ fontSize: 14 }}>我的卡密记录</strong>
              <select className="select select-sm" style={{ width: 120 }} value={cardStatusFilter} onChange={(e) => setCardStatusFilter(e.target.value)}>
                <option value="all">全部状态</option>
                <option value="unused">未核销</option>
                <option value="redeemed">已核销</option>
                <option value="revoked">已作废</option>
              </select>
            </div>
            {cards.length === 0 ? (
              <div style={{ padding: 20, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>暂无卡密记录</div>
            ) : (
              <div style={{ display: "grid", gap: 6 }}>
                {cards.map((c) => (
                  <div key={c.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, padding: "8px 10px", borderRadius: 8, border: "1px solid var(--border)", fontSize: 12 }}>
                    <div style={{ display: "grid", gap: 2 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <strong className="mono">{c.code}</strong>
                        <span className="pill">{CARD_TYPE_LABELS[c.card_type] || c.card_type}</span>
                        <span className="pill brand">{c.card_type === "addon" ? `+${c.addon_accounts}号/+${c.addon_tasks}任/+${c.addon_members}席` : `${c.plan_code.toUpperCase()} · ${c.grant_days}天`}</span>
                        <span className={`pill ${c.status === "unused" ? "ok" : c.status === "redeemed" ? "brand" : "danger"}`}>
                          {c.status === "unused" ? "未核销" : c.status === "redeemed" ? "已核销" : "已作废"}
                        </span>
                      </div>
                      <span style={{ color: "var(--ink-3)", fontSize: 11.5 }}>
                        拿货成本 {Number(c.wholesale_cost_usdt).toFixed(2)} U{c.redeemed_by_email ? ` · 核销人：${c.redeemed_by_email}` : ""}{c.note ? ` · ${c.note}` : ""}
                      </span>
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button className="btn btn-sm" onClick={() => void copyText(c.code, "卡密已复制")}>复制</button>
                      {c.status === "unused" && (
                        <button className="btn btn-sm btn-danger" onClick={() => handleRevokeCard(c)}>作废退款</button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: Commissions & Withdrawals */}
      {tab === "finance" && (
        <div style={{ display: "grid", gap: 12 }}>
          {canCommission && (
            <div className="card" style={{ padding: 14, display: "grid", gap: 10 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                <strong style={{ fontSize: 14 }}>申请 USDT-TRC20 佣金提现</strong>
                <span className="pill ok mono">可提现：{Number(ag?.commission_balance_usdt || 0).toFixed(2)} USDT</span>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "160px 1fr auto", gap: 8, alignItems: "end" }}>
                <div>
                  <label className="field-label">提现金额（USDT）</label>
                  <input className="input mono" type="number" min={1} step="0.01" value={wdAmount} onChange={(e) => setWdAmount(e.target.value)} placeholder="如 100" />
                </div>
                <div>
                  <label className="field-label">TRC20 收款地址</label>
                  <input className="input mono" value={usdtAddr} onChange={(e) => setUsdtAddr(e.target.value)} placeholder="Txxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" />
                </div>
                <button className="btn btn-primary" disabled={wdBusy} onClick={() => void handleWithdraw()}>
                  {wdBusy ? "提交中..." : "提交提现申请"}
                </button>
              </div>
              {withdrawals.length > 0 && (
                <div style={{ display: "grid", gap: 6, marginTop: 4 }}>
                  <strong style={{ fontSize: 12.5, color: "var(--ink-2)" }}>提现记录</strong>
                  {withdrawals.map((w) => (
                    <div key={w.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6, padding: "7px 10px", borderRadius: 8, background: "var(--surface-2)", fontSize: 12 }}>
                      <span className="mono">
                        <strong>{Number(w.amount_usdt).toFixed(2)} USDT</strong> → {w.usdt_address}
                        {w.tx_hash && <span style={{ color: "var(--ok)", marginLeft: 8 }}>Tx: {w.tx_hash}</span>}
                      </span>
                      <span className={`pill ${w.status === "paid" ? "ok" : w.status === "rejected" ? "danger" : "warn"}`}>
                        {w.status === "paid" ? "已打款" : w.status === "rejected" ? "已驳回" : "待审核"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="card" style={{ padding: 14, display: "grid", gap: 8 }}>
            <strong style={{ fontSize: 14 }}>佣金与货款流水明细</strong>
            {commissions.length === 0 ? (
              <div style={{ padding: 20, textAlign: "center", color: "var(--ink-3)", fontSize: 12.5 }}>暂无财务流水</div>
            ) : (
              <div style={{ display: "grid", gap: 6 }}>
                {commissions.map((l) => (
                  <div key={l.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, padding: "8px 10px", borderRadius: 8, border: "1px solid var(--border)", fontSize: 12 }}>
                    <div>
                      <span className="pill" style={{ marginRight: 6 }}>{KIND_LABELS[l.kind] || l.kind}</span>
                      <span className="pill" style={{ marginRight: 6 }}>{l.wallet === "prepaid" ? "预存钱包" : "佣金钱包"}</span>
                      <span style={{ color: "var(--ink-2)" }}>{l.note}</span>
                    </div>
                    <div className="mono" style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <strong style={{ color: l.amount_usdt >= 0 ? "var(--ok)" : "var(--danger)" }}>
                        {l.amount_usdt >= 0 ? `+${l.amount_usdt.toFixed(2)}` : l.amount_usdt.toFixed(2)} U
                      </strong>
                      <span style={{ color: "var(--ink-3)" }}>余 {l.balance_after_usdt.toFixed(2)} U</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
