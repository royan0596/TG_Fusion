import type { Lang } from "./index";

export const solutionSlugs = [
  "telegram-multi-account-management",
  "telegram-group-monitoring",
  "telegram-group-messaging"
] as const;

export type SolutionSlug = (typeof solutionSlugs)[number];

type LocalizedSolution = {
  seoTitle: string;
  description: string;
  keywords: string;
  eyebrow: string;
  title: string;
  lead: string;
  intro: string[];
  metrics: [string, string][];
  challenges: [string, string][];
  capabilities: [string, string, string][];
  workflow: [string, string][];
  guidanceTitle: string;
  guidance: string[];
  faqs: [string, string][];
};

type Solution = {
  slug: SolutionSlug;
  image: string;
  zh: LocalizedSolution;
  en: LocalizedSolution;
};

export const solutions: Record<SolutionSlug, Solution> = {
  "telegram-multi-account-management": {
    slug: "telegram-multi-account-management",
    image: "accounts.png",
    zh: {
      seoTitle: "Telegram 多账号管理软件：Session、代理与任务统一管理",
      description: "星核引擎帮助团队在 Windows 上集中管理 Telegram 多账号、Session、代理线路、账号分组和任务分配，并通过本地数据与日志降低规模化运营风险。",
      keywords: "Telegram 多账号管理, Telegram 多开软件, TG 多账号登录, Telegram Session 管理, Telegram 账号管理软件",
      eyebrow: "TELEGRAM MULTI-ACCOUNT MANAGEMENT",
      title: "Telegram 多账号管理软件：把账号、Session、代理和任务放进一个控制台",
      lead: "适合需要管理数十到数百个 Telegram 账号的工作室、跨境团队与社群运营者。星核引擎不是简单复制客户端窗口，而是围绕账号资产、网络线路、任务调度和操作记录建立统一工作台。",
      intro: [
        "Telegram 官方客户端适合个人在少量账号之间切换，但当团队需要同时维护大量账号时，账号状态、Session 文件、代理出口、目标群资源和任务归属会迅速变得混乱。仅靠多开窗口无法回答哪些账号在线、哪些代理失效、哪个任务使用了哪个账号，以及失败发生在哪一步。",
        "星核引擎将验证码登录与 Session 导入统一到账号库中，为账号添加分组、标签和独立代理线路，再把可用账号分配给群监控、用户采集、群组消息、成员邀请或养号任务。所有数据保存在本地，任务结果进入统一日志，便于团队复盘和调整策略。"
      ],
      metrics: [["统一账号库", "Session、分组与状态"], ["独立线路", "SOCKS5 / HTTP 代理"], ["本地存储", "客户与运行记录"]],
      challenges: [
        ["账号资产难以盘点", "Session 文件散落在不同目录，账号用途和登录状态依赖人工表格，交接后容易失去上下文。"],
        ["共享网络增加关联风险", "大量账号复用同一网络出口或缺少代理健康检查，容易造成任务同时失败或账号关联。"],
        ["任务与账号互相脱节", "多开客户端只能解决登录，无法把账号池稳定分配到监控、采集、消息和邀请等长期任务。"]
      ],
      capabilities: [
        ["folder_managed", "Session 与验证码登录统一管理", "批量导入 Session，也可通过手机号和验证码建立登录会话；账号状态、备注、分组和标签集中可见。"],
        ["vpn_lock", "每个账号绑定独立代理", "为账号分配 SOCKS5 或 HTTP 代理线路，检查可用性并减少不同账号共享网络环境带来的关联风险。"],
        ["account_tree", "账号池与任务分配", "按业务、地区或风险等级建立账号组，再把可用账号分配给不同自动化任务，避免重复占用。"],
        ["monitor_heart", "运行状态和异常定位", "查看账号上线、授权、代理与任务状态；失败原因写入日志，方便快速暂停、替换或恢复。"],
        ["database", "本地客户与资源数据", "账号、群组、联系人、客户和操作记录保存在本地 SQLite 数据库，便于备份与自主控制。"]
      ],
      workflow: [["导入账号资产", "导入已有 Session，或使用手机号验证码登录，并补充标签和用途。"], ["分配独立线路", "为每个账号绑定代理，检查线路可用性并按区域或业务分组。"], ["建立任务账号池", "选择符合条件的账号进入监控、采集、消息、邀请或养号任务。"], ["查看日志并轮换", "根据任务结果、限制提示和代理状态替换账号，保留完整操作记录。"]],
      guidanceTitle: "多账号管理不是账号越多越好，而是状态必须可见",
      guidance: ["先用少量账号验证代理、目标群和任务节奏，再逐步扩大账号池。", "不要承诺绝对防封；账号质量、网络线路、行为频率和 Telegram 平台规则都会影响结果。", "为不同业务建立独立账号组，避免同一批账号在多个高频任务中重复使用。", "定期备份本地数据库与有效 Session，并限制团队成员接触不必要的账号凭据。"],
      faqs: [["Telegram 官方客户端能管理多少个账号？", "官方客户端适合少量账号切换。需要管理数十或数百个账号时，真正的难点通常是 Session、代理、状态、任务分配和日志，而不只是打开更多窗口。"], ["星核引擎是 Telegram 多开客户端吗？", "它包含账号登录和 Session 管理，但定位是多账号运营工作台，还提供代理线路、任务调度、群组资源、客户库和日志管理。"], ["是否可以为每个账号配置不同代理？", "可以。账号可绑定独立 SOCKS5 或 HTTP 代理，建议在执行任务前检查线路可用性，并按地区和业务用途分组。"], ["多账号管理能保证账号不被限制吗？", "不能保证。工具只能帮助团队控制线路、频率、账号分组和运行记录，仍需遵守 Telegram 规则并根据账号质量设置合理节奏。"]]
    },
    en: {
      seoTitle: "Telegram Multi-Account Management Software",
      description: "Manage Telegram accounts, sessions, proxy routes, groups, and automation assignments from one Windows workspace with local data and auditable task logs.",
      keywords: "Telegram multi-account management, Telegram account manager, Telegram session manager, Telegram proxy management",
      eyebrow: "TELEGRAM MULTI-ACCOUNT MANAGEMENT",
      title: "Telegram multi-account management for sessions, proxies, and task assignment",
      lead: "Built for agencies, global teams, and community operators managing tens or hundreds of Telegram accounts. StarCore goes beyond opening more client windows by connecting account assets to network routes, tasks, and operational history.",
      intro: ["Telegram's official client works well for switching between a small number of personal accounts. At larger scale, teams need to know which sessions are valid, which route each account uses, which task has claimed an account, and why an execution failed. Multiple windows do not provide that operating context.", "StarCore brings code-based login and imported sessions into one account vault. Teams can tag and group accounts, bind an isolated proxy route, assign eligible accounts to monitoring, collection, messaging, invite, or warming tasks, and review results in a shared local log."],
      metrics: [["Account vault", "Sessions, groups, and status"], ["Isolated routes", "SOCKS5 / HTTP proxies"], ["Local control", "Customer and task history"]],
      challenges: [["Account assets are hard to audit", "Session files, account purpose, and login health often live in separate folders and spreadsheets."], ["Shared routes create correlated risk", "Accounts reusing the same network route can fail together and are harder to isolate during incidents."], ["Client windows do not schedule work", "Logging in is not the same as assigning healthy accounts to persistent monitoring and outreach tasks."]],
      capabilities: [["folder_managed", "Sessions and code login in one vault", "Import existing sessions or create a login with phone verification, then store status, notes, groups, and tags together."], ["vpn_lock", "Per-account proxy routes", "Bind SOCKS5 or HTTP routes to individual accounts, test availability, and reduce shared-environment risk."], ["account_tree", "Account pools for each task", "Build pools by market, business line, or risk level and assign eligible accounts without accidental overlap."], ["monitor_heart", "Health and failure visibility", "Review account, authorization, proxy, and task state; use logs to pause, replace, or restore resources."], ["database", "Local operational data", "Keep accounts, groups, contacts, customers, and execution history in a local SQLite database you control."]],
      workflow: [["Import account assets", "Import sessions or complete phone verification, then add tags and operational purpose."], ["Assign network routes", "Bind and test a proxy for each account, grouping routes by region or business use."], ["Create task pools", "Select eligible accounts for monitoring, collection, messaging, invites, or warming."], ["Review and rotate", "Use task results, limit signals, and proxy health to rotate accounts with a complete audit trail."]],
      guidanceTitle: "Scale comes from visible state, not just more accounts",
      guidance: ["Validate routes, target communities, and pacing with a small pool before scaling.", "No tool can guarantee accounts will never be limited; account quality, routes, behavior, and platform rules all matter.", "Separate account groups by business purpose to avoid concurrent use in multiple high-frequency tasks.", "Back up local data and valid sessions, and limit credential access inside the team."],
      faqs: [["How many accounts can the official Telegram client manage?", "The official client is designed for a small number of accounts. At larger scale, sessions, routes, health, task ownership, and logs become the main operating problem."], ["Is StarCore just a Telegram multi-login client?", "No. It includes account login and session management, but also connects accounts to proxy routes, task scheduling, group assets, customer data, and audit logs."], ["Can every account use a different proxy?", "Yes. Accounts can bind separate SOCKS5 or HTTP proxies. Test each route before execution and group routes by geography and purpose."], ["Does multi-account management prevent every restriction?", "No. StarCore helps control routes, pacing, groups, and records, but teams must still follow Telegram rules and use appropriate operating limits."]]
    }
  },
  "telegram-group-monitoring": {
    slug: "telegram-group-monitoring",
    image: "group-monitor.png",
    zh: {
      seoTitle: "Telegram 群监控获客：关键词与 AI 意向识别",
      description: "使用星核引擎监控 Telegram 目标群消息，按关键词发现需求信号，通过 AI 过滤噪音并将高意向用户保存到本地客户库。",
      keywords: "Telegram 群监控, TG 关键词监控, Telegram 自动获客, Telegram 群消息监控, Telegram 客户采集",
      eyebrow: "TELEGRAM GROUP MONITORING",
      title: "Telegram 群监控获客：从群消息中发现真实需求，而不是盲目群发",
      lead: "适合 Web3、跨境电商、外贸 B2B、SaaS 和咨询团队。持续监听目标群中的采购、报价、工具、合作与咨询信号，让 AI 先过滤噪音，再由自动首句或人工接管完成后续沟通。",
      intro: ["Telegram 群组中的需求通常只出现几分钟，很快就会被后续消息覆盖。人工同时盯住几十个群几乎不可持续，而简单的关键词机器人又容易把新闻、转发、闲聊和真正询盘混在一起。", "星核引擎把目标群、关键词、排除词、AI 意向判断和客户保存串成一条任务链。命中消息可转发到指定账号、机器人或群，符合条件的用户进入本地客户库，并保留来源群、原始消息、命中词和后续会话上下文。"],
      metrics: [["持续监听", "多个目标群"], ["AI 过滤", "需求与噪音分离"], ["来源可追溯", "群组、消息与命中词"]],
      challenges: [["机会窗口很短", "采购、合作和求助信息很快被新消息覆盖，团队发现时用户可能已经选择其他方案。"], ["关键词命中不等于需求", "同一个词可能出现在广告、转发或讨论中，需要结合上下文判断真实意图。"], ["线索没有进入客户流程", "只收到提醒但不保存来源、原消息和沟通记录，后续无法分配、跟进或复盘。"]],
      capabilities: [["radar", "目标群与关键词持续监听", "批量配置目标群、关键词、排除条件和运行账号，持续扫描公开讨论中的需求信号。"], ["psychology", "AI 结合上下文判断意向", "让模型读取命中消息附近的语境，区分真实采购、咨询、合作需求与无效噪音。"], ["forward_to_inbox", "提醒、转发与自动首句", "把命中同步到指定账号、机器人或内部群，也可按策略生成与上下文相关的第一条私聊。"], ["contact_page", "线索自动进入客户库", "保存用户、来源群、原始消息、命中词、标签和处理状态，支持后续 AI 或人工接管。"], ["analytics", "按来源和结果复盘", "通过日志查看哪些群、关键词和时间段产生有效线索，持续淘汰低质量来源。"]],
      workflow: [["建立目标群资源库", "按行业、地区和业务方向整理公开群组，并确认账号具备正常访问权限。"], ["设计需求词与排除词", "从采购、报价、求助、合作和工具替代等语句出发，而不是只堆产品名。"], ["启用 AI 意向过滤", "用业务知识和上下文判断命中是否值得跟进，并设置不同处理动作。"], ["沉淀并持续跟进", "把合格线索保存到客户库，分配 AI 或人工模式，保留完整来源与会话记录。"]],
      guidanceTitle: "高质量群监控依赖关键词策略和业务知识",
      guidance: ["优先监控与业务高度相关的垂直群，而不是追求群数量。", "把用户表达需求的自然语言加入词库，例如‘哪里能找到’‘需要报价’‘有没有替代方案’。", "为新闻、招聘、机器人转发和竞品广告设置排除规则，降低误报。", "自动私聊前评估群规则和用户意愿，给人工接管保留清晰入口。"],
      faqs: [["Telegram 群监控可以监控哪些内容？", "可围绕目标群消息、关键词和排除条件建立任务，并保存命中消息、来源群和用户信息。实际可见范围取决于账号权限和群组状态。"], ["关键词命中后是否会自动私聊？", "可以按任务策略转发提醒、生成首句或保存客户。建议先用 AI 过滤和人工复核验证词库质量，再逐步开启自动动作。"], ["如何减少无效线索？", "选择更垂直的目标群，使用需求型长尾词和排除词，并让 AI 结合上下文判断采购、咨询或合作意图。"], ["客户数据保存在哪里？", "客户、来源群、命中消息、标签和会话记录保存在本地数据库，方便团队自主备份和管理。"]]
    },
    en: {
      seoTitle: "Telegram Group Monitoring & Lead Alerts",
      description: "Monitor Telegram groups for demand signals, qualify context with AI, and save relevant users, source messages, and follow-up history in a local database.",
      keywords: "Telegram group monitoring, Telegram keyword monitoring, Telegram lead generation, Telegram social listening",
      eyebrow: "TELEGRAM GROUP MONITORING",
      title: "Telegram group monitoring that finds demand signals before they disappear",
      lead: "For Web3, e-commerce, B2B, SaaS, and consulting teams. Monitor sourcing, quotation, tool, partnership, and support intent across target communities, qualify context with AI, and route the right conversations to people or automated follow-up.",
      intro: ["Demand signals inside active Telegram groups can disappear under new messages within minutes. A person cannot watch dozens of communities continuously, while simple keyword bots often mix real requests with news, reposts, ads, and casual discussion.", "StarCore connects target groups, keywords, exclusions, AI intent checks, alerts, and customer storage in one task. Qualified users can be saved with the source group, original message, matched phrase, tags, and conversation context for accountable follow-up."],
      metrics: [["Continuous listening", "Across target groups"], ["AI qualification", "Demand separated from noise"], ["Traceable source", "Group, message, and keyword"]],
      challenges: [["Opportunity windows are short", "Sourcing, partnership, and help requests are quickly buried by new group messages."], ["A keyword is not always intent", "The same phrase may appear in ads, reposts, or general discussion and needs contextual review."], ["Alerts are not a customer workflow", "Without source messages and follow-up status, teams cannot assign, continue, or measure conversations."]],
      capabilities: [["radar", "Persistent group and keyword monitoring", "Configure target groups, demand phrases, exclusions, and running accounts for continuous social listening."], ["psychology", "AI intent checks with context", "Read surrounding conversation to separate buying, consulting, and partnership intent from irrelevant mentions."], ["forward_to_inbox", "Alerts, forwarding, and contextual openers", "Forward matches to internal destinations or generate a relevant first DM according to task policy."], ["contact_page", "Qualified users become customer records", "Save the user, source group, original message, matched phrase, tags, and handling status for follow-up."], ["analytics", "Source and outcome review", "Use logs to see which groups, phrases, and time windows create qualified opportunities."]],
      workflow: [["Build a target-group library", "Organize relevant public communities by industry, geography, and business purpose."], ["Write demand and exclusion phrases", "Model sourcing, quotation, help, partnership, and replacement language instead of listing product names only."], ["Enable contextual qualification", "Use business knowledge and surrounding messages to decide which matches deserve action."], ["Store and continue the conversation", "Save qualified users, assign AI or human follow-up, and retain complete source context."]],
      guidanceTitle: "Monitoring quality comes from source and query strategy",
      guidance: ["Prioritize highly relevant vertical groups instead of maximizing group count.", "Include natural demand language such as 'where can I find', 'need a quote', and 'is there an alternative'.", "Exclude news, job posts, automated forwards, and repeated ads to reduce false positives.", "Respect community rules and user intent before automated outreach, with a clear human handoff path."],
      faqs: [["What can Telegram group monitoring observe?", "Tasks can watch visible target-group messages using keywords and exclusions, then preserve matched text, source group, and user context. Visibility depends on account permissions and group state."], ["Can a match trigger an automatic DM?", "A task can forward an alert, generate an opener, or save a customer. Validate the keyword strategy with AI filtering and human review before enabling broader automation."], ["How do I reduce irrelevant leads?", "Choose focused communities, use demand-oriented long-tail phrases and exclusions, and qualify purchase or partnership intent with surrounding context."], ["Where is customer data stored?", "Customer, source, matched-message, tag, and conversation records stay in the local database for team-controlled backup and management."]]
    }
  },
  "telegram-group-messaging": {
    slug: "telegram-group-messaging",
    image: "group-message.png",
    zh: {
      seoTitle: "Telegram 群组消息自动化：账号池与发送节奏",
      description: "星核引擎支持 Telegram 多群消息任务，通过目标群导入、账号池、时间窗口、话术轮换、AI 群组画像和失败日志控制触达质量。",
      keywords: "Telegram 群发软件, TG 群发助手, Telegram 多群消息, Telegram 自动群发, Telegram 群组营销",
      eyebrow: "TELEGRAM GROUP MESSAGING",
      title: "Telegram 群组消息自动化：用任务策略管理多群触达，而不是无序群发",
      lead: "面向需要持续覆盖多个行业群、项目群和客户社群的运营团队。将目标群、账号池、发送时间、内容变量、群组画像和失败处理组合为可暂停、可复盘的任务。",
      intro: ["把同一段广告同时发送到大量群组，不仅转化低，也容易触发群规则、用户反感和平台限制。真正可持续的多群触达需要知道每个群的主题、允许的内容、合适的时间，以及当前账号是否适合继续执行。", "星核引擎将目标群批量导入任务，为账号池设置时间窗口和发送节奏，支持多套话术、变量和 AI 辅助改写。任务运行过程记录成功、跳过、限制和失败原因，团队可以据此停止低质量群源并优化下一轮内容。"],
      metrics: [["目标群任务", "批量导入与分组"], ["节奏控制", "时段、间隔与账号池"], ["完整日志", "成功、跳过与失败"]],
      challenges: [["同一话术不适合所有群", "群组行业、语言、活跃时段和规则不同，复制同一广告通常带来低互动和举报风险。"], ["账号与发送节奏不可见", "人工多开难以协调账号轮换、时间间隔和任务占用，规模扩大后容易重复发送。"], ["失败后无法复盘", "如果没有记录目标群、账号、内容和错误原因，团队只能不断重试，无法改善质量。"]],
      capabilities: [["groups", "目标群批量导入与分组", "从群组资源库选择目标，按行业、语言、地区或任务目的分组，避免不同受众混在一轮。"], ["schedule", "时间窗口和发送节奏", "设置任务运行时段、消息间隔、账号分配和暂停条件，让触达保持在可观察范围。"], ["auto_awesome", "多话术、变量与 AI 改写", "准备多套内容并插入群组或业务变量，AI 可根据群组画像生成更相关的表达。"], ["rule", "规则检查与跳过策略", "对不允许发言、验证未完成、账号受限或资源异常的情况执行跳过、暂停或人工处理。"], ["receipt_long", "结果与失败日志", "记录每个目标群的发送结果、使用账号、时间和失败原因，为内容与资源优化提供依据。"]],
      workflow: [["筛选目标群", "只选择与产品、内容或活动高度相关的群，并记录语言、主题和群规。"], ["准备多套消息", "为不同受众编写有实际信息价值的内容，设置变量和明确的后续入口。"], ["配置账号池与节奏", "选择健康账号，设置运行时段、发送间隔、轮换方式和暂停条件。"], ["复盘互动和失败", "根据日志与真实回复保留高质量群源，修改低互动内容并停止无效任务。"]],
      guidanceTitle: "群组消息自动化的核心是相关性、节奏与可停止性",
      guidance: ["遵守目标群规则，优先提供与讨论主题直接相关的信息，而不是重复广告。", "将群组按语言、行业和意图分批，使用不同内容与时间窗口。", "先用小批量验证回复、删除和限制情况，再扩大任务规模。", "把停止条件写进任务策略，账号或群组异常时不要无限重试。"],
      faqs: [["星核引擎支持 Telegram 多群消息吗？", "支持将多个目标群加入任务，并配置账号池、时间窗口、消息间隔、多套话术和运行日志。"], ["如何避免向所有群发送完全相同的内容？", "可以准备多套话术、使用变量，并让 AI 根据群组画像辅助生成更相关的表达。内容仍应经过团队审核并符合群规则。"], ["任务失败后会发生什么？", "系统会记录目标群、账号、时间和失败原因，可按配置跳过、暂停或交给人工处理，避免无条件重复。"], ["Telegram 群发软件会不会导致账号受限？", "任何高频或不相关触达都有风险。工具不能保证不受限，应遵守 Telegram 和目标群规则，控制频率，并先从小批量验证。"]]
    },
    en: {
      seoTitle: "Telegram Group Messaging Automation",
      description: "Run controlled Telegram multi-group messaging with target imports, account pools, time windows, script rotation, AI context, and auditable failure logs.",
      keywords: "Telegram group messaging automation, Telegram bulk messaging, Telegram outreach tool, Telegram account pool",
      eyebrow: "TELEGRAM GROUP MESSAGING",
      title: "Telegram group messaging automation built around relevance, pacing, and control",
      lead: "For teams that need consistent coverage across industry, project, and customer communities. Combine target groups, account pools, send windows, content variables, group context, and failure handling in tasks that can be paused and audited.",
      intro: ["Sending the same advertisement into many groups produces poor engagement and can violate community expectations or platform limits. Sustainable multi-group outreach requires context: what each group discusses, what it allows, when members are active, and whether the current account should continue.", "StarCore imports target groups into a task, applies account pools and send windows, and supports multiple scripts, variables, and AI-assisted rewriting. Execution records successes, skips, limits, and failures so teams can remove poor sources and improve the next campaign."],
      metrics: [["Target-group tasks", "Imports and segmentation"], ["Pacing controls", "Windows, intervals, and pools"], ["Complete logs", "Success, skip, and failure"]],
      challenges: [["One script does not fit every community", "Industry, language, active time, and group rules differ, making repeated generic ads low quality."], ["Account use and pacing are invisible", "Manual multi-login makes rotation, intervals, and task ownership hard to coordinate at scale."], ["Failures provide no learning", "Without target, account, content, and error records, teams repeat problems instead of improving."]],
      capabilities: [["groups", "Target import and segmentation", "Select groups from the resource library and segment by industry, language, geography, or campaign goal."], ["schedule", "Send windows and pacing", "Set operating windows, intervals, account assignment, and stop conditions so outreach remains observable."], ["auto_awesome", "Script rotation, variables, and AI assistance", "Prepare multiple approved messages, insert relevant variables, and use group context to improve wording."], ["rule", "Rules, skips, and human handling", "Skip, pause, or escalate when posting is unavailable, verification is incomplete, accounts are limited, or resources fail."], ["receipt_long", "Outcome and failure logs", "Record each group's result, account, time, and failure reason to guide source and content decisions."]],
      workflow: [["Qualify target groups", "Choose communities strongly related to the product, content, or event and record language, topic, and rules."], ["Prepare message variants", "Write useful content for each audience segment with variables and a clear next step."], ["Configure accounts and pacing", "Select healthy accounts and define windows, intervals, rotation, and stop conditions."], ["Review responses and failures", "Keep high-quality sources, improve low-response content, and stop ineffective tasks using logs."]],
      guidanceTitle: "Good automation is relevant, paced, and easy to stop",
      guidance: ["Follow community rules and contribute information connected to the active discussion instead of repeated ads.", "Segment groups by language, industry, and intent, then use distinct content and timing.", "Validate replies, deletions, and limit signals with a small batch before scaling.", "Define stop conditions so account or group errors never trigger unlimited retries."],
      faqs: [["Can StarCore send messages to multiple Telegram groups?", "Yes. A task can include multiple target groups with account pools, send windows, intervals, message variants, and execution logs."], ["How can messages avoid looking identical?", "Prepare approved variants, use variables, and let AI assist with group-context wording. Teams should still review content and follow group rules."], ["What happens when a task fails?", "The system records the target, account, time, and failure reason, then follows the configured skip, pause, or human-handling policy."], ["Can Telegram messaging automation cause account limits?", "Any high-frequency or irrelevant outreach carries risk. No tool can guarantee otherwise; follow Telegram and community rules, control pacing, and validate with small batches."]]
    }
  }
};

export function getSolution(slug: SolutionSlug, lang: Lang) {
  return solutions[slug][lang];
}
