# GitHub Publishing Notes

Repository: `https://github.com/royan0596/TG_Fusion.git`

Official website: `https://xinghe.aihop.org/`

## Publishing Goal

Use GitHub as a public entry point for traffic, search visibility, and product credibility. The repository should expose only the frontend preview and public documentation.

## Upload Scope

Include:

- `README.md`
- `.gitignore`
- `docs/github-publish.md`
- `frontend/index.html`
- `frontend/package.json`
- `frontend/package-lock.json`
- `frontend/tsconfig.json`
- `frontend/vite.config.ts`
- `frontend/src/**`

Exclude:

- `backend/`
- `backend-dist/`
- `src-tauri/`
- `bin/`
- `website/website.zip`
- `node_modules/`
- `frontend/node_modules/`
- runtime logs, databases, binaries, caches, and local scripts

## Recommended Repository Topics

Add GitHub topics that match the public-facing product:

- `telegram`
- `telegram-tools`
- `telegram-marketing`
- `account-management`
- `growth-tools`
- `react`
- `typescript`
- `vite`

## GitHub About Section

Suggested description:

```text
TG Fusion frontend preview for Telegram account operations, proxy management, task orchestration, and AI-assisted growth workflows.
```

Website field:

```text
https://xinghe.aihop.org/
```

## Safe First Push

Because this workspace is currently inside a larger Git working tree, use a clean project-level Git repository before pushing:

```bash
cd C:\Users\yan\TG_Fusion_Tauri
git init
git add README.md .gitignore docs/github-publish.md frontend
git status --short
git commit -m "Publish frontend preview"
git branch -M main
git remote add origin https://github.com/royan0596/TG_Fusion.git
git push -u origin main
```

Before pushing, confirm that `git status --short` lists only the intended files from the upload scope.
