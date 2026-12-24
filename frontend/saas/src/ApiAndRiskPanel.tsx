import React, { useCallback, useEffect, useState } from "react";
import { apiRequest, type ApiProfileItem, type RiskTemplateItem } from "./api";
import type { ConfirmDialogOptions } from "./GroupsManagerView";

interface ApiAndRiskPanelProps {
  mode: "workspace" | "superadmin";
  isMobile: boolean;
  notify: (msg: string, tone?: "ok" | "warn" | "danger") => void;
  askConfirm: (opts: ConfirmDialogOptions) => void;
  onCatalogChanged?: () => void;
}

const RISK_COLORS = ["#0F6CBD", "#7C3AED", "#107C10", "#F59E0B", "#DC2626", "#0D9488"];

export const ApiAndRiskPanel: React.FC<ApiAndRiskPanelProps> = ({
  mode,
  isMobile,
  notify,
  askConfirm,
  onCatalogChanged,
}) => {
  const isSuper = mode === "superadmin";
  const apiBase = isSuper ? "/api/saas/admin/api-profiles" : "/api/saas/api-profiles";
  const riskBase = isSuper ? "/api/saas/admin/risk-templates" : "/api/saas/risk-templates";

  const [apis, setApis] = useState<ApiProfileItem[]>([]);
  const [risks, setRisks] = useState<RiskTemplateItem[]>([]);
  const [loading, setLoading] = useState(false);

  // API modal state
  const [apiModalOpen, setApiModalOpen] = useState(false);
  const [editApi, setEditApi] = useState<ApiProfileItem | null>(null);
  const [fName, setFName] = useState("");
  const [fApiId, setFApiId] = useState("");
  const [fApiHash, setFApiHash] = useState("");
  const [fDevice, setFDevice] = useState("Desktop");
  const [fSysVer, setFSysVer] = useState("Windows 10");
  const [fAppVer, setFAppVer] = useState("6.7.8 x64");
  const [fLangPack, setFLangPack] = useState("");
  const [fNote, setFNote] = useState("");
  const [fDefault, setFDefault] = useState(false);
  const [apiSaving, setApiSaving] = useState(false);

  // Risk modal state
  const [riskModalOpen, setRiskModalOpen] = useState(false);
  const [editRisk, setEditRisk] = useState<RiskTemplateItem | null>(null);
  const [rName, setRName] = useState("");
  const [rDmHour, setRDmHour] = useState(20);
  const [rDmDay, setRDmDay] = useState(100);
  const [rDmInt, setRDmInt] = useState(8);
  const [rJoinDay, setRJoinDay] = useState(35);
  const [rGmsgHour, setRGmsgHour] = useState(150);
  const [rGmsgDay, setRGmsgDay] = useState(600);
  const [rCrossInt, setRCrossInt] = useState(2);
  const [rPassive, setRPassive] = useState(true);
  const [rNote, setRNote] = useState("");
  const [rColor, setRColor] = useState("#0F6CBD");
  const [riskSaving, setRiskSaving] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [aRes, rRes] = await Promise.all([
        apiRequest<{ items: ApiProfileItem[] }>(apiBase),
        apiRequest<{ items: RiskTemplateItem[] }>(riskBase),
      ]);
      setApis(aRes.items || []);
      setRisks(rRes.items || []);
    } catch (e) {
      notify((e as Error).message || "加载 API 与风控模板失败", "danger");
    } finally {
      setLoading(false);
    }
  }, [apiBase, notify, riskBase]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  // --- API Actions ---
  const openCreateApi = () => {
    setEditApi(null);
    setFName("");
    setFApiId("");
    setFApiHash("");
    setFDevice("Desktop");
    setFSysVer("Windows 10");
    setFAppVer("6.7.8 x64");
    setFLangPack("");
    setFNote("");
    setFDefault(false);
    setApiModalOpen(true);
  };

  const openEditApi = (item: ApiProfileItem) => {
    setEditApi(item);
    setFName(item.name);
    setFApiId(String(item.api_id));
    setFApiHash(item.api_hash);
    setFDevice(item.device_model || "Desktop");
    setFSysVer(item.system_version || "");
    setFAppVer(item.app_version || "");
    setFLangPack(item.lang_pack || "");
    setFNote(item.note || "");
    setFDefault(Boolean(item.is_default));
    setApiModalOpen(true);
  };

  const handleSaveApi = async () => {
    const idNum = Number(fApiId.trim());
    if (!fName.trim() || !Number.isFinite(idNum) || idNum <= 0 || !fApiHash.trim()) {
      notify("请填写有效的配置名称、API ID 和 API Hash", "warn");
      return;
    }
    setApiSaving(true);
    try {
      const payload = {
        name: fName.trim(),
        api_id: Math.trunc(idNum),
        api_hash: fApiHash.trim(),
        device_model: fDevice.trim() || "Desktop",
        system_version: fSysVer.trim(),
        app_version: fAppVer.trim(),
        lang_pack: fLangPack.trim(),
        note: fNote.trim(),
        is_default: fDefault,
      };
      if (editApi) {
        await apiRequest(`${apiBase}/${editApi.id}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
        notify(`已更新 API 配置「${payload.name}」`, "ok");
      } else {
        await apiRequest(apiBase, {
          method: "POST",
          body: JSON.stringify(payload),
        });
        notify(`已新增${isSuper ? "系统" : "自定义"} API 配置「${payload.name}」`, "ok");
      }
      setApiModalOpen(false);
      await loadAll();
      onCatalogChanged?.();
    } catch (e) {
      notify((e as Error).message || "保存 API 配置失败", "danger");
    } finally {
      setApiSaving(false);
    }
  };

  const handleSetDefaultApi = async (item: ApiProfileItem) => {
    try {
      if (isSuper) {
        await apiRequest(`${apiBase}/${item.id}`, {
          method: "PATCH",
          body: JSON.stringify({ is_default: true }),
        });
      } else {
        await apiRequest(`${apiBase}/${item.id}/set-default`, { method: "POST" });
      }
      notify(`已将「${item.name}」设为${isSuper ? "平台全局默认" : "当前空间默认"} API`, "ok");
      await loadAll();
      onCatalogChanged?.();
    } catch (e) {
      notify((e as Error).message || "设置默认失败", "danger");
    }
  };

  const handleDeleteApi = (item: ApiProfileItem) => {
    askConfirm({
      title: `确认删除${isSuper ? "系统" : "自定义"} API 配置`,
      message: `确定删除 API 配置「${item.name}」（API ID: ${item.api_id}）吗？`,
      detail: "已导入账号保留其现有参数不受影响，后续新建/切换将不再显示该项。",
      confirmLabel: "确认删除",
      tone: "danger",
      onConfirm: async () => {
        await apiRequest(`${apiBase}/${item.id}`, { method: "DELETE" });
        notify(`已删除 API 配置「${item.name}」`, "ok");
        await loadAll();
        onCatalogChanged?.();
      },
    });
  };

  // --- Risk Template Actions ---
  const openCreateRisk = () => {
    setEditRisk(null);
    setRName("");
    setRDmHour(20);
    setRDmDay(100);
    setRDmInt(8);
    setRJoinDay(35);
    setRGmsgHour(150);
    setRGmsgDay(600);
    setRCrossInt(2);
    setRPassive(true);
    setRNote("");
    setRColor("#0F6CBD");
    setRiskModalOpen(true);
  };

  const openEditRisk = (t: RiskTemplateItem) => {
    setEditRisk(t);
    setRName(t.name);
    setRDmHour(t.dm_hour);
    setRDmDay(t.dm_day);
    setRDmInt(t.dm_interval_seconds);
    setRJoinDay(t.join_day);
    setRGmsgHour(t.gmsg_hour);
    setRGmsgDay(t.gmsg_day);
    setRCrossInt(t.cross_group_interval_seconds);
    setRPassive(t.passive_reply_unlimited);
    setRNote(t.note || "");
    setRColor(t.color || "#0F6CBD");
    setRiskModalOpen(true);
  };

  const handleSaveRisk = async () => {
    if (!rName.trim()) {
      notify("请填写风控模板名称", "warn");
      return;
    }
    setRiskSaving(true);
    try {
      const payload = {
        name: rName.trim(),
        dm_hour: Math.max(0, Number(rDmHour) || 0),
        dm_day: Math.max(0, Number(rDmDay) || 0),
        dm_interval_seconds: Math.max(0, Number(rDmInt) || 0),
        join_day: Math.max(0, Number(rJoinDay) || 0),
        gmsg_hour: Math.max(0, Number(rGmsgHour) || 0),
        gmsg_day: Math.max(0, Number(rGmsgDay) || 0),
        cross_group_interval_seconds: Math.max(0, Number(rCrossInt) || 0),
        passive_reply_unlimited: rPassive,
        note: rNote.trim(),
        color: rColor.trim() || "#0F6CBD",
      };
      if (editRisk) {
        await apiRequest(`${riskBase}/${editRisk.id}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
        notify(`已更新风控模板「${payload.name}」`, "ok");
      } else {
        await apiRequest(riskBase, {
          method: "POST",
          body: JSON.stringify(payload),
        });
        notify(`已新增${isSuper ? "系统" : "自定义"}风控模板「${payload.name}」`, "ok");
      }
      setRiskModalOpen(false);
      await loadAll();
      onCatalogChanged?.();
    } catch (e) {
      notify((e as Error).message || "保存风控模板失败", "danger");
    } finally {
      setRiskSaving(false);
    }
  };

  const handleDuplicateRisk = async (t: RiskTemplateItem) => {
    try {
      if (isSuper) {
        await apiRequest(riskBase, {
          method: "POST",
          body: JSON.stringify({
            name: `${t.name}（副本）`,
            dm_hour: t.dm_hour,
            dm_day: t.dm_day,
            dm_interval_seconds: t.dm_interval_seconds,
            join_day: t.join_day,
            gmsg_hour: t.gmsg_hour,
            gmsg_day: t.gmsg_day,
            cross_group_interval_seconds: t.cross_group_interval_seconds,
            passive_reply_unlimited: t.passive_reply_unlimited,
            note: t.note,
            color: t.color,
          }),
        });
      } else {
        await apiRequest(`${riskBase}/${t.id}/duplicate`, { method: "POST" });
      }
      notify(`已复制模板「${t.name}」，可自由编辑调整参数`, "ok");
      await loadAll();
      onCatalogChanged?.();
    } catch (e) {
      notify((e as Error).message || "复制风控模板失败", "danger");
    }
  };

  const handleDeleteRisk = (t: RiskTemplateItem) => {
    askConfirm({
      title: `确认删除${isSuper ? "系统" : "自定义"}风控模板`,
      message: `确定删除风控模板「${t.name}」吗？`,
      confirmLabel: "确认删除",
      tone: "danger",
      onConfirm: async () => {
        await apiRequest(`${riskBase}/${t.id}`, { method: "DELETE" });
        notify(`已删除风控模板「${t.name}」`, "ok");
        await loadAll();
        onCatalogChanged?.();
      },
    });
  };

  return (
    <div style={{ display: "grid", gap: 14 }}>
      {/* ==================== SECTION 1: API MANAGEMENT ==================== */}
      <div className="card" style={{ display: "grid", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <div>
            <strong style={{ fontSize: 15 }}>{isSuper ? "系统内置 API 管理（全局生效）" : "API 管理"}</strong>
            <div style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 2 }}>
              {isSuper
                ? "在此维护全站共享的系统内置 Telegram API 预设；租户端默认开箱可用且不可修改或删除。"
                : "带「系统」标识为平台内置 API（不可修改），您可点「新增 API 配置」添加自己的专属 API，并随时切换默认项。"}
            </div>
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <button className="btn btn-sm" disabled={loading} onClick={() => void loadAll()}>
              {loading ? "刷新中..." : "刷新"}
            </button>
            <button className="btn btn-sm btn-primary" onClick={openCreateApi}>
              + {isSuper ? "新增系统 API" : "新增 API 配置"}
            </button>
          </div>
        </div>

        {isMobile ? (
          <div style={{ display: "grid", gap: 8 }}>
            {apis.map((a) => {
              const canEdit = isSuper || !a.is_system;
              return (
                <div
                  key={a.id}
                  style={{
                    padding: "10px 12px",
                    borderRadius: 9,
                    background: "var(--surface-2)",
                    border: "1px solid var(--border)",
                    display: "grid",
                    gap: 5,
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                      {a.is_system && <span className="pill brand" style={{ height: 18, fontSize: 10.5 }}>系统</span>}
                      <strong>{a.name}</strong>
                    </div>
                    <button
                      type="button"
                      className={`btn btn-sm ${a.is_default ? "btn-primary" : ""}`}
                      style={{ height: 22, padding: "0 8px", fontSize: 11 }}
                      onClick={() => !a.is_default && void handleSetDefaultApi(a)}
                    >
                      {a.is_default ? "✓ 默认" : "设为默认"}
                    </button>
                  </div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-2)", wordBreak: "break-all" }}>
                    ID: <strong>{a.api_id}</strong> · {a.api_hash}
                  </div>
                  <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{a.env_summary}</div>
                  {a.note && <div style={{ fontSize: 11.5, color: "var(--ink-2)" }}>备注：{a.note}</div>}
                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 6, marginTop: 2 }}>
                    {canEdit ? (
                      <>
                        <button className="btn btn-sm" onClick={() => openEditApi(a)}>编辑</button>
                        <button className="btn btn-sm btn-danger" onClick={() => handleDeleteApi(a)}>删除</button>
                      </>
                    ) : (
                      <span className="pill" style={{ height: 20, fontSize: 10.5, color: "var(--ink-3)" }}>系统托管</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="table-box">
            <div
              className="table-row head"
              style={{ gridTemplateColumns: "1.15fr 76px 1.6fr 1.35fr 0.75fr 68px 110px" }}
            >
              <span>配置名称</span>
              <span>API ID</span>
              <span>API Hash</span>
              <span>环境</span>
              <span>备注</span>
              <span>默认</span>
              <span style={{ textAlign: "right" }}>操作</span>
            </div>
            {apis.map((a) => {
              const canEdit = isSuper || !a.is_system;
              return (
                <div
                  key={a.id}
                  className="table-row"
                  style={{ gridTemplateColumns: "1.15fr 76px 1.6fr 1.35fr 0.75fr 68px 110px" }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                    {a.is_system && (
                      <span className="pill brand" style={{ height: 18, padding: "0 6px", fontSize: 10.5, flexShrink: 0 }}>
                        系统
                      </span>
                    )}
                    <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{a.name}</strong>
                  </div>
                  <span className="mono" style={{ fontWeight: 700 }}>{a.api_id}</span>
                  <span
                    className="mono"
                    style={{ fontSize: 11.5, color: "var(--ink-2)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                    title={a.api_hash}
                  >
                    {a.api_hash}
                  </span>
                  <span
                    style={{ fontSize: 12, color: "var(--ink-2)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                    title={a.env_summary}
                  >
                    {a.env_summary}
                  </span>
                  <span style={{ fontSize: 12, color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={a.note || undefined}>
                    {a.note || "-"}
                  </span>
                  <div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={a.is_default}
                      title={a.is_default ? "当前默认 API" : "点击设为默认 API"}
                      onClick={() => !a.is_default && void handleSetDefaultApi(a)}
                      style={{
                        width: 38,
                        height: 22,
                        borderRadius: 999,
                        border: "none",
                        padding: 2,
                        cursor: a.is_default ? "default" : "pointer",
                        background: a.is_default ? "var(--brand)" : "rgba(148,163,184,0.4)",
                        display: "inline-flex",
                        alignItems: "center",
                        justifyContent: a.is_default ? "flex-end" : "flex-start",
                        transition: "background 0.18s ease",
                      }}
                    >
                      <span
                        style={{
                          width: 18,
                          height: 18,
                          borderRadius: 999,
                          background: "#fff",
                          boxShadow: "0 1px 2px rgba(0,0,0,0.22)",
                        }}
                      />
                    </button>
                  </div>
                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 5, alignItems: "center" }}>
                    {canEdit ? (
                      <>
                        <button className="btn btn-sm" style={{ height: 26, padding: "0 8px", fontSize: 11.5 }} onClick={() => openEditApi(a)}>
                          编辑
                        </button>
                        <button className="btn btn-sm btn-danger" style={{ height: 26, padding: "0 8px", fontSize: 11.5 }} onClick={() => handleDeleteApi(a)}>
                          删
                        </button>
                      </>
                    ) : (
                      <span className="pill" style={{ height: 22, fontSize: 11, color: "var(--ink-3)" }}>
                        系统托管
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* ==================== SECTION 2: RISK TEMPLATES ==================== */}
      <div className="card" style={{ display: "grid", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <div>
            <strong style={{ fontSize: 15 }}>{isSuper ? "系统风控模板管理（全局生效）" : "风控模板"}</strong>
            <div style={{ fontSize: 12, color: "var(--ink-3)", marginTop: 2 }}>
              {isSuper
                ? "调整平台内置的系统风控模板参数；所有租户的账号分组可直接绑定。"
                : "可新增、编辑、复制、删除自定义模板；系统自带模板不可修改，可一键复制后按需微调，并在账号分组里绑定。"}
            </div>
          </div>
          <button className="btn btn-sm btn-primary" onClick={openCreateRisk}>
            + {isSuper ? "新增系统风控模板" : "新增风控模板"}
          </button>
        </div>

        {isMobile ? (
          <div style={{ display: "grid", gap: 8 }}>
            {risks.map((t) => {
              const canEdit = isSuper || !t.is_system;
              return (
                <div
                  key={t.id}
                  style={{
                    padding: "10px 12px",
                    borderRadius: 9,
                    background: "var(--surface-2)",
                    border: "1px solid var(--border)",
                    borderLeft: `4px solid ${t.color || "#0F6CBD"}`,
                    display: "grid",
                    gap: 5,
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      {t.is_system && <span className="pill brand" style={{ height: 18, fontSize: 10.5 }}>系统</span>}
                      <strong>{t.name}</strong>
                    </div>
                    <span className="pill" style={{ height: 19, fontSize: 10.5 }}>
                      被动回复：{t.passive_reply_unlimited ? "不受限" : "按上限"}
                    </span>
                  </div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-2)" }}>
                    私聊 {t.dm_hour}/时 · {t.dm_day}/日 · 间隔{t.dm_interval_seconds}秒
                  </div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-2)" }}>
                    加群 {t.join_day}/日 · 群发言 {t.gmsg_hour}/时 · {t.gmsg_day}/日 · 跨群{t.cross_group_interval_seconds}秒
                  </div>
                  {t.note && <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{t.note}</div>}
                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 6, marginTop: 2 }}>
                    <button className="btn btn-sm" onClick={() => void handleDuplicateRisk(t)}>复制</button>
                    {canEdit && (
                      <>
                        <button className="btn btn-sm" onClick={() => openEditRisk(t)}>编辑</button>
                        <button className="btn btn-sm btn-danger" onClick={() => handleDeleteRisk(t)}>删除</button>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="table-box">
            <div
              className="table-row head"
              style={{ gridTemplateColumns: "1.05fr 1.3fr 74px 1.05fr 72px 76px 1.2fr 150px" }}
            >
              <span>模板名称</span>
              <span>私聊限制</span>
              <span>加群限制</span>
              <span>群发言</span>
              <span>跨群间隔</span>
              <span>被动回复</span>
              <span>备注</span>
              <span style={{ textAlign: "right" }}>操作</span>
            </div>
            {risks.map((t) => {
              const canEdit = isSuper || !t.is_system;
              return (
                <div
                  key={t.id}
                  className="table-row"
                  style={{ gridTemplateColumns: "1.05fr 1.3fr 74px 1.05fr 72px 76px 1.2fr 150px" }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
                    <span
                      style={{
                        width: 4,
                        height: 20,
                        borderRadius: 99,
                        background: t.color || "#0F6CBD",
                        flexShrink: 0,
                      }}
                    />
                    {t.is_system && (
                      <span className="pill brand" style={{ height: 18, padding: "0 5px", fontSize: 10.5, flexShrink: 0 }}>
                        系统
                      </span>
                    )}
                    <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t.name}</strong>
                  </div>
                  <span className="mono" style={{ fontSize: 12, color: "var(--ink-2)" }}>
                    {t.dm_hour}/时 · {t.dm_day}/日 · 间隔{t.dm_interval_seconds}秒
                  </span>
                  <span className="mono" style={{ fontSize: 12, color: "var(--ink-2)" }}>
                    {t.join_day}/日
                  </span>
                  <span className="mono" style={{ fontSize: 12, color: "var(--ink-2)" }}>
                    {t.gmsg_hour}/时 · {t.gmsg_day}/日
                  </span>
                  <span className="mono" style={{ fontSize: 12, color: "var(--ink-2)" }}>
                    {t.cross_group_interval_seconds}秒
                  </span>
                  <span style={{ fontSize: 12, color: t.passive_reply_unlimited ? "var(--ok)" : "var(--ink-2)" }}>
                    {t.passive_reply_unlimited ? "不受限" : "按上限"}
                  </span>
                  <span
                    style={{ fontSize: 12, color: "var(--ink-3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
                    title={t.note || undefined}
                  >
                    {t.note || "-"}
                  </span>
                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 5, alignItems: "center" }}>
                    <button
                      className="btn btn-sm"
                      style={{ height: 26, padding: "0 8px", fontSize: 11.5 }}
                      title={t.is_system && !isSuper ? "复制为自定义模板后再修改参数" : "复制一份新模板"}
                      onClick={() => void handleDuplicateRisk(t)}
                    >
                      复制
                    </button>
                    {canEdit && (
                      <>
                        <button className="btn btn-sm" style={{ height: 26, padding: "0 8px", fontSize: 11.5 }} onClick={() => openEditRisk(t)}>
                          编辑
                        </button>
                        <button className="btn btn-sm btn-danger" style={{ height: 26, padding: "0 8px", fontSize: 11.5 }} onClick={() => handleDeleteRisk(t)}>
                          删
                        </button>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* ==================== MODAL: CREATE / EDIT API PROFILE ==================== */}
      {apiModalOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 540 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>{editApi ? `编辑 API 配置：${editApi.name}` : isSuper ? "新增系统 API 配置" : "新增自定义 API 配置"}</strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setApiModalOpen(false)}>✕</button>
            </div>
            <div className="modal-body" style={{ display: "grid", gap: 10 }}>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 140px" }}>
                <div>
                  <label className="field-label">配置名称</label>
                  <input className="input" value={fName} onChange={(e) => setFName(e.target.value)} placeholder="如：我的专属 Android API" />
                </div>
                <div>
                  <label className="field-label">API ID</label>
                  <input className="input mono" type="number" value={fApiId} onChange={(e) => setFApiId(e.target.value)} placeholder="2040" />
                </div>
              </div>
              <div>
                <label className="field-label">API Hash</label>
                <input className="input mono" value={fApiHash} onChange={(e) => setFApiHash(e.target.value)} placeholder="32 位十六进制 API Hash" />
              </div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr 1fr" }}>
                <div>
                  <label className="field-label">设备型号</label>
                  <input className="input" value={fDevice} onChange={(e) => setFDevice(e.target.value)} placeholder="Samsung SM-G998B" />
                </div>
                <div>
                  <label className="field-label">系统版本</label>
                  <input className="input" value={fSysVer} onChange={(e) => setFSysVer(e.target.value)} placeholder="SDK 31 / Windows 10" />
                </div>
                <div>
                  <label className="field-label">客户端版本</label>
                  <input className="input" value={fAppVer} onChange={(e) => setFAppVer(e.target.value)} placeholder="12.7.3" />
                </div>
              </div>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "160px 1fr" }}>
                <div>
                  <label className="field-label">语言包 (可选)</label>
                  <input className="input mono" value={fLangPack} onChange={(e) => setFLangPack(e.target.value)} placeholder="android / ios / tdesktop" />
                </div>
                <div>
                  <label className="field-label">备注</label>
                  <input className="input" value={fNote} onChange={(e) => setFNote(e.target.value)} placeholder="可选备注说明" />
                </div>
              </div>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 7, fontSize: 12.5 }}>
                <input type="checkbox" checked={fDefault} onChange={(e) => setFDefault(e.target.checked)} />
                <span>设为{isSuper ? "平台全局默认" : "当前工作空间默认"} API</span>
              </label>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setApiModalOpen(false)}>取消</button>
              <button className="btn btn-primary" disabled={apiSaving} onClick={() => void handleSaveApi()}>
                {apiSaving ? "保存中..." : "保存配置"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ==================== MODAL: CREATE / EDIT RISK TEMPLATE ==================== */}
      {riskModalOpen && (
        <div className="overlay-backdrop">
          <div className="modal-panel" style={{ maxWidth: 560 }} onClick={(e) => e.stopPropagation()}>
            <div className="sheet-handle" />
            <div className="modal-head">
              <strong>{editRisk ? `编辑风控模板：${editRisk.name}` : isSuper ? "新增系统风控模板" : "新增风控模板"}</strong>
              <button className="btn btn-sm btn-ghost" onClick={() => setRiskModalOpen(false)}>✕</button>
            </div>
            <div className="modal-body" style={{ display: "grid", gap: 10 }}>
              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr auto", alignItems: "end" }}>
                <div>
                  <label className="field-label">模板名称</label>
                  <input className="input" value={rName} onChange={(e) => setRName(e.target.value)} placeholder="如：高并发老号策略" />
                </div>
                <div style={{ display: "flex", gap: 5, alignItems: "center", paddingBottom: 4 }}>
                  {RISK_COLORS.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => setRColor(c)}
                      style={{
                        width: 22,
                        height: 22,
                        borderRadius: 999,
                        background: c,
                        border: rColor === c ? "2px solid var(--ink-1)" : "2px solid transparent",
                        cursor: "pointer",
                      }}
                      title={c}
                    />
                  ))}
                </div>
              </div>

              <div style={{ fontSize: 11.5, color: "var(--ink-3)" }}>以下频控数值填 <strong>0</strong> 表示不限制：</div>

              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr 1fr" }}>
                <div>
                  <label className="field-label">私聊上限 / 小时</label>
                  <input className="input mono" type="number" min={0} value={rDmHour} onChange={(e) => setRDmHour(Number(e.target.value) || 0)} />
                </div>
                <div>
                  <label className="field-label">私聊上限 / 日</label>
                  <input className="input mono" type="number" min={0} value={rDmDay} onChange={(e) => setRDmDay(Number(e.target.value) || 0)} />
                </div>
                <div>
                  <label className="field-label">私聊间隔 (秒)</label>
                  <input className="input mono" type="number" min={0} value={rDmInt} onChange={(e) => setRDmInt(Number(e.target.value) || 0)} />
                </div>
              </div>

              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "1fr 1fr 1fr" }}>
                <div>
                  <label className="field-label">加群上限 / 日</label>
                  <input className="input mono" type="number" min={0} value={rJoinDay} onChange={(e) => setRJoinDay(Number(e.target.value) || 0)} />
                </div>
                <div>
                  <label className="field-label">群发言 / 小时</label>
                  <input className="input mono" type="number" min={0} value={rGmsgHour} onChange={(e) => setRGmsgHour(Number(e.target.value) || 0)} />
                </div>
                <div>
                  <label className="field-label">群发言 / 日</label>
                  <input className="input mono" type="number" min={0} value={rGmsgDay} onChange={(e) => setRGmsgDay(Number(e.target.value) || 0)} />
                </div>
              </div>

              <div style={{ display: "grid", gap: 9, gridTemplateColumns: "160px 1fr", alignItems: "end" }}>
                <div>
                  <label className="field-label">跨群发言间隔 (秒)</label>
                  <input className="input mono" type="number" min={0} value={rCrossInt} onChange={(e) => setRCrossInt(Number(e.target.value) || 0)} />
                </div>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 7, fontSize: 12.5, paddingBottom: 7 }}>
                  <input type="checkbox" checked={rPassive} onChange={(e) => setRPassive(e.target.checked)} />
                  <span>被动回复不受频率上限限制</span>
                </label>
              </div>

              <div>
                <label className="field-label">备注说明</label>
                <input className="input" value={rNote} onChange={(e) => setRNote(e.target.value)} placeholder="如：适合沉淀 1 个月以上的老号群发与加群" />
              </div>
            </div>
            <div className="modal-foot" style={{ justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => setRiskModalOpen(false)}>取消</button>
              <button className="btn btn-primary" disabled={riskSaving} onClick={() => void handleSaveRisk()}>
                {riskSaving ? "保存中..." : "保存模板"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
