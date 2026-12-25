from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import time
import urllib.request
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import (
    OFFICIAL_API_ENVIRONMENTS,
    TELEGRAM_TEST_API_HASH,
    TELEGRAM_TEST_API_ID,
    _download_subscription_content,
    _filter_valid_nodes,
    _parse_subscription_document,
)
from app.proxy_runtime import (
    _build_outbound,
    _node_key,
    supports_subscription_node,
)
from saas.config import BASE_DIR, REPO_ROOT
from saas.models import EventLog, Plan, ProxyRuntimeState, ProxyServer, Subscription, utcnow
from saas.security import decrypt_secret_bytes

SAAS_RUNTIME_ROOT = (BASE_DIR / "saas_runtime").resolve()

# Single-port gateway defaults (Plan B)
GATEWAY_SOCKS_HOST = os.environ.get("SAAS_GATEWAY_SOCKS_HOST", "127.0.0.1")
GATEWAY_SOCKS_PORT = int(os.environ.get("SAAS_GATEWAY_SOCKS_PORT", "10800"))
SINGBOX_BASE_PORT = int(os.environ.get("SAAS_SINGBOX_PORT", "18800"))
GATEWAY_CONTROL_PORT = int(os.environ.get("SAAS_GATEWAY_CONTROL_PORT", "10801"))
GATEWAY_TOKEN = os.environ.get("SAAS_GATEWAY_TOKEN") or secrets.token_hex(16)
GATEWAY_AUTH_SECRET = os.environ.get("SAAS_GATEWAY_AUTH_SECRET") or secrets.token_hex(12)


def make_route_id(tenant_id: str, proxy_id: str, node_key: str) -> str:
    """Deterministic compact SOCKS5 auth_user route ID for a tenant's specific airport node."""
    digest = hashlib.sha256(f"{tenant_id}|{proxy_id}|{node_key}".encode("utf-8")).hexdigest()[:12]
    return f"r_{tenant_id.replace('-', '')[:6]}_{digest}"


def resolve_go_gateway_binary() -> Path | None:
    """Resolve compiled Go embedded sing-box hot-swap gateway (`starcore-proxy-gw`)."""
    env_p = (os.environ.get("SAAS_PROXY_GW_PATH") or "").strip()
    if env_p:
        p = Path(env_p).expanduser().resolve()
        if p.is_file():
            return p

    sys_name = platform.system().lower()
    machine = platform.machine().lower()
    arch = "arm64" if machine in {"aarch64", "arm64"} else "amd64"
    exe = "starcore-proxy-gw.exe" if sys_name == "windows" else "starcore-proxy-gw"

    candidates: list[Path] = []
    which_hit = shutil.which(exe)
    if which_hit:
        candidates.append(Path(which_hit))
    if sys_name == "linux":
        candidates.extend([
            Path("/usr/local/bin/starcore-proxy-gw"),
            Path("/usr/bin/starcore-proxy-gw"),
            REPO_ROOT / "bin" / "starcore-proxy-gw" / f"linux-{arch}" / "starcore-proxy-gw",
            REPO_ROOT / "proxy-gateway" / "starcore-proxy-gw",
        ])
    elif sys_name == "windows":
        candidates.extend([
            REPO_ROOT / "bin" / "starcore-proxy-gw" / "windows-amd64" / "starcore-proxy-gw.exe",
            REPO_ROOT / "bin" / "starcore-proxy-gw" / "windows-x64" / "starcore-proxy-gw.exe",
            REPO_ROOT / "proxy-gateway" / "starcore-proxy-gw.exe",
        ])
    else:
        candidates.append(REPO_ROOT / "bin" / "starcore-proxy-gw" / f"darwin-{arch}" / "starcore-proxy-gw")

    for cand in candidates:
        if cand.is_file():
            if sys_name != "windows" and not os.access(cand, os.X_OK):
                try:
                    cand.chmod(cand.stat().st_mode | 0o111)
                except OSError:
                    pass
            return cand
    return None


def resolve_cross_platform_singbox() -> Path | None:
    """
    Resolve native sing-box binary for both Linux cloud servers (amd64/arm64)
    and Windows/macOS dev hosts — never tries to execute .exe on Linux.
    """
    for env_key in ("SAAS_SING_BOX_PATH", "TG_FUSION_SING_BOX_PATH"):
        raw = (os.environ.get(env_key) or "").strip()
        if raw:
            p = Path(raw).expanduser().resolve()
            if p.is_file():
                return p

    sys_name = platform.system().lower()
    machine = platform.machine().lower()
    arch = "arm64" if machine in {"aarch64", "arm64"} else "amd64"

    candidates: list[Path] = []
    if sys_name == "windows":
        candidates.extend([
            REPO_ROOT / "bin" / "sing-box" / "windows-x64" / "sing-box.exe",
            REPO_ROOT / "bin" / "sing-box" / "windows-amd64" / "sing-box.exe",
        ])
        found_path = shutil.which("sing-box.exe") or shutil.which("sing-box")
        if found_path:
            candidates.append(Path(found_path))
    elif sys_name == "linux":
        found_path = shutil.which("sing-box")
        if found_path:
            candidates.append(Path(found_path))
        candidates.extend([
            Path("/usr/local/bin/sing-box"),
            Path("/usr/bin/sing-box"),
            REPO_ROOT / "bin" / "sing-box" / f"linux-{arch}" / "sing-box",
            REPO_ROOT / "bin" / "sing-box" / "linux-x64" / "sing-box",
        ])
    else:
        found_path = shutil.which("sing-box")
        if found_path:
            candidates.append(Path(found_path))
        candidates.append(REPO_ROOT / "bin" / "sing-box" / f"darwin-{arch}" / "sing-box")

    for cand in candidates:
        if cand.is_file():
            if sys_name != "windows" and not os.access(cand, os.X_OK):
                try:
                    cand.chmod(cand.stat().st_mode | 0o111)
                except OSError:
                    pass
            return cand
    return None


def _pick_free_port(preferred: int) -> int:
    for p in (preferred, preferred + 1, preferred + 2, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return int(s.getsockname()[1])
            except OSError:
                continue
    raise RuntimeError("无法分配本地空闲端口")


def _popen_kwargs(cwd: Path) -> dict[str, Any]:
    kw: dict[str, Any] = {"cwd": str(cwd)}
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    return kw


def _kill_proc(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


_PHYS_IFACE_CACHE: tuple[float, str | None] = (0.0, None)


def detect_physical_outbound_interface(*, force_refresh: bool = False) -> str | None:
    """
    Detect if a local TUN proxy (FlClash / Clash / Mihomo / Wintun / sing-tun) is active
    on this host. When a TUN proxy with TLS Sniffer (`override-destination: true`) is active,
    our outbound VLESS-REALITY connections would be intercepted by TUN and hijacked to the
    decoy SNI site (`reality verification failed`). Returning the real physical NIC (e.g.
    `WLAN` / `Ethernet`) lets `sing-box` dial airport servers directly, bypassing TUN!

    On Linux cloud servers without TUN (or when no TUN adapter is Up), returns None.
    """
    global _PHYS_IFACE_CACHE
    env_iface = (os.environ.get("SAAS_PROXY_BIND_INTERFACE") or "").strip()
    if env_iface:
        return None if env_iface.lower() in {"none", "off", "auto-off"} else env_iface

    now = time.time()
    if not force_refresh and now - _PHYS_IFACE_CACHE[0] < 30.0:
        return _PHYS_IFACE_CACHE[1]

    result: str | None = None
    if os.name == "nt":
        try:
            ps_cmd = (
                "Get-NetAdapter | Where-Object Status -eq 'Up' | "
                "Select-Object Name,InterfaceDescription,HardwareInterface | ConvertTo-Json -Compress"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=4,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw = json.loads(proc.stdout.strip())
                adapters = raw if isinstance(raw, list) else [raw]
                tun_keywords = ("flclash", "clash", "mihomo", "meta tunnel", "wintun", "sing-tun", "singbox", "v2rayn", "nekoray")
                exclude_keywords = tun_keywords + ("vethernet", "hyper-v", "wsl", "virtual", "vmware", "virtualbox", "loopback", "tailscale", "zerotier", "tap-", "radmin")

                has_tun = any(
                    any(k in f"{a.get('Name', '')} {a.get('InterfaceDescription', '')}".lower() for k in tun_keywords)
                    for a in adapters
                )
                if has_tun:
                    phys_candidates: list[tuple[int, str]] = []
                    for a in adapters:
                        name = str(a.get("Name") or "").strip()
                        desc = str(a.get("InterfaceDescription") or "").strip()
                        combo = f"{name} {desc}".lower()
                        if not name or any(k in combo for k in exclude_keywords):
                            continue
                        is_hw = bool(a.get("HardwareInterface"))
                        prio = 0 if is_hw else 1
                        if any(w in combo for w in ("wi-fi", "wlan", "ethernet", "以太网")):
                            prio -= 1
                        phys_candidates.append((prio, name))
                    if phys_candidates:
                        phys_candidates.sort(key=lambda x: x[0])
                        result = phys_candidates[0][1]
        except Exception:
            result = None

    _PHYS_IFACE_CACHE = (now, result)
    return result


def build_single_port_singbox_config(
    listen_port: int,
    routes: dict[str, dict[str, Any]],
    password: str,
    bind_interface: str | None = None,
) -> dict[str, Any]:
    """
    Build a 1-port sing-box config using native SOCKS5 `auth_user` routing.
    Regardless of whether 1 or 10,000 airport nodes are active, only ONE port is opened!
    When `bind_interface` is set (e.g. `WLAN` to bypass local FlClash/Clash TUN sniffer),
    both DNS and proxy outbounds bind directly to the physical NIC.
    """
    users: list[dict[str, str]] = []
    direct_out: dict[str, Any] = {"type": "direct", "tag": "direct"}
    if bind_interface:
        direct_out["bind_interface"] = bind_interface
    outbounds: list[dict[str, Any]] = [direct_out]
    rules: list[dict[str, Any]] = []
    for route_id, outbound_cfg in routes.items():
        users.append({"username": route_id, "password": password})
        out_copy = dict(outbound_cfg)
        out_copy["tag"] = route_id
        if bind_interface:
            out_copy["bind_interface"] = bind_interface
        outbounds.append(out_copy)
        rules.append({"action": "route", "auth_user": [route_id], "outbound": route_id})

    route_block: dict[str, Any] = {"final": "direct", "rules": rules}
    cfg: dict[str, Any] = {
        "log": {"level": "warn", "timestamp": True},
        "inbounds": [
            {
                "type": "socks",
                "tag": "single-port-gw",
                "listen": GATEWAY_SOCKS_HOST,
                "listen_port": int(listen_port),
                "users": users,
            }
        ],
        "outbounds": outbounds,
        "route": route_block,
    }
    if bind_interface:
        cfg["dns"] = {
            "servers": [
                {"tag": "alidns", "type": "udp", "server": "223.5.5.5", "bind_interface": bind_interface},
                {"tag": "dnspod", "type": "udp", "server": "119.29.29.29", "bind_interface": bind_interface},
            ],
            "final": "alidns",
        }
        route_block["default_interface"] = bind_interface
        route_block["default_domain_resolver"] = "alidns"
    return cfg


def _extract_singbox_route_error(log_text: str, tag: str) -> str:
    """Translate exact sing-box outbound failure for `tag` into a clear actionable Chinese reason."""
    if not log_text or not tag:
        return ""
    marker = f"[{tag}]:"
    matched = ""
    for line in reversed(log_text.splitlines()):
        idx = line.find(marker)
        if idx >= 0:
            matched = line[idx + len(marker) :].strip()
            break
    if not matched:
        return ""
    low = matched.lower()
    if "reality verification failed" in low:
        return "Reality 鉴权失败（可能被本机 TUN 代理劫持或节点密钥已更新）"
    if "unexpected http response status: 403" in low:
        return "上游节点拒绝连接（HTTP 403，可能被 CF/机场拦截）"
    if "unexpected http response status:" in low:
        return f"上游节点响应异常（{matched[:60]}）"
    if "i/o timeout" in low or "context deadline exceeded" in low:
        return "连接机场节点超时"
    if "connection refused" in low:
        return "机场节点端口拒绝连接"
    if "x509:" in low or "remote error: tls:" in low:
        return f"TLS 握手失败（{matched[:70]}）"
    if low == "eof" or low.endswith(": eof"):
        return "机场节点主动断开连接（EOF）"
    return f"代理核心报错：{matched[:90]}"


class SinglePortProxyGateway:
    """
    Plan B Multi-Tenant Single-Port Hot-Swap Proxy Gateway Controller.

    - Primary mode (`go_hotswap`): communicates with embedded Go `starcore-proxy-gw`
      listening on 1 single SOCKS5 port (`10800`) + Control HTTP API (`10801`).
      Routes are added/removed in memory in O(1) with ZERO restarts & ZERO dropped connections.
    - Seamless fallback (`singbox_single_port`): when `starcore-proxy-gw` isn't compiled
      on a local dev host, uses native `sing-box` single-port `auth_user` routing with
      blue-green port drain so existing connections stay alive and only ONE active port is used.
    - Lazy activation: idle subscription nodes remain strictly in PostgreSQL (0 memory / 0 ports).
    """

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._mode: str = "idle"  # go_hotswap | singbox_single_port | idle
        self._go_proc: subprocess.Popen[bytes] | None = None
        self._external_control_url: str = (os.environ.get("SAAS_GATEWAY_CONTROL_URL") or "").strip().rstrip("/")
        self._control_url: str = self._external_control_url
        self._socks_port: int = GATEWAY_SOCKS_PORT

        # Fallback single-port sing-box blue-green state
        self._sb_proc: subprocess.Popen[bytes] | None = None
        self._sb_draining: list[tuple[subprocess.Popen[bytes], float]] = []
        self._sb_port: int = SINGBOX_BASE_PORT
        self._active_routes: dict[str, dict[str, Any]] = {}  # route_id -> outbound json
        self._route_tenants: dict[str, str] = {}  # route_id -> tenant_id

    def _headers(self) -> dict[str, str]:
        return {"X-Gateway-Token": GATEWAY_TOKEN} if GATEWAY_TOKEN else {}

    def get_stats(self) -> dict[str, Any]:
        go_bin = resolve_go_gateway_binary()
        sb_bin = resolve_cross_platform_singbox()
        mode = self._mode
        if mode == "idle":
            if self._external_control_url or go_bin is not None:
                mode = "go_hotswap"
            elif sb_bin is not None:
                mode = "singbox_single_port"
        pid = 0
        if self._go_proc and self._go_proc.poll() is None:
            pid = self._go_proc.pid
        elif self._sb_proc and self._sb_proc.poll() is None:
            pid = self._sb_proc.pid
        port = self._socks_port if mode == "go_hotswap" else self._sb_port
        return {
            "mode": mode,
            "socks_host": GATEWAY_SOCKS_HOST,
            "socks_port": port,
            "active_routes": len(self._active_routes),
            "pid": pid,
            "go_gateway_available": bool(self._external_control_url or go_bin is not None),
            "sing_box_available": sb_bin is not None,
        }

    def tenant_active_route_count(self, tenant_id: str) -> int:
        return sum(1 for tid in self._route_tenants.values() if tid == tenant_id)

    async def _ensure_go_gateway_running(self) -> bool:
        if self._external_control_url:
            self._control_url = self._external_control_url
            self._socks_port = GATEWAY_SOCKS_PORT
            try:
                async with httpx.AsyncClient(timeout=2.0) as hc:
                    r = await hc.get(f"{self._control_url}/health")
                    if r.status_code == 200 and r.json().get("ok"):
                        self._mode = "go_hotswap"
                        return True
            except Exception:
                return False

        go_bin = resolve_go_gateway_binary()
        if go_bin is None:
            return False

        if self._go_proc is not None and self._go_proc.poll() is None:
            self._mode = "go_hotswap"
            return True

        socks_port = _pick_free_port(GATEWAY_SOCKS_PORT)
        ctrl_port = _pick_free_port(GATEWAY_CONTROL_PORT if GATEWAY_CONTROL_PORT != socks_port else socks_port + 1)
        rt_dir = SAAS_RUNTIME_ROOT / "gateway"
        rt_dir.mkdir(parents=True, exist_ok=True)
        log_path = rt_dir / "starcore-proxy-gw.log"

        env = dict(os.environ)
        env["SAAS_GATEWAY_SOCKS_ADDR"] = f"{GATEWAY_SOCKS_HOST}:{socks_port}"
        env["SAAS_GATEWAY_CONTROL_ADDR"] = f"127.0.0.1:{ctrl_port}"
        env["SAAS_GATEWAY_TOKEN"] = GATEWAY_TOKEN

        with log_path.open("ab") as lf:
            self._go_proc = subprocess.Popen(
                [str(go_bin)],
                stdout=lf,
                stderr=subprocess.STDOUT,
                env=env,
                **_popen_kwargs(rt_dir),
            )
        self._socks_port = socks_port
        self._control_url = f"http://127.0.0.1:{ctrl_port}"

        for _ in range(25):
            if self._go_proc.poll() is not None:
                break
            try:
                async with httpx.AsyncClient(timeout=1.0) as hc:
                    r = await hc.get(f"{self._control_url}/health")
                    if r.status_code == 200:
                        self._mode = "go_hotswap"
                        return True
            except Exception:
                await asyncio.sleep(0.15)
        return False

    def _cleanup_draining_sync(self, force: bool = False) -> None:
        now = time.time()
        kept: list[tuple[subprocess.Popen[bytes], float]] = []
        for proc, started_drain_at in self._sb_draining:
            if force or now - started_drain_at > 300:
                _kill_proc(proc)
            elif proc.poll() is None:
                kept.append((proc, started_drain_at))
        self._sb_draining = kept

    def _reload_single_port_singbox_sync(self) -> tuple[bool, int, str]:
        self._cleanup_draining_sync(force=False)
        sb_bin = resolve_cross_platform_singbox()
        if sb_bin is None:
            hint = (
                "Linux 云主机请安装原生 starcore-proxy-gw 或 sing-box（使用 Dockerfile.saas 构建）"
                if platform.system().lower() == "linux"
                else "未找到 sing-box 或 starcore-proxy-gw"
            )
            return False, 0, hint

        if not self._active_routes:
            _kill_proc(self._sb_proc)
            self._sb_proc = None
            return True, self._sb_port, "当前无活跃路由（按需休眠，0 端口占用）"

        # Blue-green port swap so existing Telethon connections on old port don't drop!
        next_pref = SINGBOX_BASE_PORT + 1 if self._sb_port == SINGBOX_BASE_PORT else SINGBOX_BASE_PORT
        next_port = _pick_free_port(next_pref)
        rt_dir = SAAS_RUNTIME_ROOT / "gateway"
        rt_dir.mkdir(parents=True, exist_ok=True)
        cfg_path = rt_dir / f"sing-box-gw-{next_port}.json"
        log_path = rt_dir / "sing-box-gw.log"

        bind_iface = detect_physical_outbound_interface()
        cfg = build_single_port_singbox_config(
            next_port, self._active_routes, GATEWAY_AUTH_SECRET, bind_interface=bind_iface
        )
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=True, indent=2), encoding="utf-8")

        with log_path.open("ab") as lf:
            proc = subprocess.Popen(
                [str(sb_bin), "run", "-c", str(cfg_path)],
                stdout=lf,
                stderr=subprocess.STDOUT,
                **_popen_kwargs(rt_dir),
            )
        time.sleep(0.55)
        if proc.poll() is not None:
            err_tail = ""
            try:
                err_tail = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-1]
            except Exception:
                pass
            return False, 0, err_tail or f"单端口 sing-box 启动失败（退出码 {proc.returncode}）"

        # Move old process into graceful draining list instead of killing live connections
        if self._sb_proc is not None and self._sb_proc.poll() is None:
            self._sb_draining.append((self._sb_proc, time.time()))
        self._sb_proc = proc
        self._sb_port = next_port
        self._mode = "singbox_single_port"
        return True, next_port, f"单端口网关就绪（端口 {next_port}，活跃路由 {len(self._active_routes)}）"

    async def ensure_route_active(
        self,
        tenant_id: str,
        route_id: str,
        node: dict[str, Any],
        *,
        ttl_seconds: int = 0,
    ) -> tuple[str, int, str, str]:
        """
        Lazily activate ONE specific airport node on the single-port gateway.
        Returns `(socks_host, socks_port, username=route_id, password=GATEWAY_AUTH_SECRET)`.
        """
        outbound_cfg = _build_outbound(node, tag=route_id)
        async with self._lock:
            if await self._ensure_go_gateway_running():
                async with httpx.AsyncClient(timeout=8.0) as hc:
                    r = await hc.put(
                        f"{self._control_url}/routes/{route_id}",
                        headers=self._headers(),
                        json={"password": GATEWAY_AUTH_SECRET, "outbound": outbound_cfg, "ttl_seconds": ttl_seconds},
                    )
                    if r.status_code != 200 or not r.json().get("ok"):
                        raise RuntimeError(f"热注册代理路由失败：{r.text[:160]}")
                self._active_routes[route_id] = outbound_cfg
                self._route_tenants[route_id] = tenant_id
                return GATEWAY_SOCKS_HOST, self._socks_port, route_id, GATEWAY_AUTH_SECRET

            # Single-port sing-box fallback
            existing = self._active_routes.get(route_id)
            if existing == outbound_cfg and self._sb_proc is not None and self._sb_proc.poll() is None:
                return GATEWAY_SOCKS_HOST, self._sb_port, route_id, GATEWAY_AUTH_SECRET

            self._active_routes[route_id] = outbound_cfg
            self._route_tenants[route_id] = tenant_id
            ok, port, msg = await asyncio.to_thread(self._reload_single_port_singbox_sync)
            if not ok:
                self._active_routes.pop(route_id, None)
                self._route_tenants.pop(route_id, None)
                raise RuntimeError(msg)
            return GATEWAY_SOCKS_HOST, port, route_id, GATEWAY_AUTH_SECRET

    async def ensure_routes_batch_active(
        self,
        tenant_id: str,
        items: list[tuple[str, dict[str, Any]]],
    ) -> int:
        """
        Pre-warm multiple airport node routes in ONE single gateway reload (for concurrent batches),
        so 10-20 concurrent accounts don't trigger 10-20 sequential sing-box reloads.
        """
        if not items:
            return 0
        prepared: list[tuple[str, dict[str, Any]]] = []
        for route_id, node in items:
            try:
                prepared.append((route_id, _build_outbound(node, tag=route_id)))
            except Exception:
                continue
        if not prepared:
            return 0
        async with self._lock:
            if await self._ensure_go_gateway_running():
                async with httpx.AsyncClient(timeout=10.0) as hc:
                    for route_id, outbound_cfg in prepared:
                        if self._active_routes.get(route_id) == outbound_cfg:
                            continue
                        r = await hc.put(
                            f"{self._control_url}/routes/{route_id}",
                            headers=self._headers(),
                            json={"password": GATEWAY_AUTH_SECRET, "outbound": outbound_cfg, "ttl_seconds": 0},
                        )
                        if r.status_code == 200 and r.json().get("ok"):
                            self._active_routes[route_id] = outbound_cfg
                            self._route_tenants[route_id] = tenant_id
                return len(prepared)

            need_reload = self._sb_proc is None or self._sb_proc.poll() is not None
            added_ids: list[str] = []
            for route_id, outbound_cfg in prepared:
                if self._active_routes.get(route_id) != outbound_cfg:
                    self._active_routes[route_id] = outbound_cfg
                    self._route_tenants[route_id] = tenant_id
                    added_ids.append(route_id)
                    need_reload = True
            if need_reload:
                ok, _, _ = await asyncio.to_thread(self._reload_single_port_singbox_sync)
                if not ok:
                    for rid in added_ids:
                        self._active_routes.pop(rid, None)
                        self._route_tenants.pop(rid, None)
                    return 0
            return len(added_ids)

    async def deactivate_tenant_routes(self, tenant_id: str) -> int:
        async with self._lock:
            to_remove = [rid for rid, tid in self._route_tenants.items() if tid == tenant_id]
            if not to_remove:
                return 0
            for rid in to_remove:
                self._active_routes.pop(rid, None)
                self._route_tenants.pop(rid, None)
            if self._mode == "go_hotswap" and self._control_url:
                try:
                    async with httpx.AsyncClient(timeout=5.0) as hc:
                        await hc.post(
                            f"{self._control_url}/routes/batch-delete",
                            headers=self._headers(),
                            json={"route_ids": to_remove},
                        )
                except Exception:
                    pass
            elif self._mode == "singbox_single_port":
                await asyncio.to_thread(self._reload_single_port_singbox_sync)
            return len(to_remove)

    async def run_ephemeral_batch_probe(
        self,
        tenant_id: str,
        proxy_id: str,
        nodes: list[dict[str, Any]],
        on_node_done: Callable[[dict[str, Any], int, int, int, int, int], Awaitable[None]] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Ephemeral single-port speed-test: temporarily mounts all nodes onto ONE port
        (via Go hot-swap TTL routes OR a short-lived temp single-port sing-box process),
        probes all nodes concurrently via SOCKS5 auth_user, streams per-node progress via
        `on_node_done`, and IMMEDIATELY tears down temporary routes/process once finished!
        """
        route_items: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        for n in nodes:
            if not isinstance(n, dict) or not supports_subscription_node(n):
                continue
            nk = str(n.get("node_key") or _node_key(n))
            rid = str(n.get("route_id") or make_route_id(tenant_id, proxy_id, nk))
            try:
                out_cfg = _build_outbound(n, tag=rid)
            except Exception:
                continue
            route_items.append((rid, n, out_cfg))

        if not route_items:
            return list(nodes)

        ephemeral_secret = secrets.token_hex(8)
        temp_proc: subprocess.Popen[bytes] | None = None
        temp_cfg_file: Path | None = None
        probe_log_file: Path | None = None
        probe_log_offset = 0
        use_go_ephemeral = False
        probe_port = 0
        registered_temp_ids: list[str] = []

        # 1. Mount ephemeral routes (Go hot-swap OR temporary 1-port sing-box)
        if await self._ensure_go_gateway_running():
            use_go_ephemeral = True
            probe_port = self._socks_port
            batch_payload = []
            for rid, _, out_cfg in route_items:
                temp_rid = f"tmp_{rid}"
                registered_temp_ids.append(temp_rid)
                batch_payload.append(
                    {"route_id": temp_rid, "password": ephemeral_secret, "outbound": out_cfg, "ttl_seconds": 90}
                )
            async with httpx.AsyncClient(timeout=15.0) as hc:
                r = await hc.post(
                    f"{self._control_url}/routes/batch-upsert",
                    headers=self._headers(),
                    json={"routes": batch_payload},
                )
                if r.status_code != 200:
                    raise RuntimeError(f"测速路由注册失败：{r.text[:140]}")
        else:
            sb_bin = resolve_cross_platform_singbox()
            if sb_bin is None:
                raise RuntimeError("云端代理测速通道暂未就绪，请联系平台管理员")
            probe_port = _pick_free_port(18910)
            rt_dir = SAAS_RUNTIME_ROOT / "speedtest"
            rt_dir.mkdir(parents=True, exist_ok=True)
            temp_cfg_file = rt_dir / f"probe-{probe_port}-{secrets.token_hex(4)}.json"
            temp_routes = {f"tmp_{rid}": out_cfg for rid, _, out_cfg in route_items}
            bind_iface = detect_physical_outbound_interface()
            cfg = build_single_port_singbox_config(
                probe_port, temp_routes, ephemeral_secret, bind_interface=bind_iface
            )
            temp_cfg_file.write_text(json.dumps(cfg, ensure_ascii=True), encoding="utf-8")
            probe_log_file = rt_dir / "probe.log"
            probe_log_offset = probe_log_file.stat().st_size if probe_log_file.exists() else 0
            with probe_log_file.open("ab") as lf:
                temp_proc = subprocess.Popen(
                    [str(sb_bin), "run", "-c", str(temp_cfg_file)],
                    stdout=lf,
                    stderr=subprocess.STDOUT,
                    **_popen_kwargs(rt_dir),
                )
            await asyncio.sleep(0.6)
            if temp_proc.poll() is not None:
                raise RuntimeError(f"云端临时测速通道启动失败（退出码 {temp_proc.returncode}）")

        def _read_new_probe_log() -> str:
            if probe_log_file is None or not probe_log_file.exists():
                return ""
            try:
                with probe_log_file.open("rb") as rf:
                    rf.seek(probe_log_offset)
                    return rf.read().decode("utf-8", errors="ignore")
            except OSError:
                return ""

        # 2. Concurrent MTProto probe across all nodes through ONE single port (auth_user)!
        try:
            sem = asyncio.Semaphore(12)
            rid_by_nk = {str(n.get("node_key") or _node_key(n)): rid for rid, n, _ in route_items}
            total_nodes = len(nodes)
            done_cnt = 0
            ok_cnt = 0
            fail_cnt = 0
            lat_sum = 0
            lat_cnt = 0

            async def _probe_one(n: dict[str, Any]) -> dict[str, Any]:
                nonlocal done_cnt, ok_cnt, fail_cnt, lat_sum, lat_cnt
                nc = dict(n)
                nk = str(nc.get("node_key") or _node_key(nc))
                rid = rid_by_nk.get(nk)
                if not rid:
                    nc["ok"] = False
                    nc["latency_ms"] = 0
                    nc["handshake_ms"] = 0
                    nc["last_error"] = "不支持的节点协议"
                else:
                    nc["node_key"] = nk
                    nc["route_id"] = rid
                    async with sem:
                        ok, rtt_ms, hs_ms, msg = _unpack_probe_result(
                            await _probe_socks5_telegram(
                                GATEWAY_SOCKS_HOST, probe_port, f"tmp_{rid}", ephemeral_secret
                            )
                        )
                    nc["ok"] = ok
                    nc["latency_ms"] = rtt_ms
                    nc["handshake_ms"] = hs_ms
                    if ok:
                        nc["last_error"] = ""
                    else:
                        sb_reason = _extract_singbox_route_error(_read_new_probe_log(), f"tmp_{rid}")
                        nc["last_error"] = sb_reason or msg

                done_cnt += 1
                if nc.get("ok"):
                    ok_cnt += 1
                    ms_v = int(nc.get("latency_ms") or 0)
                    if ms_v > 0:
                        lat_sum += ms_v
                        lat_cnt += 1
                else:
                    fail_cnt += 1
                avg_ms = round(lat_sum / lat_cnt) if lat_cnt else 0
                if on_node_done is not None:
                    try:
                        await on_node_done(nc, done_cnt, total_nodes, ok_cnt, fail_cnt, avg_ms)
                    except Exception:
                        pass
                return nc

            return list(await asyncio.gather(*(_probe_one(n) for n in nodes)))
        finally:
            # 3. Immediately release ALL ephemeral routes / temp process!
            if use_go_ephemeral and registered_temp_ids and self._control_url:
                try:
                    async with httpx.AsyncClient(timeout=5.0) as hc:
                        await hc.post(
                            f"{self._control_url}/routes/batch-delete",
                            headers=self._headers(),
                            json={"route_ids": registered_temp_ids},
                        )
                except Exception:
                    pass
            if temp_proc is not None:
                await asyncio.to_thread(_kill_proc, temp_proc)
            if temp_cfg_file is not None:
                try:
                    temp_cfg_file.unlink(missing_ok=True)
                except OSError:
                    pass

    def shutdown(self) -> None:
        _kill_proc(self._go_proc)
        self._go_proc = None
        _kill_proc(self._sb_proc)
        self._sb_proc = None
        self._cleanup_draining_sync(force=True)
        self._active_routes.clear()
        self._route_tenants.clear()


proxy_gateway = SinglePortProxyGateway()

# In-memory live speed-test progress per tenant (mirrors WS progress events for polling fallback)
_tenant_test_progress: dict[str, dict[str, dict[str, Any]]] = {}


def set_tenant_test_progress(tenant_id: str, payload: dict[str, Any]) -> None:
    pid = str(payload.get("proxy_id") or "")
    if not pid:
        return
    bucket = _tenant_test_progress.setdefault(tenant_id, {})
    enriched = dict(payload)
    enriched["updated_at"] = time.time()
    bucket[pid] = enriched


def get_tenant_test_progress(tenant_id: str) -> dict[str, dict[str, Any]]:
    bucket = _tenant_test_progress.get(tenant_id) or {}
    now = time.time()
    # Keep active jobs + recently finished jobs (for 30s)
    cleaned = {
        pid: data
        for pid, data in bucket.items()
        if not data.get("finished") or (now - float(data.get("updated_at") or 0)) < 30.0
    }
    _tenant_test_progress[tenant_id] = cleaned
    return cleaned


async def get_tenant_proxy_quotas(db: AsyncSession, tenant_id: str) -> tuple[int, int]:
    """Return `(max_proxy_subs, max_proxy_nodes)` enforced from Plan + per-tenant quota_overrides."""
    from saas.deps import compute_effective_quotas

    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id))
    plan = await db.get(Plan, sub.plan_code) if sub else None
    q = compute_effective_quotas(plan, sub)
    return q["max_proxy_subs"], q["max_proxy_nodes"]


def _download_subscription_smart(url: str) -> str:
    """Download subscription content directly first, falling back to system proxy + Clash UA if direct times out."""
    try:
        return _download_subscription_content(url)
    except Exception as first_err:
        proxies = urllib.request.getproxies()
        sys_proxy = proxies.get("https") or proxies.get("http") or ""
        if sys_proxy and not sys_proxy.startswith(("http://", "https://", "socks")):
            sys_proxy = "http://" + sys_proxy
        try:
            kw: dict[str, Any] = {
                "timeout": 15.0,
                "follow_redirects": True,
                "headers": {"User-Agent": "clash-verge/v2.0.0"},
            }
            if sys_proxy:
                kw["proxy"] = sys_proxy
            with httpx.Client(**kw) as hc:
                r = hc.get(url)
                r.raise_for_status()
                return r.text
        except Exception:
            raise first_err


async def refresh_subscription_proxy(db: AsyncSession, tenant_id: str, proxy: ProxyServer) -> dict[str, Any]:
    """
    Download & parse a REAL airport subscription URL (Clash YAML / Base64 / URI).
    Plan B: stores pure node specs + stable `route_id` in PostgreSQL with ZERO port allocation.
    Nodes are lazily activated in the single-port gateway only when an account connects or speed-tests.
    """
    _, max_nodes = await get_tenant_proxy_quotas(db, tenant_id)
    content = await asyncio.to_thread(_download_subscription_smart, proxy.endpoint.strip())
    nodes, source_type = _parse_subscription_document(content)
    valid_nodes = _filter_valid_nodes(nodes)
    supported = [n for n in valid_nodes if supports_subscription_node(n)]

    if proxy.is_system:
        allowed_here = 300
        truncated = len(supported) > allowed_here
    else:
        # Cap by tenant plan quota to protect server resources from abusive mega-subscriptions
        other_nodes = sum(
            len(p.subscription_nodes or [])
            for p in (
                await db.scalars(
                    select(ProxyServer).where(
                        ProxyServer.tenant_id == tenant_id,
                        ProxyServer.is_system.is_(False),
                        ProxyServer.proxy_type == "订阅",
                        ProxyServer.id != proxy.id,
                    )
                )
            ).all()
        )
        allowed_here = max(1, max_nodes - other_nodes)
        truncated = len(supported) > allowed_here

    parsed_nodes: list[dict[str, Any]] = []
    for n in supported[:allowed_here]:
        nc = dict(n)
        nk = _node_key(nc)
        nc["node_key"] = nk
        nc["route_id"] = make_route_id(tenant_id, proxy.id, nk)
        nc.pop("assigned_port", None)
        nc["ok"] = True
        nc["latency_ms"] = 0
        parsed_nodes.append(nc)

    proxy.subscription_nodes = parsed_nodes
    proxy.nodes_total = max(1, len(parsed_nodes))
    proxy.nodes_online = len(parsed_nodes)
    proxy.is_valid = len(parsed_nodes) > 0
    note = f"解析成功 ({source_type})：支持 {len(parsed_nodes)} 节点（云端按需独立路由）"
    if truncated:
        note += f"；已按套餐上限裁剪至 {allowed_here} 节点"
    proxy.last_test_result = note
    proxy.last_tested_at = utcnow()
    await db.flush()
    return {
        "ok": True,
        "source_type": source_type,
        "parsed": len(valid_nodes),
        "supported": len(parsed_nodes),
        "truncated": truncated,
        "message": note,
    }


async def restart_tenant_proxy_gateway(db: AsyncSession, tenant_id: str) -> dict[str, Any]:
    """Ensure the shared single-port gateway is healthy & mark tenant runtime as running."""
    stats = proxy_gateway.get_stats()
    has_engine = stats["go_gateway_available"] or stats["sing_box_available"]
    if not has_engine:
        err = f"未找到适用于 {platform.system()}/{platform.machine()} 的 starcore-proxy-gw 或 sing-box"
        rt = await db.get(ProxyRuntimeState, tenant_id)
        if rt is None:
            rt = ProxyRuntimeState(tenant_id=tenant_id)
            db.add(rt)
        rt.status = "error"
        rt.pid = 0
        rt.error_message = err
        rt.last_checked_at = utcnow()
        await db.commit()
        return {"ok": False, "status": "error", "error": err, "message": "缺少代理核心"}

    # Warm up Go hot-swap daemon immediately if present
    if stats["go_gateway_available"]:
        await proxy_gateway._ensure_go_gateway_running()
        stats = proxy_gateway.get_stats()

    rt = await db.get(ProxyRuntimeState, tenant_id)
    if rt is None:
        rt = ProxyRuntimeState(tenant_id=tenant_id)
        db.add(rt)
    rt.status = "running"
    rt.engine = f"single-port:{stats['mode']}"
    rt.pid = int(stats["pid"] or 0)
    rt.error_message = ""
    rt.last_checked_at = utcnow()
    msg = f"单端口热插拔网关已就绪（模式：{stats['mode']}，监听 :{stats['socks_port']}，按需激活路由）"
    db.add(EventLog(tenant_id=tenant_id, level="info", event_type="PROXY_GATEWAY_START", message=msg))
    await db.commit()
    return {"ok": True, "status": "running", "pid": rt.pid, "message": msg}


async def stop_tenant_proxy_gateway(db: AsyncSession, tenant_id: str) -> dict[str, Any]:
    """Deactivate ONLY this tenant's routes from the single-port gateway (zero impact on other tenants)."""
    removed = await proxy_gateway.deactivate_tenant_routes(tenant_id)
    rt = await db.get(ProxyRuntimeState, tenant_id)
    if rt is None:
        rt = ProxyRuntimeState(tenant_id=tenant_id)
        db.add(rt)
    rt.status = "stopped"
    rt.pid = 0
    rt.error_message = ""
    rt.last_checked_at = utcnow()
    db.add(
        EventLog(
            tenant_id=tenant_id,
            level="warn",
            event_type="PROXY_GATEWAY_STOP",
            message=f"已暂停本租户代理路由（注销 {removed} 条活跃路由，不影响其他租户）",
        )
    )
    await db.commit()
    return {"ok": True, "status": "stopped", "removed_routes": removed}


def _decode_proxy_password(proxy: ProxyServer) -> str:
    if not proxy.password_cipher:
        return ""
    try:
        return decrypt_secret_bytes(proxy.password_cipher).decode("utf-8")
    except Exception:
        return ""


def _parse_host_port(endpoint: str) -> tuple[str, int] | None:
    clean = endpoint.strip()
    for prefix in ("socks5://", "http://", "https://"):
        if clean.lower().startswith(prefix):
            clean = clean[len(prefix) :]
    if "@" in clean:
        clean = clean.rsplit("@", 1)[-1]
    clean = clean.split("/", 1)[0]
    if ":" not in clean:
        return None
    host, _, port_s = clean.rpartition(":")
    try:
        port = int(port_s)
        return (host.strip(), port) if host.strip() and 1 <= port <= 65535 else None
    except ValueError:
        return None


async def _probe_tcp(host: str, port: int, timeout: float = 2.5) -> tuple[bool, int, str]:
    t0 = time.perf_counter()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        writer.close()
        return True, max(1, int((time.perf_counter() - t0) * 1000)), "TCP 握手成功"
    except asyncio.TimeoutError:
        return False, 0, f"连接超时 ({timeout:.1f}s)"
    except Exception as exc:
        return False, 0, f"连接失败：{exc}"


def _unpack_probe_result(res: tuple) -> tuple[bool, int, int, str]:
    """Accept either 4-tuple (ok, rtt_ms, handshake_ms, msg) or legacy 3-tuple (ok, ms, msg)."""
    if len(res) >= 4:
        return bool(res[0]), int(res[1] or 0), int(res[2] or 0), str(res[3] or "")
    return bool(res[0]), int(res[1] or 0), 0, str(res[2] or "")


async def _probe_telegram_proxy(
    proxy_proto: int,
    host: str,
    port: int,
    username: str = "",
    password: str = "",
) -> tuple[bool, int, int, str]:
    """
    REAL Telegram probe over SOCKS5 / HTTP proxy returning:
        (ok, communication_rtt_ms, handshake_ms, message)
    1. `handshake_ms`: full MTProto connect + DH key exchange (`client.connect()`).
    2. `communication_rtt_ms`: lightweight `PingRequest` round-trip AFTER connected (true communication latency).
    """
    tcp_ok, _, tcp_msg = await _probe_tcp(host, port, timeout=2.5)
    if not tcp_ok:
        return False, 0, 0, f"代理端口不可达（{tcp_msg}）"

    import random
    from telethon import TelegramClient
    from telethon.sessions import MemorySession
    from telethon.tl.functions import PingRequest

    proxy_tuple: tuple = (proxy_proto, host, port, True, username, password) if username else (proxy_proto, host, port)
    env = OFFICIAL_API_ENVIRONMENTS.get(TELEGRAM_TEST_API_ID, {})
    client = TelegramClient(
        MemorySession(),
        TELEGRAM_TEST_API_ID,
        TELEGRAM_TEST_API_HASH,
        proxy=proxy_tuple,
        device_model=env.get("device_model", "Desktop"),
        system_version=env.get("system_version", "Windows 10"),
        app_version=env.get("app_version", "6.7.8 x64"),
        connection_retries=1,
        retry_delay=0,
        request_retries=1,
        timeout=6,
    )
    hs_ms = 0
    t_hs = time.perf_counter()
    try:
        await asyncio.wait_for(client.connect(), timeout=8.5)
        hs_ms = max(1, int((time.perf_counter() - t_hs) * 1000))
        if not client.is_connected():
            return False, 0, 0, "Telegram DC 握手失败"
        t_rtt = time.perf_counter()
        try:
            await asyncio.wait_for(
                client(PingRequest(ping_id=random.randint(1, (1 << 62) - 1))),
                timeout=4.5,
            )
            rtt_ms = max(1, int((time.perf_counter() - t_rtt) * 1000))
        except asyncio.TimeoutError:
            return False, 0, hs_ms, f"Telegram 握手成功但通信超时（握手 {hs_ms}ms）"
        return True, rtt_ms, hs_ms, f"Telegram 通信 {rtt_ms}ms（握手 {hs_ms}ms）"
    except asyncio.TimeoutError:
        return False, 0, 0, "Telegram MTProto 握手超时（8.5s）"
    except Exception as exc:
        return False, 0, hs_ms, f"握手失败：{str(exc)[:120]}"
    finally:
        try:
            await asyncio.wait_for(client.disconnect(), timeout=1.5)
        except Exception:
            pass


async def _probe_socks5_telegram(host: str, port: int, username: str = "", password: str = "") -> tuple[bool, int, int, str]:
    import socks

    return await _probe_telegram_proxy(socks.SOCKS5, host, port, username, password)


async def _probe_http_telegram(host: str, port: int, username: str = "", password: str = "") -> tuple[bool, int, int, str]:
    import socks

    return await _probe_telegram_proxy(socks.HTTP, host, port, username, password)


async def test_single_proxy_real(
    proxy: ProxyServer,
    on_progress: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Run real connectivity check on a manual proxy OR ephemeral single-port batch probe for a subscription."""
    if proxy.proxy_type == "订阅":
        nodes = list(proxy.subscription_nodes or [])
        if not nodes:
            proxy.is_valid = False
            proxy.nodes_online = 0
            proxy.latency_ms = 0
            proxy.last_test_result = "请先刷新订阅以解析真实节点"
            proxy.last_tested_at = utcnow()
            return {"ok": False, "message": proxy.last_test_result}

        if on_progress is not None:
            await on_progress(
                {
                    "proxy_id": proxy.id,
                    "proxy_name": proxy.name,
                    "scope": "subscription",
                    "stage": "preparing",
                    "done": 0,
                    "total": len(nodes),
                    "ok_count": 0,
                    "failed_count": 0,
                    "avg_latency_ms": 0,
                    "current_node": "正在初始化云端测速通道...",
                    "finished": False,
                }
            )

        async def _on_node_done(
            nc: dict[str, Any],
            done_c: int,
            total_c: int,
            ok_c: int,
            fail_c: int,
            avg_ms: int,
        ) -> None:
            if on_progress is not None:
                await on_progress(
                    {
                        "proxy_id": proxy.id,
                        "proxy_name": proxy.name,
                        "scope": "subscription",
                        "stage": "testing",
                        "done": done_c,
                        "total": total_c,
                        "ok_count": ok_c,
                        "failed_count": fail_c,
                        "avg_latency_ms": avg_ms,
                        "current_node": str(nc.get("name") or ""),
                        "last_node_key": str(nc.get("node_key") or ""),
                        "last_ok": bool(nc.get("ok")),
                        "last_latency_ms": int(nc.get("latency_ms") or 0),
                        "last_handshake_ms": int(nc.get("handshake_ms") or 0),
                        "last_error": str(nc.get("last_error") or ""),
                        "finished": False,
                    }
                )

        try:
            updated_nodes = await proxy_gateway.run_ephemeral_batch_probe(
                proxy.tenant_id, proxy.id, nodes, on_node_done=_on_node_done
            )
        except Exception as exc:
            proxy.last_test_result = f"测速失败：{exc}"
            proxy.last_tested_at = utcnow()
            if on_progress is not None:
                await on_progress(
                    {
                        "proxy_id": proxy.id,
                        "proxy_name": proxy.name,
                        "scope": "subscription",
                        "stage": "error",
                        "done": 0,
                        "total": len(nodes),
                        "ok_count": 0,
                        "failed_count": len(nodes),
                        "avg_latency_ms": 0,
                        "current_node": str(exc)[:140],
                        "finished": True,
                    }
                )
            return {"ok": False, "message": proxy.last_test_result}

        latencies = [int(n.get("latency_ms") or 0) for n in updated_nodes if n.get("ok") and int(n.get("latency_ms") or 0) > 0]
        handshakes = [int(n.get("handshake_ms") or 0) for n in updated_nodes if n.get("ok") and int(n.get("handshake_ms") or 0) > 0]
        ok_cnt = sum(1 for n in updated_nodes if n.get("ok"))

        proxy.subscription_nodes = updated_nodes
        proxy.nodes_total = len(updated_nodes)
        proxy.nodes_online = ok_cnt
        proxy.is_valid = ok_cnt > 0
        proxy.latency_ms = round(sum(latencies) / len(latencies)) if latencies else 0
        proxy.handshake_ms = round(sum(handshakes) / len(handshakes)) if handshakes else 0
        if latencies:
            hs_txt = f" · 握手 {proxy.handshake_ms}ms" if proxy.handshake_ms > 0 else ""
            proxy.last_test_result = f"实测通过 {ok_cnt}/{len(updated_nodes)} 节点（通信 {proxy.latency_ms}ms{hs_txt}，测速路由已自动释放）"
        else:
            proxy.last_test_result = f"实测通过 {ok_cnt}/{len(updated_nodes)} 节点（均无法连 Telegram）"
        proxy.last_tested_at = utcnow()
        if on_progress is not None:
            await on_progress(
                {
                    "proxy_id": proxy.id,
                    "proxy_name": proxy.name,
                    "scope": "subscription",
                    "stage": "done",
                    "done": len(updated_nodes),
                    "total": len(updated_nodes),
                    "ok_count": ok_cnt,
                    "failed_count": len(updated_nodes) - ok_cnt,
                    "avg_latency_ms": proxy.latency_ms,
                    "current_node": proxy.last_test_result,
                    "finished": True,
                }
            )
        return {
            "ok": proxy.is_valid,
            "latency_ms": proxy.latency_ms,
            "handshake_ms": proxy.handshake_ms,
            "nodes_online": ok_cnt,
            "nodes_total": len(updated_nodes),
            "message": proxy.last_test_result,
        }

    hp = _parse_host_port(proxy.endpoint)
    if not hp:
        proxy.is_valid = False
        proxy.nodes_online = 0
        proxy.latency_ms = 0
        proxy.last_test_result = "代理地址格式错误，应为 host:port"
        proxy.last_tested_at = utcnow()
        return {"ok": False, "latency_ms": 0, "message": proxy.last_test_result}

    host, port = hp
    pwd = _decode_proxy_password(proxy)
    if on_progress is not None:
        await on_progress(
            {
                "proxy_id": proxy.id,
                "proxy_name": proxy.name,
                "scope": "node",
                "stage": "testing",
                "done": 0,
                "total": 1,
                "ok_count": 0,
                "failed_count": 0,
                "avg_latency_ms": 0,
                "current_node": proxy.name,
                "finished": False,
            }
        )
    if proxy.proxy_type.upper() == "SOCKS5":
        ok, ms, hs_ms, msg = _unpack_probe_result(await _probe_socks5_telegram(host, port, proxy.username, pwd))
    elif proxy.proxy_type.upper() == "HTTP":
        ok, ms, hs_ms, msg = _unpack_probe_result(await _probe_http_telegram(host, port, proxy.username, pwd))
    else:
        ok, ms, hs_ms, msg = _unpack_probe_result(await _probe_tcp(host, port))

    proxy.is_valid = ok
    proxy.nodes_total = 1
    proxy.nodes_online = 1 if ok else 0
    proxy.latency_ms = ms
    proxy.handshake_ms = hs_ms
    proxy.last_test_result = msg
    proxy.last_tested_at = utcnow()
    if on_progress is not None:
        await on_progress(
            {
                "proxy_id": proxy.id,
                "proxy_name": proxy.name,
                "scope": "node",
                "stage": "done" if ok else "error",
                "done": 1,
                "total": 1,
                "ok_count": 1 if ok else 0,
                "failed_count": 0 if ok else 1,
                "avg_latency_ms": ms,
                "last_handshake_ms": hs_ms,
                "current_node": msg,
                "finished": True,
            }
        )
    return {"ok": ok, "latency_ms": ms, "handshake_ms": hs_ms, "message": msg}


async def test_single_subscription_node_real(
    proxy: ProxyServer,
    node_key: str,
    on_progress: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Ephemerally mount & probe ONE specific node inside a subscription, update JSONB & latency immediately."""
    nodes = [dict(n) for n in (proxy.subscription_nodes or []) if isinstance(n, dict)]
    target_idx = -1
    for idx, n in enumerate(nodes):
        nk = str(n.get("node_key") or _node_key(n))
        if nk == node_key:
            target_idx = idx
            break
    if target_idx < 0:
        raise ValueError("未找到指定节点，请刷新订阅列表后重试")

    target_node = nodes[target_idx]
    node_name = str(target_node.get("name") or "未命名节点")
    if on_progress is not None:
        await on_progress(
            {
                "proxy_id": proxy.id,
                "proxy_name": proxy.name,
                "scope": "node",
                "stage": "testing",
                "done": 0,
                "total": 1,
                "ok_count": 0,
                "failed_count": 0,
                "avg_latency_ms": 0,
                "current_node": f"正在测速节点：{node_name}",
                "last_node_key": node_key,
                "finished": False,
            }
        )

    probed_list = await proxy_gateway.run_ephemeral_batch_probe(proxy.tenant_id, proxy.id, [target_node])
    updated_node = probed_list[0] if probed_list else target_node
    nodes[target_idx] = updated_node

    ok_cnt = sum(1 for n in nodes if n.get("ok"))
    latencies = [int(n.get("latency_ms") or 0) for n in nodes if n.get("ok") and int(n.get("latency_ms") or 0) > 0]
    handshakes = [int(n.get("handshake_ms") or 0) for n in nodes if n.get("ok") and int(n.get("handshake_ms") or 0) > 0]
    avg_lat = round(sum(latencies) / len(latencies)) if latencies else 0
    avg_hs = round(sum(handshakes) / len(handshakes)) if handshakes else 0

    proxy.subscription_nodes = nodes
    proxy.nodes_total = len(nodes)
    proxy.nodes_online = ok_cnt
    proxy.is_valid = ok_cnt > 0
    if avg_lat > 0:
        proxy.latency_ms = avg_lat
    if avg_hs > 0:
        proxy.handshake_ms = avg_hs
    proxy.last_tested_at = utcnow()

    node_ok = bool(updated_node.get("ok"))
    node_ms = int(updated_node.get("latency_ms") or 0)
    node_hs = int(updated_node.get("handshake_ms") or 0)
    node_err = str(updated_node.get("last_error") or "")
    if node_ok:
        msg = f"{node_name}：通信 {node_ms}ms" + (f"（握手 {node_hs}ms）" if node_hs > 0 else "")
    else:
        msg = f"{node_name}：{node_err or '不可用'}"

    if on_progress is not None:
        await on_progress(
            {
                "proxy_id": proxy.id,
                "proxy_name": proxy.name,
                "scope": "node",
                "stage": "done" if node_ok else "error",
                "done": 1,
                "total": 1,
                "ok_count": 1 if node_ok else 0,
                "failed_count": 0 if node_ok else 1,
                "avg_latency_ms": node_ms,
                "current_node": msg,
                "last_node_key": node_key,
                "last_ok": node_ok,
                "last_latency_ms": node_ms,
                "last_handshake_ms": node_hs,
                "last_error": node_err,
                "finished": True,
            }
        )

    return {
        "ok": node_ok,
        "proxy_id": proxy.id,
        "node_key": node_key,
        "name": node_name,
        "latency_ms": node_ms,
        "handshake_ms": node_hs,
        "last_error": node_err,
        "message": msg,
        "proxy_latency_ms": proxy.latency_ms,
        "proxy_handshake_ms": proxy.handshake_ms,
        "nodes_online": ok_cnt,
        "nodes_total": len(nodes),
    }


async def test_proxies_concurrent(
    proxies: list[ProxyServer],
    on_progress: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> None:
    if not proxies:
        return
    await asyncio.gather(*(test_single_proxy_real(p, on_progress=on_progress) for p in proxies))


def visible_proxy_clause(tenant_id: str):
    """SQLAlchemy filter matching proxies owned by tenant OR global platform system proxies."""
    return or_(ProxyServer.tenant_id == tenant_id, ProxyServer.is_system.is_(True))


def proxy_allowed_for_plan(proxy: ProxyServer, plan_code: str) -> bool:
    """Return True if a proxy is owned by the tenant or allowed for the tenant's subscription plan."""
    if not proxy.is_system:
        return True
    allowed = [str(x).strip().lower() for x in (getattr(proxy, "allowed_plans", None) or []) if str(x).strip()]
    if not allowed:
        return True
    return (plan_code or "free").strip().lower() in allowed


async def get_tenant_plan_code(db: AsyncSession, tenant_id: str) -> str:
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id))
    return str(sub.plan_code if sub else "free")


def _proxy_has_usable_endpoint(proxy: ProxyServer) -> bool:
    if not proxy.enabled:
        return False
    if proxy.proxy_type == "订阅":
        nodes = [n for n in (proxy.subscription_nodes or []) if isinstance(n, dict) and supports_subscription_node(n)]
        return len(nodes) > 0
    return _parse_host_port(proxy.endpoint) is not None


async def has_available_proxies(db: AsyncSession, tenant_id: str) -> bool:
    """Return True if the tenant has at least one usable own or plan-eligible system proxy/node."""
    plan_code = await get_tenant_plan_code(db, tenant_id)
    proxies = (
        await db.scalars(
            select(ProxyServer).where(visible_proxy_clause(tenant_id), ProxyServer.enabled.is_(True))
        )
    ).all()
    return any(_proxy_has_usable_endpoint(p) and proxy_allowed_for_plan(p, plan_code) for p in proxies)


async def ensure_account_has_bound_proxy(
    db: AsyncSession,
    tenant_id: str,
    account: Any,
) -> ProxyServer | None:
    """
    Enforce mandatory proxy binding whenever usable proxies/nodes exist (own OR plan-eligible system).
    - If NO usable proxies exist in the tenant or system: returns None (direct allowed).
    - If usable proxies exist: account MUST have a valid enabled proxy bound, otherwise raises RuntimeError.
    """
    plan_code = await get_tenant_plan_code(db, tenant_id)
    proxies = (
        await db.scalars(
            select(ProxyServer).where(visible_proxy_clause(tenant_id), ProxyServer.enabled.is_(True))
        )
    ).all()
    usable = [p for p in proxies if _proxy_has_usable_endpoint(p) and proxy_allowed_for_plan(p, plan_code)]
    if not usable:
        return None
    by_id = {p.id: p for p in usable}
    pid = getattr(account, "proxy_id", None)
    if pid and pid in by_id:
        return by_id[pid]
    label = (
        getattr(account, "handle", None)
        or getattr(account, "display_name", None)
        or getattr(account, "phone", None)
        or "该账号"
    )
    if pid:
        raise RuntimeError(
            f"账号「{label}」所绑定的代理已失效或被停用。当前存在可用代理节点，请先在「账号管理」重新绑定代理后再上线或执行任务"
        )
    raise RuntimeError(
        f"当前存在可用的系统/自定义代理节点，账号「{label}」尚未绑定代理，禁止直连上线或执行任务。请先到「账号管理」为该账号绑定节点（支持批量智能分配）"
    )


async def resolve_telethon_proxy(
    db: AsyncSession, tenant_id: str, proxy_id: str | None, proxy_node_key: str = ""
) -> tuple | None:
    """
    Resolve Telethon SOCKS5/HTTP tuple for an account's pinned proxy (own or system).
    For airport subscriptions (Plan B): lazily registers ONLY this account's exact node
    onto the single-port gateway and returns `(socks.SOCKS5, host, single_port, True, route_id, secret)`.
    """
    if not proxy_id:
        return None
    proxy = await db.scalar(
        select(ProxyServer).where(
            ProxyServer.id == proxy_id,
            visible_proxy_clause(tenant_id),
            ProxyServer.enabled.is_(True),
        )
    )
    if proxy is None:
        return None
    import socks

    if proxy.proxy_type == "订阅":
        rt = await db.get(ProxyRuntimeState, tenant_id)
        if rt and rt.status == "stopped":
            raise RuntimeError("当前租户代理网关已手动停止，请先在「代理与节点」恢复启动")

        nodes = [n for n in (proxy.subscription_nodes or []) if isinstance(n, dict) and supports_subscription_node(n)]
        if not nodes:
            return None
        chosen = None
        if proxy_node_key:
            for n in nodes:
                nk = str(n.get("node_key") or _node_key(n))
                if nk == proxy_node_key:
                    chosen = n
                    break
        if chosen is None:
            healthy = [n for n in nodes if n.get("ok")]
            chosen = healthy[0] if healthy else nodes[0]

        nk = str(chosen.get("node_key") or _node_key(chosen))
        route_id = str(chosen.get("route_id") or make_route_id(tenant_id, proxy.id, nk))
        host, port, uname, pwd = await proxy_gateway.ensure_route_active(tenant_id, route_id, chosen)
        return (socks.SOCKS5, host, port, True, uname, pwd)

    hp = _parse_host_port(proxy.endpoint)
    if not hp:
        return None
    host, port = hp
    pwd = _decode_proxy_password(proxy)
    ptype = socks.HTTP if proxy.proxy_type.upper() == "HTTP" else socks.SOCKS5
    if proxy.username:
        return (ptype, host, port, True, proxy.username, pwd)
    return (ptype, host, port)


def is_network_error_text(raw: str) -> bool:
    """Return True if an exception message indicates a transient network / proxy failure (eligible for auto-switch)."""
    txt = str(raw or "").strip().lower()
    if not txt:
        return False
    non_net_markers = (
        "unauthorized",
        "authkeyunregistered",
        "sessionrevoked",
        "sessionexpired",
        "userdeactivatedban",
        "flood_wait",
        "floodwait",
        "peer_flood",
        "peerflood",
        "chatwriteforbidden",
        "chat admin privileges",
        "chat_send_media_forbidden",
        "chat_send_photos_forbidden",
        "user_banned_in_channel",
        "channel_private",
        "slowmode_wait",
        "未授权",
        "已封禁",
        "已失效",
        "禁止发言",
        "禁止发图",
        "仅管理员",
        "手动停止",
    )
    if any(m in txt for m in non_net_markers):
        return False
    net_markers = (
        "timeout",
        "timed out",
        "timeouterror",
        "connection",
        "connect_failed",
        "proxy",
        "socks",
        "eof",
        "broken pipe",
        "reset by peer",
        "refused",
        "unreachable",
        "network",
        "socket",
        "ssl",
        "tls",
        "reality",
        "i/o",
        "oserror",
        "握手失败",
        "连接超时",
        "代理",
        "节点",
        "网络",
        "断开连接",
    )
    return any(m in txt for m in net_markers)


def simplify_tg_error(raw: str) -> dict[str, str]:
    """
    Convert raw Telethon / SOCKS5 / sing-box errors into a concise Chinese message,
    machine category, and suggested follow-up label for clean UI rendering.
    """
    import re

    txt = str(raw or "").strip()
    low = txt.lower()

    if not txt:
        return {"short": "未知异常", "category": "unknown", "followup": "本轮不再重试"}

    if "代理网关已手动停止" in txt:
        return {"short": "代理网关已手动停止，请先启动网关", "category": "gateway_stopped", "followup": "需启动代理网关"}

    if "userdeactivatedban" in low or "userdeactivated" in low or "phone_number_banned" in low or "已被 telegram 封禁" in low or "已被封禁" in low:
        return {"short": "账号已被 Telegram 封禁", "category": "account_banned", "followup": "自动换号"}

    if "frozen_method_invalid" in low or "account_frozen" in low or "frozen" in low or "冻结" in txt:
        return {"short": "账号已被 Telegram 冻结", "category": "account_frozen", "followup": "自动换号"}

    if any(k in low for k in ("authkeyunregistered", "authkeyduplicated", "sessionrevoked", "sessionexpired", "unauthorized", "会话未授权", "授权已失效", "已被踢出")):
        return {"short": "账号授权已失效，需重新登录", "category": "account_auth", "followup": "自动换号"}

    if "peer_flood" in low or "peerflood" in low:
        return {"short": "账号触发频控限制 (PeerFlood)", "category": "account_flood", "followup": "自动换号"}

    if "flood_wait" in low or "floodwait" in low or "a wait of" in low:
        m = re.search(r"(\d+)\s*s|wait of\s+(\d+)|flood_wait_(\d+)", low)
        secs = next((g for g in (m.groups() if m else ()) if g), "")
        sec_tip = f" ({secs}s)" if secs else ""
        return {"short": f"账号触发 Telegram 频控冷却{sec_tip}", "category": "account_flood", "followup": "自动换号"}

    if "chat admin privileges are required" in low and ("sendmediarequest" in low or "send_file" in low):
        return {"short": "该群禁止普通成员发图/媒体（仅管理员）", "category": "media_forbidden", "followup": "禁图改纯文"}

    if any(k in low for k in ("chat_send_media_forbidden", "chat_send_photos_forbidden", "send_media_invalid", "chat_send_gifs_forbidden")):
        return {"short": "该群禁止发送图片或媒体附件", "category": "media_forbidden", "followup": "禁图改纯文"}

    if "chat admin privileges are required" in low:
        return {"short": "该群/频道仅管理员可发言", "category": "group_readonly", "followup": "本轮不再重试"}

    if "chatwriteforbidden" in low or "can't write in this chat" in low:
        return {"short": "目标群全员禁言或禁止发言", "category": "group_readonly", "followup": "本轮不再重试"}

    if "chat_restricted" in low or "chatrestrictederror" in low or "the chat is restricted" in low:
        return {"short": "目标群受限，无法发送", "category": "group_readonly", "followup": "本轮不再重试"}

    if "user_banned_in_channel" in low or "you're banned from sending" in low:
        return {"short": "该账号在本群被禁言或移出", "category": "account_muted", "followup": "自动换号"}

    if "slowmode_wait" in low or "slowmodewait" in low:
        m = re.search(r"(\d+)\s*s|wait of\s+(\d+)|slowmode_wait_(\d+)", low)
        secs = next((g for g in (m.groups() if m else ()) if g), "")
        sec_tip = f" ({secs}s)" if secs else ""
        return {"short": f"触发群慢速模式间隔限制{sec_tip}", "category": "slowmode", "followup": "本轮跳过"}

    if any(k in low for k in ("channel_private", "channelprivate", "not part of", "join the group and retry", "cannot get entity from a channel")):
        return {"short": "账号尚未加入该私有群，请勾选「加入新群组」或先加群", "category": "not_in_group", "followup": "需先加群"}

    if any(k in low for k in ("usernamenotoccupied", "usernameinvalid", "no user has", "cannot find any entity", "nobody is using this username")):
        return {"short": "群链接无效或已失效", "category": "group_invalid", "followup": "本轮不再重试"}

    if any(k in low for k in ("chatidinvalid", "peeridinvalid", "channelinvalid", "chat_migrated")):
        return {"short": "目标群标识无效或已迁移", "category": "group_invalid", "followup": "本轮不再重试"}

    if "message_too_long" in low or "messagetoolong" in low:
        return {"short": "发送文案超出 Telegram 字数上限", "category": "content_error", "followup": "需缩短文案"}

    if "userprivacyrestricted" in low:
        return {"short": "对方隐私设置限制，无法操作", "category": "privacy", "followup": "本轮不再重试"}

    if "useralreadyparticipant" in low:
        return {"short": "账号/用户已在目标群内", "category": "already_in", "followup": "已跳过"}

    if "userchannelstoomuch" in low or "channels_too_much" in low:
        return {"short": "加群数量已达 Telegram 上限", "category": "limit", "followup": "自动换号"}

    if "reality verification failed" in low:
        return {"short": "代理节点 Reality 鉴权失败", "category": "network", "followup": "自动换网"}

    if any(k in low for k in ("timeout", "timed out", "i/o timeout", "context deadline")):
        return {"short": "代理节点或网络连接超时", "category": "network", "followup": "自动换网"}

    if is_network_error_text(txt):
        return {"short": "代理节点连接失败（网络波动或节点不可用）", "category": "network", "followup": "自动换网"}

    # Clean up Telethon "(caused by ...)" boilerplate for any remaining unmapped error
    cleaned = re.sub(r"\s*\(caused by [^)]+\)", "", txt).strip()
    return {"short": cleaned[:95], "category": "other", "followup": "本轮不再重试"}


async def pick_healthy_proxy_candidates(
    db: AsyncSession,
    tenant_id: str,
    current_proxy_id: str | None,
    current_node_key: str = "",
    excluded_pairs: set[tuple[str, str]] | None = None,
    *,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """
    Pick alternate healthy proxy/node candidates for Plan B auto-network failover.
    Priority:
      1. Healthy (`ok=True`) nodes in the same subscription (lowest latency first)
      2. Healthy (`ok=True`) nodes in other enabled subscriptions
      3. Valid direct SOCKS5/HTTP proxies
      4. Untested nodes in the same subscription (fallback if user hasn't run speed test yet)
    """
    excluded = set(excluded_pairs or set())
    if current_proxy_id:
        excluded.add((current_proxy_id, current_node_key or ""))

    proxies = (
        await db.scalars(
            select(ProxyServer).where(visible_proxy_clause(tenant_id), ProxyServer.enabled.is_(True))
        )
    ).all()

    scored: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
    for p in proxies:
        is_same = 0 if (current_proxy_id and p.id == current_proxy_id) else 1
        if p.proxy_type == "订阅":
            nodes = [n for n in (p.subscription_nodes or []) if isinstance(n, dict) and supports_subscription_node(n)]
            for idx, n in enumerate(nodes):
                nk = str(n.get("node_key") or _node_key(n))
                if not nk or (p.id, nk) in excluded:
                    continue
                is_ok = bool(n.get("ok"))
                lat = int(n.get("latency_ms") or 0)
                has_err = bool(n.get("last_error"))
                if is_ok:
                    tier = 0 if is_same == 0 else 1
                    lat_score = lat if lat > 0 else 9999
                elif not has_err:
                    # Untested node: try only after known healthy nodes
                    tier = 3 if is_same == 0 else 4
                    lat_score = 10000 + idx
                else:
                    continue
                node_name = str(n.get("name") or f"节点#{idx + 1}")
                scored.append(
                    (
                        (tier, lat_score, idx),
                        {
                            "proxy_id": p.id,
                            "proxy_node_key": nk,
                            "label": f"{p.name} · {node_name}",
                            "node_name": node_name,
                            "latency_ms": lat,
                            "ok": is_ok,
                        },
                    )
                )
        else:
            if (p.id, "") in excluded:
                continue
            if not _parse_host_port(p.endpoint):
                continue
            tier = 2 if p.is_valid else 5
            lat = int(p.latency_ms or 0)
            scored.append(
                (
                    (tier, lat if lat > 0 else 9999, 0),
                    {
                        "proxy_id": p.id,
                        "proxy_node_key": "",
                        "label": f"{p.name} ({p.proxy_type})",
                        "node_name": p.name,
                        "latency_ms": lat,
                        "ok": bool(p.is_valid),
                    },
                )
            )

    scored.sort(key=lambda item: item[0])
    return [item[1] for item in scored[: max(1, limit)]]


async def prewarm_accounts_proxy_routes(
    db: AsyncSession, tenant_id: str, account_proxy_pairs: list[tuple[str | None, str]]
) -> int:
    """Batch-mount subscription routes for a concurrent batch of accounts in one single gateway reload."""
    proxy_ids = {pid for pid, _ in account_proxy_pairs if pid}
    if not proxy_ids:
        return 0
    rt = await db.get(ProxyRuntimeState, tenant_id)
    if rt and rt.status == "stopped":
        return 0
    proxies = (
        await db.scalars(
            select(ProxyServer).where(
                visible_proxy_clause(tenant_id),
                ProxyServer.id.in_(list(proxy_ids)),
                ProxyServer.enabled.is_(True),
                ProxyServer.proxy_type == "订阅",
            )
        )
    ).all()
    by_id = {p.id: p for p in proxies}
    to_mount: list[tuple[str, dict[str, Any]]] = []
    seen_rids: set[str] = set()
    for pid, node_key in account_proxy_pairs:
        if not pid or pid not in by_id:
            continue
        p = by_id[pid]
        nodes = [n for n in (p.subscription_nodes or []) if isinstance(n, dict) and supports_subscription_node(n)]
        if not nodes:
            continue
        chosen = None
        if node_key:
            for n in nodes:
                nk = str(n.get("node_key") or _node_key(n))
                if nk == node_key:
                    chosen = n
                    break
        if chosen is None:
            healthy = [n for n in nodes if n.get("ok")]
            chosen = healthy[0] if healthy else nodes[0]
        nk = str(chosen.get("node_key") or _node_key(chosen))
        rid = str(chosen.get("route_id") or make_route_id(tenant_id, p.id, nk))
        if rid not in seen_rids:
            seen_rids.add(rid)
            to_mount.append((rid, chosen))
    if not to_mount:
        return 0
    return await proxy_gateway.ensure_routes_batch_active(tenant_id, to_mount)


def shutdown_all_tenant_gateways() -> None:
    proxy_gateway.shutdown()


# =============================================================================
# BACKGROUND SYSTEM PROXY AUTO-PROBE SCHEDULER (SUPERADMIN CONFIGURABLE)
# =============================================================================
DEFAULT_SYSTEM_PROXY_PROBE_CONFIG: dict[str, Any] = {
    "enabled": True,
    "interval_minutes": 30,
}


class SystemProxyProbeScheduler:
    """
    Periodically speed-tests all enabled system proxies/subscriptions in the background
    so tenants always see fresh latency & online node counts out of the box.
    Controlled by Super Admin via PlatformSetting('system_proxy_probe').
    """

    def __init__(self) -> None:
        self._task: asyncio.Task[Any] | None = None
        self._stop_event = asyncio.Event()
        self._wakeup_event = asyncio.Event()
        self._run_lock = asyncio.Lock()
        self._in_progress: bool = False
        self._last_run_at: str = ""
        self._next_run_at: str = ""
        self._last_summary: str = ""
        self._last_error: str = ""
        self._last_tested_count: int = 0

    def get_status(self) -> dict[str, Any]:
        return {
            "in_progress": self._in_progress,
            "last_run_at": self._last_run_at,
            "next_run_at": self._next_run_at,
            "last_summary": self._last_summary,
            "last_error": self._last_error,
            "last_tested_count": self._last_tested_count,
        }

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event = asyncio.Event()
        self._wakeup_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="system-proxy-probe-scheduler")

    async def stop(self) -> None:
        self._stop_event.set()
        self._wakeup_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None

    def notify_config_changed(self) -> None:
        self._wakeup_event.set()

    async def _load_config(self) -> dict[str, Any]:
        import saas.database as saas_db
        from saas.models import PlatformSetting

        try:
            async with saas_db.SessionLocal() as db:
                await saas_db.clear_tenant_context(db)
                ps = await db.get(PlatformSetting, "system_proxy_probe")
                val = dict(ps.value) if (ps and isinstance(ps.value, dict)) else dict(DEFAULT_SYSTEM_PROXY_PROBE_CONFIG)
        except Exception:
            val = dict(DEFAULT_SYSTEM_PROXY_PROBE_CONFIG)
        enabled = bool(val.get("enabled", True))
        try:
            interval = int(val.get("interval_minutes", 30))
        except Exception:
            interval = 30
        interval = max(5, min(1440, interval))
        return {"enabled": enabled, "interval_minutes": interval}

    async def run_once(self) -> dict[str, Any]:
        import saas.database as saas_db
        from saas.realtime import realtime_hub

        if self._run_lock.locked():
            return {"ok": True, "already_running": True, "status": self.get_status()}

        async with self._run_lock:
            self._in_progress = True
            self._last_error = ""
            tested = 0
            total_online = 0
            total_nodes = 0
            parts: list[str] = []
            try:
                async with saas_db.SessionLocal() as db:
                    await saas_db.clear_tenant_context(db)
                    sys_proxies = (
                        await db.scalars(
                            select(ProxyServer)
                            .where(ProxyServer.is_system.is_(True), ProxyServer.enabled.is_(True))
                            .order_by(ProxyServer.created_at.asc())
                        )
                    ).all()
                    if not sys_proxies:
                        self._last_run_at = utcnow().isoformat()
                        self._last_tested_count = 0
                        self._last_summary = "当前暂无已启用的系统代理/订阅"
                        return {"ok": True, "tested": 0, "status": self.get_status()}

                    for p in sys_proxies:
                        if self._stop_event.is_set():
                            break
                        try:
                            await test_single_proxy_real(p)
                            tested += 1
                            total_online += int(p.nodes_online or 0)
                            total_nodes += max(1, int(p.nodes_total or 1))
                            lat_val = int(p.latency_ms or 0)
                            hs_val = int(getattr(p, "handshake_ms", 0) or 0)
                            if lat_val > 0 and hs_val > 0:
                                lat_txt = f"通信{lat_val}ms·握{hs_val}ms"
                            elif lat_val > 0:
                                lat_txt = f"通信{lat_val}ms"
                            else:
                                lat_txt = "--"
                            parts.append(f"{p.short_name or p.name}({p.nodes_online}/{p.nodes_total}·{lat_txt})")
                        except Exception as exc:
                            parts.append(f"{p.short_name or p.name}(失败:{str(exc)[:40]})")
                        await db.commit()

                self._last_run_at = utcnow().isoformat()
                self._last_tested_count = tested
                self._last_summary = (
                    f"已轮询 {tested} 项系统线路 · 在线节点 {total_online}/{total_nodes}"
                    + (f"（{'；'.join(parts[:3])}）" if parts else "")
                )
                # Notify active tenant sockets so proxy latency views refresh automatically
                try:
                    for tid in list(getattr(realtime_hub, "_conns", {}).keys()):
                        await realtime_hub.broadcast(tid, "proxy_updated", {"action": "system_probe"})
                except Exception:
                    pass
                return {"ok": True, "tested": tested, "status": self.get_status()}
            except Exception as exc:
                self._last_error = str(exc)[:180]
                self._last_run_at = utcnow().isoformat()
                return {"ok": False, "error": self._last_error, "status": self.get_status()}
            finally:
                self._in_progress = False

    def trigger_now(self) -> dict[str, Any]:
        if self._in_progress or self._run_lock.locked():
            return {"started": False, "message": "系统代理轮询测速正在进行中", "status": self.get_status()}
        asyncio.create_task(self.run_once(), name="system-proxy-probe-manual")
        return {"started": True, "message": "已触发一轮系统代理全量测速", "status": self.get_status()}

    async def _loop(self) -> None:
        from datetime import timedelta

        # Avoid running network probes automatically during unit tests
        if os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                await self._stop_event.wait()
            except asyncio.CancelledError:
                return
            return

        # Brief startup warmup so server binds HTTP port immediately before first check
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=20.0)
            return
        except asyncio.TimeoutError:
            pass

        while not self._stop_event.is_set():
            cfg = await self._load_config()
            if not cfg["enabled"]:
                self._next_run_at = ""
                self._wakeup_event.clear()
                try:
                    await self._wakeup_event.wait()
                except asyncio.CancelledError:
                    break
                continue

            interval_sec = int(cfg["interval_minutes"]) * 60

            # Check if system proxies were already tested recently; if stale/never tested, run soon
            wait_sec = float(interval_sec)
            try:
                import saas.database as saas_db

                async with saas_db.SessionLocal() as db:
                    await saas_db.clear_tenant_context(db)
                    sys_rows = (
                        await db.scalars(
                            select(ProxyServer).where(ProxyServer.is_system.is_(True), ProxyServer.enabled.is_(True))
                        )
                    ).all()
                    if sys_rows:
                        needs_hs_backfill = any(
                            bool(r.is_valid)
                            and int(r.latency_ms or 0) > 0
                            and int(getattr(r, "handshake_ms", 0) or 0) == 0
                            for r in sys_rows
                        )
                        oldest_ts = min(
                            (r.last_tested_at for r in sys_rows if r.last_tested_at is not None),
                            default=None,
                        )
                        if oldest_ts is None or needs_hs_backfill:
                            wait_sec = 0.0
                        else:
                            now_dt = utcnow()
                            if oldest_ts.tzinfo is None:
                                from datetime import timezone as _tz
                                oldest_ts = oldest_ts.replace(tzinfo=_tz.utc)
                            elapsed = (now_dt - oldest_ts).total_seconds()
                            wait_sec = max(0.0, float(interval_sec) - elapsed)
            except Exception:
                wait_sec = float(interval_sec)

            if wait_sec > 0:
                self._next_run_at = (utcnow() + timedelta(seconds=wait_sec)).isoformat()
                self._wakeup_event.clear()
                try:
                    await asyncio.wait_for(self._wakeup_event.wait(), timeout=wait_sec)
                    # Woken up by config change or stop -> re-evaluate config immediately
                    continue
                except asyncio.TimeoutError:
                    pass
                except asyncio.CancelledError:
                    break

            if self._stop_event.is_set():
                break

            # Re-check enabled flag right before running
            cfg_now = await self._load_config()
            if not cfg_now["enabled"]:
                self._next_run_at = ""
                continue

            await self.run_once()
            next_interval = int((await self._load_config())["interval_minutes"]) * 60
            self._next_run_at = (utcnow() + timedelta(seconds=next_interval)).isoformat()


system_proxy_probe = SystemProxyProbeScheduler()
