# GitHub 发布说明

仓库地址：`https://github.com/royan0596/TG_Fusion.git`

官网地址：`https://xinghe.aihop.org/`

## 发布目标

GitHub 页面应作为 TG Fusion 的公开产品介绍入口，重点展示项目定位、核心能力、适用场景、技术栈和官网链接。README 文案应优先面向搜索用户和潜在客户，避免把项目描述成“只为了引流的前端仓库”。

## 上传范围

包含：

- `README.md`
- `.gitignore`
- `docs/github-publish.md`
- `frontend/index.html`
- `frontend/package.json`
- `frontend/package-lock.json`
- `frontend/tsconfig.json`
- `frontend/vite.config.ts`
- `frontend/src/**`

排除：

- `backend/`
- `backend-dist/`
- `src-tauri/`
- `bin/`
- `website/website.zip`
- `node_modules/`
- `frontend/node_modules/`
- 运行日志、数据库、二进制文件、缓存和本地脚本

## 推荐仓库 Topics

建议添加与产品关键词匹配的 GitHub topics：

- `telegram`
- `telegram-tools`
- `telegram-marketing`
- `account-management`
- `growth-tools`
- `react`
- `typescript`
- `vite`

## GitHub About 区域

建议描述：

```text
Telegram 多账号运营、代理管理、任务编排、风控策略和 AI 辅助私域增长工作台。
```

Website 字段：

```text
https://xinghe.aihop.org/
```

## 安全推送

当前项目已在 `C:\Users\yan\TG_Fusion_Tauri` 内建立独立 Git 仓库。后续更新文档或前端后，使用以下命令提交推送：

```bash
cd C:\Users\yan\TG_Fusion_Tauri
git add README.md docs/github-publish.md frontend
git status --short
git commit -m "Update project introduction"
git push
```

推送前确认 `git status --short` 只包含预期文件。
