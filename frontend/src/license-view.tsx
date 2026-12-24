import { useCallback, useEffect, useState } from "react";
import { Button, Input } from "@fluentui/react-components";
import { useI18n } from "./i18n";

type FeedbackTone = "success" | "error";

export type LicenseQuota = {
  max_running_tasks?: number;
  max_tasks?: number;
  max_accounts?: number;
  max_account_groups?: number;
  max_groups_per_task?: number;
  max_keywords_per_task?: number;
  max_customers?: number;
  max_contacts?: number;
  max_tg_resources?: number;
  max_daily_hits?: number;
  allow_group_monitor?: boolean;
  allow_active_user_collect?: boolean;
  allow_asset_group_message?: boolean;
  allow_bulk_invite?: boolean;
  max_bulk_invite_per_account?: number;
  max_bulk_invite_contacts_import?: number;
  allow_bulk_join_groups?: boolean;
  max_bulk_join_groups_per_task?: number;
  max_bulk_join_accounts_per_group?: number;
  max_bulk_join_concurrent_accounts?: number;
  max_daily_bulk_join_attempts?: number;
  max_group_engagement_targets_per_task?: number;
  max_group_engagement_targets_total?: number;
  max_daily_group_engagement_sends?: number;
  allow_group_engagement?: boolean;
  allow_group_engagement_auto_send?: boolean;
  allow_group_engagement_proactive?: boolean;
  allow_account_nurture?: boolean;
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

function formatPlanLabel(state: LicenseState | null, t: (key: string, params?: Record<string, string | number>) => string) {
  if (!state) return t("license.freePlan");
  if (state.plan === "free") return t("license.freePlan");
  if (state.plan === "pro") return t("license.proPlan");
  return state.plan_label || state.plan;
}

function formatLocaleDate(value: string) {
  if (!value) return "-";
  const trimmed = value.replace("Z", "");
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return trimmed;
  return date.toLocaleString();
}

function describeQuotaValue(value: number | boolean | undefined, t: (key: string, params?: Record<string, string | number>) => string) {
  if (value === undefined || value === null) return "-";
  if (typeof value === "boolean") return value ? t("license.open") : t("license.closed");
  if (value === 0) return t("license.unlimited");
  return value.toLocaleString();
}

const QUOTA_GROUPS: Array<{ titleKey: string; items: Array<{ key: keyof LicenseQuota; labelKey: string }> }> = [
  { titleKey: "license.coreQuota", items: [
    { key: "max_running_tasks", labelKey: "license.maxRunningTasks" },
    { key: "max_tasks", labelKey: "license.maxTasks" },
    { key: "max_accounts", labelKey: "license.maxAccounts" },
    { key: "max_account_groups", labelKey: "license.maxAccountGroups" },
    { key: "max_customers", labelKey: "license.maxCustomers" },
    { key: "max_contacts", labelKey: "license.maxContacts" },
    { key: "max_tg_resources", labelKey: "license.maxTgResources" },
  ] },
  { titleKey: "license.monitorQuota", items: [
    { key: "allow_group_monitor", labelKey: "license.taskEnabled" },
    { key: "max_groups_per_task", labelKey: "license.maxGroupsPerTask" },
    { key: "max_keywords_per_task", labelKey: "license.maxKeywordsPerTask" },
    { key: "max_daily_hits", labelKey: "license.maxDailyHits" },
  ] },
  { titleKey: "license.collectQuota", items: [
    { key: "allow_active_user_collect", labelKey: "license.taskEnabled" },
  ] },
  { titleKey: "license.groupMessageQuota", items: [
    { key: "allow_asset_group_message", labelKey: "license.taskEnabled" },
  ] },
  { titleKey: "license.bulkInviteQuota", items: [
    { key: "allow_bulk_invite", labelKey: "license.taskEnabled" },
    { key: "max_bulk_invite_per_account", labelKey: "license.maxBulkInvitePerAccount" },
    { key: "max_bulk_invite_contacts_import", labelKey: "license.maxBulkInviteContacts" },
  ] },
  { titleKey: "license.bulkJoinQuota", items: [
    { key: "allow_bulk_join_groups", labelKey: "license.taskEnabled" },
    { key: "max_bulk_join_groups_per_task", labelKey: "license.maxBulkJoinGroups" },
    { key: "max_bulk_join_accounts_per_group", labelKey: "license.maxBulkJoinAccounts" },
    { key: "max_bulk_join_concurrent_accounts", labelKey: "license.maxBulkJoinConcurrent" },
    { key: "max_daily_bulk_join_attempts", labelKey: "license.maxDailyBulkJoinAttempts" },
  ] },
  { titleKey: "license.engagementQuota", items: [
    { key: "allow_group_engagement", labelKey: "license.taskEnabled" },
    { key: "max_group_engagement_targets_per_task", labelKey: "license.maxEngagementTargetsPerTask" },
    { key: "max_group_engagement_targets_total", labelKey: "license.maxEngagementTargetsTotal" },
    { key: "max_daily_group_engagement_sends", labelKey: "license.maxDailyEngagementSends" },
    { key: "allow_group_engagement_auto_send", labelKey: "license.allowEngagementAutoSend" },
    { key: "allow_group_engagement_proactive", labelKey: "license.allowEngagementProactive" },
  ] },
  { titleKey: "license.nurtureQuota", items: [
    { key: "allow_account_nurture", labelKey: "license.taskEnabled" },
  ] },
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
  const { t } = useI18n();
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
      // Keep the last state on network errors to avoid noisy startup failures.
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
      onShowFeedback("error", t("license.enterLicenseKey"));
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
        onShowFeedback("success", t("license.activateSuccess"));
        setLicenseKeyInput("");
        await loadState();
      } else {
        onShowFeedback("error", data?.message || t("license.activateFailed"));
      }
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("license.activateFailed")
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
        onShowFeedback("success", t("license.refreshSuccess"));
      } else {
        onShowFeedback("error", data?.message || t("license.refreshFailed"));
      }
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("license.refreshFailed")
      );
    } finally {
      setRefreshing(false);
    }
  };

  const handleDeactivate = async () => {
    if (!state || state.plan === "free") return;
    if (!window.confirm(t("license.confirmDeactivate"))) {
      return;
    }
    setDeactivating(true);
    try {
      const res = await fetch(`${apiBase}/api/license/deactivate`, {
        method: "POST",
      });
      const data = await res.json();
      if (data?.ok) {
        onShowFeedback("success", t("license.deactivateSuccess"));
        if (data.state) {
          setState(data.state as LicenseState);
          onLicenseChanged?.(data.state as LicenseState);
        } else {
          await loadState();
        }
      } else {
        onShowFeedback("error", data?.message || t("license.deactivateFailed"));
      }
    } catch (exc) {
      onShowFeedback(
        "error",
        exc instanceof Error ? exc.message : t("license.deactivateFailed")
      );
    } finally {
      setDeactivating(false);
    }
  };

  const planBadgeClass = state ? PLAN_BADGE[state.plan] || "license-plan-free" : "license-plan-free";
  const aiUsage = state?.ai_usage;
  const aiLimit = aiUsage?.limit ?? state?.quota?.max_ai_requests_monthly ?? 500;
  const isAiUnlimited = aiUsage?.unlimited === true || aiLimit === 0;
  const aiUsageText = isAiUnlimited
    ? `${(aiUsage?.used || 0).toLocaleString()} / ${t("license.unlimited")}`
    : `${(aiUsage?.used || 0).toLocaleString()} / ${aiLimit.toLocaleString()}`;

  return (
    <section className="panel settings-panel license-panel">
      <div className="table-toolbar">
        <div>
          <h2>{t("license.title")}</h2>
          <p>
            {t("license.subtitle")}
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
              ? t("license.refreshing")
              : loading
                ? t("license.loading")
                : state && state.plan !== "free" && state.license_key
                  ? t("license.refreshQuota")
                  : t("license.refreshStatus")}
          </Button>
        </div>
      </div>

      <div className="license-summary">
        <div className="license-summary-card">
          <span className="license-card-label">{t("license.currentPlan")}</span>
          <strong className={`license-plan-badge ${planBadgeClass}`}>
            {formatPlanLabel(state, t)}
          </strong>
          {state?.expired && state.plan === "free" && (
            <span className="license-hint license-hint-warn">{t("license.expiredFree")}</span>
          )}
        </div>
        <div className="license-summary-card">
          <span className="license-card-label">{t("license.expiresAt")}</span>
          <strong>{state?.expires_at ? formatLocaleDate(state.expires_at) : "—"}</strong>
          {state?.days_remaining !== null && state?.days_remaining !== undefined && state.days_remaining >= 0 && (
            <span className="license-hint">{t("license.daysLeft", { days: state.days_remaining })}</span>
          )}
        </div>
        <div className="license-summary-card">
          <span className="license-card-label">{t("license.billingPeriod")}</span>
          <strong>
            {state?.billing_period
              ? state.billing_period === "monthly"
                ? t("license.monthly")
                : state.billing_period === "yearly"
                  ? t("license.yearly")
                  : state.billing_period === "quarterly"
                    ? t("license.quarterly")
                    : state.billing_period
              : "—"}
          </strong>
        </div>
        <div className="license-summary-card">
          <span className="license-card-label">{t("license.lastChecked")}</span>
          <strong>{state?.last_checked_at ? formatLocaleDate(state.last_checked_at) : "—"}</strong>
        </div>
        <div className="license-summary-card license-ai-usage-card">
          <span className="license-card-label">{t("license.aiQuota")}</span>
          <strong>{aiUsageText}</strong>
          <span className="license-hint">
            {isAiUnlimited ? t("license.unlimitedQuota") : aiUsage?.reset_at ? t("license.resetAt", { time: formatLocaleDate(aiUsage.reset_at) }) : t("license.monthlyLimit", { limit: aiLimit.toLocaleString() })}
          </span>
        </div>
      </div>

      <div className="license-quota-sections">
        {QUOTA_GROUPS.map((group) => (
          <section className="license-quota-section" key={group.titleKey}>
            <h3>{t(group.titleKey)}</h3>
            <div className="license-quota-grid">
              {group.items.map((item) => (
                <div className="license-quota-cell" key={String(item.key)}>
                  <span className="license-quota-label">{t(item.labelKey)}</span>
                  <strong>{describeQuotaValue(state?.quota?.[item.key], t)}</strong>
                </div>
              ))}
            </div>
          </section>
        ))}
      </div>

      <div className="license-actions">
        <label className="license-input-field">
          <span>{t("license.licenseKey")}</span>
          <Input
            placeholder={t("license.licensePlaceholder")}
            value={licenseKeyInput}
            onChange={(_, data) => setLicenseKeyInput(data.value)}
          />
        </label>
        <div className="license-action-buttons">
          <Button appearance="primary" onClick={() => void handleActivate()} disabled={activating}>
            {activating ? t("license.activating") : t("license.activate")}
          </Button>
          <Button onClick={() => void handleRefresh()} disabled={refreshing}>
            {refreshing ? t("license.refreshing") : t("license.refreshQuota")}
          </Button>
          {state && state.plan !== "free" && (
            <Button onClick={() => void handleDeactivate()} disabled={deactivating}>
              {deactivating ? t("license.deactivating") : t("license.deactivate")}
            </Button>
          )}
        </div>
        <div className="license-action-links">
          <a href="https://xinghe.aihop.org/pricing" target="_blank" rel="noreferrer">
            {t("license.pricing")}
          </a>
          <a href="https://t.me/Global_Acc_Hub" target="_blank" rel="noreferrer">
            {t("license.support")}
          </a>
        </div>
      </div>

      {state?.license_key && (
        <div className="license-meta">
          <div>
            <span className="license-meta-label">{t("license.licenseKey")}</span>
            <code>{state.license_key}</code>
          </div>
          <div>
            <span className="license-meta-label">{t("license.deviceId")}</span>
            <code>{state.device_id || "-"}</code>
          </div>
          <div>
            <span className="license-meta-label">{t("license.deviceCount")}</span>
            <code>{state.device_limit || 1}</code>
          </div>
        </div>
      )}
    </section>
  );
}
