from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from saas.database import configure_database
from saas.security import decrypt_secret_bytes, encrypt_secret_bytes


def test_aes256_session_encryption_roundtrip():
    raw = b"SQLite format 3\x00fake-telegram-session-payload-123456"
    cipher = encrypt_secret_bytes(raw)
    assert cipher != raw
    assert cipher[:2] == b"v1"
    assert decrypt_secret_bytes(cipher) == raw


def test_cross_platform_singbox_resolution(monkeypatch, tmp_path):
    """Verify Linux cloud servers resolve native Linux sing-box and NEVER select Windows .exe."""
    import saas.runtime.proxy_engine as pe

    monkeypatch.delenv("SAAS_SING_BOX_PATH", raising=False)
    monkeypatch.delenv("TG_FUSION_SING_BOX_PATH", raising=False)

    fake_repo = tmp_path / "repo"
    (fake_repo / "bin" / "sing-box" / "windows-x64").mkdir(parents=True)
    (fake_repo / "bin" / "sing-box" / "windows-x64" / "sing-box.exe").write_bytes(b"MZ-win-exe")
    linux_amd64 = fake_repo / "bin" / "sing-box" / "linux-amd64" / "sing-box"
    linux_amd64.parent.mkdir(parents=True)
    linux_amd64.write_bytes(b"\x7fELF-linux-amd64")
    linux_arm64 = fake_repo / "bin" / "sing-box" / "linux-arm64" / "sing-box"
    linux_arm64.parent.mkdir(parents=True)
    linux_arm64.write_bytes(b"\x7fELF-linux-arm64")

    monkeypatch.setattr(pe, "REPO_ROOT", fake_repo)
    monkeypatch.setattr(pe.shutil, "which", lambda _name: None)

    # Linux amd64 -> picks linux-amd64/sing-box (not .exe)
    monkeypatch.setattr(pe.platform, "system", lambda: "Linux")
    monkeypatch.setattr(pe.platform, "machine", lambda: "x86_64")
    resolved_amd64 = pe.resolve_cross_platform_singbox()
    assert resolved_amd64 == linux_amd64
    assert not str(resolved_amd64).endswith(".exe")

    # Linux arm64 -> picks linux-arm64/sing-box
    monkeypatch.setattr(pe.platform, "machine", lambda: "aarch64")
    resolved_arm64 = pe.resolve_cross_platform_singbox()
    assert resolved_arm64 == linux_arm64

    # Explicit SAAS_SING_BOX_PATH override takes highest priority
    custom_bin = tmp_path / "custom-sing-box"
    custom_bin.write_bytes(b"\x7fELF-custom")
    monkeypatch.setenv("SAAS_SING_BOX_PATH", str(custom_bin))
    assert pe.resolve_cross_platform_singbox() == custom_bin.resolve()


def test_plan_b_single_port_gateway_config_and_go_binary_resolution(monkeypatch, tmp_path):
    """Verify Plan B: 1 single SOCKS5 port routes N nodes by auth_user & passes sing-box check."""
    import json
    import subprocess
    import saas.runtime.proxy_engine as pe

    # 1. Deterministic compact route_id generation
    r1 = pe.make_route_id("tenant-aaa", "proxy-1", "node-hk-01")
    r2 = pe.make_route_id("tenant-aaa", "proxy-1", "node-jp-02")
    r3 = pe.make_route_id("tenant-bbb", "proxy-1", "node-hk-01")
    assert r1.startswith("r_") and len(r1) <= 24
    assert len({r1, r2, r3}) == 3

    # 2. Single-port config mounts 3 nodes onto ONE inbound port with auth_user routing
    routes = {
        r1: {"type": "socks", "server": "1.1.1.1", "server_port": 1080},
        r2: {"type": "socks", "server": "2.2.2.2", "server_port": 1080},
        r3: {"type": "socks", "server": "3.3.3.3", "server_port": 1080},
    }
    cfg = pe.build_single_port_singbox_config(18800, routes, "secret123")
    assert len(cfg["inbounds"]) == 1
    assert cfg["inbounds"][0]["listen_port"] == 18800
    assert len(cfg["inbounds"][0]["users"]) == 3
    assert len(cfg["route"]["rules"]) == 3
    assert {rule["auth_user"][0] for rule in cfg["route"]["rules"]} == {r1, r2, r3}

    # Validate generated JSON with bundled sing-box binary if present on host (both default & TUN-bypass bind_interface)
    sb_bin = pe.resolve_cross_platform_singbox()
    if sb_bin is not None:
        cfg_file = tmp_path / "single-port-check.json"
        cfg_file.write_text(json.dumps(cfg), encoding="utf-8")
        proc = subprocess.run([str(sb_bin), "check", "-c", str(cfg_file)], capture_output=True, text=True)
        assert proc.returncode == 0, f"sing-box check failed: {proc.stderr}"

        cfg_bypass = pe.build_single_port_singbox_config(18800, routes, "secret123", bind_interface="WLAN")
        assert cfg_bypass["route"]["default_interface"] == "WLAN"
        assert cfg_bypass["dns"]["final"] == "alidns"
        cfg_file2 = tmp_path / "single-port-bypass-check.json"
        cfg_file2.write_text(json.dumps(cfg_bypass), encoding="utf-8")
        proc2 = subprocess.run([str(sb_bin), "check", "-c", str(cfg_file2)], capture_output=True, text=True)
        assert proc2.returncode == 0, f"sing-box bypass check failed: {proc2.stderr}"

    # 3. Cross-platform starcore-proxy-gw binary resolution (Linux never selects .exe)
    monkeypatch.delenv("SAAS_PROXY_GW_PATH", raising=False)
    fake_repo = tmp_path / "repo-gw"
    (fake_repo / "bin" / "starcore-proxy-gw" / "windows-amd64").mkdir(parents=True)
    (fake_repo / "bin" / "starcore-proxy-gw" / "windows-amd64" / "starcore-proxy-gw.exe").write_bytes(b"MZ")
    linux_gw = fake_repo / "bin" / "starcore-proxy-gw" / "linux-amd64" / "starcore-proxy-gw"
    linux_gw.parent.mkdir(parents=True)
    linux_gw.write_bytes(b"\x7fELF")
    monkeypatch.setattr(pe, "REPO_ROOT", fake_repo)
    monkeypatch.setattr(pe.shutil, "which", lambda _name: None)
    monkeypatch.setattr(pe.platform, "system", lambda: "Linux")
    monkeypatch.setattr(pe.platform, "machine", lambda: "x86_64")
    assert pe.resolve_go_gateway_binary() == linux_gw


def test_saas_multi_tenant_isolation_uploads_ai_and_real_engines(monkeypatch, tmp_path):
    """
    End-to-end verification of:
    1. Multi-tenant user registration, login & refresh token rotation
    2. Strict tenant isolation across tasks, uploads, proxies, and encrypted AI keys
    3. Online cloud upload mode (.session AES-256 encrypted as offline sqlite_file,
       task media upload + nosniff download, CSV/TXT target list import, Knowledge Base doc upload)
    4. Real proxy test runner & tenant-isolated runtime stop/restart
    5. Task creation with attachments, toggle, and inbox AI <-> Human takeover
    """
    pg_url = os.environ.get("SAAS_TEST_PG_URL")
    db_url = pg_url or f"sqlite+aiosqlite:///{(tmp_path / 'saas_test.db').as_posix()}"
    configure_database(db_url)

    import saas.uploads as uploads_mod
    import saas.runtime.proxy_engine as proxy_eng

    uploads_mod.UPLOAD_ROOT = (tmp_path / "uploads").resolve()
    proxy_eng.SAAS_RUNTIME_ROOT = (tmp_path / "runtime").resolve()

    # Keep unit tests deterministic & fast without external network calls
    async def _fake_socks5_probe(host: str, port: int, username: str = "", password: str = ""):
        if "103.42" in host or "198.18" in host:
            return True, 58, "Telegram DC 握手成功（58ms）"
        return False, 0, "连接超时"

    async def _fake_tcp_probe(host: str, port: int, timeout: float = 5.0):
        return True, 72, "TCP 握手成功"

    async def _fake_http_probe(host: str, port: int, username: str = "", password: str = ""):
        return True, 72, 210, "Telegram 通信 72ms（握手 210ms）"

    monkeypatch.setattr(proxy_eng, "_probe_socks5_telegram", _fake_socks5_probe)
    monkeypatch.setattr(proxy_eng, "_probe_http_telegram", _fake_http_probe)
    monkeypatch.setattr(proxy_eng, "_probe_tcp", _fake_tcp_probe)

    from saas.app import create_saas_app

    app = create_saas_app()
    with TestClient(app) as client:
        # 1. Health check reports upload mode and Plan B single-port proxy gateway telemetry
        h = client.get("/api/saas/health")
        assert h.status_code == 200
        hj = h.json()
        assert hj["ok"] is True
        assert hj["upload_mode"] == "cloud_multipart"
        assert "platform" in hj and "sing_box_available" in hj
        assert "proxy_gateway_mode" in hj and "proxy_gateway_port" in hj

        # 2. Register Tenant A (with sample data) & Tenant B (blank)
        reg_a = client.post(
            "/api/saas/auth/register",
            json={
                "email": "alice@starcore.test",
                "password": "StrongPassword123!",
                "workspace_name": "Alice Team",
                "seed_sample": True,
            },
        )
        assert reg_a.status_code == 201, reg_a.text
        tok_a = reg_a.json()["access_token"]
        ref_a = reg_a.json()["refresh_token"]
        hdr_a = {"Authorization": f"Bearer {tok_a}"}

        reg_b = client.post(
            "/api/saas/auth/register",
            json={
                "email": "bob@starcore.test",
                "password": "StrongPassword123!",
                "workspace_name": "Bob Team",
                "seed_sample": False,
            },
        )
        assert reg_b.status_code == 201, reg_b.text
        tok_b = reg_b.json()["access_token"]
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        # 3. Overview includes proxy & node counts + Plan B gateway mode & plan quotas
        ov_a = client.get("/api/saas/overview", headers=hdr_a)
        assert ov_a.status_code == 200
        ps_a = ov_a.json()["proxy_summary"]
        assert ps_a["proxy_count"] == 4
        assert ps_a["manual_count"] == 3
        assert ps_a["sub_count"] == 1
        assert ps_a["nodes_total"] == 15
        assert ps_a["max_proxy_subs"] == 5
        assert ps_a["max_proxy_nodes"] == 200
        assert ps_a["gateway_port"] > 0

        # Plan B anti-abuse quota: pro plan allows at most 5 subscriptions (1 already seeded + 4 more = ok, 6th = 402)
        for idx in range(4):
            r_sub = client.post(
                "/api/saas/proxies",
                headers=hdr_a,
                json={"name": f"Sub-Quota-{idx}", "proxy_type": "订阅", "endpoint": f"sub://quota-{idx}"},
            )
            assert r_sub.status_code == 201, r_sub.text
        r_over = client.post(
            "/api/saas/proxies",
            headers=hdr_a,
            json={"name": "Sub-Quota-Over", "proxy_type": "订阅", "endpoint": "sub://quota-over"},
        )
        assert r_over.status_code == 402
        # Clean up the 4 quota-test subscriptions so subsequent assertions stay identical
        for it in client.get("/api/saas/proxies", headers=hdr_a).json()["items"]:
            if it["name"].startswith("Sub-Quota-"):
                assert client.delete(f"/api/saas/proxies/{it['id']}", headers=hdr_a).status_code == 200

        # Tenant B has 0 proxies/tasks (completely isolated from Tenant A)
        ov_b = client.get("/api/saas/overview", headers=hdr_b)
        assert ov_b.status_code == 200
        assert ov_b.json()["proxy_summary"]["proxy_count"] == 0
        assert ov_b.json()["kpis"]["total_tasks"] == 0

        # 4. Proxy runtime stop/restart is strictly superadmin-only (regular Tenant A & B both get 403!)
        assert client.post("/api/saas/proxies/runtime/stop", headers=hdr_a).status_code == 403
        assert client.post("/api/saas/proxies/runtime/restart", headers=hdr_a).status_code == 403
        assert client.post("/api/saas/proxies/runtime/stop", headers=hdr_b).status_code == 403
        assert client.post("/api/saas/proxies/runtime/restart", headers=hdr_b).status_code == 403

        # Real proxy test updates manual proxies via MTProto/TCP probes and honestly flags unrefreshed sub
        st_test = client.post("/api/saas/proxies/test-all", headers=hdr_a)
        assert st_test.status_code == 200, st_test.text
        nodes_by_short = {n["short_name"]: n for n in st_test.json()["items"]}
        assert nodes_by_short["HK-Res-01"]["latency_ms"] == 58
        assert nodes_by_short["HK-Res-01"]["status_cls"] == "ok"
        assert "请先刷新订阅" in nodes_by_short["EU 订阅池"]["last_test_result"]

        # Single proxy test endpoint + single subscription node test + test-progress endpoint
        hk_id = nodes_by_short["HK-Res-01"]["id"]
        one_test = client.post(f"/api/saas/proxies/{hk_id}/test", headers=hdr_a)
        assert one_test.status_code == 200, one_test.text
        assert one_test.json()["ok"] is True and one_test.json()["latency_ms"] == 58
        prog_res = client.get("/api/saas/proxies/test-progress", headers=hdr_a)
        assert prog_res.status_code == 200 and hk_id in prog_res.json()["items"]

        # Test subscription single-node speed-test & batch speed-test with mocked ephemeral probe
        async def _fake_ephemeral_probe(tenant_id, proxy_id, nodes, on_node_done=None):
            out = []
            for idx, n in enumerate(nodes, 1):
                nc = dict(n)
                nc["ok"] = True
                nc["latency_ms"] = 110 + idx * 15
                nc["last_error"] = ""
                out.append(nc)
                if on_node_done is not None:
                    await on_node_done(nc, idx, len(nodes), idx, 0, nc["latency_ms"])
            return out

        monkeypatch.setattr(proxy_eng.proxy_gateway, "run_ephemeral_batch_probe", _fake_ephemeral_probe)
        eu_id = nodes_by_short["EU 订阅池"]["id"]
        # Seed 2 nodes into EU sub directly via DB to test both sub-level and single-node speed-test
        import asyncio as _aio
        from sqlalchemy import update as _upd
        from saas import database as _sdb
        from saas.models import ProxyServer as _PS

        async def _seed_sub_nodes():
            async with _sdb.SessionLocal() as s:
                await s.execute(
                    _upd(_PS)
                    .where(_PS.id == eu_id)
                    .values(
                        subscription_nodes=[
                            {"node_key": "nk_hk_1", "name": "HK-01", "type": "socks", "server": "1.1.1.1", "port": 443, "ok": True, "latency_ms": 0},
                            {"node_key": "nk_jp_2", "name": "JP-02", "type": "socks", "server": "2.2.2.2", "port": 443, "ok": True, "latency_ms": 0},
                        ],
                        nodes_total=2,
                        nodes_online=2,
                    )
                )
                await s.commit()

        _aio.run(_seed_sub_nodes())
        sub_test_res = client.post(f"/api/saas/proxies/{eu_id}/test", headers=hdr_a)
        assert sub_test_res.status_code == 200, sub_test_res.text
        assert sub_test_res.json()["ok"] is True
        assert sub_test_res.json()["latency_ms"] == 132  # avg(125, 140) -> round(132.5)=132
        node_test_res = client.post(f"/api/saas/proxies/{eu_id}/nodes/test", headers=hdr_a, json={"node_key": "nk_jp_2"})
        assert node_test_res.status_code == 200, node_test_res.text
        assert node_test_res.json()["ok"] is True and node_test_res.json()["latency_ms"] == 125

        # 5. Tenant AI config encryption & strict tenant isolation
        ai_save = client.put(
            "/api/saas/ai/config",
            headers=hdr_a,
            json={
                "provider": "deepseek",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": "sk-secret-alice-1234567890",
                "system_prompt": "你是专业客服",
            },
        )
        assert ai_save.status_code == 200, ai_save.text
        assert ai_save.json()["config"]["has_api_key"] is True
        assert "sk-secret-alice" not in ai_save.json()["config"]["api_key_masked"]

        ai_get_b = client.get("/api/saas/ai/config", headers=hdr_b)
        assert ai_get_b.status_code == 200
        assert ai_get_b.json()["config"]["has_api_key"] is False

        # 6. Online Upload Mode: upload .session file -> encrypted in DB, honestly offline until verified
        up_sess = client.post(
            "/api/saas/uploads/sessions",
            headers=hdr_a,
            data={"group_name": "云端导入组"},
            files=[("files", ("85291234567.session", b"SQLite format 3\x00fake-telethon-session", "application/octet-stream"))],
        )
        assert up_sess.status_code == 200, up_sess.text
        assert up_sess.json()["imported"] == 1

        acc_list_a = client.get("/api/saas/accounts", headers=hdr_a).json()["items"]
        uploaded_acc = [a for a in acc_list_a if a["display_name"] == "85291234567"][0]
        assert uploaded_acc["has_encrypted_session"] is True
        assert uploaded_acc["session_source"] == "session_upload"
        assert uploaded_acc["session_format"] == "sqlite_file"
        assert uploaded_acc["status"] == "offline"

        # 7. Online Upload Mode: upload task media -> create task -> cross-tenant download blocked!
        up_media = client.post(
            "/api/saas/uploads/files",
            headers=hdr_a,
            data={"category": "task_media"},
            files=[("files", ("promo.png", b"\x89PNG\r\n\x1a\nfakeimg", "image/png"))],
        )
        assert up_media.status_code == 200, up_media.text
        media_id = up_media.json()["items"][0]["id"]

        dl_a = client.get(f"/api/saas/uploads/{media_id}", headers=hdr_a)
        assert dl_a.status_code == 200
        assert dl_a.headers.get("x-content-type-options") == "nosniff"
        assert dl_a.content.startswith(b"\x89PNG")

        # Tenant B CANNOT download Tenant A's file (404)
        dl_b = client.get(f"/api/saas/uploads/{media_id}", headers=hdr_b)
        assert dl_b.status_code == 404

        # Create task with full desktop-parity config & uploaded attachment, edit via PUT, read detail & records, reset runtime
        created_task = client.post(
            "/api/saas/tasks",
            headers=hdr_a,
            json={
                "kind": "asset_group_message",
                "name": "云端附件群发测试",
                "group_name": "云端导入组",
                "targets": ["@group_one", "@group_two"],
                "message_text": "Hello cloud!",
                "config": {
                    "targets": ["@group_one", "@group_two"],
                    "asset_group_message_config": {
                        "execution_mode": "goal",
                        "speed_profile": "balanced",
                        "total_success_target": 50,
                        "delivery_check_delay_seconds": 5,
                    },
                    "group_message_config": {
                        "delivery_mode": "direct",
                        "greeting_enabled": True,
                        "greeting_text": "大家好",
                        "templates": ["Hello cloud!"],
                    },
                },
                "attachment_file_ids": [media_id],
                "start_immediately": False,
            },
        )
        assert created_task.status_code == 201, created_task.text
        task_id = created_task.json()["id"]
        assert created_task.json()["attachment_file_ids"] == [media_id]
        assert created_task.json()["config"]["asset_group_message_config"]["speed_profile"] == "balanced"

        # Edit full task config via PUT + inspect GET detail/records + reset-runtime
        upd_task = client.put(
            f"/api/saas/tasks/{task_id}",
            headers=hdr_a,
            json={
                "name": "云端附件群发（已编辑）",
                "config": {
                    "targets": ["@group_one", "@group_two", "@group_three"],
                    "asset_group_message_config": {"execution_mode": "one_pass", "speed_profile": "fast"},
                },
            },
        )
        assert upd_task.status_code == 200 and upd_task.json()["name"] == "云端附件群发（已编辑）"
        assert upd_task.json()["metrics"]["groups_total"] == 3
        det_task = client.get(f"/api/saas/tasks/{task_id}", headers=hdr_a)
        assert det_task.status_code == 200 and det_task.json()["records_total"] == 0
        rec_list = client.get(f"/api/saas/tasks/{task_id}/records", headers=hdr_a)
        assert rec_list.status_code == 200 and rec_list.json()["items"] == []
        rst_task = client.post(f"/api/saas/tasks/{task_id}/reset-runtime", headers=hdr_a)
        assert rst_task.status_code == 200 and rst_task.json()["status"] == "draft"

        # Tenant B CANNOT toggle Tenant A's task
        assert client.post(f"/api/saas/tasks/{task_id}/toggle", headers=hdr_b).status_code == 404

        # Tenant B has 0 accounts with saved sessions -> starting a task honestly returns 400
        tb_task = client.post(
            "/api/saas/tasks",
            headers=hdr_b,
            json={"kind": "monitor", "name": "空账号空间任务", "start_immediately": False},
        )
        assert tb_task.status_code == 201
        start_no_tg = client.post(f"/api/saas/tasks/{tb_task.json()['id']}/toggle", headers=hdr_b)
        assert start_no_tg.status_code == 400
        assert "Telegram" in start_no_tg.json()["detail"]

        # Tenant A has proxies AND an offline .session account WITHOUT a bound proxy -> mandatory proxy binding blocks startup (400)!
        start_unbound = client.post(f"/api/saas/tasks/{task_id}/toggle", headers=hdr_a)
        assert start_unbound.status_code == 400 and "未绑定代理" in start_unbound.json()["detail"]

        # Bind one of Tenant A's enabled proxies to that .session account -> now starting task succeeds immediately (on-demand dispatch!)
        acc_list_bind = client.get("/api/saas/accounts", headers=hdr_a).json()["items"]
        sess_acc_bind = next(a for a in acc_list_bind if a.get("has_encrypted_session"))
        px_list_bind = client.get("/api/saas/proxies", headers=hdr_a).json()["items"]
        assert len(px_list_bind) >= 1
        bind_res = client.patch(
            f"/api/saas/accounts/{sess_acc_bind['id']}",
            headers=hdr_a,
            json={"proxy_id": px_list_bind[0]["id"]},
        )
        assert bind_res.status_code == 200, bind_res.text

        start_auto_dispatch = client.post(f"/api/saas/tasks/{task_id}/toggle", headers=hdr_a)
        assert start_auto_dispatch.status_code == 200, start_auto_dispatch.text
        assert start_auto_dispatch.json()["status"] == "running"
        # Pause it cleanly so background worker stops
        pause_res = client.post(f"/api/saas/tasks/{task_id}/toggle", headers=hdr_a)
        assert pause_res.status_code == 200 and pause_res.json()["status"] == "paused"

        # Active user collect startup preflight:
        # 1) No execution accounts selected -> paused with preflight_failed
        col_no_acc = client.post(
            "/api/saas/tasks",
            headers=hdr_a,
            json={
                "kind": "active_user_collect",
                "name": "采集校验测试",
                "targets": ["https://t.me/test_collect_grp"],
                "config": {"account_ids": []},
                "start_immediately": True,
            },
        )
        assert col_no_acc.status_code == 201, col_no_acc.text
        col_data = col_no_acc.json()
        assert col_data["status"] == "paused"
        assert col_data.get("preflight_failed") is True
        assert any(e.get("fix_hint") == "select_account" for e in (col_data.get("preflight_errors") or []))

        # 2) Selected execution account with encrypted session is offline -> toggle pauses with preflight_failed (go_online)
        acc_list_a = client.get("/api/saas/accounts", headers=hdr_a).json()["items"]
        sess_accs_a = [a for a in acc_list_a if a.get("has_encrypted_session")]
        assert len(sess_accs_a) >= 1
        offline_acc_id = sess_accs_a[0]["id"]
        upd_col = client.put(
            f"/api/saas/tasks/{col_data['id']}",
            headers=hdr_a,
            json={"config": {"account_ids": [offline_acc_id], "targets": ["https://t.me/test_collect_grp"]}},
        )
        assert upd_col.status_code == 200
        tog_col = client.post(f"/api/saas/tasks/{col_data['id']}/toggle", headers=hdr_a)
        assert tog_col.status_code == 200, tog_col.text
        tog_col_data = tog_col.json()
        assert tog_col_data["status"] == "paused"
        assert tog_col_data.get("preflight_failed") is True
        assert any(e.get("fix_hint") == "go_online" for e in (tog_col_data.get("preflight_errors") or []))

        # Manual group add, edit, tags CRUD, 21-rule restriction policies, batch ops & delete
        g1 = client.post(
            "/api/saas/groups",
            headers=hdr_a,
            json={"link": "@real_test_group", "title": "测试主群", "kind": "group", "language": "zh"},
        )
        assert g1.status_code == 201, g1.text
        g1_id = g1.json()["id"]
        g2 = client.post(
            "/api/saas/groups",
            headers=hdr_a,
            json={"link": "https://t.me/test_channel_demo", "title": "测试频道", "kind": "channel"},
        )
        assert g2.status_code == 201, g2.text
        g2_id = g2.json()["id"]

        # Create tag, rename tag (syncs to resources), add/remove batch tags
        t_new = client.post("/api/saas/group-tags", headers=hdr_a, json={"name": "跨境资源", "color": "#10B981"})
        assert t_new.status_code == 201, t_new.text
        t_id = t_new.json()["id"]

        bt_add = client.post(
            "/api/saas/groups/bulk-tags",
            headers=hdr_a,
            json={"group_ids": [g1_id, g2_id], "tags": ["跨境资源", "精选群"], "mode": "add"},
        )
        assert bt_add.status_code == 200 and bt_add.json()["updated"] == 2

        # Rename tag -> auto-syncs to g1/g2
        t_ren = client.patch(f"/api/saas/group-tags/{t_id}", headers=hdr_a, json={"name": "跨境精选"})
        assert t_ren.status_code == 200 and t_ren.json()["name"] == "跨境精选"

        # Single item edit
        g1_upd = client.patch(
            f"/api/saas/groups/{g1_id}",
            headers=hdr_a,
            json={"title": "测试主群（已编辑）", "permission": "禁言/受限", "note": "仅限文字"},
        )
        assert g1_upd.status_code == 200 and g1_upd.json()["title"] == "测试主群（已编辑）"
        assert "跨境精选" in g1_upd.json()["tags"]

        # Group restriction policies (21 desktop rules)
        pol_add = client.post(
            f"/api/saas/groups/{g1_id}/policies",
            headers=hdr_a,
            json={
                "rule_key": "content.text_length",
                "action": "fallback",
                "params": {"max_chars": 120},
                "note": "超过120字会被机器人删除",
            },
        )
        assert pol_add.status_code == 200 and pol_add.json()["active_policy_count"] == 1
        pol_id = pol_add.json()["manual_policies"][0]["id"]

        # Filter by tag, has_policies, and untagged
        flt_pol = client.get("/api/saas/groups?has_policies=true", headers=hdr_a).json()
        assert flt_pol["total"] == 1 and flt_pol["items"][0]["id"] == g1_id
        flt_tag = client.get("/api/saas/groups?tags=跨境精选", headers=hdr_a).json()
        assert flt_tag["total"] == 2
        assert any(tc["name"] == "跨境精选" and tc["count"] == 2 for tc in flt_tag["tag_counts"])

        # Remove policy + bulk remove tag + bulk clear profile + delete tag + bulk delete
        pol_del = client.delete(f"/api/saas/groups/{g1_id}/policies/{pol_id}", headers=hdr_a)
        assert pol_del.status_code == 200 and pol_del.json()["active_policy_count"] == 0

        bt_rm = client.post(
            "/api/saas/groups/bulk-tags",
            headers=hdr_a,
            json={"group_ids": [g2_id], "tags": ["跨境精选", "精选群"], "mode": "remove"},
        )
        assert bt_rm.status_code == 200 and bt_rm.json()["updated"] == 1

        flt_untagged = client.get("/api/saas/groups?untagged=true", headers=hdr_a).json()
        assert any(x["id"] == g2_id for x in flt_untagged["items"])

        clr_prof = client.post("/api/saas/groups/bulk-clear-profile", headers=hdr_a, json={"group_ids": [g1_id]})
        assert clr_prof.status_code == 200 and clr_prof.json()["cleared"] == 1

        assert client.delete(f"/api/saas/group-tags/{t_id}", headers=hdr_a).status_code == 200
        # Tenant B cannot delete Tenant A's groups
        assert client.delete(f"/api/saas/groups/{g1_id}", headers=hdr_b).status_code == 404
        b_del = client.post("/api/saas/groups/bulk-delete", headers=hdr_a, json={"group_ids": [g1_id, g2_id]})
        assert b_del.status_code == 200 and b_del.json()["deleted"] == 2

        # CRM: create, edit (policies/tags/stage), filter by can_message/can_invite, promote, bulk-tags & bulk-delete
        c_new = client.post(
            "/api/saas/crm",
            headers=hdr_a,
            json={
                "kind": "contact",
                "name": "测试联系人",
                "handle": "demo_lead_01",
                "language_code": "zh",
                "tags": ["高意向"],
                "can_invite": False,
                "can_invite_reason": "隐私禁止拉群",
            },
        )
        assert c_new.status_code == 201, c_new.text
        cid = c_new.json()["id"]
        assert c_new.json()["handle"] == "@demo_lead_01"
        assert c_new.json()["can_invite"] is False

        c_upd = client.patch(
            f"/api/saas/crm/{cid}",
            headers=hdr_a,
            json={
                "stage": "following",
                "tags": ["高意向", "VIP"],
                "can_message": True,
                "can_message_set": True,
                "notes": "已加备注",
            },
        )
        assert c_upd.status_code == 200 and c_upd.json()["can_message"] is True
        assert "VIP" in c_upd.json()["tags"]

        c_flt = client.get("/api/saas/crm?kind=contact&can_invite=false", headers=hdr_a).json()
        assert any(x["id"] == cid for x in c_flt["items"])
        assert c_flt["stats"]["can_invite_blocked"] >= 1

        c_prom = client.post(f"/api/saas/crm/{cid}/promote", headers=hdr_a)
        assert c_prom.status_code == 200 and c_prom.json()["kind"] == "customer"

        c_btag = client.post("/api/saas/crm/bulk-tags", headers=hdr_a, json={"ids": [cid], "tags": ["复购"], "mode": "add"})
        assert c_btag.status_code == 200 and c_btag.json()["updated"] == 1

        # Tenant B cannot edit Tenant A's CRM record
        assert client.patch(f"/api/saas/crm/{cid}", headers=hdr_b, json={"notes": "hack"}).status_code == 404
        c_bdel = client.post("/api/saas/crm/bulk-delete", headers=hdr_a, json={"ids": [cid]})
        assert c_bdel.status_code == 200 and c_bdel.json()["deleted"] == 1

        # Account Group CRUD + batch move group + smart manual proxy assign + batch delete
        ag_new = client.post(
            "/api/saas/account-groups",
            headers=hdr_a,
            json={"name": "测试养号组", "description": "新号段", "risk_policy": "conservative"},
        )
        assert ag_new.status_code == 201, ag_new.text
        ag_id = ag_new.json()["id"]

        mv_res = client.post(
            "/api/saas/accounts/bulk-move-group",
            headers=hdr_a,
            json={"account_ids": [uploaded_acc["id"]], "group_id": ag_id, "group_name": "测试养号组"},
        )
        assert mv_res.status_code == 200 and mv_res.json()["moved"] == 1

        # Rename account group -> auto-syncs member account's group_name
        ag_upd = client.patch(
            f"/api/saas/account-groups/{ag_id}",
            headers=hdr_a,
            json={"name": "欧美养号组", "description": "已改名", "risk_policy": "trusted"},
        )
        assert ag_upd.status_code == 200
        acc_after_rename = [a for a in client.get("/api/saas/accounts", headers=hdr_a).json()["items"] if a["id"] == uploaded_acc["id"]][0]
        assert acc_after_rename["group_name"] == "欧美养号组"

        # Smart assign manual proxy
        sa_res = client.post(
            "/api/saas/accounts/bulk-assign-proxy",
            headers=hdr_a,
            json={"account_ids": [uploaded_acc["id"]], "source_type": "manual"},
        )
        assert sa_res.status_code == 200 and sa_res.json()["assigned"] == 1

        # Delete account group -> relocates account safely to 默认分组 (never deletes account)
        ag_del = client.delete(f"/api/saas/account-groups/{ag_id}", headers=hdr_a)
        assert ag_del.status_code == 200 and ag_del.json()["moved_accounts"] == 1

        # Toggle per-account message notification bell + save/read AI persona + read joined groups
        bell_res = client.post(
            f"/api/saas/accounts/{uploaded_acc['id']}/message-notifications",
            headers=hdr_a,
            json={"enabled": False},
        )
        assert bell_res.status_code == 200 and bell_res.json()["message_notifications_enabled"] is False

        pers_put = client.put(
            f"/api/saas/accounts/{uploaded_acc['id']}/persona",
            headers=hdr_a,
            json={"persona": {"nickname": "阿凯", "tone": "自然克制", "expertise": "海外仓"}},
        )
        assert pers_put.status_code == 200 and pers_put.json()["persona"]["nickname"] == "阿凯"
        pers_get = client.get(f"/api/saas/accounts/{uploaded_acc['id']}/persona", headers=hdr_a)
        assert pers_get.status_code == 200 and pers_get.json()["persona"]["expertise"] == "海外仓"

        jg_res = client.get(f"/api/saas/accounts/{uploaded_acc['id']}/joined-groups", headers=hdr_a)
        assert jg_res.status_code == 200 and jg_res.json()["items"] == []

        # Asset group message target preview aggregates strictly from selected account group's AccountJoinedGroup assets
        ag_prev = client.post(
            "/api/saas/tasks/asset-group-preview",
            headers=hdr_a,
            json={"account_group_names": ["默认分组"]},
        )
        assert ag_prev.status_code == 200, ag_prev.text
        assert ag_prev.json()["selected_account_count"] >= 1
        assert ag_prev.json()["total_unique_groups"] == 0

        # Quick batch-tag by links (creates missing TgResource + registers tag catalog cleanly)
        bt_links = client.post(
            "/api/saas/groups/bulk-tags-by-links",
            headers=hdr_a,
            json={
                "items": [{"link": "@quick_tag_demo_grp", "title": "快捷打标测试群", "member_count": 320}],
                "tags": ["重点触达群"],
                "mode": "add",
            },
        )
        assert bt_links.status_code == 200 and bt_links.json()["updated"] == 1
        grp_chk = client.get("/api/saas/groups?tags=重点触达群", headers=hdr_a).json()
        assert grp_chk["total"] == 1 and grp_chk["items"][0]["link"] == "https://t.me/quick_tag_demo_grp"
        # Adding the same group via @username or uppercase URL must merge instead of duplicating
        dup_add = client.post(
            "/api/saas/groups",
            headers=hdr_a,
            json={"title": "快捷打标测试群", "link": "@Quick_Tag_Demo_Grp", "tags": ["去重验证"]},
        )
        assert dup_add.status_code == 201
        grp_chk2 = client.get("/api/saas/groups?tags=重点触达群", headers=hdr_a).json()
        assert grp_chk2["total"] == 1 and "去重验证" in grp_chk2["items"][0]["tags"]

        # Batch delete selected account
        bd_res = client.post("/api/saas/accounts/bulk-delete", headers=hdr_a, json={"account_ids": [uploaded_acc["id"]]})
        assert bd_res.status_code == 200 and bd_res.json()["deleted"] == 1

        # 8. Upload group list (.txt) & knowledge doc (.md)
        up_list = client.post(
            "/api/saas/uploads/import-list",
            headers=hdr_a,
            data={"target_kind": "groups"},
            files={"file": ("targets.txt", b"@alpha_group\nhttps://t.me/beta_group\n@alpha_group\n", "text/plain")},
        )
        assert up_list.status_code == 200
        assert up_list.json()["imported"] == 2  # deduplicated

        up_kb = client.post(
            "/api/saas/uploads/knowledge",
            headers=hdr_a,
            data={"name": "云端问答手册"},
            files={"file": ("faq.md", b"# FAQ\nQ1: Price?\nA1: 799/mo\n", "text/markdown")},
        )
        assert up_kb.status_code == 200
        assert up_kb.json()["items_count"] == 3
        kb_id = up_kb.json()["id"]

        # Create + edit + read full content_text of Knowledge Base (with tenant isolation)
        kb_edit = client.put(
            f"/api/saas/knowledge/{kb_id}",
            headers=hdr_a,
            json={"name": "云端问答手册 v2", "content_text": "# FAQ\nQ1: 价格?\nA1: 799/月\nQ2: 支持试用?\nA2: 支持\n", "is_default": True},
        )
        assert kb_edit.status_code == 200, kb_edit.text
        assert kb_edit.json()["name"] == "云端问答手册 v2"
        assert kb_edit.json()["items_count"] == 5
        assert kb_edit.json()["is_default"] is True
        assert "799/月" in kb_edit.json()["content_text"]
        assert client.put(f"/api/saas/knowledge/{kb_id}", headers=hdr_b, json={"name": "hack"}).status_code == 404

        kb_manual = client.post(
            "/api/saas/knowledge",
            headers=hdr_a,
            json={"name": "手动新建知识库", "content_text": "话术1\n话术2\n"},
        )
        assert kb_manual.status_code == 201 and kb_manual.json()["items_count"] == 2

        # Workspace reset clears all demo/business records cleanly while keeping AI config intact
        rst = client.post("/api/saas/workspace/reset", headers=hdr_a)
        assert rst.status_code == 200
        ov_after = client.get("/api/saas/overview", headers=hdr_a).json()
        assert ov_after["kpis"]["total_accounts"] == 0
        assert ov_after["kpis"]["total_tasks"] == 0
        assert ov_after["proxy_summary"]["proxy_count"] == 0
        assert client.get("/api/saas/ai/config", headers=hdr_a).json()["config"]["has_api_key"] is True

        # 9. Refresh token rotation works & revokes old token
        ref_res = client.post("/api/saas/auth/refresh", json={"refresh_token": ref_a})
        assert ref_res.status_code == 200
        assert ref_res.json()["access_token"]
        assert client.post("/api/saas/auth/refresh", json={"refresh_token": ref_a}).status_code == 401


def test_saas_admin_rbac_invites_and_support_consent(tmp_path: Path):
    """Verify Platform Admin, 3 registration modes, max_members quota, 5-tier RBAC, and customer-consented support access."""
    import asyncio
    from sqlalchemy import update
    import saas.database as saas_db
    from saas.app import create_saas_app
    from saas.models import User

    db_file = tmp_path / "saas_admin_test.sqlite3"
    saas_db.configure_database(f"sqlite+aiosqlite:///{db_file.as_posix()}")

    app = create_saas_app()
    with TestClient(app) as client:
        # 1. Register superadmin owner & regular customer owner
        sup_reg = client.post(
            "/api/saas/auth/register",
            json={"email": "boss@starcore.test", "password": "Password123!", "workspace_name": "总部空间", "seed_sample": False},
        )
        assert sup_reg.status_code == 201
        sup_hdr = {"Authorization": f"Bearer {sup_reg.json()['access_token']}"}
        sup_uid = sup_reg.json()["user"]["id"]

        cust_reg = client.post(
            "/api/saas/auth/register",
            json={"email": "cust@client.test", "password": "Password123!", "workspace_name": "客户A空间", "seed_sample": False},
        )
        assert cust_reg.status_code == 201
        cust_hdr = {"Authorization": f"Bearer {cust_reg.json()['access_token']}"}
        cust_tid = cust_reg.json()["tenant"]["id"]

        # Non-superadmin blocked 403 on admin endpoints
        assert client.get("/api/saas/admin/overview", headers=sup_hdr).status_code == 403
        assert client.get("/api/saas/admin/overview", headers=cust_hdr).status_code == 403

        # Promote boss@starcore.test to superadmin directly in DB (simulating bootstrap)
        async def _promote_super():
            async with saas_db.SessionLocal() as s:
                await s.execute(update(User).where(User.id == sup_uid).values(is_superadmin=True))
                await s.commit()

        asyncio.run(_promote_super())
        ov = client.get("/api/saas/admin/overview", headers=sup_hdr)
        assert ov.status_code == 200 and ov.json()["kpis"]["users_total"] == 2

        # 2. Switch registration mode to invite_only -> public register without code rejected, with code succeeds
        set_inv = client.put("/api/saas/admin/settings", headers=sup_hdr, json={"registration_mode": "invite_only"})
        assert set_inv.status_code == 200
        assert client.get("/api/saas/auth/register-policy").json()["mode"] == "invite_only"

        no_code = client.post(
            "/api/saas/auth/register",
            json={"email": "blocked@test.com", "password": "Password123!", "workspace_name": "无码空间", "seed_sample": False},
        )
        assert no_code.status_code == 400

        inv_gen = client.post(
            "/api/saas/admin/invites",
            headers=sup_hdr,
            json={"plan_code": "free", "grant_days": 30, "max_uses": 1, "expire_days": 7, "count": 1},
        )
        assert inv_gen.status_code == 201
        plat_code = inv_gen.json()["items"][0]["code"]

        with_code = client.post(
            "/api/saas/auth/register",
            json={"email": "freeuser@test.com", "password": "Password123!", "workspace_name": "体验空间", "invite_code": plat_code, "seed_sample": False},
        )
        assert with_code.status_code == 201
        free_hdr = {"Authorization": f"Bearer {with_code.json()['access_token']}"}
        free_tid = with_code.json()["tenant"]["id"]

        # 3. Enforce max_members quota: free plan has max_members=1 -> adding a 2nd member fails until superadmin overrides quota!
        add_over = client.post(
            "/api/saas/workspace/members",
            headers=free_hdr,
            json={"email": "sub1@test.com", "password": "Password123!", "role": "agent"},
        )
        assert add_over.status_code == 400 and "席位" in add_over.json()["detail"]

        # Superadmin overrides max_members=3 on free_tid -> now adding agent & operator succeeds!
        ov_res = client.patch(
            f"/api/saas/admin/tenants/{free_tid}",
            headers=sup_hdr,
            json={"quota_overrides": {"max_members": 3}},
        )
        assert ov_res.status_code == 200

        add_agent = client.post(
            "/api/saas/workspace/members",
            headers=free_hdr,
            json={"email": "agent1@test.com", "password": "Password123!", "role": "agent"},
        )
        assert add_agent.status_code == 201
        agent_login = client.post("/api/saas/auth/login", json={"email": "agent1@test.com", "password": "Password123!"})
        agent_hdr = {"Authorization": f"Bearer {agent_login.json()['access_token']}"}

        # 4. 5-tier RBAC check: agent CAN create CRM contact, CANNOT create tasks (403) or edit AI config (403)
        assert client.post("/api/saas/crm", headers=agent_hdr, json={"name": "客服录客户", "handle": "@lead_a"}).status_code == 201
        assert client.post("/api/saas/tasks", headers=agent_hdr, json={"kind": "monitor", "name": "越权任务"}).status_code == 403
        assert client.put("/api/saas/ai/config", headers=agent_hdr, json={"provider": "deepseek"}).status_code == 403

        # 5. Customer-Consented Support Access: blocked 403 without consent -> allowed after owner grant -> immediately 403 after revoke!
        enter_no_consent = client.post("/api/saas/admin/support/enter", headers=sup_hdr, json={"tenant_id": cust_tid})
        assert enter_no_consent.status_code == 403

        grant_res = client.post(
            "/api/saas/workspace/support-grants",
            headers=cust_hdr,
            json={"duration_hours": 2, "mode": "readonly", "reason": "请帮查代理日志"},
        )
        assert grant_res.status_code == 201
        grant_id = grant_res.json()["id"]

        enter_ok = client.post("/api/saas/admin/support/enter", headers=sup_hdr, json={"tenant_id": cust_tid})
        assert enter_ok.status_code == 200
        supp_hdr = {"Authorization": f"Bearer {enter_ok.json()['support_access_token']}"}

        # Read works in readonly support session, write is blocked 403!
        assert client.get("/api/saas/overview", headers=supp_hdr).status_code == 200
        assert client.post("/api/saas/groups", headers=supp_hdr, json={"link": "@forbidden"}).status_code == 403

        # Customer revokes grant -> support token immediately returns 403 on next request!
        assert client.post(f"/api/saas/workspace/support-grants/{grant_id}/revoke", headers=cust_hdr).status_code == 200
        assert client.get("/api/saas/overview", headers=supp_hdr).status_code == 403

        # 6. Banning user immediately blocks their active token
        agent_uid = add_agent.json()["member"]["user_id"]
        assert client.patch(f"/api/saas/admin/users/{agent_uid}", headers=sup_hdr, json={"is_active": False, "disabled_reason": "违规"}).status_code == 200
        assert client.get("/api/saas/auth/me", headers=agent_hdr).status_code == 401

        # 7. Superadmin System Proxy: visible out-of-the-box to other tenants, naturally masked, read-only for tenants
        sp_create = client.post(
            "/api/saas/admin/system-proxies",
            headers=sup_hdr,
            json={
                "name": "平台内置高速专线",
                "proxy_type": "SOCKS5",
                "endpoint": "198.51.100.77:10808",
                "username": "secret_user",
                "password": "secret_pass",
                "enabled": True,
            },
        )
        assert sp_create.status_code == 201, sp_create.text
        sp_id = sp_create.json()["item"]["id"]
        # Superadmin sees full unmasked endpoint
        adm_sp = client.get("/api/saas/admin/system-proxies", headers=sup_hdr)
        assert adm_sp.status_code == 200
        assert any(x["id"] == sp_id and x["endpoint"] == "198.51.100.77:10808" for x in adm_sp.json()["items"])

        # Customer tenant sees system proxy out-of-the-box with is_system=True and sensitive IP/port naturally masked!
        cust_px = client.get("/api/saas/proxies", headers=cust_hdr)
        assert cust_px.status_code == 200
        sys_items = [x for x in cust_px.json()["items"] if x["id"] == sp_id]
        assert len(sys_items) == 1
        assert sys_items[0]["is_system"] is True
        assert "198.51.100.77" not in sys_items[0]["endpoint"]
        assert "10808" not in sys_items[0]["endpoint"]

        # Customer tenant CANNOT delete, refresh, or test system proxy (403)
        assert client.delete(f"/api/saas/proxies/{sp_id}", headers=cust_hdr).status_code == 403
        assert client.post(f"/api/saas/proxies/{sp_id}/refresh", headers=cust_hdr).status_code == 403
        assert client.post(f"/api/saas/proxies/{sp_id}/test", headers=cust_hdr).status_code == 403

        # Superadmin CAN stop/restart proxy gateway, while regular tenant gets 403
        assert client.post("/api/saas/proxies/runtime/stop", headers=cust_hdr).status_code == 403
        assert client.post("/api/saas/proxies/runtime/restart", headers=cust_hdr).status_code == 403
        st_sup_stop = client.post("/api/saas/proxies/runtime/stop", headers=sup_hdr)
        assert st_sup_stop.status_code == 200 and st_sup_stop.json()["status"] == "stopped"
        st_sup_restart = client.post("/api/saas/proxies/runtime/restart", headers=sup_hdr)
        assert st_sup_restart.status_code == 200 and st_sup_restart.json()["raw_status"] == "running"

        # Superadmin CAN configure & trigger system proxy background auto-probe, regular tenant gets 403
        assert client.put("/api/saas/admin/system-proxies/probe-config", headers=cust_hdr, json={"enabled": False, "interval_minutes": 15}).status_code == 403
        pc_upd = client.put(
            "/api/saas/admin/system-proxies/probe-config",
            headers=sup_hdr,
            json={"enabled": True, "interval_minutes": 15},
        )
        assert pc_upd.status_code == 200 and pc_upd.json()["probe_config"] == {"enabled": True, "interval_minutes": 15}
        adm_sp2 = client.get("/api/saas/admin/system-proxies", headers=sup_hdr)
        assert adm_sp2.status_code == 200 and adm_sp2.json()["probe_config"]["interval_minutes"] == 15
        assert "probe_status" in adm_sp2.json()

        # Superadmin can cleanly delete system proxy
        assert client.delete(f"/api/saas/admin/system-proxies/{sp_id}", headers=sup_hdr).status_code == 200

        # 8. Built-in System API Profiles (7) & Risk Templates (4): read-only for tenants, customizable + superadmin CRUD
        apis_cust = client.get("/api/saas/api-profiles", headers=cust_hdr)
        assert apis_cust.status_code == 200
        api_items = apis_cust.json()["items"]
        assert len(api_items) >= 7
        sys_api = next(x for x in api_items if x["is_system"])
        # System API hash must be masked in regular workspace view, while superadmin sees full hash
        assert "•" in sys_api["api_hash"] and len(sys_api["api_hash"]) < 24
        adm_apis = client.get("/api/saas/admin/api-profiles", headers=sup_hdr).json()["items"]
        adm_sys_api = next(x for x in adm_apis if x["id"] == sys_api["id"])
        assert "•" not in adm_sys_api["api_hash"] and len(adm_sys_api["api_hash"]) >= 24
        # Customer CANNOT modify or delete system API (403), CAN set default & add own custom API
        assert client.patch(f"/api/saas/api-profiles/{sys_api['id']}", headers=cust_hdr, json={"name": "篡改"}).status_code == 403
        assert client.delete(f"/api/saas/api-profiles/{sys_api['id']}", headers=cust_hdr).status_code == 403
        assert client.post(f"/api/saas/api-profiles/{sys_api['id']}/set-default", headers=cust_hdr).status_code == 200
        my_api = client.post(
            "/api/saas/api-profiles",
            headers=cust_hdr,
            json={"name": "我的专属 API", "api_id": 998877, "api_hash": "abcdef1234567890abcdef1234567890"},
        )
        assert my_api.status_code == 201 and my_api.json()["item"]["is_system"] is False
        my_api_id = my_api.json()["item"]["id"]
        assert client.patch(f"/api/saas/api-profiles/{my_api_id}", headers=cust_hdr, json={"note": "已更新"}).status_code == 200
        assert client.delete(f"/api/saas/api-profiles/{my_api_id}", headers=cust_hdr).status_code == 200

        risks_cust = client.get("/api/saas/risk-templates", headers=cust_hdr)
        assert risks_cust.status_code == 200
        risk_items = risks_cust.json()["items"]
        assert len(risk_items) >= 4
        sys_risk = next(x for x in risk_items if x["is_system"] and x["key"] == "trusted")
        assert sys_risk["dm_day"] >= 100 and sys_risk["join_day"] >= 35  # aggressively tuned!
        # Customer CANNOT edit/delete system risk template (403), CAN duplicate & edit/delete own copy
        assert client.patch(f"/api/saas/risk-templates/{sys_risk['id']}", headers=cust_hdr, json={"dm_day": 999}).status_code == 403
        assert client.delete(f"/api/saas/risk-templates/{sys_risk['id']}", headers=cust_hdr).status_code == 403
        dup_risk = client.post(f"/api/saas/risk-templates/{sys_risk['id']}/duplicate", headers=cust_hdr)
        assert dup_risk.status_code == 201 and dup_risk.json()["item"]["is_system"] is False
        dup_id = dup_risk.json()["item"]["id"]
        assert client.patch(f"/api/saas/risk-templates/{dup_id}", headers=cust_hdr, json={"name": "自定激进版", "dm_day": 250}).status_code == 200
        assert client.delete(f"/api/saas/risk-templates/{dup_id}", headers=cust_hdr).status_code == 200

        # Superadmin CAN update system API & system risk template
        assert client.patch(f"/api/saas/admin/api-profiles/{sys_api['id']}", headers=sup_hdr, json={"note": "超管备注"}).status_code == 200
        assert client.patch(f"/api/saas/admin/risk-templates/{sys_risk['id']}", headers=sup_hdr, json={"join_day": 60}).status_code == 200

        # 9. Bulk Invite CRM tag/invitable filter, batch export & startup preflight validation
        c1 = client.post(
            "/api/saas/crm",
            headers=cust_hdr,
            json={"name": "高意向客户", "handle": "@invite_vip1", "kind": "customer", "tags": ["高意向", "跨境"]},
        )
        assert c1.status_code == 201, c1.text
        c2 = client.post(
            "/api/saas/crm",
            headers=cust_hdr,
            json={"name": "隐私受限号", "handle": "@invite_blocked", "kind": "contact", "tags": ["高意向"]},
        )
        assert c2.status_code == 201, c2.text
        c2_id = c2.json()["id"]
        assert client.patch(
            f"/api/saas/crm/{c2_id}",
            headers=cust_hdr,
            json={"can_invite": False, "can_invite_reason": "对方隐私限制"},
        ).status_code == 200

        crm_inv = client.get("/api/saas/crm?can_invite=not_blocked&tag=高意向", headers=cust_hdr)
        assert crm_inv.status_code == 200, crm_inv.text
        crm_inv_data = crm_inv.json()
        assert [it["handle"] for it in crm_inv_data["items"]] == ["@invite_vip1"]
        assert any(t["name"] == "高意向" for t in crm_inv_data["available_tags"])

        exp_res = client.post(
            "/api/saas/tasks/bulk-invite-crm-export",
            headers=cust_hdr,
            json={"kind": "all", "tag": "高意向", "can_invite": "not_blocked", "require_username": True, "limit": 50},
        )
        assert exp_res.status_code == 200, exp_res.text
        assert exp_res.json()["handles"] == ["@invite_vip1"]

        # Bulk invite preflight blocks startup when missing group_link/contact_list or channel creator
        bi_empty = client.post(
            "/api/saas/tasks",
            headers=cust_hdr,
            json={
                "kind": "bulk_invite",
                "name": "空参数批量邀请",
                "config": {
                    "target_kind": "channel",
                    "group_link": "",
                    "contact_list": [],
                    "account_prepare_strategy": "sliding_admin_pool",
                },
                "start_immediately": True,
            },
        )
        assert bi_empty.status_code == 201, bi_empty.text
        bi_data = bi_empty.json()
        assert bi_data["status"] == "paused"
        assert bi_data["preflight_failed"] is True
        err_hints = {e.get("fix_hint") for e in (bi_data.get("preflight_errors") or [])}
        assert {"config_target", "pick_contacts", "pick_creator", "pick_pool"}.issubset(err_hints)

        # 10. Single explicit /accounts/{id}/online & concurrent /accounts/bulk-online
        acc_up = client.post(
            "/api/saas/uploads/sessions",
            headers=cust_hdr,
            data={"group_name": "测试组"},
            files=[
                ("files", ("85290001111.session", b"SQLite format 3\x00fake-1", "application/octet-stream")),
                ("files", ("85290002222.session", b"SQLite format 3\x00fake-2", "application/octet-stream")),
            ],
        )
        assert acc_up.status_code == 200 and acc_up.json()["imported"] == 2
        cust_accs = client.get("/api/saas/accounts", headers=cust_hdr).json()["items"]
        aid_list = [a["id"] for a in cust_accs[:2]]
        # Explicit offline call on offline account is idempotent & returns ok=True
        off_one = client.post(f"/api/saas/accounts/{aid_list[0]}/online", headers=cust_hdr, json={"online": False})
        assert off_one.status_code == 200 and off_one.json()["status"] == "offline"
        # Concurrent bulk-online (offline mode) runs with bounded concurrency and preserves order
        bulk_off = client.post(
            "/api/saas/accounts/bulk-online",
            headers=cust_hdr,
            json={"account_ids": aid_list, "online": False, "concurrency": 5},
        )
        assert bulk_off.status_code == 200, bulk_off.text
        bo = bulk_off.json()
        assert bo["succeeded"] == 2 and bo["failed"] == 0 and bo["concurrency"] == 2
        assert [r["account_id"] for r in bo["results"]] == aid_list

        # 11. Account Nurture startup preflight & rich continuous telemetry metrics
        nur_bad = client.post(
            "/api/saas/tasks",
            headers=cust_hdr,
            json={
                "kind": "account_nurture",
                "name": "空配置养号",
                "config": {
                    "nurture_strategy": "moderate",
                    "nurture_online_batch_size": 10,
                    "nurture_online_duration_minutes": 30,
                    "nurture_group_source": "target_pool",
                    "account_group_ids": [],
                    "targets": [],
                    "nurture_actions_config": {
                        "read_messages": False,
                        "react_to_messages": False,
                        "send_message_to_group": False,
                        "reply_to_group_messages": False,
                        "join_group": False,
                    },
                },
                "start_immediately": True,
            },
        )
        assert nur_bad.status_code == 201, nur_bad.text
        nd = nur_bad.json()
        assert nd["status"] == "paused"
        assert nd["preflight_failed"] is True
        nur_hints = {e.get("fix_hint") for e in (nd.get("preflight_errors") or [])}
        assert {"pick_actions", "pick_account_groups", "pick_targets"}.issubset(nur_hints)
        assert "replies_sent" in nd["metrics"] and "batch_total" in nd["metrics"] and "online_accounts" in nd["metrics"]


def test_commercial_cards_dual_mode_agents_and_ops(tmp_path: Path):
    """End-to-end test for license cards, dual-mode agents, commissions, withdrawals, tiered proxies, announcements & expiry guard."""
    import asyncio
    from datetime import timedelta
    from sqlalchemy import update
    import saas.database as saas_db
    from saas.app import create_saas_app
    from saas.models import Subscription, User, utcnow

    db_file = tmp_path / "saas_commerce_test.sqlite3"
    saas_db.configure_database(f"sqlite+aiosqlite:///{db_file.as_posix()}")

    app = create_saas_app()
    with TestClient(app) as client:
        # 1. Bootstrap superadmin + agent user
        sup = client.post(
            "/api/saas/auth/register",
            json={"email": "boss@commerce.test", "password": "Password123!", "workspace_name": "平台总部", "seed_sample": False},
        )
        assert sup.status_code == 201
        sup_hdr = {"Authorization": f"Bearer {sup.json()['access_token']}"}
        sup_uid = sup.json()["user"]["id"]

        ag_user = client.post(
            "/api/saas/auth/register",
            json={"email": "partner@channel.test", "password": "Password123!", "workspace_name": "代理自用空间", "seed_sample": False},
        )
        assert ag_user.status_code == 201
        ag_hdr = {"Authorization": f"Bearer {ag_user.json()['access_token']}"}

        async def _promote():
            async with saas_db.SessionLocal() as s:
                await s.execute(update(User).where(User.id == sup_uid).values(is_superadmin=True))
                await s.commit()

        asyncio.run(_promote())

        # Verify default plans include USDT pricing and enterprise tier
        plans_res = client.get("/api/saas/admin/plans", headers=sup_hdr)
        assert plans_res.status_code == 200
        plans_map = {p["code"]: p for p in plans_res.json()["items"]}
        assert "enterprise" in plans_map and plans_map["pro"]["price_usdt"] == 59.0

        # 2. Create dual-mode agent & top up prepaid balance
        create_ag = client.post(
            "/api/saas/admin/agents",
            headers=sup_hdr,
            json={
                "email": "partner@channel.test",
                "name": "金牌渠道A",
                "mode": "both",
                "first_order_rate": 0.30,
                "renewal_rate": 0.20,
                "wholesale_discount": 0.60,
                "support_contact": "@GoldAgent88",
            },
        )
        assert create_ag.status_code == 201, create_ag.text
        agent_id = create_ag.json()["id"]

        topup = client.post(
            f"/api/saas/admin/agents/{agent_id}/topup",
            headers=sup_hdr,
            json={"amount_usdt": 200.0, "tx_hash": "tx_topup_001", "note": "首充拿货预存"},
        )
        assert topup.status_code == 200 and abs(topup.json()["prepaid_balance_usdt"] - 200.0) < 0.01

        # Agent sees is_agent=True on /me, blocked from superadmin APIs
        ag_me = client.get("/api/saas/auth/me", headers=ag_hdr).json()
        assert ag_me["user"]["is_agent"] is True
        assert client.get("/api/saas/admin/overview", headers=ag_hdr).status_code == 403

        # 3. Agent self-generates 2 wholesale register cards (pro 30d -> 59 * 0.60 = 35.4U each) & revokes 1 -> refunded!
        gen_ws = client.post(
            "/api/saas/agent/cards/generate",
            headers=ag_hdr,
            json={"card_type": "register", "plan_code": "pro", "grant_days": 30, "count": 2, "note": "批发出货"},
        )
        assert gen_ws.status_code == 201, gen_ws.text
        ws_cards = gen_ws.json()["items"]
        assert len(ws_cards) == 2
        assert abs(gen_ws.json()["prepaid_balance_usdt"] - (200.0 - 70.8)) < 0.05

        rev = client.post(f"/api/saas/agent/cards/{ws_cards[1]['id']}/revoke", headers=ag_hdr)
        assert rev.status_code == 200 and abs(rev.json()["refund_usdt"] - 35.4) < 0.05
        assert abs(rev.json()["prepaid_balance_usdt"] - (200.0 - 35.4)) < 0.05

        # 4. Enforce invite_only mode -> customer registers with agent's wholesale register card
        assert client.put("/api/saas/admin/settings", headers=sup_hdr, json={"registration_mode": "invite_only"}).status_code == 200
        cust_reg = client.post(
            "/api/saas/auth/register",
            json={
                "email": "buyer1@shop.test",
                "password": "Password123!",
                "workspace_name": "电商增长部",
                "invite_code": ws_cards[0]["code"],
                "seed_sample": False,
            },
        )
        assert cust_reg.status_code == 201, cust_reg.text
        cust_hdr = {"Authorization": f"Bearer {cust_reg.json()['access_token']}"}
        cust_tid = cust_reg.json()["tenant"]["id"]

        # Customer sees agent's custom support_contact on /me
        cust_me = client.get("/api/saas/auth/me", headers=cust_hdr).json()
        assert cust_me["support_info"]["source"] == "agent"
        assert cust_me["support_info"]["support_contact"] == "@GoldAgent88"

        # Agent sees attributed customer metadata only (zero email/accounts/sessions exposure)
        ag_custs = client.get("/api/saas/agent/customers", headers=ag_hdr).json()["items"]
        assert len(ag_custs) == 1
        assert ag_custs[0]["name"] == "电商增长部"
        assert "accounts" not in ag_custs[0] and "sessions" not in ag_custs[0] and "email" not in ag_custs[0]

        # 5. Superadmin generates a direct renewal card + add-on quota card -> customer redeems both
        gen_rnw = client.post(
            "/api/saas/admin/cards/generate",
            headers=sup_hdr,
            json={"card_type": "renew", "plan_code": "pro", "grant_days": 30, "face_value_usdt": 59.0, "count": 1},
        )
        assert gen_rnw.status_code == 201
        rnw_code = gen_rnw.json()["items"][0]["code"]

        gen_add = client.post(
            "/api/saas/admin/cards/generate",
            headers=sup_hdr,
            json={
                "card_type": "addon",
                "grant_days": 30,
                "addon_accounts": 20,
                "addon_tasks": 5,
                "addon_members": 2,
                "face_value_usdt": 25.0,
                "count": 1,
            },
        )
        assert gen_add.status_code == 201
        add_code = gen_add.json()["items"][0]["code"]

        r1 = client.post("/api/saas/workspace/redeem-card", headers=cust_hdr, json={"code": rnw_code})
        assert r1.status_code == 200, r1.text
        r2 = client.post("/api/saas/workspace/redeem-card", headers=cust_hdr, json={"code": add_code})
        assert r2.status_code == 200, r2.text

        # Verify add-on quotas took effect on /me (pro 50 + 20 = 70 accounts, 10 + 5 = 15 tasks)
        cust_me2 = client.get("/api/saas/auth/me", headers=cust_hdr).json()
        assert cust_me2["subscription"]["extra_accounts"] == 20
        assert cust_me2["subscription"]["max_accounts"] == 70
        assert cust_me2["subscription"]["max_running_tasks"] == 15

        # 6. Superadmin records a manual USDT upgrade order (169U -> team) -> auto-credits renewal commission
        man_ord = client.post(
            "/api/saas/admin/orders/manual",
            headers=sup_hdr,
            json={
                "tenant_id": cust_tid,
                "order_type": "upgrade",
                "plan_code": "team",
                "grant_days": 30,
                "amount_usdt": 169.0,
                "pay_method": "usdt_trc20",
                "tx_hash": "tx_buyer_upgrade_169",
            },
        )
        assert man_ord.status_code == 201, man_ord.text

        # Agent earned commissions on: renew card (59*0.20 = 11.8U), addon (25*0.20 = 5.0U), upgrade (169*0.20 = 33.8U) => >=50U
        ag_ov = client.get("/api/saas/agent/overview", headers=ag_hdr).json()
        assert ag_ov["agent"]["commission_balance_usdt"] >= 50.0
        comm_before = ag_ov["agent"]["commission_balance_usdt"]

        # 7. Agent submits two withdrawals: one approved, one rejected (refunded)
        w1 = client.post(
            "/api/saas/agent/withdrawals",
            headers=ag_hdr,
            json={"amount_usdt": 20.0, "usdt_address": "TAgentWallet1111111111111111111111"},
        )
        assert w1.status_code == 201, w1.text
        w2 = client.post(
            "/api/saas/agent/withdrawals",
            headers=ag_hdr,
            json={"amount_usdt": 10.0, "usdt_address": "TAgentWallet1111111111111111111111"},
        )
        assert w2.status_code == 201, w2.text

        app_w = client.post(
            f"/api/saas/admin/withdrawals/{w1.json()['id']}/process",
            headers=sup_hdr,
            json={"action": "approve", "tx_hash": "tx_payout_20", "admin_note": "已打款"},
        )
        assert app_w.status_code == 200 and app_w.json()["status"] == "paid"

        rej_w = client.post(
            f"/api/saas/admin/withdrawals/{w2.json()['id']}/process",
            headers=sup_hdr,
            json={"action": "reject", "admin_note": "地址核对中"},
        )
        assert rej_w.status_code == 200 and rej_w.json()["status"] == "rejected"

        ag_ov2 = client.get("/api/saas/agent/overview", headers=ag_hdr).json()
        assert abs(ag_ov2["agent"]["commission_balance_usdt"] - (comm_before - 20.0)) < 0.05

        # 8. Superadmin ops: Announcements, Backup Domains, System Health & Tiered System Proxy
        ann = client.post(
            "/api/saas/admin/announcements",
            headers=sup_hdr,
            json={"title": "系统维护通知", "content": "今晚节点例行优化", "level": "warn", "display_mode": "banner"},
        )
        assert ann.status_code == 201
        ops_put = client.put(
            "/api/saas/admin/operations-settings",
            headers=sup_hdr,
            json={"support_contact": "@OfficialSupport", "backup_domains": ["https://backup1.starcore.example"]},
        )
        assert ops_put.status_code == 200
        cust_me3 = client.get("/api/saas/auth/me", headers=cust_hdr).json()
        assert len(cust_me3["announcements"]) == 1 and cust_me3["announcements"][0]["title"] == "系统维护通知"
        assert "https://backup1.starcore.example" in cust_me3["support_info"]["backup_domains"]

        health = client.get("/api/saas/admin/system-health", headers=sup_hdr)
        assert health.status_code == 200
        hd = health.json()
        assert "host" in hd and "ram_percent" in hd["host"] and "top_tenants" in hd

        # Plan-tiered system proxy: visible to team customer, hidden from pro agent workspace!
        sp = client.post(
            "/api/saas/admin/system-proxies",
            headers=sup_hdr,
            json={
                "name": "团队独享专线",
                "proxy_type": "SOCKS5",
                "endpoint": "10.99.88.77:1080",
                "enabled": True,
                "allowed_plans": ["team", "enterprise"],
            },
        )
        assert sp.status_code == 201, sp.text
        team_proxies = client.get("/api/saas/proxies", headers=cust_hdr).json()["items"]
        pro_proxies = client.get("/api/saas/proxies", headers=ag_hdr).json()["items"]
        assert any(p["name"] == "团队独享专线" for p in team_proxies)
        assert not any(p["name"] == "团队独享专线" for p in pro_proxies)

        # 9. Expired subscription blocks task startup with HTTP 402 & expiry sweeper runs cleanly
        async def _expire_cust():
            async with saas_db.SessionLocal() as s:
                await s.execute(
                    update(Subscription)
                    .where(Subscription.tenant_id == cust_tid)
                    .values(current_period_end=utcnow() - timedelta(days=5))
                )
                await s.commit()

        asyncio.run(_expire_cust())
        blocked_task = client.post(
            "/api/saas/tasks",
            headers=cust_hdr,
            json={"kind": "monitor", "name": "到期拦截测试", "config": {}, "start_immediately": True},
        )
        assert blocked_task.status_code == 402, blocked_task.text

        sweep = client.post("/api/saas/admin/expiry-sweep", headers=sup_hdr)
        assert sweep.status_code == 200 and sweep.json()["ok"] is True


def test_system_vs_custom_ai_config_and_token_quota_billing(monkeypatch, tmp_path):
    """
    Verify dual-mode AI configuration & quota billing:
    1. Superadmin manages platform system AI (encrypted key, display_name, allowed_plans, test).
    2. Tenant in 'system' mode consumes platform AI & deducts tokens from monthly_ai_tokens quota,
       and is blocked once monthly quota is exhausted.
    3. Tenant in 'custom' mode uses their own API key, is NOT blocked by exhausted quota,
       and NEVER increments Subscription.ai_tokens_used.
    4. Superadmin can reset tenant monthly AI token usage.
    """
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'saas_ai_quota.db').as_posix()}"
    configure_database(db_url)

    import asyncio
    from sqlalchemy import update
    import saas.database as saas_db
    import saas.runtime.ai_engine as ai_eng
    from saas.app import create_saas_app
    from saas.models import User

    calls: list[dict] = []

    async def _fake_llm(*, base_url, api_key, model, messages, max_tokens=400, temperature=0.6, timeout=30.0):
        calls.append({"base_url": base_url, "api_key": api_key, "model": model})
        return f"OK from {model}", 600

    monkeypatch.setattr(ai_eng, "call_openai_compatible", _fake_llm)

    app = create_saas_app()
    with TestClient(app) as client:
        sup = client.post(
            "/api/saas/auth/register",
            json={"email": "admin-ai@starcore.test", "password": "StrongPassword123!", "workspace_name": "Admin WS"},
        )
        assert sup.status_code == 201, sup.text
        sup_hdr = {"Authorization": f"Bearer {sup.json()['access_token']}"}
        sup_uid = sup.json()["user"]["id"]

        async def _promote():
            async with saas_db.SessionLocal() as s:
                await s.execute(update(User).where(User.id == sup_uid).values(is_superadmin=True))
                await s.commit()

        asyncio.run(_promote())

        u1 = client.post(
            "/api/saas/auth/register",
            json={"email": "tenant-ai@starcore.test", "password": "StrongPassword123!", "workspace_name": "Tenant AI WS"},
        )
        assert u1.status_code == 201, u1.text
        u1_hdr = {"Authorization": f"Bearer {u1.json()['access_token']}"}
        u1_tid = u1.json()["tenant"]["id"]

        assert client.get("/api/saas/admin/ai/config", headers=u1_hdr).status_code == 403

        put_sys = client.put(
            "/api/saas/admin/ai/config",
            headers=sup_hdr,
            json={
                "enabled": True,
                "display_name": "星核云内置 AI · Pro",
                "provider": "deepseek",
                "base_url": "https://platform-internal.example/v1",
                "model": "deepseek-chat-internal",
                "api_key": "sk-platform-secret-9999",
                "allowed_plans": ["pro", "team"],
            },
        )
        assert put_sys.status_code == 200, put_sys.text
        assert put_sys.json()["config"]["has_api_key"] is True
        assert put_sys.json()["config"]["api_key_masked"].endswith("9999")

        sys_test = client.post("/api/saas/admin/ai/test", headers=sup_hdr)
        assert sys_test.status_code == 200, sys_test.text
        assert sys_test.json()["ok"] is True
        assert calls[-1]["api_key"] == "sk-platform-secret-9999"

        t_cfg = client.get("/api/saas/ai/config", headers=u1_hdr)
        assert t_cfg.status_code == 200, t_cfg.text
        cfg_obj = t_cfg.json()["config"]
        assert cfg_obj["source"] == "system"
        assert cfg_obj["system_ai"]["available_for_plan"] is True
        assert cfg_obj["system_ai"]["display_name"] == "星核云内置 AI · Pro"
        assert "platform-internal.example" not in str(cfg_obj)
        assert "sk-platform-secret-9999" not in str(cfg_obj)

        ov_res = client.patch(
            f"/api/saas/admin/tenants/{u1_tid}",
            headers=sup_hdr,
            json={"quota_overrides": {"monthly_ai_tokens": 1000}},
        )
        assert ov_res.status_code == 200, ov_res.text

        r1 = client.post("/api/saas/ai/test", headers=u1_hdr)
        assert r1.status_code == 200, r1.text
        assert r1.json()["source"] == "system"
        assert r1.json()["billed_to_quota"] is True
        assert calls[-1]["api_key"] == "sk-platform-secret-9999"

        me1 = client.get("/api/saas/auth/me", headers=u1_hdr).json()
        assert me1["subscription"]["ai_tokens_used"] == 600
        assert me1["subscription"]["monthly_ai_tokens"] == 1000

        r2 = client.post("/api/saas/ai/test", headers=u1_hdr)
        assert r2.status_code == 200, r2.text
        me2 = client.get("/api/saas/auth/me", headers=u1_hdr).json()
        assert me2["subscription"]["ai_tokens_used"] == 1200

        r3 = client.post("/api/saas/ai/test", headers=u1_hdr)
        assert r3.status_code == 400
        assert "配额已用尽" in r3.json()["detail"]

        save_custom = client.put(
            "/api/saas/ai/config",
            headers=u1_hdr,
            json={
                "source": "custom",
                "provider": "custom",
                "base_url": "https://user-own-llm.example/v1",
                "model": "user-grok-4.5",
                "api_key": "sk-user-own-key-1234",
                "system_prompt": "用户自定义人设",
            },
        )
        assert save_custom.status_code == 200, save_custom.text
        assert save_custom.json()["config"]["source"] == "custom"
        assert save_custom.json()["config"]["quota"]["billed_to_quota"] is False

        r4 = client.post("/api/saas/ai/test", headers=u1_hdr)
        assert r4.status_code == 200, r4.text
        assert r4.json()["source"] == "custom"
        assert r4.json()["billed_to_quota"] is False
        assert calls[-1]["api_key"] == "sk-user-own-key-1234"
        assert calls[-1]["base_url"] == "https://user-own-llm.example/v1"

        me3 = client.get("/api/saas/auth/me", headers=u1_hdr).json()
        assert me3["subscription"]["ai_tokens_used"] == 1200

        reset_res = client.patch(
            f"/api/saas/admin/tenants/{u1_tid}",
            headers=sup_hdr,
            json={"reset_ai_tokens": True},
        )
        assert reset_res.status_code == 200, reset_res.text

        back_sys = client.put(
            "/api/saas/ai/config",
            headers=u1_hdr,
            json={
                "source": "system",
                "provider": "custom",
                "base_url": "https://user-own-llm.example/v1",
                "model": "user-grok-4.5",
                "api_key": None,
                "system_prompt": "用户自定义人设",
            },
        )
        assert back_sys.status_code == 200
        assert back_sys.json()["config"]["quota"]["ai_tokens_used"] == 0

        r5 = client.post("/api/saas/ai/test", headers=u1_hdr)
        assert r5.status_code == 200, r5.text
        assert r5.json()["source"] == "system"
        assert r5.json()["billed_to_quota"] is True
        me4 = client.get("/api/saas/auth/me", headers=u1_hdr).json()
        assert me4["subscription"]["ai_tokens_used"] == 600

        admin_ai = client.get("/api/saas/admin/ai/config", headers=sup_hdr).json()
        assert admin_ai["stats"]["total_month_tokens"] == 600
        assert admin_ai["stats"]["active_billed_tenants"] == 1


def test_system_group_catalog_management_filtering_copy_and_plan_gating(tmp_path):
    """
    Verify platform system group catalog end-to-end:
    1. Non-superadmin receives 403 on admin system-groups endpoints.
    2. Superadmin can batch import (CSV + plain lines, dedup + merge), edit, attach 21-type policies, bulk-tag, and configure allowed_plans/free_limit.
    3. Tenants can filter by source=all|system|tenant, see is_system/system_total/tenant_total, and are blocked (403) from mutating system groups.
    4. Tenants can copy system groups into their own library (deduped in source=all, marked in_my_library=True in source=system, skipped on re-copy).
    5. Free plan truncation and allowed_plans gating work cleanly (including preventing copy of locked items).
    6. Superadmin can publish workspace groups into the platform system catalog.
    """
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'saas_sys_groups.db').as_posix()}"
    configure_database(db_url)

    import asyncio
    from sqlalchemy import update
    import saas.database as saas_db
    from saas.app import create_saas_app
    from saas.models import User

    app = create_saas_app()
    with TestClient(app) as client:
        # Register superadmin
        sup_reg = client.post(
            "/api/saas/auth/register",
            json={
                "email": "boss-groups@starcore.test",
                "password": "StrongPassword123!",
                "workspace_name": "Admin WS",
                "seed_sample": False,
            },
        )
        assert sup_reg.status_code == 201, sup_reg.text
        sup_uid = sup_reg.json()["user"]["id"]
        sup_hdr = {"Authorization": f"Bearer {sup_reg.json()['access_token']}"}

        async def _promote():
            async with saas_db.SessionLocal() as db:
                await db.execute(update(User).where(User.id == sup_uid).values(is_superadmin=True))
                await db.commit()

        asyncio.run(_promote())

        # Register normal tenant
        u_reg = client.post(
            "/api/saas/auth/register",
            json={
                "email": "tenant-groups@starcore.test",
                "password": "StrongPassword123!",
                "workspace_name": "Tenant WS",
                "seed_sample": False,
            },
        )
        assert u_reg.status_code == 201, u_reg.text
        u_tid = u_reg.json()["tenant"]["id"]
        u_hdr = {"Authorization": f"Bearer {u_reg.json()['access_token']}"}

        # 1. Non-superadmin denied
        assert client.get("/api/saas/admin/system-groups", headers=u_hdr).status_code == 403

        # 2. Superadmin CSV import + duplicate skip + merge update
        csv_text = (
            "link,title,kind,language,member_count,permission,tags,note\n"
            "https://t.me/sys_web3_cn,Web3 中文大群,group,zh,12000,可发言,Web3|中文,优质交流群\n"
            "@sys_ecom_en,CrossBorder Hub,group,en,8500,可发言,跨境电商,英语区\n"
            "https://t.me/sys_news_ch,行业资讯频道,channel,zh,3000,禁言/仅浏览,资讯,仅发布\n"
            "https://t.me/sys_web3_cn,重复链接应跳过,group,zh,12000,可发言,重复标签,\n"
        )
        imp1 = client.post(
            "/api/saas/admin/system-groups/import",
            headers=sup_hdr,
            json={"raw_text": csv_text, "update_existing": False},
        )
        assert imp1.status_code == 200, imp1.text
        assert imp1.json()["created"] == 3
        assert imp1.json()["skipped"] == 1

        # Import plain lines with update_existing=True to merge tag on existing + add 1 new
        imp2 = client.post(
            "/api/saas/admin/system-groups/import",
            headers=sup_hdr,
            json={
                "raw_text": "https://t.me/sys_web3_cn\n@sys_small_grp\nnot a valid link!!!",
                "default_tags": ["精选"],
                "update_existing": True,
            },
        )
        assert imp2.status_code == 200, imp2.text
        assert imp2.json()["created"] == 1
        assert imp2.json()["updated"] == 1
        assert imp2.json()["invalid"] == 1

        # List, edit, attach policy, bulk-tag
        adm_list = client.get("/api/saas/admin/system-groups?limit=50", headers=sup_hdr)
        assert adm_list.status_code == 200, adm_list.text
        assert adm_list.json()["all_total"] == 4
        sys_items = adm_list.json()["items"]
        web3_item = next(x for x in sys_items if "sys_web3_cn" in x["link"])
        assert "精选" in web3_item["tags"] and "Web3" in web3_item["tags"]

        upd = client.patch(
            f"/api/saas/admin/system-groups/{web3_item['id']}",
            headers=sup_hdr,
            json={"member_count": 15000, "note": "已更新备注"},
        )
        assert upd.status_code == 200, upd.text
        assert upd.json()["item"]["member_count"] == 15000

        pol_add = client.post(
            f"/api/saas/admin/system-groups/{web3_item['id']}/policies",
            headers=sup_hdr,
            json={"rule_key": "content.photo", "action": "warn", "note": "禁止图片广告"},
        )
        assert pol_add.status_code == 200, pol_add.text
        assert pol_add.json()["active_policy_count"] == 1
        pol_id = pol_add.json()["manual_policies"][0]["id"]

        b_tag = client.post(
            "/api/saas/admin/system-groups/bulk-tags",
            headers=sup_hdr,
            json={"group_ids": [web3_item["id"]], "tags": ["官方推荐"], "mode": "add"},
        )
        assert b_tag.status_code == 200 and b_tag.json()["updated"] == 1

        # Enable catalog for all plans with free_limit=2
        cfg_res = client.put(
            "/api/saas/admin/system-groups/config",
            headers=sup_hdr,
            json={"enabled": True, "allowed_plans": [], "free_limit": 2},
        )
        assert cfg_res.status_code == 200, cfg_res.text

        # Tenant adds 1 own group
        own_add = client.post(
            "/api/saas/groups",
            headers=u_hdr,
            json={"link": "https://t.me/tenant_private_grp", "title": "我的私有群", "tags": ["私域"]},
        )
        assert own_add.status_code == 201, own_add.text

        # 3. Source filtering (default pro plan sees all 4 system + 1 own = 5)
        g_all = client.get("/api/saas/groups?source=all", headers=u_hdr).json()
        assert g_all["all_total"] == 5
        assert g_all["system_total"] == 4
        assert g_all["tenant_total"] == 1

        g_sys = client.get("/api/saas/groups?source=system", headers=u_hdr).json()
        assert len(g_sys["items"]) == 4
        assert all(x["is_system"] is True and x["source"] == "system" for x in g_sys["items"])

        g_ten = client.get("/api/saas/groups?source=tenant", headers=u_hdr).json()
        assert len(g_ten["items"]) == 1
        assert g_ten["items"][0]["is_system"] is False

        # Tenant cannot mutate/delete system group or its policies
        assert client.patch(f"/api/saas/groups/{web3_item['id']}", headers=u_hdr, json={"title": "hacked"}).status_code == 403
        assert client.delete(f"/api/saas/groups/{web3_item['id']}", headers=u_hdr).status_code == 403
        assert client.delete(f"/api/saas/groups/{web3_item['id']}/policies/{pol_id}", headers=u_hdr).status_code == 403

        # 4. Copy system group to tenant library -> deduped in all, marked in_my_library in system, re-copy skipped
        cp1 = client.post(
            "/api/saas/groups/copy-from-system",
            headers=u_hdr,
            json={"group_ids": [web3_item["id"]]},
        )
        assert cp1.status_code == 200, cp1.text
        assert cp1.json()["copied"] == 1 and cp1.json()["skipped"] == 0
        assert cp1.json()["items"][0]["active_policy_count"] == 1

        cp2 = client.post(
            "/api/saas/groups/copy-from-system",
            headers=u_hdr,
            json={"group_ids": [web3_item["id"]]},
        )
        assert cp2.status_code == 200 and cp2.json()["copied"] == 0 and cp2.json()["skipped"] == 1

        g_all_after = client.get("/api/saas/groups?source=all", headers=u_hdr).json()
        assert g_all_after["tenant_total"] == 2
        assert g_all_after["system_total"] == 4
        assert g_all_after["all_total"] == 5  # collapsed duplicate!

        g_sys_after = client.get("/api/saas/groups?source=system", headers=u_hdr).json()
        web3_sys_view = next(x for x in g_sys_after["items"] if x["id"] == web3_item["id"])
        assert web3_sys_view["in_my_library"] is True

        # 5. Free plan truncation & allowed_plans gating
        set_free = client.patch(
            f"/api/saas/admin/tenants/{u_tid}",
            headers=sup_hdr,
            json={"plan_code": "free"},
        )
        assert set_free.status_code == 200, set_free.text

        g_sys_free = client.get("/api/saas/groups?source=system", headers=u_hdr).json()
        assert g_sys_free["system_total"] == 2
        assert g_sys_free["system_catalog"]["truncated_by_plan"] is True
        assert g_sys_free["system_catalog"]["total_in_catalog"] == 4

        # Cannot copy locked system item (smallest group outside top 2)
        small_item = next(x for x in sys_items if "sys_small_grp" in x["link"])
        cp_locked = client.post(
            "/api/saas/groups/copy-from-system",
            headers=u_hdr,
            json={"group_ids": [small_item["id"]]},
        )
        assert cp_locked.status_code == 200 and cp_locked.json()["copied"] == 0

        # Gate to pro/team only -> free tenant sees 0 system items & gets 403 on copy
        gate_res = client.put(
            "/api/saas/admin/system-groups/config",
            headers=sup_hdr,
            json={"enabled": True, "allowed_plans": ["pro", "team"], "free_limit": 0},
        )
        assert gate_res.status_code == 200
        g_sys_gated = client.get("/api/saas/groups?source=system", headers=u_hdr).json()
        assert g_sys_gated["system_total"] == 0
        assert g_sys_gated["system_catalog"]["available_for_plan"] is False
        assert client.post("/api/saas/groups/copy-from-system", headers=u_hdr, json={"group_ids": [web3_item["id"]]}).status_code == 403

        # 6. Superadmin publishes workspace group to system catalog
        ws_grp = client.post(
            "/api/saas/groups",
            headers=sup_hdr,
            json={"link": "https://t.me/admin_collected_grp", "title": "超管采集群", "tags": ["新采集"]},
        )
        assert ws_grp.status_code == 201, ws_grp.text
        pub = client.post(
            "/api/saas/admin/system-groups/publish-from-workspace",
            headers=sup_hdr,
            json={"group_ids": [ws_grp.json()["id"]], "extra_tags": ["已审核"]},
        )
        assert pub.status_code == 200, pub.text
        assert pub.json()["created"] == 1
        adm_after = client.get("/api/saas/admin/system-groups", headers=sup_hdr).json()
        assert adm_after["all_total"] == 5
        pub_item = next(x for x in adm_after["items"] if "admin_collected_grp" in x["link"])
        assert "新采集" in pub_item["tags"] and "已审核" in pub_item["tags"]

        # Delete policy & bulk delete
        del_pol = client.delete(f"/api/saas/admin/system-groups/{web3_item['id']}/policies/{pol_id}", headers=sup_hdr)
        assert del_pol.status_code == 200 and del_pol.json()["active_policy_count"] == 0
        b_del = client.post("/api/saas/admin/system-groups/bulk-delete", headers=sup_hdr, json={"group_ids": [small_item["id"]]})
        assert b_del.status_code == 200 and b_del.json()["deleted"] == 1

        # 7. Group vs seed channel separation across tenant, admin, links_only, and asset-group-preview
        gate_open = client.put(
            "/api/saas/admin/system-groups/config",
            headers=sup_hdr,
            json={"enabled": True, "allowed_plans": [], "free_limit": 0},
        )
        assert gate_open.status_code == 200

        t_groups_only = client.get("/api/saas/groups?source=all&exclude_channels=true", headers=u_hdr).json()
        assert t_groups_only["channels_count"] == 1
        assert t_groups_only["groups_count"] == t_groups_only["all_total"]
        assert all(x["kind"] != "channel" for x in t_groups_only["items"])

        t_links_only = client.get("/api/saas/groups?source=all&exclude_channels=true&links_only=true", headers=u_hdr).json()
        assert all("sys_news_ch" not in lk for lk in t_links_only["links"])

        t_channels_only = client.get("/api/saas/groups?source=all&kind=channel", headers=u_hdr).json()
        assert len(t_channels_only["items"]) == 1
        assert "sys_news_ch" in t_channels_only["items"][0]["link"]

        adm_grp_only = client.get("/api/saas/admin/system-groups?exclude_channels=true", headers=sup_hdr).json()
        assert adm_grp_only["channels_count"] == 1
        assert all(x["kind"] != "channel" for x in adm_grp_only["items"])
        adm_ch_only = client.get("/api/saas/admin/system-groups?kind=channel", headers=sup_hdr).json()
        assert len(adm_ch_only["items"]) == 1 and "sys_news_ch" in adm_ch_only["items"][0]["link"]

        # asset-group-preview excludes known broadcast channels automatically
        from saas.models import Account, AccountJoinedGroup

        async def _seed_joined():
            async with saas_db.SessionLocal() as db:
                acc = Account(
                    tenant_id=u_tid,
                    phone="+15550009999",
                    display_name="Preview Acc",
                    handle="@preview_acc",
                    group_name="默认分组",
                    status="offline",
                )
                db.add(acc)
                await db.flush()
                db.add(
                    AccountJoinedGroup(
                        tenant_id=u_tid,
                        account_id=acc.id,
                        tg_chat_id="-100111",
                        title="Web3 中文大群",
                        link="https://t.me/sys_web3_cn",
                        member_count=15000,
                        permission="可发言",
                    )
                )
                db.add(
                    AccountJoinedGroup(
                        tenant_id=u_tid,
                        account_id=acc.id,
                        tg_chat_id="-100222",
                        title="行业资讯频道",
                        link="https://t.me/sys_news_ch",
                        member_count=3000,
                        permission="禁言/仅浏览",
                    )
                )
                await db.commit()
                return acc.id

        acc_id = asyncio.run(_seed_joined())
        prev_res = client.post(
            "/api/saas/tasks/asset-group-preview",
            headers=u_hdr,
            json={"account_ids": [acc_id]},
        )
        assert prev_res.status_code == 200, prev_res.text
        prev_links = [it["link"] for it in prev_res.json()["items"]]
        assert "https://t.me/sys_web3_cn" in prev_links
        assert "https://t.me/sys_news_ch" not in prev_links


def test_proxy_probe_splits_communication_rtt_and_handshake_ms(monkeypatch, tmp_path):
    """
    Verify dual-metric Telegram proxy probing:
    - Both SOCKS5 and HTTP manual proxies report communication RTT (`latency_ms`) and MTProto `handshake_ms`.
    - Overview `avg_latency_ms` exposes only communication RTT, while proxy pool items expose both metrics.
    """
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'saas_probe_rtt.db').as_posix()}"
    configure_database(db_url)

    import saas.runtime.proxy_engine as proxy_eng
    from saas.app import create_saas_app

    async def _fake_socks5(host: str, port: int, username: str = "", password: str = ""):
        return True, 85, 620, "Telegram 通信 85ms（握手 620ms）"

    async def _fake_http(host: str, port: int, username: str = "", password: str = ""):
        return True, 95, 740, "Telegram 通信 95ms（握手 740ms）"

    monkeypatch.setattr(proxy_eng, "_probe_socks5_telegram", _fake_socks5)
    monkeypatch.setattr(proxy_eng, "_probe_http_telegram", _fake_http)

    app = create_saas_app()
    with TestClient(app) as client:
        reg = client.post(
            "/api/saas/auth/register",
            json={
                "email": "rtt-probe@starcore.test",
                "password": "StrongPassword123!",
                "workspace_name": "RTT WS",
                "seed_sample": False,
            },
        )
        assert reg.status_code == 201, reg.text
        hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        s5 = client.post(
            "/api/saas/proxies",
            headers=hdr,
            json={"name": "S5-RTT", "proxy_type": "SOCKS5", "endpoint": "103.42.1.1:1080"},
        )
        assert s5.status_code == 201, s5.text
        hp = client.post(
            "/api/saas/proxies",
            headers=hdr,
            json={"name": "HTTP-RTT", "proxy_type": "HTTP", "endpoint": "103.42.1.2:8080"},
        )
        assert hp.status_code == 201, hp.text

        r1 = client.post(f"/api/saas/proxies/{s5.json()['id']}/test", headers=hdr)
        assert r1.status_code == 200 and r1.json()["latency_ms"] == 85 and r1.json()["handshake_ms"] == 620

        r2 = client.post(f"/api/saas/proxies/{hp.json()['id']}/test", headers=hdr)
        assert r2.status_code == 200 and r2.json()["latency_ms"] == 95 and r2.json()["handshake_ms"] == 740

        ov = client.get("/api/saas/overview", headers=hdr).json()
        ps = ov["proxy_summary"]
        assert ps["avg_latency_ms"] == 90  # pure communication RTT average of 85 and 95
        by_name = {p["name"]: p for p in ps["items"]}
        assert by_name["S5-RTT"]["latency_ms"] == 85 and by_name["S5-RTT"]["handshake_ms"] == 620
        assert by_name["HTTP-RTT"]["latency_ms"] == 95 and by_name["HTTP-RTT"]["handshake_ms"] == 740
