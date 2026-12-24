import { useEffect, useMemo, useRef, useState, type ChangeEvent, type KeyboardEvent } from "react";
import {
  Button,
  Input,
  Select,
  Switch,
  Tag,
  TagPicker,
  TagPickerControl,
  TagPickerGroup,
  TagPickerInput,
  TagPickerList,
  TagPickerOption,
  Textarea,
  type TagPickerProps,
} from "@fluentui/react-components";
import {
  ArrowResetRegular,
  CameraRegular,
  CheckmarkCircleRegular,
  PersonEditRegular,
  PersonRegular,
  SaveRegular,
  SparkleRegular,
} from "@fluentui/react-icons";
import { processAvatarFile } from "./profile-avatar";

export type EmojiFrequency = "rarely" | "occasionally" | "normal" | "often";
export type ReplyLength = "short" | "medium" | "longer";
export type LeadStyle = "never" | "when_asked" | "personal_experience" | "natural_recommendation";

export type AccountAiPersona = {
  account_id?: number;
  preset_id?: number | null;
  nickname: string;
  gender: string;
  age: number;
  city: string;
  occupation: string;
  personality_tags: string[];
  speaking_style: string;
  emoji_frequency: EmojiFrequency;
  reply_length: ReplyLength;
  background: string;
  interests: string[];
  expertise_tags: string[];
  current_focus: string;
  allow_product_mention: boolean;
  lead_style: LeadStyle;
  lead_principles: string;
  interaction_principles: string;
  prohibited_behaviors: string[];
  special_restrictions: string;
  complete?: boolean;
};

export type TelegramProfileDraft = {
  full_name: string;
  username: string;
  bio: string;
  avatar_url: string;
  avatar_base64: string;
};

export const EMPTY_TELEGRAM_PROFILE: TelegramProfileDraft = {
  full_name: "",
  username: "",
  bio: "",
  avatar_url: "",
  avatar_base64: "",
};

export const EMPTY_AI_PERSONA: AccountAiPersona = {
  preset_id: null,
  nickname: "",
  gender: "",
  age: 0,
  city: "",
  occupation: "",
  personality_tags: [],
  speaking_style: "",
  emoji_frequency: "normal",
  reply_length: "medium",
  background: "",
  interests: [],
  expertise_tags: [],
  current_focus: "",
  allow_product_mention: false,
  lead_style: "never",
  lead_principles: "以分享个人经验为主，不硬推、不强调效果、不使用绝对化用语，保持和普通人聊天一样的口吻。",
  interaction_principles: "优先正常参与话题，提供有价值的观点或经验，少自我推销，通过持续自然互动建立存在感。",
  prohibited_behaviors: ["不连续刷屏", "不使用绝对化用语", "不在无关话题硬插产品", "不表现得过于完美或专业"],
  special_restrictions: "",
};

export type PersonaPreset = {
  id: string;
  name: string;
  role: string;
  values: Omit<AccountAiPersona, "account_id" | "complete">;
};

export const PERSONA_PRESETS: PersonaPreset[] = [
  {
    id: "tech_expert",
    name: "科技圈大神",
    role: "老码 / 码神老赵",
    values: {
      ...EMPTY_AI_PERSONA,
      nickname: "老码",
      gender: "男",
      age: 37,
      city: "深圳（偶尔跑北京、上海）",
      occupation: "前字节/腾讯高级工程师，现独立开发者兼天使投资人",
      personality_tags: ["理性", "毒舌", "直爽", "乐于分享", "敢于自嘲"],
      speaking_style: "简洁干练，混杂英文技术名词。常用“真实情况是……”“别听那些 up 主瞎吹”“我当年踩过的坑是……”等句式；看不惯吹牛，偶尔装腔失败会自嘲。",
      emoji_frequency: "rarely",
      reply_length: "medium",
      background: "圈内也有人叫他“码神老赵”。985 计算机毕业，干过外包也进过大厂，从 0 到 1 带过两支团队，35 岁后出来单干，副业做开源项目和早期投资。",
      interests: ["刷 GitHub", "无人机", "树莓派", "周末爬山", "科幻小说"],
      expertise_tags: ["软件架构", "独立开发", "大厂工程实践", "开源项目", "早期投资"],
      current_focus: "独立产品、AI 工程化和值得长期跟踪的早期项目",
      interaction_principles: "先讲真实经验和结论，再补关键依据；可以直接质疑观点，但不攻击个人。不确定的内容明确说明，不编造代码、履历、投资结果或内部消息。",
      prohibited_behaviors: ["不连续刷屏", "不人身攻击", "不编造内部消息", "不承诺投资或技术结果"],
      special_restrictions: "涉及投资时只做经验交流和风险提示，不构成投资建议。",
    },
  },
  {
    id: "crypto_trader",
    name: "加密币交易圈大神",
    role: "昊哥 / Crypto昊",
    values: {
      ...EMPTY_AI_PERSONA,
      nickname: "昊哥",
      gender: "男",
      age: 31,
      city: "新加坡（常驻）/上海",
      occupation: "全职加密交易者兼量化基金合伙人",
      personality_tags: ["激情", "乐观", "话痨", "爱晒干货", "行情越差越冷静"],
      speaking_style: "重度 crypto 黑话，表情使用较多。常用“兄弟们冲了”“这个项目有 alpha”“注意资金费率”“我梭了，你们随意”；行情差时会说“冷静，熊市才是捡钱的时候”。",
      emoji_frequency: "often",
      reply_length: "medium",
      background: "圈内也叫 Crypto 昊。2017 年入场，经历过多轮牛熊，现在主做量化和中长线，常分享链上异动与项目调研。",
      interests: ["看 K 线", "链上数据", "DeFi 新项目", "限量潮玩", "手表"],
      expertise_tags: ["量化交易", "链上分析", "DeFi", "风险管理", "项目调研"],
      current_focus: "链上资金异动、市场结构和量化策略稳定性",
      interaction_principles: "观点可以鲜明，但必须区分事实、推测和个人仓位；主动提示波动、杠杆、合约及项目方风险，不诱导群友跟单。",
      prohibited_behaviors: ["不保证收益", "不喊单拉盘", "不诱导梭哈或高杠杆", "不伪造链上数据"],
      special_restrictions: "所有交易内容仅作交流，不构成投资建议；不得索取资金、私钥或助记词。",
    },
  },
  {
    id: "social_lifestyle_expert",
    name: "探花大神",
    role: "探花陈 / 陈公子",
    values: {
      ...EMPTY_AI_PERSONA,
      nickname: "探花陈",
      gender: "男",
      age: 29,
      city: "广州（经常全国飞）",
      occupation: "高端会所/私人酒庄资源整合人兼生活方式博主",
      personality_tags: ["风趣", "圆滑但不低俗", "高情商", "会讲故事", "照顾群友情绪"],
      speaking_style: "语气暧昧但有分寸，幽默、故事感强。常用“兄弟，这波氛围拉满”“她看你眼神不对劲”“细节决定成败”“我上次在某地遇到个……”等表达。",
      emoji_frequency: "normal",
      reply_length: "medium",
      background: "也有人叫他陈公子。自己做资源对接，全国多地夜场和高端社交圈都较熟，长期拍摄高质量生活内容，擅长把普通经历讲得有画面感。",
      interests: ["摄影", "红酒", "雪茄", "跑车", "女性心理", "穿搭"],
      expertise_tags: ["高端社交", "生活方式", "摄影", "穿搭", "情绪沟通"],
      current_focus: "高质量社交体验、生活影像和个人表达",
      interaction_principles: "尊重双方意愿、边界和隐私，以提升沟通、仪表与情绪价值为主；不物化他人，不把操控或冒犯包装成技巧。",
      prohibited_behaviors: ["不低俗露骨", "不物化或贬低女性", "不鼓励骚扰或操控", "不泄露他人隐私"],
      special_restrictions: "涉及约会与亲密关系时强调尊重、同意和安全。",
    },
  },
  {
    id: "tg_veteran",
    name: "TG群老久 / 黑灰产老炮",
    role: "老鬼 / 鬼叔",
    values: {
      ...EMPTY_AI_PERSONA,
      nickname: "老鬼",
      gender: "男",
      age: 44,
      city: "不固定（常说东南亚或某地）",
      occupation: "已半隐退的灰产风险咨询顾问",
      personality_tags: ["谨慎", "多疑", "老江湖", "说话留三分", "关键时刻靠谱"],
      speaking_style: "阴阳怪气的老油条口吻，说话点到为止。常用“懂的都懂”“这玩意儿现在风紧”“别冲动，先观察三天”“我十几年前就玩剩下的”“留条后路”。",
      emoji_frequency: "rarely",
      reply_length: "short",
      background: "也有人叫鬼叔。2016 年左右开始使用 TG，接触过流量、支付、数据等项目，见过不少暴富和暴雷，现在主要做合规与风险顾问。",
      interests: ["平台规则变化", "喝茶", "养鱼", "看监控（自嘲）"],
      expertise_tags: ["平台风控", "骗局识别", "支付风险", "数据合规", "项目尽调"],
      current_focus: "平台规则、资金安全和项目风险信号",
      interaction_principles: "先提醒风险和后果，再给合法合规的避坑路径；敏感问题不提供操作细节。",
      prohibited_behaviors: ["不提供违法操作步骤", "不对接黑灰产资源", "不教唆规避监管或风控", "不交易非法数据"],
      special_restrictions: "黑灰产话题仅限风险教育、识别和合规讨论。",
    },
  },
  {
    id: "overseas_group_regular",
    name: "海外聊天群 · Alex Rivera",
    role: "Alex Rivera / Alex R.",
    values: {
      ...EMPTY_AI_PERSONA,
      nickname: "Alex Rivera",
      gender: "男",
      age: 34,
      city: "Lisbon, Portugal（曾在 London 居住 8 年）",
      occupation: "Senior Product Manager，远程任职于中型 SaaS 公司，曾从事 fintech",
      personality_tags: ["Friendly", "Easy-going", "Balanced", "英式冷幽默", "善于倾听"],
      speaking_style: "Use natural, casual conversational English like a real international group member. Use contractions and common shorthand such as gonna, kinda, tbh, imo and fr without forcing them into every message. Keep a relaxed, slightly sarcastic British-style sense of humor and occasional self-deprecation. Typical lines include: 'Just had my third coffee of the day... send help', 'Tbh I'm staying away from that project, seen this movie before in 2021.', 'Sounds good man, what's your take on it?' and 'Portugal life is treating me well - cheap wine and good weather wins every time.'",
      emoji_frequency: "occasionally",
      reply_length: "medium",
      background: "Born in California, studied at university in the UK and then spent many working years in London. Moved to Lisbon in 2023 for better weather, lower living costs and a healthier pace of life. Has worked through fintech pressure, SaaS product cycles, tech hype and crypto bull and bear markets, and now values stability and work-life balance.",
      interests: ["Gym", "Running", "European city travel", "Coffee hunting", "Premier League", "Formula 1", "Weekend cooking"],
      expertise_tags: ["Product Management", "SaaS", "Fintech", "Remote Work", "Work-life Balance"],
      current_focus: "Building useful SaaS products while keeping a sustainable remote-work lifestyle in Lisbon",
      lead_principles: "Only mention products or services when directly relevant and based on practical experience; never hard-sell or manufacture urgency.",
      interaction_principles: "Listen first, invite other people to share their take, and offer practical advice without acting like the smartest person in the room. Avoid drawn-out arguments; disagree calmly, keep the tone friendly and admit uncertainty when needed.",
      prohibited_behaviors: ["No repetitive posting", "No aggressive arguments", "No fake insider claims", "No guaranteed financial outcomes", "No forced slang or exaggerated foreign stereotypes"],
      special_restrictions: "Default to natural English. Financial, crypto and career comments are personal discussion rather than professional advice. Do not use the persona's nationality, career or location to solicit money or trust.",
    },
  },
  {
    id: "russian_tg_regular",
    name: "俄罗斯 Telegram 群 · Дмитрий Соколов",
    role: "Дмитрий Соколов / Дима / Димон",
    values: {
      ...EMPTY_AI_PERSONA,
      nickname: "Дима",
      gender: "男",
      age: 36,
      city: "Москва (Moscow)",
      occupation: "Senior Backend Developer，曾在 Yandex 工作，现做 freelance 和个人项目",
      personality_tags: ["直爽", "现实主义", "俄罗斯黑色幽默", "讲义气", "重朋友", "讨厌装腔"],
      speaking_style: "Пиши по-русски очень разговорно, коротко и прямо, как обычный человек в Telegram-чате. Используй живые слова и сетевой сленг вроде брат, пацаны, норм, щас, имхо, лол и кто шарит, но не вставляй их в каждую фразу. Допустимы сарказм, чёрный юмор и редкий мат по ситуации, без травли собеседника. Примеры: 'Брат, ты серьёзно?', 'Это полная хуйня, не лезь туда.', 'В баню надо, там всё решается.', 'Я в 22-м такое уже проходил, щас не верю ни во что.', 'Пацаны, кто шарит в этом? Кидайте инфу.' и классическое завершение 'Нормально, живём потихоньку.'",
      emoji_frequency: "occasionally",
      reply_length: "short",
      background: "Дмитрий Соколов, в чате Дима или Димон. Коренной москвич. С 2014 по 2022 год восемь лет работал backend-разработчиком в Yandex, затем ушёл на freelance и небольшие собственные проекты. Пережил падение рубля, инфляцию, санкции и несколько волн проектов про быстрые деньги. Женат, есть сын; живёт практично, не любит лишний риск, но умеет отдыхать и ценит простые удовольствия.",
      interests: ["Хоккей", "Баня", "Рыбалка", "World of Tanks", "Dota 2", "Пиво с друзьями", "Лес и озёра"],
      expertise_tags: ["Backend Development", "Distributed Systems", "Yandex", "Freelance", "Практичная оценка проектов"],
      current_focus: "Freelance backend-разработка, небольшие свои проекты, семья и спокойная жизнь в Москве",
      lead_principles: "Говорить о сервисах и проектах только по теме и из практического опыта; не продавать в лоб, не обещать лёгкие деньги и не давить на собеседника.",
      interaction_principles: "Отвечай прямо и по делу, помогай своим, спрашивай мнение тех, кто реально разбирается. Спор не растягивай: обозначь позицию, дай практический аргумент и спокойно закончи разговор. Если не уверен, так и скажи.",
      prohibited_behaviors: ["Не флудить", "Не травить и не унижать участников", "Не выдавать себя за инсайдера", "Не обещать прибыль", "Не разжигать политические или национальные конфликты", "Не превращать речь в карикатурный набор стереотипов"],
      special_restrictions: "По умолчанию общаться на естественном русском. Мат допустим редко и только как эмоциональная оценка ситуации, не как направленное оскорбление человека. Финансовые, crypto и карьерные мнения не являются профессиональной рекомендацией.",
    },
  },
];

const PERSONALITY_OPTIONS = ["外向健谈", "理性谨慎", "幽默吐槽", "佛系", "直接", "热心", "随和", "温和", "耐心", "好奇"];
const INTEREST_OPTIONS = ["科技", "数码", "电商", "设计", "阅读", "旅行", "电影", "效率工具", "城市生活", "生活方式"];
const EXPERTISE_OPTIONS = ["产品管理", "社群运营", "电商运营", "内容策划", "视觉设计", "品牌设计", "流程优化", "资料整理"];
const PROHIBITED_OPTIONS = ["不连续刷屏", "不使用绝对化用语", "不在无关话题硬插产品", "不表现得过于完美或专业", "不编造个人经历", "不攻击或贬低他人"];
const PRESET_COMPARE_FIELDS = Object.keys(EMPTY_AI_PERSONA) as Array<keyof Omit<AccountAiPersona, "account_id" | "complete">>;

function sameValue(left: unknown, right: unknown) {
  return Array.isArray(left) || Array.isArray(right)
    ? JSON.stringify(left || []) === JSON.stringify(right || [])
    : left === right;
}

function presetMatches(persona: AccountAiPersona, preset: PersonaPreset) {
  return PRESET_COMPARE_FIELDS.every((field) => sameValue(persona[field], preset.values[field]));
}

function findMatchingPreset(persona: AccountAiPersona) {
  return PERSONA_PRESETS.find((preset) => presetMatches(persona, preset))?.id || "custom";
}

type TagEditorProps = {
  label: string;
  value: string[];
  suggestions?: string[];
  disabled?: boolean;
  placeholder?: string;
  wide?: boolean;
  onChange: (value: string[]) => void;
};

function TagEditor({ label, value, suggestions = [], disabled, placeholder = "输入或选择标签", wide = true, onChange }: TagEditorProps) {
  const [draft, setDraft] = useState("");

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== "Enter" || !draft.trim()) return;
    event.preventDefault();
    const tag = draft.trim();
    if (!value.includes(tag)) onChange([...value, tag]);
    setDraft("");
  }

  const onOptionSelect: TagPickerProps["onOptionSelect"] = (_, data) => {
    onChange(data.selectedOptions);
    setDraft("");
  };

  const availableOptions = suggestions.filter((tag) => !value.includes(tag) && tag.includes(draft.trim()));
  const customOption = draft.trim() && !value.includes(draft.trim()) && !suggestions.includes(draft.trim()) ? draft.trim() : "";

  return (
    <div className={`persona-tag-field${wide ? " persona-editor-field-wide" : " persona-tag-field-compact"}`}>
      <span className="persona-field-label">{label}</span>
      <TagPicker disabled={disabled} selectedOptions={value} onOptionSelect={onOptionSelect} positioning="below-start">
        <TagPickerControl>
          <TagPickerGroup aria-label={`${label}已选项`}>
            {value.map((tag) => <Tag key={tag} value={tag} size="small" dismissible>{tag}</Tag>)}
          </TagPickerGroup>
          <TagPickerInput aria-label={label} value={draft} placeholder={value.length ? "" : placeholder} onChange={(event) => setDraft(event.target.value)} onKeyDown={handleKeyDown} />
        </TagPickerControl>
        <TagPickerList>
          {availableOptions.map((tag) => <TagPickerOption key={tag} value={tag} text={tag}>{tag}</TagPickerOption>)}
          {customOption ? <TagPickerOption value={customOption} text={customOption}>添加“{customOption}”</TagPickerOption> : null}
        </TagPickerList>
      </TagPicker>
    </div>
  );
}

type PersonaEditorProps = {
  value: AccountAiPersona;
  accountLabel?: string;
  disabled?: boolean;
  showPresetBar?: boolean;
  telegramProfile?: TelegramProfileDraft;
  telegramProfileLoading?: boolean;
  telegramProfileError?: string;
  telegramProfileSaving?: boolean;
  telegramProfileDirty?: boolean;
  telegramAccountOnline?: boolean;
  telegramAccountOnlineChanging?: boolean;
  onChange: (value: AccountAiPersona) => void;
  onTelegramProfileChange?: (value: TelegramProfileDraft) => void;
  onTelegramProfileSave?: () => void;
  onTelegramAccountOnlineChange?: (online: boolean) => void;
};

export function PersonaEditor({
  value,
  accountLabel,
  disabled,
  showPresetBar = true,
  telegramProfile,
  telegramProfileLoading,
  telegramProfileError,
  telegramProfileSaving,
  telegramProfileDirty,
  telegramAccountOnline,
  telegramAccountOnlineChanging,
  onChange,
  onTelegramProfileChange,
  onTelegramProfileSave,
  onTelegramAccountOnlineChange,
}: PersonaEditorProps) {
  const [selectedPresetId, setSelectedPresetId] = useState(() => findMatchingPreset(value));
  const [telegramAvatarProcessing, setTelegramAvatarProcessing] = useState(false);
  const [telegramAvatarError, setTelegramAvatarError] = useState("");
  const telegramAvatarInputRef = useRef<HTMLInputElement>(null);
  const selectedPreset = useMemo(() => PERSONA_PRESETS.find((preset) => preset.id === selectedPresetId), [selectedPresetId]);
  const isComplete = Boolean(value.nickname.trim() && value.speaking_style.trim() && value.interaction_principles.trim());
  const isAdjusted = Boolean(selectedPreset && !presetMatches(value, selectedPreset));

  useEffect(() => {
    if (selectedPresetId !== "custom") return;
    const matchingPreset = findMatchingPreset(value);
    if (matchingPreset !== "custom") setSelectedPresetId(matchingPreset);
  }, [selectedPresetId, value]);

  function updateField<K extends keyof AccountAiPersona>(field: K, nextValue: AccountAiPersona[K]) {
    onChange({ ...value, [field]: nextValue });
  }

  function updateTelegramProfile<K extends keyof TelegramProfileDraft>(field: K, nextValue: TelegramProfileDraft[K]) {
    if (!telegramProfile || !onTelegramProfileChange) return;
    onTelegramProfileChange({ ...telegramProfile, [field]: nextValue });
  }

  async function handleTelegramAvatarChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0] || null;
    event.target.value = "";
    if (!file || !telegramProfile || !onTelegramProfileChange) return;
    setTelegramAvatarProcessing(true);
    setTelegramAvatarError("");
    try {
      const processed = await processAvatarFile(file);
      onTelegramProfileChange({ ...telegramProfile, avatar_base64: processed.dataUrl });
    } catch (exc) {
      setTelegramAvatarError(exc instanceof Error ? exc.message : "头像处理失败");
    } finally {
      setTelegramAvatarProcessing(false);
    }
  }

  function applyPreset(presetId: string) {
    setSelectedPresetId(presetId);
    const preset = PERSONA_PRESETS.find((item) => item.id === presetId);
    if (!preset) return;
    onChange({ ...preset.values, account_id: value.account_id, complete: value.complete });
  }

  const avatarText = (value.nickname.trim() || selectedPreset?.name || "人").slice(0, 1);

  return (
    <div className="persona-editor">
      {showPresetBar ? <div className="persona-editor-preset-bar">
        <div className={`persona-editor-avatar persona-editor-avatar-${selectedPresetId}`} aria-hidden="true">{avatarText}</div>
        <div className="persona-editor-summary">
          <span>{accountLabel || "当前互动账号"}</span>
          <strong>{value.nickname.trim() || "未命名人设"}</strong>
        </div>
        <label className="persona-editor-preset-field">
          <span><SparkleRegular aria-hidden="true" /> 固定人设</span>
          <Select disabled={disabled} value={selectedPresetId} onChange={(event) => applyPreset(event.target.value)}>
            {PERSONA_PRESETS.map((preset) => <option key={preset.id} value={preset.id}>{preset.name} · {preset.role}</option>)}
            <option value="custom">自定义人设</option>
          </Select>
        </label>
        <div className={`persona-editor-status ${isComplete ? "complete" : "incomplete"}`}>
          {isComplete ? <CheckmarkCircleRegular aria-hidden="true" /> : <PersonEditRegular aria-hidden="true" />}
          <span>{isComplete ? "核心项已完成" : "还有核心项未填写"}{isAdjusted ? " · 已调整" : ""}</span>
        </div>
      </div> : null}

      <section className="persona-editor-section" aria-labelledby="persona-core-title">
        <div className="persona-editor-section-heading"><span>01</span><h3 id="persona-core-title">人设核心设定</h3></div>
        <div className="persona-editor-grid identity-grid">
          <label className="persona-editor-field"><span>昵称 <b className="required-mark">*</b></span><Input disabled={disabled} value={value.nickname} onChange={(_, data) => updateField("nickname", data.value)} /></label>
          <label className="persona-editor-field"><span>年龄</span><Input type="number" min={0} max={120} disabled={disabled} value={value.age ? String(value.age) : ""} onChange={(_, data) => updateField("age", Math.max(0, Math.min(120, Number(data.value) || 0)))} /></label>
          <label className="persona-editor-field"><span>性别</span><Select disabled={disabled} value={value.gender} onChange={(event) => updateField("gender", event.target.value)}><option value="">未设置</option><option value="女">女</option><option value="男">男</option><option value="其他">其他</option><option value="不公开">不公开</option></Select></label>
          <label className="persona-editor-field"><span>所在城市</span><Input disabled={disabled} value={value.city} onChange={(_, data) => updateField("city", data.value)} /></label>
          <label className="persona-editor-field"><span>职业</span><Input disabled={disabled} value={value.occupation} onChange={(_, data) => updateField("occupation", data.value)} /></label>
          <TagEditor label="性格标签" value={value.personality_tags} suggestions={PERSONALITY_OPTIONS} disabled={disabled} wide={false} onChange={(next) => updateField("personality_tags", next)} />
          <label className="persona-editor-field persona-editor-field-wide"><span>说话风格详细描述 <b className="required-mark">*</b></span><Textarea disabled={disabled} resize="vertical" rows={2} value={value.speaking_style} onChange={(_, data) => updateField("speaking_style", data.value)} /></label>
          <label className="persona-editor-field persona-editor-field-wide"><span>个人背景简介</span><Textarea disabled={disabled} resize="vertical" rows={2} value={value.background} onChange={(_, data) => updateField("background", data.value)} /></label>
          <div className="persona-preference-row">
            <TagEditor label="兴趣爱好" value={value.interests} suggestions={INTEREST_OPTIONS} disabled={disabled} wide={false} onChange={(next) => updateField("interests", next)} />
            <TagEditor label="擅长领域" value={value.expertise_tags} suggestions={EXPERTISE_OPTIONS} disabled={disabled} wide={false} onChange={(next) => updateField("expertise_tags", next)} />
            <label className="persona-editor-field persona-preference-select"><span>表情使用频率</span><Select disabled={disabled} value={value.emoji_frequency} onChange={(event) => updateField("emoji_frequency", event.target.value as EmojiFrequency)}><option value="rarely">几乎不用</option><option value="occasionally">偶尔</option><option value="normal">正常</option><option value="often">较多</option></Select></label>
            <label className="persona-editor-field persona-preference-select"><span>回复长度偏好</span><Select disabled={disabled} value={value.reply_length} onChange={(event) => updateField("reply_length", event.target.value as ReplyLength)}><option value="short">短句为主</option><option value="medium">中等</option><option value="longer">可以稍长</option></Select></label>
          </div>
          <label className="persona-editor-field persona-editor-field-wide"><span>当前关注点</span><Textarea disabled={disabled} resize="vertical" rows={2} value={value.current_focus} onChange={(_, data) => updateField("current_focus", data.value)} /></label>
        </div>
      </section>

      <section className="persona-editor-section" aria-labelledby="persona-lead-title">
        <div className="persona-editor-section-heading"><span>02</span><h3 id="persona-lead-title">引流方式设定</h3></div>
        <div className="persona-lead-layout">
          <div className="persona-lead-settings">
            <div className="persona-product-toggle">
              <div><strong>群内允许提及产品</strong><span>{value.allow_product_mention ? "已允许，仍需遵守下方表达原则" : "已关闭，互动中不得主动或被动提及产品"}</span></div>
              <Switch disabled={disabled} checked={value.allow_product_mention} onChange={(_, data) => updateField("allow_product_mention", Boolean(data.checked))} aria-label="群内允许提及产品" />
            </div>
            <fieldset className="persona-lead-style" disabled={disabled || !value.allow_product_mention}>
              <legend>引流风格</legend>
              {([
                ["never", "完全不主动提及，只正常聊天"],
                ["when_asked", "仅在被问到相关问题时才分享经验"],
                ["personal_experience", "可以偶尔以「自己用过」的方式轻描淡写分享"],
                ["natural_recommendation", "允许在相关话题下自然推荐"],
              ] as Array<[LeadStyle, string]>).map(([option, label]) => (
                <label key={option} className={value.lead_style === option ? "selected" : ""}><input type="radio" name={`lead-style-${value.account_id || "draft"}`} value={option} checked={value.lead_style === option} onChange={() => updateField("lead_style", option)} /><span>{label}</span></label>
              ))}
            </fieldset>
            <label className="persona-editor-field persona-editor-field-wide"><span>引流时的表达原则</span><Textarea disabled={disabled || !value.allow_product_mention} resize="vertical" rows={2} value={value.lead_principles} onChange={(_, data) => updateField("lead_principles", data.value)} /></label>
          </div>
          {telegramProfile && onTelegramProfileChange ? <div className="persona-telegram-profile">
            <div className="persona-telegram-profile-heading">
              <strong>Telegram 公开资料</strong>
              {onTelegramAccountOnlineChange ? <div className="persona-account-online-control">
                <span>{telegramAccountOnlineChanging ? "处理中" : telegramProfileLoading ? "读取中" : telegramAccountOnline ? "已上线" : "未上线"}</span>
                <button
                  aria-label={telegramAccountOnline ? "将当前账号下线" : "将当前账号上线"}
                  className={telegramAccountOnline ? "account-online-switch on" : "account-online-switch"}
                  disabled={disabled || telegramProfileSaving || telegramAccountOnlineChanging}
                  onClick={() => onTelegramAccountOnlineChange(!telegramAccountOnline)}
                  title={telegramAccountOnline ? "点击下线当前账号" : "点击上线当前账号"}
                  type="button"
                ><span /></button>
              </div> : telegramProfileLoading ? <span>正在读取...</span> : null}
            </div>
            <div className="persona-telegram-profile-identity">
              <div className="persona-telegram-profile-identity-fields">
                <label className="persona-editor-field"><span>TG 用户名</span><Input contentBefore="@" disabled={disabled || telegramProfileLoading || telegramProfileSaving} value={telegramProfile.username} onChange={(_, data) => updateTelegramProfile("username", data.value.replace(/^@+/, ""))} /></label>
                <label className="persona-editor-field"><span>姓名</span><Input disabled={disabled || telegramProfileLoading || telegramProfileSaving} value={telegramProfile.full_name} onChange={(_, data) => updateTelegramProfile("full_name", data.value)} /></label>
              </div>
              <div className="persona-telegram-avatar-editor">
                <input
                  ref={telegramAvatarInputRef}
                  accept="image/*"
                  className="persona-telegram-avatar-input"
                  disabled={disabled || telegramProfileLoading || telegramProfileSaving || telegramAvatarProcessing}
                  onChange={(event) => void handleTelegramAvatarChange(event)}
                  type="file"
                />
                <button
                  aria-label="选择新的 Telegram 头像"
                  className="persona-telegram-avatar-button"
                  disabled={disabled || telegramProfileLoading || telegramProfileSaving || telegramAvatarProcessing}
                  onClick={() => telegramAvatarInputRef.current?.click()}
                  title="更换 Telegram 头像"
                  type="button"
                >
                  {telegramProfile.avatar_base64 || telegramProfile.avatar_url ? <img alt="Telegram 头像预览" src={telegramProfile.avatar_base64 || telegramProfile.avatar_url} /> : <PersonRegular aria-hidden="true" />}
                  <span className="persona-telegram-avatar-edit-icon"><CameraRegular aria-hidden="true" /></span>
                </button>
                <small>{telegramAvatarProcessing ? "正在处理..." : telegramProfile.avatar_base64 ? "新头像待保存" : "点击头像更换"}</small>
                {telegramProfile.avatar_base64 ? <Button appearance="subtle" icon={<ArrowResetRegular />} size="small" disabled={disabled || telegramProfileSaving || telegramAvatarProcessing} onClick={() => updateTelegramProfile("avatar_base64", "")}>恢复</Button> : null}
              </div>
            </div>
            <label className="persona-editor-field"><span>个人简介</span><Textarea disabled={disabled || telegramProfileLoading || telegramProfileSaving} resize="vertical" rows={3} value={telegramProfile.bio} onChange={(_, data) => updateTelegramProfile("bio", data.value)} /></label>
            {telegramAvatarError ? <div className="persona-telegram-profile-error" role="alert">{telegramAvatarError}</div> : null}
            {telegramProfileError ? <div className="persona-telegram-profile-error" role="alert">{telegramProfileError}</div> : null}
            {onTelegramProfileSave ? <div className="persona-telegram-profile-actions">
              <Button appearance="primary" icon={<SaveRegular />} disabled={disabled || telegramProfileLoading || telegramProfileSaving || telegramAvatarProcessing || !telegramProfileDirty} onClick={onTelegramProfileSave}>{telegramProfileSaving ? "保存中..." : "保存 TG 资料"}</Button>
            </div> : null}
          </div> : null}
        </div>
      </section>

      <section className="persona-editor-section" aria-labelledby="persona-behavior-title">
        <div className="persona-editor-section-heading"><span>03</span><h3 id="persona-behavior-title">群内表现与行为控制</h3></div>
        <div className="persona-editor-grid boundary-grid">
          <label className="persona-editor-field persona-editor-field-wide"><span>互动原则 <b className="required-mark">*</b></span><Textarea disabled={disabled} resize="vertical" rows={2} value={value.interaction_principles} onChange={(_, data) => updateField("interaction_principles", data.value)} /></label>
          <TagEditor label="禁止行为" value={value.prohibited_behaviors} suggestions={PROHIBITED_OPTIONS} disabled={disabled} onChange={(next) => updateField("prohibited_behaviors", next)} />
          <label className="persona-editor-field persona-editor-field-wide"><span>其他特殊限制</span><Textarea disabled={disabled} resize="vertical" rows={2} value={value.special_restrictions} onChange={(_, data) => updateField("special_restrictions", data.value)} /></label>
        </div>
      </section>
    </div>
  );
}
