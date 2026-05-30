"""
Telegram 群组验证处理模块

处理加群后的各种防自动化验证：
- 频道关注验证
- 按钮问答验证
- 文字回答验证
- 复杂验证（推送到聊天界面）
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any

import aiosqlite

from app.db import DB_PATH, _append_event_log


class VerificationType(Enum):
    """验证类型枚举"""
    NONE = "none"                      # 无验证
    CHANNEL_FOLLOW = "channel_follow"  # 频道关注
    BUTTON_QUIZ = "button_quiz"        # 按钮问答
    TEXT_ANSWER = "text_answer"        # 文字回答
    CAPTCHA = "captcha"                # 验证码
    COMPLEX = "complex"                # 复杂验证（需人工）


@dataclass
class VerificationResult:
    """验证检测结果"""
    type: VerificationType
    message: Any = None
    message_id: str = ""
    chat_id: Any = None
    question: str = ""
    buttons: list[dict] = None
    channel_links: list[str] = None
    confidence: float = 1.0
    
    def __post_init__(self):
        if self.buttons is None:
            self.buttons = []
        if self.channel_links is None:
            self.channel_links = []


class VerificationDetector:
    """检测加群后的验证消息"""
    
    # 验证相关关键词
    VERIFICATION_KEYWORDS = [
        "验证", "verify", "verification",
        "关注", "订阅", "subscribe", "follow",
        "频道", "channel",
        "回答", "answer", "问题", "question",
        "确认", "confirm", "同意", "agree",
        "点击", "click", "按钮", "button"
    ]
    
    # 频道链接模式
    CHANNEL_PATTERNS = [
        r"@([a-zA-Z0-9_]{5,32})",
        r"t\.me/([a-zA-Z0-9_]{5,32})",
        r"telegram\.me/([a-zA-Z0-9_]{5,32})"
    ]
    
    async def detect_verification(
        self, 
        client: Any, 
        chat_id: Any, 
        timeout: int = 10
    ) -> VerificationResult:
        """
        监听加群后的消息，检测验证类型
        
        Args:
            client: Telegram 客户端
            chat_id: 群组 ID
            timeout: 检测超时时间（秒）
            
        Returns:
            VerificationResult: 验证检测结果
        """
        messages = []
        
        # 创建消息监听器
        from telethon import events
        
        async def message_handler(event):
            messages.append(event.message)
        
        # 注册监听器
        client.add_event_handler(
            message_handler,
            events.NewMessage(chats=chat_id)
        )
        
        try:
            # 等待消息
            await asyncio.sleep(timeout)
            
            # 移除监听器
            client.remove_event_handler(message_handler)
            
            # 分析收到的消息
            for message in messages:
                result = await self.analyze_message(message, chat_id)
                if result.type != VerificationType.NONE:
                    return result
            
            # 没有检测到验证
            return VerificationResult(type=VerificationType.NONE)
            
        except Exception as exc:
            # 移除监听器
            try:
                client.remove_event_handler(message_handler)
            except:
                pass
            
            # 返回无验证
            return VerificationResult(type=VerificationType.NONE)
    
    async def analyze_message(
        self, 
        message: Any, 
        chat_id: Any
    ) -> VerificationResult:
        """
        分析消息内容，识别验证类型
        
        Args:
            message: Telegram 消息对象
            chat_id: 群组 ID
            
        Returns:
            VerificationResult: 验证检测结果
        """
        # 获取消息文本
        text = await self._get_message_text(message)
        message_id = str(getattr(message, "id", ""))
        
        # 检查是否包含验证关键词
        if not self._contains_verification_keywords(text):
            return VerificationResult(type=VerificationType.NONE)
        
        # 检测按钮
        buttons = self._extract_buttons(message)
        
        # 检测频道链接
        channel_links = self._extract_channel_links(text)
        
        # 判断验证类型
        if channel_links and buttons:
            # 频道关注验证（有频道链接 + 有按钮）
            return VerificationResult(
                type=VerificationType.CHANNEL_FOLLOW,
                message=message,
                message_id=message_id,
                chat_id=chat_id,
                question=text,
                buttons=buttons,
                channel_links=channel_links
            )
        
        elif buttons and len(buttons) > 1:
            # 按钮问答验证（多个按钮选项）
            return VerificationResult(
                type=VerificationType.BUTTON_QUIZ,
                message=message,
                message_id=message_id,
                chat_id=chat_id,
                question=text,
                buttons=buttons
            )
        
        elif self._is_text_question(text):
            # 文字回答验证
            return VerificationResult(
                type=VerificationType.TEXT_ANSWER,
                message=message,
                message_id=message_id,
                chat_id=chat_id,
                question=text
            )
        
        else:
            # 复杂验证（无法自动识别）
            return VerificationResult(
                type=VerificationType.COMPLEX,
                message=message,
                message_id=message_id,
                chat_id=chat_id,
                question=text,
                buttons=buttons
            )
    
    async def _get_message_text(self, message: Any) -> str:
        """获取消息文本"""
        for field in ("text", "message", "raw_text"):
            value = getattr(message, field, "")
            if value:
                return str(value)
        return ""
    
    def _contains_verification_keywords(self, text: str) -> bool:
        """检查文本是否包含验证关键词"""
        text_lower = text.lower()
        return any(keyword in text_lower for keyword in self.VERIFICATION_KEYWORDS)
    
    def _extract_buttons(self, message: Any) -> list[dict]:
        """提取消息中的按钮"""
        buttons = []
        
        if not hasattr(message, "reply_markup") or not message.reply_markup:
            return buttons
        
        if not hasattr(message.reply_markup, "rows"):
            return buttons
        
        for row in message.reply_markup.rows:
            for button in row.buttons:
                button_data = {
                    "text": getattr(button, "text", ""),
                    "data": getattr(button, "data", b""),
                    "url": getattr(button, "url", "")
                }
                buttons.append(button_data)
        
        return buttons
    
    def _extract_channel_links(self, text: str) -> list[str]:
        """提取文本中的频道链接"""
        links = []
        
        for pattern in self.CHANNEL_PATTERNS:
            matches = re.findall(pattern, text, re.IGNORECASE)
            links.extend(matches)
        
        # 去重
        return list(set(links))
    
    def _is_text_question(self, text: str) -> bool:
        """判断是否为需要文字回答的问题"""
        question_indicators = ["?", "？", "请回答", "请输入", "answer", "input"]
        return any(indicator in text for indicator in question_indicators)


class ChannelFollowHandler:
    """处理频道关注验证"""
    
    async def handle(
        self, 
        client: Any, 
        verification: VerificationResult
    ) -> bool:
        """
        处理频道关注验证
        
        Args:
            client: Telegram 客户端
            verification: 验证结果
            
        Returns:
            bool: 是否成功
        """
        try:
            # 1. 加入所有频道
            for channel_link in verification.channel_links:
                await self._join_channel(client, channel_link)
                await asyncio.sleep(2)  # 等待 2 秒
            
            # 2. 点击验证按钮
            if verification.buttons:
                await self._click_verification_button(
                    client,
                    verification.chat_id,
                    verification.message_id,
                    verification.buttons[0]  # 点击第一个按钮
                )
            
            return True
            
        except Exception as exc:
            return False
    
    async def _join_channel(self, client: Any, channel_link: str):
        """加入频道"""
        from telethon.tl.functions.channels import JoinChannelRequest
        
        # 清理频道链接
        channel = channel_link.strip().lstrip("@")
        
        try:
            await client(JoinChannelRequest(channel))
        except Exception as exc:
            # 如果已经加入，忽略错误
            if "ALREADY" not in str(exc).upper():
                raise
    
    async def _click_verification_button(
        self,
        client: Any,
        chat_id: Any,
        message_id: str,
        button: dict
    ):
        """点击验证按钮"""
        from telethon.tl.functions.messages import GetBotCallbackAnswerRequest
        
        if not button.get("data"):
            return
        
        await client(GetBotCallbackAnswerRequest(
            peer=chat_id,
            msg_id=int(message_id),
            data=button["data"]
        ))


class ButtonQuizHandler:
    """处理按钮式问答验证 - AI 驱动"""
    
    async def handle(
        self,
        client: Any,
        verification: VerificationResult,
        ai_confidence_threshold: float = 0.7
    ) -> dict:
        """
        处理按钮问答验证
        
        Args:
            client: Telegram 客户端
            verification: 验证结果
            ai_confidence_threshold: AI 置信度阈值
            
        Returns:
            dict: {"success": bool, "confidence": float, "answer": str}
        """
        try:
            # 1. 使用 AI 分析问题
            result = await self._ai_analyze_question(
                verification.question,
                [btn["text"] for btn in verification.buttons]
            )
            
            answer_index = result.get("answer_index", 0)
            confidence = result.get("confidence", 0.0)
            
            # 2. 如果置信度高，自动点击按钮
            if confidence >= ai_confidence_threshold:
                button = verification.buttons[answer_index]
                await self._click_button(
                    client,
                    verification.chat_id,
                    verification.message_id,
                    button
                )
                
                return {
                    "success": True,
                    "confidence": confidence,
                    "answer": button["text"]
                }
            else:
                # 置信度低，需要人工处理
                return {
                    "success": False,
                    "confidence": confidence,
                    "answer": ""
                }
                
        except Exception as exc:
            return {
                "success": False,
                "confidence": 0.0,
                "answer": "",
                "error": str(exc)
            }
    
    async def _ai_analyze_question(
        self,
        question: str,
        options: list[str]
    ) -> dict:
        """
        使用 AI 分析问题并选择答案
        
        Returns:
            dict: {"answer_index": int, "confidence": float, "reasoning": str}
        """
        from app.ai_preview import generate_ai_text
        
        # 构建 AI 提示词
        options_text = "\n".join(f"{i+1}. {opt}" for i, opt in enumerate(options))
        
        prompt = f"""你是一个 Telegram 群组验证助手。请分析以下验证问题并选择正确答案。

问题：{question}

选项：
{options_text}

请按以下 JSON 格式返回（只返回 JSON，不要其他解释）：
{{
  "answer_index": 选择的选项索引（0-based，例如选择第1个选项返回0），
  "confidence": 置信度（0.0-1.0之间的小数），
  "reasoning": "简短的推理说明"
}}

注意：
- 如果是群规确认，选择"同意"、"接受"、"确认"等选项
- 如果是数学题，计算后选择正确答案
- 如果是常识问题，根据常识选择
- 如果无法确定答案，confidence 设为 0.5 以下
- 必须返回有效的 JSON 格式"""

        try:
            # 调用 AI
            response = await generate_ai_text(prompt, scenario="verification", max_tokens=200)
            
            # 解析 JSON 响应
            import json
            import re
            
            # 尝试提取 JSON
            json_match = re.search(r'\{[^}]+\}', response, re.DOTALL)
            if json_match:
                result = json.loads(json_match.group())
                
                # 验证和规范化结果
                answer_index = int(result.get("answer_index", 0))
                confidence = float(result.get("confidence", 0.5))
                reasoning = str(result.get("reasoning", "AI 分析"))
                
                # 确保索引有效
                if answer_index < 0 or answer_index >= len(options):
                    answer_index = 0
                    confidence = 0.3
                
                # 确保置信度在有效范围
                confidence = max(0.0, min(1.0, confidence))
                
                return {
                    "answer_index": answer_index,
                    "confidence": confidence,
                    "reasoning": reasoning
                }
        except Exception as exc:
            # AI 调用失败，使用简单规则匹配作为后备
            pass
        
        # 后备方案：简单的规则匹配
        question_lower = question.lower()
        
        # 群规确认
        if any(keyword in question_lower for keyword in ["群规", "规则", "同意", "接受"]):
            for i, opt in enumerate(options):
                if any(keyword in opt for keyword in ["同意", "接受", "确认", "是", "yes"]):
                    return {"answer_index": i, "confidence": 0.85, "reasoning": "群规确认"}
        
        # 数学题
        if any(op in question for op in ["+", "-", "*", "/", "×", "÷"]):
            try:
                # 提取数字和运算符
                match = re.search(r"(\d+)\s*([+\-*/×÷])\s*(\d+)", question)
                if match:
                    num1, op, num2 = match.groups()
                    num1, num2 = int(num1), int(num2)
                    
                    if op in ["+", "+"]:
                        result = num1 + num2
                    elif op in ["-", "−"]:
                        result = num1 - num2
                    elif op in ["*", "×"]:
                        result = num1 * num2
                    elif op in ["/", "÷"]:
                        result = num1 // num2
                    
                    # 查找匹配的选项
                    for i, opt in enumerate(options):
                        if str(result) in opt:
                            return {"answer_index": i, "confidence": 0.95, "reasoning": "数学计算"}
            except:
                pass
        
        # 默认返回第一个选项，低置信度
        return {"answer_index": 0, "confidence": 0.3, "reasoning": "无法确定，使用默认选项"}
    
    async def _click_button(
        self,
        client: Any,
        chat_id: Any,
        message_id: str,
        button: dict
    ):
        """点击按钮"""
        from telethon.tl.functions.messages import GetBotCallbackAnswerRequest
        
        if not button.get("data"):
            return
        
        await client(GetBotCallbackAnswerRequest(
            peer=chat_id,
            msg_id=int(message_id),
            data=button["data"]
        ))


class TextAnswerHandler:
    """处理文字回答验证 - AI 驱动"""
    
    async def handle(
        self,
        client: Any,
        chat_id: Any,
        question: str,
        ai_confidence_threshold: float = 0.7,
        account_id: int | None = None,
        group_link: str = "",
    ) -> dict:
        """
        处理文字回答验证
        
        Returns:
            dict: {"success": bool, "confidence": float, "answer": str}
        """
        try:
            # 1. 使用 AI 生成答案
            result = await self._generate_answer(question)
            
            answer = result.get("answer", "")
            confidence = result.get("confidence", 0.0)
            
            # 2. 如果置信度高，自动发送回复
            if confidence >= ai_confidence_threshold and answer:
                if account_id:
                    from app.db import DB_PATH, _check_account_risk
                    import aiosqlite

                    async with aiosqlite.connect(DB_PATH) as db:
                        db.row_factory = aiosqlite.Row
                        risk = await _check_account_risk(db, int(account_id), "group_msg_passive", target_key=group_link)
                    if not risk.get("allow"):
                        return {
                            "success": False,
                            "confidence": confidence,
                            "answer": answer,
                            "error": str(risk.get("reason") or "风控阻止"),
                            "cooldown_seconds": int(risk.get("cooldown_seconds") or 0),
                        }
                await client.send_message(chat_id, answer)
                if account_id:
                    from app.db import DB_PATH
                    import aiosqlite

                    async with aiosqlite.connect(DB_PATH) as db:
                        await db.execute(
                            "INSERT INTO action_counters(account_id, kind, target_key) VALUES (?, 'gmsg', ?)",
                            (int(account_id), str(group_link or "").strip()),
                        )
                        await db.commit()
                
                return {
                    "success": True,
                    "confidence": confidence,
                    "answer": answer
                }
            else:
                # 置信度低，需要人工处理
                return {
                    "success": False,
                    "confidence": confidence,
                    "answer": answer
                }
                
        except Exception as exc:
            return {
                "success": False,
                "confidence": 0.0,
                "answer": "",
                "error": str(exc)
            }
    
    async def _generate_answer(self, question: str) -> dict:
        """
        使用 AI 生成答案
        
        Returns:
            dict: {"answer": str, "confidence": float}
        """
        from app.ai_preview import generate_ai_text
        
        # 构建 AI 提示词
        prompt = f"""你是一个 Telegram 群组验证助手。请回答以下验证问题。

问题：{question}

请按以下 JSON 格式返回（只返回 JSON，不要其他解释）：
{{
  "answer": "你的答案（简短、自然）",
  "confidence": 置信度（0.0-1.0之间的小数）
}}

注意：
- 如果是群规确认，回答"同意"或"接受"
- 如果是数学题，直接给出计算结果
- 如果是常识问题，给出简短答案
- 答案要简短、自然，像真人回答
- 如果无法确定答案，confidence 设为 0.5 以下
- 必须返回有效的 JSON 格式"""

        try:
            # 调用 AI
            response = await generate_ai_text(prompt, scenario="verification", max_tokens=150)
            
            # 解析 JSON 响应
            import json
            import re
            
            # 尝试提取 JSON
            json_match = re.search(r'\{[^}]+\}', response, re.DOTALL)
            if json_match:
                result = json.loads(json_match.group())
                
                # 验证和规范化结果
                answer = str(result.get("answer", "")).strip()
                confidence = float(result.get("confidence", 0.5))
                
                # 确保置信度在有效范围
                confidence = max(0.0, min(1.0, confidence))
                
                if answer:
                    return {
                        "answer": answer,
                        "confidence": confidence
                    }
        except Exception as exc:
            # AI 调用失败，使用简单规则匹配作为后备
            pass
        
        # 后备方案：简单的规则匹配
        question_lower = question.lower()
        
        # 群规确认
        if "同意" in question_lower or "接受" in question_lower:
            return {"answer": "同意", "confidence": 0.8}
        
        # 数学题
        if any(op in question for op in ["+", "-", "*", "/", "×", "÷"]):
            try:
                match = re.search(r"(\d+)\s*([+\-*/×÷])\s*(\d+)", question)
                if match:
                    num1, op, num2 = match.groups()
                    num1, num2 = int(num1), int(num2)
                    
                    if op in ["+", "+"]:
                        result = num1 + num2
                    elif op in ["-", "−"]:
                        result = num1 - num2
                    elif op in ["*", "×"]:
                        result = num1 * num2
                    elif op in ["/", "÷"]:
                        result = num1 // num2
                    
                    return {"answer": str(result), "confidence": 0.95}
            except:
                pass
        
        # 默认返回空，低置信度
        return {"answer": "", "confidence": 0.2}


async def push_verification_to_chat(
    task_id: int,
    account_id: int,
    group_link: str,
    verification_type: str,
    verification_data: dict
) -> int:
    """
    将验证推送到聊天界面
    
    Args:
        task_id: 任务 ID
        account_id: 账号 ID
        group_link: 群组链接
        verification_type: 验证类型
        verification_data: 验证数据
        
    Returns:
        int: 会话 ID
    """
    async with aiosqlite.connect(DB_PATH) as db:
        # 1. 创建验证会话
        cursor = await db.execute(
            """
            INSERT INTO conversations(
                task_id, account_id, source_group_link, group_link,
                target_user_id, target_display_name,
                status, reply_mode, verification_type, verification_data,
                reason, updated_at
            ) VALUES (?, ?, ?, ?, '', ?, 'pending_verification', 'manual', ?, ?, '等待验证', CURRENT_TIMESTAMP)
            """,
            (
                task_id,
                account_id,
                group_link,
                group_link,
                f"群组验证 - {group_link}",
                verification_type,
                json.dumps(verification_data, ensure_ascii=False)
            )
        )
        conversation_id = cursor.lastrowid
        await cursor.close()
        
        # 2. 添加系统消息
        message_text = _format_verification_message(verification_type, verification_data)
        
        # 如果有按钮，存储按钮信息
        buttons_json = None
        if verification_data.get("buttons"):
            buttons_json = json.dumps(verification_data["buttons"], ensure_ascii=False)
        
        await db.execute(
            """
            INSERT INTO conversation_messages(
                conversation_id, role, text, verification_buttons
            ) VALUES (?, 'system', ?, ?)
            """,
            (conversation_id, message_text, buttons_json)
        )
        
        await db.commit()
        
        # 3. 记录日志
        await _append_event_log(
            db,
            level="info",
            event_type="verification_pushed_to_chat",
            message=f"验证已推送到聊天界面（会话 ID：{conversation_id}）",
            details={
                "task_id": task_id,
                "account_id": account_id,
                "group_link": group_link,
                "conversation_id": conversation_id,
                "verification_type": verification_type
            }
        )
        await db.commit()
    
    return conversation_id


def _format_verification_message(verification_type: str, verification_data: dict) -> str:
    """格式化验证消息"""
    question = verification_data.get("question", "")
    
    if verification_type == "channel_follow":
        channels = ", ".join(verification_data.get("channel_links", []))
        return f"🔐 频道关注验证\n\n{question}\n\n需要关注的频道：{channels}"
    
    elif verification_type == "button_quiz":
        return f"🔐 问答验证\n\n{question}\n\n请点击下方按钮选择答案："
    
    elif verification_type == "text_answer":
        return f"🔐 文字回答验证\n\n{question}\n\n请在输入框中输入答案："
    
    else:
        return f"🔐 群组验证\n\n{question}\n\n请手动完成验证。"


async def record_verification(
    task_id: int,
    account_id: int,
    group_link: str,
    verification_type: str,
    question_text: str,
    ai_answer: str,
    ai_confidence: float,
    handled_by: str,
    success: bool,
    error_message: str = ""
):
    """记录验证结果"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO verification_records(
                task_id, account_id, group_link, verification_type,
                question_text, ai_answer, ai_confidence, handled_by,
                success, error_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                task_id, account_id, group_link, verification_type,
                question_text, ai_answer, ai_confidence, handled_by,
                1 if success else 0, error_message
            )
        )
        await db.commit()
