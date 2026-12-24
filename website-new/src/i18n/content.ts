import type { Lang } from "./index";

export const site = {
  zh: {
    name: "星核引擎",
    tagline: "Telegram AI Lead Generation System",
    languageName: "中文",
    seoSuffix: "星核引擎官网",
    nav: { features: "产品能力", workflow: "工作流", scenarios: "应用场景", pricing: "定价", download: "免费下载" },
    footer: {
      desc: "致力于为全球出海团队提供更安全、高效的 Telegram 自动化增长工具。",
      quick: "快速开始",
      install: "安装指南",
      pricing: "套餐定价",
      risk: "风控设置",
      community: "开源社区",
      github: "GitHub 贡献",
      roadmap: "功能路线图",
      support: "Telegram 客服",
      legal: "合规与支持",
      terms: "服务条款",
      privacy: "隐私政策"
    }
  },
  en: {
    name: "StarCore Engine",
    tagline: "Telegram AI Lead Generation System",
    languageName: "English",
    seoSuffix: "StarCore Engine",
    nav: { features: "Features", workflow: "Workflow", scenarios: "Use Cases", pricing: "Pricing", download: "Free Download" },
    footer: {
      desc: "A safer and more efficient Telegram automation growth system for global teams.",
      quick: "Get Started",
      install: "Setup Guide",
      pricing: "Pricing",
      risk: "Anti-ban Setup",
      community: "Community",
      github: "GitHub",
      roadmap: "Roadmap",
      support: "Telegram Support",
      legal: "Legal & Support",
      terms: "Terms",
      privacy: "Privacy"
    }
  }
} as const;

export const home = {
  zh: {
    seo: {
      title: "专业 Telegram 群监控自动引流系统 | 免费下载",
      description: "星核引擎是一款专业的 Telegram 矩阵化自动化增长系统，覆盖群监控、用户采集、批量群发、批量邀请、账号养号、AI 客服和账号线路隔离。",
      keywords: "星核引擎, Telegram 引流, TG 监控, 自动化获客, 群发, 采集用户, 账号养号"
    },
    badge: "免费版可用 · PRO 版 ¥75/月起",
    version: "Nova Core Engine v2.5",
    title: "把 Telegram 账号矩阵、群组资源和客户线索，",
    titleAccent: "变成可控的自动化增长系统",
    desc: "星核引擎不只是群监控工具，而是一套本地化运行的 Telegram 矩阵化运营系统：监控需求信号、采集活跃用户、批量群发、批量邀请、账号养号、AI 续聊和知识库客服都能在一个控制台完成。",
    cta: "立即免费下载",
    pricingCta: "查看定价",
    stats: [
      ["5", "核心自动化任务"],
      ["100%", "本地化数据资产"],
      ["Isolated", "每账号线路隔离"]
    ],
    priorityTitle: "最容易形成规模效果的两类任务",
    priorityDesc: "面向有账号池、群组资源和频道增长需求的团队，星核引擎把批量触达和成员增长做成可配置、可调度、可复盘的任务系统。",
    priorityOps: [
      ["批量群组信息", "把目标群组批量导入任务，按时间段、频率、账号分配和话术策略执行多群触达。支持 AI 根据群组画像生成差异化内容，支持变量、轮换话术、失败处理和运行日志，适合需要持续覆盖多个垂直社群的运营场景。", "campaign", "group-message.png", ["目标群导入", "账号池分配", "AI 话术", "节奏控制", "失败复盘"]],
      ["批量邀请增加群/频道用户", "从联系人库或采集结果中选择目标用户，按任务策略邀请到群组或频道。可结合账号分组、代理线路、运行窗口和结果统计，帮助团队把沉淀的联系人资源转化为群组成员或频道订阅增长。", "group_add", "bulk-invite.png", ["联系人资源", "群/频道增长", "线路隔离", "分批执行", "结果统计"]]
    ],
    painsTitle: "Telegram 运营真正难的不是发消息，而是矩阵化控制",
    painsDesc: "账号、代理、群组、联系人、客户、话术、AI、日志和风控如果分散管理，规模一上来就会失控。星核引擎把这些能力统一到本地控制台。",
    pains: [
      ["账号矩阵需要统一调度", "验证码登录、Session 导入、上下线、资料修改、分组、代理绑定和 API 类型都要集中管理。", "admin_panel_settings"],
      ["线路隔离决定风控上限", "每个账号可独立绑定代理线路，结合策略限制、阅读停留和随机互动，降低关联风险。", "verified_user"],
      ["群组触达不能只靠群发", "群监控、群发、邀请、采集和续聊需要联动，才能形成真正的客户转化链路。", "hub"],
      ["AI 不能只写一句开场白", "AI 需要识别群组画像、过滤噪音、生成话术、结合知识库回答，并支持人工接管。", "psychology"]
    ],
    matrixTitle: "五大核心任务 + 底层运营资产",
    features: [
      ["群信息监控", "按关键词监控群消息，命中后自动私聊、自动转发到指定账号/机器人/群，并结合 AI 判断意向和群组画像。", "radar"],
      ["采集群里用户", "根据群内活跃度、最后上线时间、来源群和标签采集联系人，把分散用户沉淀为可运营资产。", "person_search"],
      ["批量群组信息", "批量导入群组，AI 识别群组画像并生成差异化话术，支持轮换话术和智能处理反垃圾验证。", "campaign"],
      ["批量邀请成员", "将目标联系人按策略批量邀请进群组或频道，配合账号池和代理线路实现规模化订阅增长。", "group_add"],
      ["账号养号", "AI 自动管理账号上线、阅读群消息、反应、发言和自然互动，提升账号权重和可信度。", "self_improvement"],
      ["AI 客服与续聊", "客户接入后可读取知识库自动回答咨询，支持 AI/人工模式切换，不会只发完第一句就结束。", "support_agent"]
    ],
    screenshotsTitle: "真实界面展示：从任务控制台到账号线路隔离",
    screenshotsDesc: "这些是系统当前的主要操作界面，不是概念图。官网会直接展示产品的任务、账号、群发、邀请、养号、客户和知识库能力。",
    screenshots: [
      ["批量群组信息", "定时/循环群发、目标群导入、账号分配、失败重试、AI 话术生成和任务复盘。", "group-message.png"],
      ["批量邀请任务", "按联系人和目标群/频道执行成员增长，结合账号池、线路隔离、策略窗口和失败处理。", "bulk-invite.png"],
      ["总控任务面板", "监控、采集、邀请等任务统一运行，客户会话可直接进入 AI/人工接管。", "console.png"],
      ["账号矩阵管理", "批量 Session、验证码登录、账号分组、代理绑定、上下线和资料管理集中处理。", "accounts.png"],
      ["群信息监控任务", "关键词、AI 过滤、AI 首句、群组画像识别、自动保存客户和持续续聊。", "group-monitor.png"],
      ["账号养号任务", "AI 管理账号阅读、发言、反应、自然互动和加群验证，提升账号权重。", "account-warming.png"],
      ["客户与联系人库", "自动沉淀客户、联系人、标签、来源、命中记录、DM 和邀请状态。", "customers.png"],
      ["代理与知识库", "代理服务器库、线路隔离和知识库客服支撑长期安全运营。", "knowledge-base.png"]
    ],
    infraTitle: "账号、线路、数据资产和 AI 知识库统一管理",
    infraDesc: "每个账号都可独立绑定代理线路，做到网络环境隔离；支持验证码登录保存 Session，也支持 Session 文件批量导入。客户库、联系人库、群/频道库、代理库、知识库、日志库和系统配置全部本地管理。",
    scenariosTitle: "适用于多种增长场景",
    scenarios: [
      ["Web3 社区增长", "捕获 KOL 频道、项目群、交易讨论群中的合作、工具和咨询需求。"],
      ["跨境电商私域", "监控海外采购、代发、找货和供应链需求，将流量沉淀到私聊。"],
      ["外贸 B2B 拓客", "围绕地区、品类、采购、报价等关键词发现真实买家和渠道伙伴。"]
    ],
    finalTitle: "免费。强大。触手可及。",
    finalDesc: "先用免费版跑通流程，确认效果后再升级 PRO 或 Team 扩大规模。",
    allPlans: "查看全部套餐"
  },
  en: {
    seo: {
      title: "Professional Telegram Group Monitoring & Lead Generation System | Free Download",
      description: "StarCore Engine is a Telegram matrix automation platform for group monitoring, contact collection, bulk group messaging, bulk invites, account warming, AI support, and isolated proxy routing.",
      keywords: "StarCore Engine, Telegram automation, Telegram lead generation, group monitoring, account warming, bulk messaging"
    },
    badge: "Free plan available · PRO from ¥75/mo",
    version: "Nova Core Engine v2.5",
    title: "Turn Telegram account matrices, group assets, and lead signals ",
    titleAccent: "into one controllable growth system",
    desc: "StarCore Engine is not just a group monitoring tool. It is a locally deployed Telegram matrix operations platform for demand monitoring, active-user collection, bulk group messaging, bulk member invites, account warming, AI follow-up, and knowledge-base support.",
    cta: "Download Free",
    pricingCta: "View Pricing",
    stats: [
      ["5", "Core automation tasks"],
      ["100%", "Local data assets"],
      ["Isolated", "Per-account routing"]
    ],
    priorityTitle: "Two task types that create scale fastest",
    priorityDesc: "For teams with account pools, group resources, and channel growth goals, StarCore turns bulk outreach and member growth into configurable, schedulable, and auditable task workflows.",
    priorityOps: [
      ["Bulk Group Messaging", "Import target groups into a task and run multi-group outreach by schedule, frequency, account assignment, and script strategy. AI can generate contextual copy based on group profiles, with variables, script rotation, failure handling, and logs for continuous coverage across vertical communities.", "campaign", "group-message.png", ["Group import", "Account pool", "AI scripts", "Pacing control", "Failure review"]],
      ["Bulk Group/Channel Invites", "Select users from the contact database or collection results and invite them into groups or channels by task strategy. Combine account groups, proxy routes, execution windows, and result tracking to convert contact assets into group members or channel subscribers.", "group_add", "bulk-invite.png", ["Contact assets", "Group/channel growth", "Route isolation", "Batch execution", "Result tracking"]]
    ],
    painsTitle: "Telegram operations are hard because everything must be controlled as a matrix",
    painsDesc: "Accounts, proxies, groups, contacts, customers, scripts, AI, logs, and anti-ban rules quickly become unmanageable when they live in separate tools. StarCore brings them into one local console.",
    pains: [
      ["Account matrices need centralized control", "Phone-code login, imported sessions, grouping, online status, profile changes, API type, and proxy bindings are managed together.", "admin_panel_settings"],
      ["Routing isolation defines anti-ban capacity", "Each account can use an independent proxy route with behavior limits, reading delays, and randomized interactions.", "verified_user"],
      ["Growth is more than sending messages", "Monitoring, bulk messages, invites, contact collection, and follow-up must work together to build a conversion pipeline.", "hub"],
      ["AI must do more than write one opener", "AI profiles groups, filters noise, writes scripts, answers from the knowledge base, and lets humans take over anytime.", "psychology"]
    ],
    matrixTitle: "Five Core Tasks + Operational Assets",
    features: [
      ["Group Monitoring", "Monitor group messages by keyword, then automatically DM users, forward hits to accounts/bots/groups, and use AI to detect lead intent and group profiles.", "radar"],
      ["Contact Collection", "Collect contacts by activity level, last seen time, source group, and tags so scattered users become operational assets.", "person_search"],
      ["Bulk Group Messaging", "Import groups in bulk, let AI profile each group and generate contextual scripts, rotate messages, and handle anti-spam checks.", "campaign"],
      ["Bulk Member Invites", "Invite selected contacts into groups or channels with account pools, proxy routing, and task-level failure handling.", "group_add"],
      ["Account Warming", "AI manages online presence, message reading, reactions, posting, and natural interactions to improve account trust.", "self_improvement"],
      ["AI Support & Follow-up", "When leads reply, accounts can answer from your knowledge base, continue conversations, and switch to human takeover anytime.", "support_agent"]
    ],
    screenshotsTitle: "Real product screens: from task control to isolated account routing",
    screenshotsDesc: "These are current operating interfaces, not concept mockups. The site now highlights the actual task, account, group messaging, invite, warming, customer, and knowledge-base workflows.",
    screenshots: [
      ["Bulk Group Messaging", "Scheduled/recurring group outreach, target group import, account assignment, failure retries, AI scripts, and task review.", "group-message.png"],
      ["Bulk Invite Tasks", "Grow groups/channels from contact assets with account pools, route isolation, strategy windows, and failure handling.", "bulk-invite.png"],
      ["Control Console", "Run monitoring, collection, invite, and conversation tasks from one panel with AI/manual handoff.", "console.png"],
      ["Account Matrix", "Manage sessions, phone-code login, account groups, proxies, online status, profiles, and API type.", "accounts.png"],
      ["Group Monitoring Task", "Keywords, AI filters, AI first replies, group profile detection, auto-save customers, and follow-up.", "group-monitor.png"],
      ["Account Warming", "AI controls reading, posting, reactions, natural interactions, and join verification to improve account trust.", "account-warming.png"],
      ["Customer & Contact Database", "Store leads, contacts, tags, sources, hits, DM status, invite status, and update history.", "customers.png"],
      ["Proxy & Knowledge Base", "Proxy libraries, isolated routes, and knowledge-base support enable long-term operations.", "knowledge-base.png"]
    ],
    infraTitle: "Accounts, routes, data assets, and AI knowledge bases in one local system",
    infraDesc: "Each account can bind to an independent proxy route for environment isolation. StarCore supports phone-code login with saved sessions and bulk session imports. Customers, contacts, groups/channels, proxies, knowledge bases, logs, and system configuration are all managed locally.",
    scenariosTitle: "Built for multiple growth motions",
    scenarios: [
      ["Web3 Community Growth", "Capture partnership, tool, and consulting needs in KOL channels, project groups, and trading communities."],
      ["Cross-border E-commerce", "Monitor overseas sourcing, dropshipping, supply chain, and buying signals, then move prospects into DMs."],
      ["B2B Export Lead Generation", "Discover real buyers and channel partners through region, category, sourcing, quotation, and supplier keywords."]
    ],
    finalTitle: "Free, powerful, and ready to use.",
    finalDesc: "Start with the free plan, validate your workflow, then upgrade to PRO or Team when you need scale.",
    allPlans: "View all plans"
  }
} as const;

export const pricing = {
  zh: {
    seo: { title: "定价 - 从免费版到企业版的全场景方案", description: "星核引擎定价：免费版、PRO 版、Team 企业版三档套餐对比。PRO 年付低至 ¥75/月，Team 支持 5 台设备协作。" },
    eyebrow: "Pricing & Plans",
    title: "选择适合您的版本",
    desc: "从免费版开始探索，随时升级到 PRO 版或 Team 企业版，解锁规模化运营能力。本地化运行，数据私有，到期自动降级保留数据。",
    periods: { monthly: "月付", quarterly: "季付", yearly: "年付", save10: "省 10%", save25: "省 25%" },
    trust: ["本地化运行", "数据私有", "7 天离线宽限", "到期自动降级保留数据"],
    popular: "最受欢迎",
    annualOnly: "年付解锁定制 + 云端部署",
    buyPro: "立即购买 PRO",
    buyTeam: "联系商务购买",
    download: "免费下载",
    plans: {
      free: { name: "免费版", desc: "个人试用与小规模验证", price: "¥0", note: "永久免费 · 无需激活", features: ["1 个并发任务 · 共 3 个任务", "100 个 Telegram 账号", "每任务 50 目标群 · 10 关键词", "每日获客命中 50 次", "200 客户库 · 1,000 联系人库", "设备 1 台"] },
      pro: { name: "PRO 版", desc: "中小团队与专业用户首选", prices: { monthly: "¥99", quarterly: "¥267", yearly: "¥899" }, units: { monthly: "/月", quarterly: "/季", yearly: "/年" }, notes: { monthly: "按月续费 · 无折扣", quarterly: "合 ¥89/月 · 9 折优惠 · 省 ¥30", yearly: "合 ¥75/月 · 约 76 折 · 省 ¥289" }, features: ["10 个并发任务 · 共 100 个任务", "不限 Telegram 账号", "每任务 1,000 目标群 · 不限关键词", "每日获客命中 5,000 次", "50,000 客户库 · 100,000 联系人库", "设备 1 台"] },
      team: { name: "Team 企业版", desc: "规模化运营与多人协作", prices: { monthly: "¥599", quarterly: "¥1,617", yearly: "¥5,399" }, units: { monthly: "/月", quarterly: "/季", yearly: "/年" }, notes: { monthly: "按月续费 · 无折扣", quarterly: "合 ¥539/月 · 9 折优惠 · 省 ¥180", yearly: "合 ¥450/月 · 约 75 折 · 省 ¥1,789" }, features: ["不限并发任务 · 不限任务总数", "不限 Telegram 账号", "每任务不限目标群与关键词", "每日获客命中不限", "不限客户库 · 不限联系人库", "设备 5 台协作", "年付专属：定制功能开发", "年付专属：云端独立部署"] }
    },
    tableTitle: "详细配额对比",
    tableDesc: "数据严格依据线上后台实际生效配置，所见即所得。",
    whyTitle: "为什么选择星核引擎",
    why: [["数据私有", "所有客户数据、Session、对话记录都存储在您本地的 SQLite 数据库中。", "dns"], ["风控隔离", "每个账号拥有独立运行环境与代理出口，降低封号风险。", "verified_user"], ["即买即用", "授权码激活即时生效，到期后自动降级保留数据。", "bolt"]],
    faqTitle: "常见问题",
    faqs: [["免费版有哪些限制？", "免费版支持 1 个并发任务、共 3 个任务，每日获客命中上限 50 次，单任务最多 50 个目标群和 10 个关键词。"], ["如何升级到 PRO 版或 Team 版？", "联系 Telegram 客服 @Global_Acc_Hub 完成订单后会拿到授权码，在软件内打开版本与授权页面输入即可激活。"], ["授权到期后会怎样？", "到期后自动降级为免费版，所有客户库、联系人库、Session 与历史数据全部保留在本地。"]],
    finalTitle: "准备好开始了吗？",
    finalDesc: "先免费下载试用 1 个任务跑通流程，确认效果后再升级 PRO / Team 版扩大规模。",
    contact: "联系客服购买"
  },
  en: {
    seo: { title: "Pricing - Free, PRO, and Team Plans", description: "StarCore Engine pricing: Free, PRO, and Team plans. PRO starts from ¥75/month annually, and Team supports 5 devices with annual custom delivery options." },
    eyebrow: "Pricing & Plans",
    title: "Choose the plan that fits your operation",
    desc: "Start free, then upgrade to PRO or Team whenever you need higher limits and team-scale operations. Local deployment, private data, and automatic downgrade without data loss.",
    periods: { monthly: "Monthly", quarterly: "Quarterly", yearly: "Yearly", save10: "Save 10%", save25: "Save 25%" },
    trust: ["Local deployment", "Private data", "7-day offline grace", "Auto downgrade keeps data"],
    popular: "Most Popular",
    annualOnly: "Annual unlocks custom + cloud deployment",
    buyPro: "Buy PRO",
    buyTeam: "Contact Sales",
    download: "Download Free",
    plans: {
      free: { name: "Free", desc: "For trials and small-scale validation", price: "¥0", note: "Forever free · No activation required", features: ["1 concurrent task · 3 tasks total", "100 Telegram accounts", "50 target groups/task · 10 keywords", "50 lead capture hits/day", "200 customers · 1,000 contacts", "1 device"] },
      pro: { name: "PRO", desc: "For professionals and growing teams", prices: { monthly: "¥99", quarterly: "¥267", yearly: "¥899" }, units: { monthly: "/mo", quarterly: "/quarter", yearly: "/year" }, notes: { monthly: "Monthly renewal · No discount", quarterly: "Equivalent to ¥89/mo · 10% off", yearly: "Equivalent to ¥75/mo · Best value" }, features: ["10 concurrent tasks · 100 tasks total", "Unlimited Telegram accounts", "1,000 target groups/task · Unlimited keywords", "5,000 lead capture hits/day", "50,000 customers · 100,000 contacts", "1 device"] },
      team: { name: "Team", desc: "For scaled operations and collaboration", prices: { monthly: "¥599", quarterly: "¥1,617", yearly: "¥5,399" }, units: { monthly: "/mo", quarterly: "/quarter", yearly: "/year" }, notes: { monthly: "Monthly renewal · No discount", quarterly: "Equivalent to ¥539/mo · 10% off", yearly: "Equivalent to ¥450/mo · Best value" }, features: ["Unlimited concurrent tasks · Unlimited tasks", "Unlimited Telegram accounts", "Unlimited target groups and keywords", "Unlimited lead capture hits", "Unlimited customers and contacts", "5 devices for collaboration", "Annual only: custom feature development", "Annual only: dedicated cloud deployment"] }
    },
    tableTitle: "Detailed Limit Comparison",
    tableDesc: "Limits reflect the live backend configuration.",
    whyTitle: "Why StarCore Engine",
    why: [["Private by design", "Customers, sessions, and conversations stay in your local SQLite database.", "dns"], ["Anti-ban isolation", "Each account can run with an isolated proxy route and behavior profile.", "verified_user"], ["Ready after activation", "License codes activate instantly; expired plans downgrade without deleting data.", "bolt"]],
    faqTitle: "FAQ",
    faqs: [["What limits does the Free plan have?", "The Free plan supports 1 concurrent task, 3 tasks total, 50 lead capture hits per day, and up to 50 target groups with 10 keywords per task."], ["How do I upgrade to PRO or Team?", "Contact Telegram support at @Global_Acc_Hub. After purchase, enter the license code in the app's License page to activate."], ["What happens when a license expires?", "The app automatically downgrades to Free. Customers, contacts, sessions, and historical data remain stored locally."]],
    finalTitle: "Ready to start?",
    finalDesc: "Download for free, validate your first workflow, then upgrade to PRO or Team when you need more scale.",
    contact: "Contact Support"
  }
} as const;

export const workflow = {
  zh: {
    seo: { title: "自动化工作流 - 从群消息到转化客户只需 6 步", description: "了解星核引擎的自动化工作流：账号、代理风控、监控任务、AI 判断、自动触达和会话管理。" },
    title: "从群消息到客户会话，",
    accent: "只需要 6 步",
    desc: "全自动监听、智能判断、即时触达。星核引擎通过本地化运行，确保您的数据资产完全隐私安全。",
    steps: [
      ["配置账号资产", "批量导入 Telegram Session，或通过验证码登录后保存为 Session。支持按业务、地区和用途分组。", "免费版 100 账号 · PRO 版起不限", "remote-06.jpg"],
      ["配置代理与风控", "内置代理核心，支持机场订阅、SOCKS5/HTTP 代理和账号独立线路隔离。", "全版本可用", "remote-07.jpg"],
      ["创建监控或采集任务", "配置目标群、关键词、活跃度、最后上线时间等条件，系统开始自动扫描。", "免费版 1 并发 · PRO 版 10 并发", "remote-08.jpg"],
      ["启用 AI 智能化能力", "AI 识别群组画像、过滤无效信息、生成首句和续聊策略。", "全版本可用", "remote-09.jpg"],
      ["自动执行触达动作", "命中后自动私聊、转发、群发或邀请，失败会按策略重试和记录。", "按套餐配额执行", "remote-10.jpg"],
      ["集中管理客户会话", "客户进入客户库和会话控制台，小号可使用知识库自动答疑，人工随时接管。", "客户和联系人资产本地沉淀", "remote-01.jpg"]
    ],
    finalTitle: "让 Telegram 群里的机会，不再被错过",
    finalDesc: "星核引擎专为极致效率而生，为您打造稳定、可复盘的自动化增长流水线。"
  },
  en: {
    seo: { title: "Automation Workflow - From Group Signals to Customer Conversations", description: "Learn the StarCore Engine workflow: accounts, proxies, anti-ban setup, monitoring tasks, AI decisions, automated outreach, and conversation management." },
    title: "From group messages to customer conversations ",
    accent: "in 6 steps",
    desc: "Always-on monitoring, AI-powered decisions, and instant outreach. StarCore Engine runs locally so your operational data stays private.",
    steps: [
      ["Prepare account assets", "Import Telegram sessions in bulk or log in by phone code and save sessions. Group accounts by business line, region, or purpose.", "Free: 100 accounts · PRO+: unlimited", "remote-06.jpg"],
      ["Configure proxies and anti-ban rules", "Use subscription proxies, SOCKS5/HTTP proxies, and per-account route isolation to separate environments.", "Available on all plans", "remote-07.jpg"],
      ["Create monitoring or collection tasks", "Set target groups, keywords, activity filters, last-seen rules, and let the engine scan automatically.", "Free: 1 concurrent · PRO: 10 concurrent", "remote-08.jpg"],
      ["Enable AI intelligence", "AI profiles groups, filters irrelevant messages, writes natural openers, and supports follow-up conversations.", "Available on all plans", "remote-09.jpg"],
      ["Execute outreach automatically", "When a match is found, the system can DM, forward, post group messages, or invite users with retry and logging.", "Runs within plan limits", "remote-10.jpg"],
      ["Manage customer conversations", "Leads enter the customer database and conversation console. Accounts can answer from your knowledge base while humans can take over anytime.", "Local customer and contact assets", "remote-01.jpg"]
    ],
    finalTitle: "Stop missing opportunities hidden in Telegram groups",
    finalDesc: "StarCore Engine gives your team a stable and auditable automation pipeline for Telegram growth."
  }
} as const;

export const scenarios = {
  zh: {
    seo: { title: "应用场景 - 适配 Web3、跨境电商、外贸等增长需求", description: "探索星核引擎在 Web3 社区增长、跨境电商私域、外贸 B2B 获客、社群招商等场景的实际应用。" },
    title: "赋能全行业，",
    accent: "驱动多平台业务增长",
    desc: "从加密项目到外贸 B2B，星核引擎帮助全球团队在 Telegram 生态中精准捕获商机。",
    cards: [["Web3 / 加密项目增长", "监听行业群、项目群、交易讨论群中的合作、咨询、工具推荐和 KOL 需求。", "currency_bitcoin", "推荐 PRO 版"], ["跨境电商与独立站", "监控海外社群中的采购、代发、供应链、工具需求，将买家沉淀到私聊。", "shopping_cart", "推荐 PRO 版"], ["社群招商与代理招募", "识别想做代理、找项目、找资源的人群，自动建立初始沟通。", "group_add", "推荐 PRO 版"], ["课程、咨询与服务转化", "捕捉公开讨论中的学习、咨询、诊断和服务需求，用 AI 首句开启对话。", "school", "推荐 PRO 版"], ["SaaS 与工具产品获客", "监控竞品群、技术群和垂直行业群，识别正在寻找解决方案的用户。", "settings_input_component", "推荐 PRO 版"], ["外贸 B2B 线索开发", "围绕地区、品类、采购、供应、报价等关键词，自动发现潜在买家。", "business", "推荐 Team 版"]],
    thesis: "星核引擎不仅是 Telegram 群发工具，更是需求触发的全场景增长系统",
    thesisDesc: "区别于传统暴力群发，系统只在目标客户表达真实采购、咨询或合作需求时介入，并用 AI 过滤噪音、生成话术和管理后续跟进。",
    finalTitle: "让 TG 群里的机会，不再被错过",
    finalDesc: "如果你的团队正在 Telegram 上寻找客户、渠道、合作伙伴或高意向用户，星核引擎可以帮你把分散消息变成可执行、可跟进、可复盘的增长流水线。"
  },
  en: {
    seo: { title: "Use Cases - Web3, E-commerce, B2B Export, SaaS, and Communities", description: "Explore how StarCore Engine helps Web3 teams, cross-border sellers, B2B exporters, SaaS companies, and community operators capture Telegram demand signals." },
    title: "Built for multiple industries, ",
    accent: "designed for Telegram growth",
    desc: "From crypto projects to B2B exporters, StarCore Engine helps global teams capture business opportunities inside Telegram communities.",
    cards: [["Web3 / Crypto Growth", "Monitor industry groups, project communities, and trading discussions for partnership, consulting, tool, and KOL needs.", "currency_bitcoin", "PRO recommended"], ["Cross-border E-commerce & DTC", "Find sourcing, dropshipping, supplier, and tool needs in overseas communities and move buyers into DMs.", "shopping_cart", "PRO recommended"], ["Community Recruitment", "Identify users looking for agencies, projects, or resources, then start the first conversation automatically.", "group_add", "PRO recommended"], ["Courses, Consulting & Services", "Capture learning, consulting, diagnosis, and service needs in public conversations with AI-written openers.", "school", "PRO recommended"], ["SaaS & Tool Acquisition", "Monitor competitor, technical, and vertical communities to find users actively looking for solutions.", "settings_input_component", "PRO recommended"], ["B2B Export Lead Development", "Use region, category, sourcing, supplier, and quotation keywords to discover potential buyers and channel partners.", "business", "Team recommended"]],
    thesis: "StarCore Engine is not just a Telegram bulk sender. It is a demand-triggered growth system.",
    thesisDesc: "Instead of blasting messages blindly, StarCore intervenes only when a target user expresses real purchasing, consulting, or partnership intent. AI filters noise, generates scripts, and manages follow-up.",
    finalTitle: "Stop missing opportunities hidden in Telegram groups",
    finalDesc: "If your team uses Telegram to find customers, partners, channels, or high-intent users, StarCore Engine turns scattered group messages into an actionable growth pipeline."
  }
} as const;

export function getContent<T extends Record<Lang, unknown>>(content: T, lang: Lang): T[Lang] {
  return content[lang] as T[Lang];
}
