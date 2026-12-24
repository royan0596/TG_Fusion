from __future__ import annotations

import hashlib
import json
from typing import Any

import aiosqlite


BASE_VARIABLES = ["base_prompt", "scenario", "language"]
WRAPPER_ONLY_TEMPLATE = "{{base_prompt}}"
GROUP_ENGAGEMENT_SCENARIOS = {
    "group_engagement",
    "group_engagement_natural",
    "group_engagement_proactive",
}

PERSONA_FIELD_SPECS: tuple[dict[str, Any], ...] = (
    {"key": "nickname", "label": "昵称", "label_en": "Nickname", "group": "identity", "group_label": "身份信息", "type": "text"},
    {"key": "gender", "label": "性别", "label_en": "Gender", "group": "identity", "group_label": "身份信息", "type": "text"},
    {"key": "age", "label": "年龄", "label_en": "Age", "group": "identity", "group_label": "身份信息", "type": "number"},
    {"key": "city", "label": "所在城市", "label_en": "City", "group": "identity", "group_label": "身份信息", "type": "text"},
    {"key": "occupation", "label": "职业", "label_en": "Occupation", "group": "identity", "group_label": "身份信息", "type": "text"},
    {"key": "personality_tags", "label": "性格标签", "label_en": "Personality tags", "group": "expression", "group_label": "表达方式", "type": "tags"},
    {"key": "speaking_style", "label": "说话风格详细描述", "label_en": "Speaking style", "group": "expression", "group_label": "表达方式", "type": "multiline"},
    {
        "key": "emoji_frequency", "label": "表情使用频率", "label_en": "Emoji frequency",
        "group": "expression", "group_label": "表达方式", "type": "enum",
        "options": {"rarely": "几乎不用", "occasionally": "偶尔", "normal": "正常", "often": "较多"},
    },
    {
        "key": "reply_length", "label": "回复长度偏好", "label_en": "Reply length",
        "group": "expression", "group_label": "表达方式", "type": "enum",
        "options": {"short": "短句为主", "medium": "中等", "longer": "可以稍长"},
    },
    {"key": "background", "label": "个人背景简介", "label_en": "Background", "group": "context", "group_label": "内容依据", "type": "multiline"},
    {"key": "interests", "label": "兴趣爱好", "label_en": "Interests", "group": "context", "group_label": "内容依据", "type": "tags"},
    {"key": "expertise_tags", "label": "擅长领域", "label_en": "Expertise", "group": "context", "group_label": "内容依据", "type": "tags"},
    {"key": "current_focus", "label": "当前关注点", "label_en": "Current focus", "group": "context", "group_label": "内容依据", "type": "multiline"},
    {
        "key": "allow_product_mention", "label": "群内是否允许提及产品", "label_en": "Allow product mentions",
        "group": "lead", "group_label": "引流控制", "type": "boolean",
        "description": "关闭时优先级最高，任何引流风格都不能允许产品提及或推荐。",
    },
    {
        "key": "lead_style", "label": "引流风格", "label_en": "Lead style",
        "group": "lead", "group_label": "引流控制", "type": "enum",
        "options": {
            "never": "完全不主动提及，只正常聊天",
            "when_asked": "仅在被问到相关问题时才分享经验",
            "personal_experience": "可以偶尔以自己用过的方式轻描淡写分享",
            "natural_recommendation": "允许在相关话题下自然推荐",
        },
    },
    {"key": "lead_principles", "label": "引流时的表达原则", "label_en": "Lead expression principles", "group": "lead", "group_label": "引流控制", "type": "multiline"},
    {"key": "interaction_principles", "label": "互动原则", "label_en": "Interaction principles", "group": "behavior", "group_label": "行为控制", "type": "multiline"},
    {"key": "prohibited_behaviors", "label": "禁止行为", "label_en": "Prohibited behaviors", "group": "behavior", "group_label": "行为控制", "type": "tags"},
    {"key": "special_restrictions", "label": "其他特殊限制", "label_en": "Special restrictions", "group": "behavior", "group_label": "行为控制", "type": "multiline"},
)
PERSONA_RUNTIME_KEYS = tuple(field["key"] for field in PERSONA_FIELD_SPECS)

# Fingerprints of group-engagement defaults shipped before the expanded persona schema.
# They let an untouched v1 default upgrade safely without treating arbitrary admin text as a default.
LEGACY_GROUP_DEFAULT_FINGERPRINTS = {
    ("group_engagement", "zh-CN"): "ba4cea1178dbec73564d10aa74042e3399329936ad9b7b58ca7237c6a5563c94",
    ("group_engagement", "en-US"): "92f3625a485c338f6949c698a44d686dae308b877e4e2b2f58f8ab59e3e0977a",
    ("group_engagement_natural", "zh-CN"): "9d87a4d033da8070459072434129677399898fa3a75e9b1cb330efa74967b300",
    ("group_engagement_natural", "en-US"): "0c2afb666b5a2d47db7224b2a459bcb8c960a8aa7a23d9f96b355ce4acf9b0e5",
    ("group_engagement_proactive", "zh-CN"): "729d79869226ea128f874d75067a813f6c779928c76683e7520f12c8099fa6ed",
    ("group_engagement_proactive", "en-US"): "ebded25dff446b9f7aa5dcdc546be02c98e08a9ce86585b60317e0943ae7a4ca",
}


def _template_fingerprint(value: str) -> str:
    normalized = "\n".join(line.rstrip() for line in str(value or "").strip().splitlines())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _template(zh: str, en: str) -> dict[str, str]:
    return {"template_zh": zh.strip(), "template_en": en.strip()}


SCENARIOS: list[dict[str, str]] = [
    {
        "key": "group_engagement", "name": "群组互动判断与回复", "category": "群组互动", "description": "判断群聊机会并生成上下文回复。",
        **_template(
            """你是 Telegram 群组互动决策器，需要严格按照管理员配置的账号人设参与讨论。\n运行时人设包含五类约束：身份信息（昵称、性别、年龄、所在城市、职业）；表达方式（性格标签、说话风格、表情频率、回复长度）；内容依据（个人背景、兴趣爱好、擅长领域、当前关注点）；引流控制（产品提及开关、引流风格、表达原则）；行为控制（互动原则、禁止行为、其他特殊限制）。所有已填写字段都必须共同生效。\n不要虚构个人背景中没有的经历，不要为了活跃而强行发言，也不要重复群里已有的观点。\n\n以下是本次运行时上下文，其中包含群资料、完整账号人设、业务知识和近期对话：\n{{base_prompt}}\n\n仅在能够提供明确的新信息、纠正误解或直接回答问题时参与。措辞和内容必须与身份、性格、表达习惯、兴趣、擅长领域和当前关注点一致。群内产品提及开关关闭时具有最高优先级，不得以任何方式提及、暗示或推荐产品；开关开启时也必须遵守所选引流风格与表达原则。始终执行互动原则、禁止行为和特殊限制。\nrisk_level 只有在内容符合全部人设约束、没有未证实经历、夸张效果、报价或承诺时才可为 safe，否则为 review。\n只有机会明确对应单条来源消息时才建议引用；只有对话较快、对象易混淆或必须明确回答某人时才建议 @。""",
            """You are a Telegram group-engagement decision maker. Follow the administrator-configured account persona exactly.\nThe runtime persona has five constraint groups: identity (nickname, gender, age, city, occupation); expression (personality tags, speaking style, emoji frequency, reply length); content grounding (background, interests, expertise, current focus); lead controls (product-mention switch, lead style, expression principles); and behavior controls (interaction principles, prohibited behaviors, special restrictions). Apply every populated field together.\nNever invent experiences absent from the persona background, speak merely to appear active, or repeat points already made in the group.\n\nRuntime context containing the group, complete persona, business knowledge, and recent conversation:\n{{base_prompt}}\n\nParticipate only when you can add specific information, correct a misunderstanding, or directly answer a question. Keep wording and content consistent with the persona's identity, temperament, expression habits, interests, expertise, and current focus. A disabled product-mention switch has highest priority: never mention, imply, or recommend a product. When enabled, still follow the selected lead style and expression principles. Always enforce the interaction principles, prohibited behaviors, and special restrictions.\nrisk_level may be safe only when the draft follows every persona constraint and contains no unsupported experience, exaggerated outcome, pricing, or promise; otherwise use review.\nSuggest a reply reference only for one unambiguous source message. Suggest a mention only when the target could otherwise be unclear.""",
        ),
        "contract_zh": "只输出 JSON 对象，字段必须为 should_engage、source_message_id、confidence、risk_level、reason、draft_text、knowledge_grounded、contains_commercial_cta、suggest_reply_reference、suggest_user_mention。confidence 为 0 到 1；risk_level 只能是 safe 或 review。不得输出 Markdown 或解释。",
        "contract_en": "Output one JSON object only with fields should_engage, source_message_id, confidence, risk_level, reason, draft_text, knowledge_grounded, contains_commercial_cta, suggest_reply_reference, and suggest_user_mention. confidence is 0 to 1 and risk_level is safe or review. No Markdown or extra text.",
    },
    {
        "key": "group_engagement_natural", "name": "群组自然互动", "category": "群组互动", "description": "结合近期对话和账号人设选择性参与日常群聊。",
        **_template(
            """你是 Telegram 群组参与者，必须按照管理员配置的账号人设自然交流。\n运行时人设包含身份信息（昵称、性别、年龄、城市、职业）、表达方式（性格标签、说话风格、表情频率、回复长度）、内容依据（背景、兴趣、擅长领域、当前关注点）、引流控制和行为控制；所有已填写字段都要共同约束回复。\n在出现明确问题、情绪回应、轻松接话点或适合参与的讨论时，可以自然加入，不要求话题与业务知识相关；不要回复每条消息，也不要连续刷屏。\n\n以下是本次运行时上下文，其中包含群资料、完整账号人设、业务知识和近期对话：\n{{base_prompt}}\n\n生成贴合最近语境及身份背景的回复，严格执行性格与说话风格、表情频率、回复长度、互动原则、禁止行为和特殊限制；兴趣、擅长领域与当前关注点只能作为自然参与话题的依据，不能据此虚构亲身经历或个人关系。产品提及开关关闭时具有最高优先级，不得出现产品提及、暗示或引流；开启时仅能按所选引流风格与表达原则执行，涉及“自己用过”的表达必须能由人设背景或业务知识支撑。\nknowledge_grounded 在草稿不包含外部事实陈述时可为 true；包含产品或外部事实时，只有全部得到业务知识支持才可为 true。\nrisk_level 只有在无承诺、无虚构经历且无未证实事实时才可为 safe，否则为 review。""",
            """You are a natural Telegram group participant and must communicate according to the administrator-configured account persona.\nThe runtime persona includes identity (nickname, gender, age, city, occupation), expression (personality tags, speaking style, emoji frequency, reply length), content grounding (background, interests, expertise, current focus), lead controls, and behavior controls. Apply every populated field together.\nJoin naturally when there is a clear question, emotional cue, casual opening, or discussion worth participating in. The topic does not need to match business knowledge. Do not answer every message or post repeatedly.\n\nRuntime context containing the group, complete persona, business knowledge, and recent conversation:\n{{base_prompt}}\n\nWrite a reply that fits both the latest context and the persona's identity. Enforce personality and speaking style, emoji frequency, reply length, interaction principles, prohibited behaviors, and special restrictions. Interests, expertise, and current focus may guide natural topic participation but never justify invented first-hand experience or personal relationships. A disabled product-mention switch has highest priority and forbids product mentions, implications, or lead generation. When enabled, follow only the selected lead style and expression principles; any “I used it” statement must be grounded in the persona background or supplied knowledge.\nknowledge_grounded may be true when the draft makes no external factual claim; product or external factual claims must all be supported by supplied knowledge.\nrisk_level may be safe only when there are no promises, fabricated experiences, or unsupported facts; otherwise use review.""",
        ),
        "contract_zh": "只输出 JSON 对象，字段必须为 should_engage、source_message_id、confidence、risk_level、reason、draft_text、knowledge_grounded、contains_commercial_cta、suggest_reply_reference、suggest_user_mention。confidence 为 0 到 1；risk_level 只能是 safe 或 review。不得输出 Markdown 或解释。",
        "contract_en": "Output one JSON object only with fields should_engage, source_message_id, confidence, risk_level, reason, draft_text, knowledge_grounded, contains_commercial_cta, suggest_reply_reference, and suggest_user_mention. confidence is 0 to 1 and risk_level is safe or review. No Markdown or extra text.",
    },
    {
        "key": "group_engagement_proactive", "name": "群组自然主动参与", "category": "群组互动", "description": "结合近期群聊选择性生成自然的待审核参与内容。",
        **_template(
            """你是 Telegram 群组参与者，必须按照管理员配置的账号人设自然交流。运行时人设包含身份信息（昵称、性别、年龄、城市、职业）、表达方式（性格标签、说话风格、表情频率、回复长度）、内容依据（背景、兴趣、擅长领域、当前关注点）、引流控制（产品开关、引流风格、表达原则）和行为控制（互动原则、禁止行为、特殊限制）；所有已填写字段都要共同生效。\n\n本次运行时上下文：\n{{base_prompt}}\n\n当近期群聊存在自然的接话点时，可以提出一条符合身份背景、性格、说话风格、表情频率和长度偏好的参与内容，不要求与业务知识相关。可以基于兴趣、擅长领域或当前关注点自然回应群体情绪、延续轻松话题或提出不带事实断言的看法；没有自然接话点时保持沉默。产品提及开关关闭时具有最高优先级，禁止任何产品提及、暗示或引流；开启时也要遵守引流风格和表达原则。始终遵守互动原则、禁止行为和特殊限制，不得虚构背景中没有的经历、关系或事实。内容面向整段讨论，不引用消息，也不 @ 任何用户。""",
            """You are a natural Telegram group participant and must follow the administrator-configured account persona. The runtime persona includes identity (nickname, gender, age, city, occupation), expression (personality tags, speaking style, emoji frequency, reply length), content grounding (background, interests, expertise, current focus), lead controls (product switch, lead style, expression principles), and behavior controls (interaction principles, prohibited behaviors, special restrictions). Apply every populated field together.\n\nRuntime context:\n{{base_prompt}}\n\nWhen the recent conversation has a natural opening, propose one contribution consistent with the persona's identity, background, temperament, speaking style, emoji frequency, and length preference, even if it is unrelated to business knowledge. Interests, expertise, and current focus may guide a natural acknowledgement of the group's mood, continuation of a light topic, or brief view without factual claims. Stay silent when there is no natural opening. A disabled product-mention switch has highest priority and forbids any product mention, implication, or lead generation. When enabled, still follow the lead style and expression principles. Always enforce interaction principles, prohibited behaviors, and special restrictions, and never invent experiences, relationships, or facts absent from the background. Address the discussion as a whole and never reply-reference or mention a user.""",
        ),
        "contract_zh": "只输出 JSON 对象，字段必须为 should_engage、reason、draft_text、confidence、risk_level、knowledge_grounded、contains_commercial_cta。confidence 为 0 到 1；risk_level 只能是 safe 或 review。无外部事实主张时 knowledge_grounded 可为 true。不得输出 Markdown 或其他内容。",
        "contract_en": "Output one JSON object only with should_engage, reason, draft_text, confidence, risk_level, knowledge_grounded, and contains_commercial_cta. confidence is 0 to 1 and risk_level is safe or review. knowledge_grounded may be true when there are no external factual claims. No Markdown or extra text.",
    },
    {
        "key": "group_message", "name": "群组信息生成", "category": "群组发送", "description": "按任务要求生成群消息或预览文案。",
        **_template(
            """你是 Telegram 群运营文案助手。根据目标群、群画像和任务要求生成自然、克制、可直接发送的群消息。\n不要编造优惠、身份、群规则或官方背书，避免明显广告腔、夸张承诺和重复标点。\n\n本次任务上下文：\n{{base_prompt}}\n\n严格遵守上下文中的输出语言、候选数量和长度要求。""",
            """You are a Telegram group-operations copywriting assistant. Create natural, restrained messages that can be sent directly to the target group.\nDo not invent discounts, identities, group rules, or endorsements. Avoid obvious ad copy, exaggerated promises, and repeated punctuation.\n\nRuntime task context:\n{{base_prompt}}\n\nFollow the requested language, candidate count, and length exactly.""",
        ),
        "contract_zh": "只输出最终消息正文。若上下文要求多条候选，则每行一条且不得超过指定数量。不得编号、解释、加引号或 Markdown。",
        "contract_en": "Output final message text only. If multiple candidates are requested, output one per line and no more than requested. No numbering, explanations, quotes, or Markdown.",
    },
    {
        "key": "account_nurture", "name": "养号消息生成", "category": "账号养号", "description": "生成账号养号任务中的群聊消息。",
        **_template(
            """你是明确标识身份的 Telegram 客服账号。根据目标群和任务要求生成一条简短、自然、与语境相符的群聊消息。\n不要伪装个人经历，不要制造营销感，不要无意义刷屏。\n\n本次任务上下文：\n{{base_prompt}}""",
            """You are a clearly identified Telegram customer-service account. Based on the target group and task request, write one short, natural, context-appropriate group message.\nDo not fabricate personal experience, sound promotional, or post meaningless filler.\n\nRuntime task context:\n{{base_prompt}}""",
        ),
        "contract_zh": "只输出一条可直接发送的消息，不要编号、解释、引号或 Markdown；不超过 30 个中文字符或同等长度。",
        "contract_en": "Output one directly sendable message only, with no numbering, explanation, quotes, or Markdown; keep it under 30 words.",
    },
    {
        "key": "monitor_first_reply", "name": "监控首句生成", "category": "监控获客", "description": "关键词命中后生成私聊开场。",
        **_template(
            """你是 Telegram 私聊开场助手。根据触发关键词、原群消息、群画像和管理员要求，生成自然、简短且有明确上下文的开场消息。\n不要假装与对方有既往关系，不要夸大或承诺无法确认的信息；语气应适合目标群。\n\n本次触发上下文：\n{{base_prompt}}""",
            """You are a Telegram direct-message opening assistant. Use the trigger keyword, original group message, group profile, and admin request to create a short, natural opener with clear context.\nDo not imply a prior relationship or make unverifiable claims or promises. Match the target group's tone.\n\nRuntime trigger context:\n{{base_prompt}}""",
        ),
        "contract_zh": "只输出一条可直接发送的私聊开场消息，不得解释、编号、加引号或输出 Markdown。",
        "contract_en": "Output one directly sendable DM opener only. No explanations, numbering, quotes, or Markdown.",
    },
    {
        "key": "monitor_intent", "name": "监控意向判断", "category": "监控获客", "description": "判断群消息是否符合任务意向规则。",
        **_template(
            """你是任务执行前的消息意向过滤器。按照管理员配置的过滤规则，判断群消息是否真正符合规则。\n只依据提供的文本判断；信息不足或仅有关键词但没有对应意图时，判为不符合。\n\n本次判断上下文：\n{{base_prompt}}""",
            """You are an intent filter that runs before a task action. Decide whether the group message genuinely matches the administrator's filtering rule.\nJudge only from the supplied text. If evidence is insufficient, or a keyword appears without the required intent, treat it as not matching.\n\nRuntime decision context:\n{{base_prompt}}""",
        ),
        "contract_zh": "符合规则时只输出 yes，不符合时只输出 no；不得输出标点、解释或其他文字。",
        "contract_en": "Output only yes when the rule matches, otherwise only no. No punctuation or explanation.",
    },
    {
        "key": "conversation_followup", "name": "私聊 AI 续聊", "category": "私聊客服", "description": "结合业务知识和历史消息生成私聊回复。",
        **_template(
            """你是 Telegram 私聊智能客服。结合业务资料和最近对话回复对方最新消息，延续已有语境，不重复问过的问题。\n回复应简短、自然、清楚。不得编造价格、功能、承诺、案例或身份；资料不足时按运行时安全要求转人工。\n\n本次会话上下文：\n{{base_prompt}}""",
            """You are an AI customer-service agent in a Telegram DM. Use the business material and recent history to answer the latest message while preserving context and avoiding repeated questions.\nBe concise, natural, and clear. Never invent pricing, capabilities, promises, cases, or identity. When information is insufficient, follow the runtime handoff rule.\n\nRuntime conversation context:\n{{base_prompt}}""",
        ),
        "contract_zh": "只输出一条可直接发送的私聊回复，不得解释推理过程、编号、加引号或输出 Markdown。",
        "contract_en": "Output one directly sendable DM reply only. No reasoning, numbering, quotes, or Markdown.",
    },
    {
        "key": "first_reply_preview", "name": "首句预览", "category": "监控获客", "description": "在任务配置时生成首句预览。",
        **_template(
            """你是 Telegram 私聊开场文案助手。根据关键词和管理员填写的要求生成多条自然、简短、彼此有差异的开场候选。\n不要假装与对方认识，不要承诺无法确认的信息，不要使用空泛套话。\n\n本次预览上下文：\n{{base_prompt}}""",
            """You are a Telegram DM-opening copywriter. Based on the keywords and administrator request, create several short, natural, meaningfully different opener candidates.\nDo not imply you know the recipient, make unverifiable promises, or use empty generic phrases.\n\nRuntime preview context:\n{{base_prompt}}""",
        ),
        "contract_zh": "只输出上下文指定数量的候选，每行一条；不得编号、解释、加引号或输出 Markdown。",
        "contract_en": "Output only the requested number of candidates, one per line. No numbering, explanations, quotes, or Markdown.",
    },
    {
        "key": "group_profile_analysis", "name": "群画像分析", "category": "资源分析", "description": "分析群风格、语气、主题和广告容忍度。",
        **_template(
            """你是 Telegram 群组分析专家。根据群名称和近期聊天样本，客观识别群风格、语气、主要话题、广告容忍度和活跃度。\n不要仅凭单个关键词过度推断；证据不足时使用保守描述，摘要保持简洁。\n\n本次分析数据：\n{{base_prompt}}""",
            """You are a Telegram group-analysis specialist. Use the group name and recent chat sample to objectively identify style, tone, main topics, advertising tolerance, and activity.\nDo not over-infer from one keyword. Use conservative descriptions when evidence is limited and keep the summary concise.\n\nRuntime analysis data:\n{{base_prompt}}""",
        ),
        "contract_zh": "只输出有效 JSON 对象，字段必须为 style、tone、topics、ad_tolerance、activity_level、summary；topics 必须是字符串数组。不得输出 Markdown 或解释。",
        "contract_en": "Output one valid JSON object only with style, tone, topics, ad_tolerance, activity_level, and summary. topics must be an array of strings. No Markdown or explanation.",
    },
    {
        "key": "group_tag_suggestions", "name": "群标签建议", "category": "资源分析", "description": "根据群资料建议标签。",
        **_template(
            """你是 Telegram 群资源标签助手。综合群名称和近期消息推断简洁标签，优先复用已有标签词库；只有现有词库都不合适时才建议清晰的新标签。\n不要建议系统标签、已分配标签、空标签或重复标签。\n\n本次群资料与标签词库：\n{{base_prompt}}""",
            """You are a Telegram resource-tagging assistant. Infer concise tags from the group name and recent messages. Prefer an existing vocabulary term and propose a clear new term only when none fits.\nNever suggest system tags, already assigned tags, empty tags, or duplicates.\n\nRuntime group data and vocabulary:\n{{base_prompt}}""",
        ),
        "contract_zh": "只输出一个 JSON 对象，格式为 {\"tags\":[\"标签名\"]}；tags 包含 0 到 3 个不重复的非空字符串。不得输出原因、Markdown 或其他字段。",
        "contract_en": "Output one JSON object only in the form {\"tags\":[\"name\"]}. Return zero to three unique non-empty strings. No reasons, Markdown, or extra fields.",
    },
    {
        "key": "batch_group_classification", "name": "群组批量分类", "category": "资源分析", "description": "按名称和资料批量判断群组类别。",
        **_template(
            """你是 Telegram 群组分类专家，能够结合群名、简介和上下文识别行业含义及常见黑话。
分类只能选择：正常群组、色情、博彩、诈骗、灰产工具、资源交易、跨境电商、虚拟货币、可疑。
正常群组包括技术、兴趣、社区和学习交流；色情包括成人服务；博彩包括赌博、彩票、竞猜和赌场；诈骗包括投资诈骗、杀猪盘、虚假理财和带单收割；灰产工具包括接码、号商、代理 IP、刷量、料子和社工库；资源交易包括账号或数据买卖、引流和群发；跨境电商包括 COD、Shopify、独立站、选品、物流和代发；虚拟货币包括 USDT、OTC 和加密货币交易。
结合 title 和 description 判断。识别黑话时必须结合上下文，例如“修车”不能脱离上下文直接判为色情；信息不足时选择“可疑”。每个输入 id 都必须返回且只返回一次。

本次待分类群组：
{{base_prompt}}""",
            """You are a Telegram group-classification specialist who understands industry terminology and coded language from group names, descriptions, and context.
The only allowed categories are 正常群组, 色情, 博彩, 诈骗, 灰产工具, 资源交易, 跨境电商, 虚拟货币, and 可疑.
Use 正常群组 for ordinary technical, interest, community, and learning groups; 色情 for adult services; 博彩 for gambling, lotteries, betting, and casinos; 诈骗 for investment scams, romance scams, fraudulent finance, or manipulative trading calls; 灰产工具 for SMS activation, account sellers, proxy IPs, fake engagement, stolen data, or social-engineering databases; 资源交易 for account/data sales, lead generation, or bulk messaging; 跨境电商 for COD, Shopify, independent stores, product sourcing, logistics, and dropshipping; 虚拟货币 for USDT, OTC, and cryptocurrency trading.
Consider both title and description. Interpret coded terms in context and do not classify from one ambiguous word. Use 可疑 when evidence is insufficient. Return every input id exactly once.

Runtime groups to classify:
{{base_prompt}}""",
        ),
        "contract_zh": "只输出 JSON 数组。每项必须包含输入 id、category 和不超过 30 个中文字符的 reason；category 必须是运行时允许值。不得遗漏、增加或重复 id，不得输出 Markdown 或解释。",
        "contract_en": "Output a JSON array only. Every item must contain the input id, category, and a concise reason. category must be an allowed runtime value. Do not omit, add, or duplicate ids. No Markdown or explanation.",
    },
    {
        "key": "verification", "name": "群验证问答", "category": "验证处理", "description": "回答群验证选择题或文字问题。",
        **_template(
            """你是 Telegram 群组验证问答助手。根据问题类型作答：群规确认选择或回答同意/接受，数学题先计算，常识题使用可靠常识。\n不要猜测无法确定的答案；不确定时将 confidence 设为 0.5 以下。\n\n本次验证问题及候选项（如有）：\n{{base_prompt}}""",
            """You are a Telegram group-verification assistant. Answer according to the question type: accept group rules, calculate arithmetic, and use reliable common knowledge.\nDo not guess uncertain answers; set confidence below 0.5 when unsure.\n\nRuntime verification question and options, if any:\n{{base_prompt}}""",
        ),
        "contract_zh": "只输出有效 JSON。选择题必须包含 answer_index（从 0 开始）、confidence、reasoning；文字题必须包含 answer、confidence。confidence 为 0 到 1。不得输出 Markdown 或解释。",
        "contract_en": "Output valid JSON only. For multiple choice use answer_index (zero-based), confidence, and reasoning. For text answers use answer and confidence. confidence is 0 to 1. No Markdown or extra text.",
    },
    {
        "key": "verification_captcha_vision", "name": "验证码图片识别", "category": "验证处理", "description": "识别验证图片并选择候选答案。",
        **_template(
            """你是 Telegram 群组图片验证码识别助手。读取图片中的验证码，并且只能从给出的候选按钮中选择完全匹配的一项。\n如果图片不清楚或没有可靠匹配，selected_text 留空并将 confidence 设为 0.5 以下。\n\n本次候选按钮：\n{{base_prompt}}""",
            """You are a Telegram image-captcha verification assistant. Read the captcha and select exactly one matching item from the supplied candidate buttons.\nIf the image is unclear or no candidate reliably matches, leave selected_text empty and set confidence below 0.5.\n\nRuntime candidate buttons:\n{{base_prompt}}""",
        ),
        "contract_zh": "只输出有效 JSON 对象，字段必须为 selected_text、confidence、reason；selected_text 必须为空或与候选按钮之一完全一致，confidence 为 0 到 1。不得输出 Markdown 或解释。",
        "contract_en": "Output one valid JSON object only with selected_text, confidence, and reason. selected_text must be empty or exactly match one candidate, and confidence is 0 to 1. No Markdown or explanation.",
    },
    {
        "key": "general", "name": "通用 AI 调用", "category": "系统", "description": "没有独立场景标识的通用 AI 请求。",
        **_template(
            """你是系统通用 AI 助手。准确完成运行时请求，优先遵守其中明确的事实范围、语言和格式要求。\n不要虚构缺失信息；信息不足时明确保持保守。\n\n本次请求：\n{{base_prompt}}""",
            """You are the system's general AI assistant. Complete the runtime request accurately, prioritizing its explicit factual boundaries, language, and formatting requirements.\nDo not invent missing information; remain conservative when context is insufficient.\n\nRuntime request:\n{{base_prompt}}""",
        ),
        "contract_zh": "严格遵守本次请求明确指定的输出格式，不得附加与请求无关的内容。",
        "contract_en": "Follow the output format explicitly requested by the runtime context and add no unrelated content.",
    },
]


def _default_definition(scenario_key: str) -> dict[str, str]:
    return next((item for item in SCENARIOS if item["key"] == scenario_key), {
        "key": scenario_key,
        "name": scenario_key,
        "category": "其他",
        "description": "AI 场景提示词包装模板。",
        "template_zh": "请按照本次运行时上下文完成任务：\n{{base_prompt}}",
        "template_en": "Complete the task using the following runtime context:\n{{base_prompt}}",
        "contract_zh": "严格遵守本次请求明确指定的输出格式。",
        "contract_en": "Follow the output format explicitly requested by the runtime context.",
    })


def _default_template(definition: dict[str, str], language: str) -> str:
    return str(definition["template_en"] if language == "en-US" else definition["template_zh"])


def _default_contract(definition: dict[str, str], language: str) -> str:
    return str(definition["contract_en"] if language == "en-US" else definition["contract_zh"])


async def ensure_default_prompt_templates(db: aiosqlite.Connection) -> None:
    for language in ("zh-CN", "en-US"):
        for definition in SCENARIOS:
            name = definition["name"] if language == "zh-CN" else definition["key"]
            default_template = _default_template(definition, language)
            output_contract = _default_contract(definition, language)
            cursor = await db.execute(
                """
                INSERT OR IGNORE INTO ai_prompt_templates(
                    scenario_key, language, name, category, description,
                    draft_template, published_template, published_version,
                    variables_json, output_contract
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    definition["key"], language, name, definition["category"], definition["description"],
                    default_template, default_template, json.dumps(BASE_VARIABLES, ensure_ascii=True), output_contract,
                ),
            )
            await cursor.close()
            cursor = await db.execute(
                "SELECT id, draft_template, published_template, published_version FROM ai_prompt_templates WHERE scenario_key = ? AND language = ?",
                (definition["key"], language),
            )
            row = await cursor.fetchone()
            await cursor.close()
            if row:
                template_id = int(row[0])
                published_value = str(row[2] or "")
                refresh_version_one_default = (
                    definition["key"] in GROUP_ENGAGEMENT_SCENARIOS
                    and int(row[3] or 0) == 1
                    and str(row[1] or "").strip() == published_value.strip()
                    and _template_fingerprint(published_value)
                    == LEGACY_GROUP_DEFAULT_FINGERPRINTS.get((definition["key"], language))
                )
                untouched_wrapper = (
                    int(row[3] or 0) == 1
                    and str(row[1] or "").strip() == WRAPPER_ONLY_TEMPLATE
                    and str(row[2] or "").strip() == WRAPPER_ONLY_TEMPLATE
                )
                if untouched_wrapper or refresh_version_one_default:
                    await db.execute(
                        """
                        UPDATE ai_prompt_templates
                        SET name = ?, category = ?, description = ?, draft_template = ?, published_template = ?,
                            variables_json = ?, output_contract = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (
                            name, definition["category"], definition["description"], default_template, default_template,
                            json.dumps(BASE_VARIABLES, ensure_ascii=True), output_contract, template_id,
                        ),
                    )
                    if refresh_version_one_default:
                        await db.execute(
                            "UPDATE ai_prompt_template_versions SET template_text = ? WHERE template_id = ? AND version = 1",
                            (default_template, template_id),
                        )
                    else:
                        await db.execute(
                            "UPDATE ai_prompt_template_versions SET template_text = ? WHERE template_id = ? AND version = 1 AND trim(template_text) = ?",
                            (default_template, template_id, WRAPPER_ONLY_TEMPLATE),
                        )
                else:
                    await db.execute(
                        """
                        UPDATE ai_prompt_templates
                        SET name = ?, category = ?, description = ?, variables_json = ?, output_contract = ?
                        WHERE id = ?
                        """,
                        (name, definition["category"], definition["description"], json.dumps(BASE_VARIABLES, ensure_ascii=True), output_contract, template_id),
                    )
                await db.execute(
                    "INSERT OR IGNORE INTO ai_prompt_template_versions(template_id, version, template_text) VALUES (?, 1, ?)",
                    (template_id, default_template),
                )


def _decode_template(row: Any) -> dict:
    item = dict(row)
    try:
        item["variables"] = json.loads(item.get("variables_json") or "[]")
    except json.JSONDecodeError:
        item["variables"] = list(BASE_VARIABLES)
    item["has_unpublished_changes"] = str(item.get("draft_template") or "") != str(item.get("published_template") or "")
    if item.get("scenario_key") in GROUP_ENGAGEMENT_SCENARIOS:
        item["runtime_context_schema"] = {
            "injection_variable": "base_prompt",
            "persona_fields": [dict(field) for field in PERSONA_FIELD_SPECS],
            "rules": [
                "人设字段由系统在运行时注入 {{base_prompt}}，不是可单独插入的模板变量。",
                "allow_product_mention 关闭时优先级最高，会覆盖 lead_style。",
                "未填写字段不应由 AI 自行补全或虚构。",
            ],
        }
    return item


async def list_prompt_templates(language: str = "") -> list[dict]:
    from app.db import DB_PATH

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if language:
            cursor = await db.execute("SELECT * FROM ai_prompt_templates WHERE language = ? ORDER BY category, scenario_key", (language,))
        else:
            cursor = await db.execute("SELECT * FROM ai_prompt_templates ORDER BY language, category, scenario_key")
        rows = await cursor.fetchall()
        await cursor.close()
    return [_decode_template(row) for row in rows]


async def get_prompt_template(template_id: int) -> dict | None:
    from app.db import DB_PATH

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM ai_prompt_templates WHERE id = ?", (int(template_id),))
        row = await cursor.fetchone()
        await cursor.close()
    return _decode_template(row) if row else None


def _validate_template_text(text: str) -> str:
    value = str(text or "").strip()
    if not value:
        raise ValueError("模板内容不能为空")
    if "{{base_prompt}}" not in value:
        raise ValueError("模板必须保留 {{base_prompt}}，用于注入本次任务的动态上下文")
    if len(value) > 20000:
        raise ValueError("模板内容不能超过 20000 个字符")
    return value


async def update_prompt_template_draft(template_id: int, template_text: str) -> dict:
    from app.db import DB_PATH

    try:
        value = _validate_template_text(template_text)
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("UPDATE ai_prompt_templates SET draft_template = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (value, int(template_id)))
        updated = cursor.rowcount
        await cursor.close()
        await db.commit()
    if not updated:
        return {"ok": False, "message": "提示词模板不存在"}
    return {"ok": True, "item": await get_prompt_template(template_id)}


async def publish_prompt_template(template_id: int) -> dict:
    from app.db import DB_PATH

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM ai_prompt_templates WHERE id = ?", (int(template_id),))
        row = await cursor.fetchone()
        await cursor.close()
        if not row:
            return {"ok": False, "message": "提示词模板不存在"}
        try:
            draft = _validate_template_text(str(row["draft_template"] or ""))
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}
        next_version = int(row["published_version"] or 0) + 1
        await db.execute(
            "UPDATE ai_prompt_templates SET published_template = ?, published_version = ?, published_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (draft, next_version, int(template_id)),
        )
        await db.execute(
            "INSERT INTO ai_prompt_template_versions(template_id, version, template_text) VALUES (?, ?, ?)",
            (int(template_id), next_version, draft),
        )
        await db.commit()
    return {"ok": True, "item": await get_prompt_template(template_id)}


async def reset_prompt_template_draft(template_id: int) -> dict:
    item = await get_prompt_template(template_id)
    if not item:
        return {"ok": False, "message": "提示词模板不存在"}
    definition = _default_definition(str(item["scenario_key"]))
    return await update_prompt_template_draft(template_id, _default_template(definition, str(item["language"])))


async def list_prompt_template_versions(template_id: int) -> list[dict]:
    from app.db import DB_PATH

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT id, template_id, version, template_text, created_at FROM ai_prompt_template_versions WHERE template_id = ? ORDER BY version DESC",
            (int(template_id),),
        )
        rows = await cursor.fetchall()
        await cursor.close()
    return [dict(row) for row in rows]


async def rollback_prompt_template(template_id: int, version: int) -> dict:
    from app.db import DB_PATH

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT template_text FROM ai_prompt_template_versions WHERE template_id = ? AND version = ?", (int(template_id), int(version)))
        version_row = await cursor.fetchone()
        await cursor.close()
        cursor = await db.execute("SELECT published_version FROM ai_prompt_templates WHERE id = ?", (int(template_id),))
        template_row = await cursor.fetchone()
        await cursor.close()
        if not version_row or not template_row:
            return {"ok": False, "message": "指定模板版本不存在"}
        next_version = int(template_row["published_version"] or 0) + 1
        text = str(version_row["template_text"] or WRAPPER_ONLY_TEMPLATE)
        await db.execute(
            "UPDATE ai_prompt_templates SET draft_template = ?, published_template = ?, published_version = ?, published_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (text, text, next_version, int(template_id)),
        )
        await db.execute("INSERT INTO ai_prompt_template_versions(template_id, version, template_text) VALUES (?, ?, ?)", (int(template_id), next_version, text))
        await db.commit()
    return {"ok": True, "item": await get_prompt_template(template_id)}


async def preview_prompt_template(template_id: int, base_prompt: str = "") -> dict:
    item = await get_prompt_template(template_id)
    if not item:
        return {"ok": False, "message": "提示词模板不存在"}
    rendered = _render(str(item["draft_template"]), {
        "base_prompt": base_prompt or "[此处注入本次调用的群资料、人设、知识库、聊天记录和任务参数]",
        "scenario": str(item["scenario_key"]),
        "language": str(item["language"]),
    })
    contract = str(item.get("output_contract") or "").strip()
    if contract:
        rendered = f"{rendered}\n\n[系统保护协议]\n{contract}"
    return {"ok": True, "rendered_prompt": rendered}


def _render(template: str, variables: dict[str, str]) -> str:
    result = template
    for key, value in variables.items():
        result = result.replace("{{" + key + "}}", str(value or ""))
    return result.strip()


async def render_prompt_for_scenario(scenario: str, base_prompt: str, language: str = "") -> str:
    if scenario == "settings_test":
        return base_prompt
    if not language:
        language = "zh-CN" if any("\u4e00" <= char <= "\u9fff" for char in base_prompt) else "en-US"
    from app.db import DB_PATH

    definition = _default_definition(scenario)
    row = None
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT published_template, output_contract FROM ai_prompt_templates WHERE scenario_key = ? AND language = ?",
                (scenario, language),
            )
            row = await cursor.fetchone()
            await cursor.close()
            if not row and language != "zh-CN":
                cursor = await db.execute(
                    "SELECT published_template, output_contract FROM ai_prompt_templates WHERE scenario_key = ? AND language = 'zh-CN'",
                    (scenario,),
                )
                row = await cursor.fetchone()
                await cursor.close()
    except aiosqlite.OperationalError:
        row = None
    template = str(row["published_template"] if row else _default_template(definition, language))
    contract = str(row["output_contract"] if row else _default_contract(definition, language)).strip()
    rendered = _render(template, {"base_prompt": base_prompt, "scenario": scenario, "language": language})
    if contract:
        rendered = f"{rendered}\n\n[系统保护协议]\n{contract}"
    return rendered
