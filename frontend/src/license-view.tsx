import { useCallback, useEffect, useState } from "react";
import { Button, Input } from "@fluentui/react-components";

type FeedbackTone = "success" | "error";

export type LicenseQuota = {
  max_running_tasks?: number;
  max_tasks?: number;
  max_accounts?: number;
  max_groups_per_task?: number;
  max_keywords_per_task?: number;
  max_customers?: number;
  max_contacts?: number;
  max_tg_resources?: number;
  max_ai_requests_monthly?: number;
  [key: string]: number | boolean | undefined;
};

export type LicenseState = {
  plan: string;
  plan_label: string;
  license_key: string;
  license_status: string;
  billing_period: string;
  subscription_status: string;
  device_id: string;
  device_limit: number;
  expires_at: string;
  activated_at: string;
  renewed_at: string;
  last_checked_at: string;
  quota: LicenseQuota;
  ai_usage?: {
    period?: string;
    used?: number;
    limit?: number;
    remaining?: number | null;
    unlimited?: boolean;
    reset_at?: string;
  };
  expired: boolean;
  days_remaining: number | null;
  endpoint: string;
};

const PLAN_BADGE: Record<string, string> = {
  free: "license-plan-free",
  pro: "license-plan-pro",
  team: "license-plan-team",
};

function formatLocaleDate(value: string) {
  if (!value) return "-";
  const trimmed = value.replace("Z", "");
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return trimmed;
  return date.toLocaleString();
}

function describeQuotaValue(value: number | boolean | undefined) {
  if (value === undefined || value === null) return "-";
  if (typeof value === "boolean") return value ? "开放" : "未开放";
  if (value === 0) return "不限";
  return value.toLocaleString();
}

const QUOTA_SUMMARY: Array<{ key: keyof LicenseQuota; label: string }> = [
  { key: "max_running_tasks", label: "同时运行任务" },
  { key: "max_tasks", label: "任务总数" },
  { key: "max_accounts", label: "Telegram 账号" },
  { key: "max_groups_per_task", label: "每任务目标群" },
  { key: "max_keywords_per_task", label: "每任务关键词" },
  { key: "max_customers", label: "客户库容量" },
  { key: "max_contacts", label: "联系人库容量" },
  { key: "max_tg_resources", label: "群/频道资源库" },
];

export function LicensePanel({
  apiBase,
  onShowFeedback,
  onLicenseChanged,
}: {
  apiBase: string;
  onShowFeedback: (tone: FeedbackTone, text: string) => void;
  onLicenseChanged?: (state: LicenseState) => void;
}) {
  const [state, setState] = useState<LicenseState | null>(null);
  const [loading, setLoading] = useState(false);
  const [licenseKeyInput, setLicenseKeyInput] = useState("");
  const [activating, setActivating] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [deactivating, setDeactivating] = useState(false);

  const loadState = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(`${apiBase}/api/license/status`);
      const data = await res.json();
      if (data?.state) {
        setState(data.state as LicenseState);
        onLicenseChanged?.(data.state as LicenseState);
      }
    } catch {
      // 网络异常：保持上次状态，不打扰用户
    } finally {
      setLoading(false);
    }
  }, [apiBase, onLicenseChanged]);

  useEffect(() => {
    void loadState();
  }, [loadState]);

  const handleActivate = async () => {
    const key = licenseKeyInput.trim();
    if (!key) {
      onShowFeedback("error", "请先输入授权码");
      return;
    }
    setActivating(true);
    try {
      const res = await fetch(`${apiBase}/api/license/activate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ license_key: key }),
      });
      const data = await res.json();
      if (data?.ok) {
        onShowFeedback("success", "授权激活成功");
        setLicenseKeyInput("");
        await loadState();
      } else {
        onShowFeedback("error", data?.message || "授权激活失败");
      }
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : "授权激活失败"
      );
    } finally {
      setActivating(false);
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      const res = await fetch(`${apiBase}/api/license/refresh`, {
        method: "POST",
      });
      const data = await res.json();
      if (data?.state) {
        setState(data.state as LicenseState);
        onLicenseChanged?.(data.state as LicenseState);
        onShowFeedback("success", "授权状态已刷新");
      } else {
        onShowFeedback("error", data?.message || "刷新失败");
      }
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : "刷新失败"
      );
    } finally {
      setRefreshing(false);
    }
  };

  const handleDeactivate = async () => {
    if (!state || state.plan === "free") return;
    if (!window.confirm("确认本机解绑授权并切换为免费版？数据不会被删除。")) {
      return;
    }
    setDeactivating(true);
    try {
      const res = await fetch(`${apiBase}/api/license/deactivate`, {
        method: "POST",
      });
      const data = await res.json();
      if (data?.ok) {
        onShowFeedback("success", "已解绑当前授权，已切回免费版");
        if (data.state) {
          setState(data.state as LicenseState);
          onLicenseChanged?.(data.state as LicenseState);
        } else {
          await loadState();
        }
      } else {
        onShowFeedback("error", data?.message || "解绑失败");
      }
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : "解绑失败"
      );
    } finally {
      setDeactivating(false);
    }
  };

  const planBadgeClass = state ? PLAN_BADGE[state.plan] || "license-plan-free" : "license-plan-free";
  const aiUsage = state?.ai_usage;
  const isAiUnlimited = state?.plan !== "free";
  const aiUsageText = isAiUnlimited
    ? `${(aiUsage?.used || 0).toLocaleString()} / 不限`
    : `${(aiUsage?.used || 0).toLocaleString()} / ${(aiUsage?.limit ?? state?.quota?.max_ai_requests_monthly ?? 500).toLocaleString()}`;

  return (
    <section className="panel settings-panel license-panel">
      <div className="table-toolbar">
        <div>
          <h2>版本与授权</h2>
          <p>
            免费版默认可用，限规模使用。专业版按月/季/年订阅，输入授权码即可激活；到期后会自动切回免费版，数据保留。
          </p>
        </div>
        <div className="hero-actions">
          <Button
            appearance={state && state.plan !== "free" ? "primary" : "secondary"}
            onClick={() => {
              if (state && state.plan !== "free" && state.license_key) {
                void handleRefresh();
              } else {
                void loadState();
              }
            }}
            disabled={loading || refreshing}
          >
            {refreshing
              ? "联网刷新中..."
              : loading
                ? "加载中..."
                : state && state.plan !== "free" && state.license_key
                  ? "联网刷新配额"
                  : "刷新状态"}
          </Button>
        </div>
      </div>

      <div className="license-summary">
        <div className="license-summary-card">
          <span className="license-card-label">当前版本</span>
          <strong className={`license-plan-badge ${planBadgeClass}`}>
            {state?.plan_label || "免费版"}
          </strong>
          {state?.expired && state.plan === "free" && (
            <span className="license-hint license-hint-warn">订阅已到期，已切换为免费版</span>
          )}
        </div>
        <div className="license-summary-card">
          <span className="license-card-label">到期时间</span>
          <strong>{state?.expires_at ? formatLocaleDate(state.expires_at) : "—"}</strong>
          {state?.days_remaining !== null && state?.days_remaining !== undefined && state.days_remaining >= 0 && (
            <span className="license-hint">还剩 {state.days_remaining} 天</span>
          )}
        </div>
        <div className="license-summary-card">
          <span className="license-card-label">订阅周期</span>
          <strong>
            {state?.billing_period
              ? state.billing_period === "monthly"
                ? "月付"
                : state.billing_period === "yearly"
                  ? "年付"
                  : state.billing_period === "quarterly"
                    ? "季付"
                    : state.billing_period
              : "—"}
          </strong>
        </div>
        <div className="license-summary-card">
          <span className="license-card-label">最近校验</span>
          <strong>{state?.last_checked_at ? formatLocaleDate(state.last_checked_at) : "—"}</strong>
        </div>
        <div className="license-summary-card license-ai-usage-card">
          <span className="license-card-label">本月 AI 额度</span>
          <strong>{aiUsageText}</strong>
          <span className="license-hint">
            {isAiUnlimited ? "付费版不限量" : aiUsage?.reset_at ? `${formatLocaleDate(aiUsage.reset_at)} 重置` : "每月 500 次"}
          </span>
        </div>
      </div>

      <div className="license-quota-grid">
        {QUOTA_SUMMARY.map((item) => (
          <div className="license-quota-cell" key={String(item.key)}>
            <span className="license-quota-label">{item.label}</span>
            <strong>{describeQuotaValue(state?.quota?.[item.key])}</strong>
          </div>
        ))}
      </div>

      <div className="license-actions">
        <label className="license-input-field">
          <span>授权码</span>
          <Input
            placeholder="例如 PRO-XXXX-XXXX"
            value={licenseKeyInput}
            onChange={(_, data) => setLicenseKeyInput(data.value)}
          />
        </label>
        <div className="license-action-buttons">
          <Button appearance="primary" onClick={() => void handleActivate()} disabled={activating}>
            {activating ? "激活中..." : "激活"}
          </Button>
          <Button onClick={() => void handleRefresh()} disabled={refreshing}>
            {refreshing ? "联网刷新中..." : "联网刷新配额"}
          </Button>
          {state && state.plan !== "free" && (
            <Button onClick={() => void handleDeactivate()} disabled={deactivating}>
              {deactivating ? "解绑中..." : "本机解绑"}
            </Button>
          )}
        </div>
        <div className="license-action-links">
          <a href="https://xinghe.aihop.org/pricing" target="_blank" rel="noreferrer">
            查看最新价格
          </a>
          <a href="https://t.me/Global_Acc_Hub" target="_blank" rel="noreferrer">
            联系客服
          </a>
        </div>
      </div>

      {state?.license_key && (
        <div className="license-meta">
          <div>
            <span className="license-meta-label">授权码</span>
            <code>{state.license_key}</code>
          </div>
          <div>
            <span className="license-meta-label">设备 ID</span>
            <code>{state.device_id || "-"}</code>
          </div>
          <div>
            <span className="license-meta-label">设备数</span>
            <code>{state.device_limit || 1}</code>
          </div>
        </div>
      )}
    </section>
  );
}
