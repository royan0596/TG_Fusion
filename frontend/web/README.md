# 星核云工作台 · Web 方案选择

这是用户端，不是把桌面控制台放上网。入口在 `frontend/web`，只复用项目的中英文框架、错误边界和品牌图标。不调用桌面 API、不加载桌面样式、不启动任务或向 Telegram 发送消息、不收费。运营端、多人登录、租户隔离、调度和支付尚未实现。

## 打开预览

以下命令在仓库根目录运行，直接使用已有前端依赖。构建与桌面版的 `frontend/dist` 分离。

```powershell
npm.cmd --prefix frontend run web:demo
```

双击 `frontend/web/demo-dist/Compare.html` 可以在同一页看六种方案，切换「手机 / 电脑」，点击心形收藏，点方案进入交互。也可以直接打开 `A.html` 至 `F.html` 中任意一个文件。电脑右上角有 **手机预览**，支持 360 / 390 / 430 / 768 像素。开发时可用 `npm.cmd --prefix frontend run web:dev` 在本机 5178 端口预览（加上 `?look=all` 显示对比页），不要把开发服务器发布到公网。

| 编号 | 默认配色 | 工作台 |
| --- | --- | --- |
| A | 松林绿 | 速建台：六种任务快捷入口，最近任务与待办切换 |
| B | 杏橙 | 日程轴：选择周和日期，逐条打开当天安排 |
| C | 紫藤 | 收件箱：查看消息摘要，分流监控、审核和回复 |
| D | 曜黑青柠 | 运行仪表：查看执行比例、连续任务数据和批处理进度 |
| E | 砂金 | 素材册：从现有模板或清单直接开始 |
| F | 山茶红 | 分栏看板：按阶段切换，支持只看暂停项 |

进入后点「换方案」，上半部分选整套，下半部分只替换配色。例如 `?look=B&color=A` 使用 B 日程和 A 绿。方案选择仅用于演示构建，私有构建暂用 A，不会显示选版控件或加载六份示例。无需重新构建私有服务即可比较，不会覆盖原有交付文件 `outputs/web-workspace/StarCore.html`。桌面版和旧预览入口均未动。

- 试一次：工作台 → 群消息 → 添加清单、插入模板、填写名称 → 确认授权 → 选时间 → 核对 → 保存草稿 → 在任务页点开编辑。
- 六个入口分别为群监控、群消息、客户私信、AI 群互动、加入目标群、批量邀请。持续服务按覆盖群数和时长核算；群消息等批处理按目标计数。定时时刻按设备时区填写，以 UTC 存入草稿。选择时间并不会安排真实执行。
- 首页的常用排序、消息标记、语言偏好保存在本浏览器。示例只用于说明界面；用户创建的素材和草稿在点击保存后写入本地浏览器，不随 HTML 传给其他人。浏览器阻止存储时会提示仅本次有效。更换浏览器、文件路径或清除网站数据可能会导致本地内容不可见。请使用虚构测试资料。
- 如果要用真机通过局域网看效果，可在**可信网络**仅提供演示构建的静态目录，例如运行下列命令前，将 `$ip` 设为该电脑的局域网 IPv4 地址。手机在同一 Wi-Fi 打开终端显示的地址；完成后按 Ctrl+C 停止。此时能访问该地址的人都可以加载演示页，不能输入真实资料，不要使用仓库或后端数据目录作为静态站点。

```powershell
$ip = Read-Host '电脑局域网 IPv4 地址'
python -m http.server 5179 --bind $ip --directory frontend/web/demo-dist
```

## 私有草稿服务

这是独立的**单人工作空间**。服务端版本从空白数据开始，不把预览数据混入真实草稿。保存后另一台已登录设备刷新即可读取；同时编辑遇到版本冲突时不会覆盖较新的记录。只同步点过保存的草稿和素材，尚未保存的表单不上传。每类最多 100 份，两类合计 2 MiB。

```powershell
npm.cmd --prefix frontend run web:build
# 仅在构建成功后继续。请使用独立随机口令（至少 16 字符），不要复用现有账号密码。
$secret = Read-Host '设置工作区访问口令' -AsSecureString
try {
    $env:TG_WEB_PASSWORD = [System.Net.NetworkCredential]::new('', $secret).Password
    .\backend\.venv\Scripts\python.exe -B backend\web_workspace.py --storage "$env:LOCALAPPDATA\StarcoreWeb\workspace"
} finally {
    Remove-Item Env:TG_WEB_PASSWORD -ErrorAction SilentlyContinue
    $secret.Dispose()
}
```

浏览器打开 `http://127.0.0.1:8790/`，用户名为 `workspace`，密码为本次设置的访问口令。服务只在回环地址监听，不是公网服务。使用独立空目录初始化，后续只接受同一个专用格式的数据库。停止后草稿仍在 `--storage` 指定的文件夹内，不在项目的桌面数据目录中。请保护该目录，数据库内容没有单独加密。停止服务后再作备份。

跨设备私有访问须另行配置受控 HTTPS 反向代理和访问限制。不能把这个单一口令当作 SaaS 多租户认证，也不要转发现有桌面控制端口。公开用户服务另需独立登录、按租户校验资源归属、权限、审计、任务执行与回执等。

## 代码与验证

- `main.tsx` 为工作空间入口；`Home.tsx`、`ui.tsx`、`panels.tsx` 渲染五个页面与详情，`Wizard.tsx` 管理分步草稿。浏览器后退先返回上一步，放弃未保存的输入需要确认。
- `copy.ts`、`wizard-copy.ts` 向 `frontend/src/i18n.tsx` 的 Provider 注入中英词条。品牌图标在 `frontend/src/assets/star-core-logo.svg`。采用蓝色操作色、白底分区、浅灰画布，900px 及以下使用底栏，719px 及以下单列详情和底部弹层。
- `workspace.ts` 用编译模式分离演示与私有数据；服务端 `backend/web_workspace.py` 提供同源 GET / PUT `/api/web/workspace`，需认证和 `X-Starcore-Workspace: 1`。保存使用修订号条件更新；冲突返回 409。请求失败不会降级到演示模式。
- `web:build` 输出到 `frontend/web/dist`。私有构建应由上述服务承载，不应直接双击其 index 文件。

```powershell
# 需要已生成的 web:demo 和 Python Playwright + Chromium
python frontend/web/check_ui.py
.\backend\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q backend/tests/test_web_workspace.py
.\frontend\node_modules\.bin\tsc.cmd -p frontend --noEmit
```

## 停用

关闭演示页，或在启动私有服务的终端按 Ctrl+C。桌面启动方式不变。保留独立工作空间文件即可保留草稿；不要删除或替换任何现有桌面数据。
