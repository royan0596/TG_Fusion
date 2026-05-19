# TG Fusion

TG Fusion is a Telegram growth and account operations dashboard focused on multi-account management, proxy routing, risk controls, task orchestration, and AI-assisted conversation workflows.

This repository is published as a public frontend preview for product discovery, SEO, and UI reference. Backend services, desktop packaging code, private data, runtime binaries, and operational configuration are intentionally not included.

Official website: [https://xinghe.aihop.org/](https://xinghe.aihop.org/)

## What This Frontend Shows

- Telegram account dashboard shell with health and module status surfaces.
- Account, group, proxy, log, risk policy, and settings interface structure.
- Task workflow UI for keyword monitoring, forwarding, nurturing, and AI reply configuration.
- Fluent UI based React implementation for a desktop-style operations console.

## Tech Stack

- React
- TypeScript
- Vite
- Fluent UI React Components

## Repository Scope

The public repository is limited to:

- `frontend/`: React + Vite frontend source.
- `README.md`: public product and development introduction.
- `docs/github-publish.md`: upload checklist and repository publishing notes.

The following local-only parts are excluded from GitHub:

- Backend source, databases, logs, and generated cache files.
- Desktop/Tauri packaging files and native binaries.
- Dependency folders such as `node_modules/`.
- Build outputs such as `dist/`, `build/`, `.exe`, and `.zip` files.

## Local Frontend Development

```bash
cd frontend
npm install
npm run dev
```

The Vite dev server runs at `http://127.0.0.1:1420`.

Build the frontend:

```bash
cd frontend
npm run build
```

## Notes

The frontend expects a backend API during full local operation. In this public repository, API implementation and production deployment details are not distributed.

For product information, demos, and contact details, visit the official website: [https://xinghe.aihop.org/](https://xinghe.aihop.org/).
