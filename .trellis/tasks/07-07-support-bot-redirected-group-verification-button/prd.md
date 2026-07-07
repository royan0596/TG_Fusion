# Support bot redirected group verification button

## Goal

批量加群遇到群内“点我验证”URL 按钮时，如果该按钮实际跳转到机器人私聊验证，应复用现有 Bot 私聊验证人工接管链路，而不是提示“该按钮无法自动执行”。

## Requirements

* 识别 `t.me/<username>?start=...` / `tg://resolve?domain=<username>&start=...` 类型的 Telegram Bot 私聊验证入口。
* 当群验证消息上下文明确是验证、按钮文本也是验证动作时，识别裸 Telegram 用户名/链接（如 `mbot` / `t.me/mbot`）为 Bot 私聊验证入口，并以空 payload 发送 `/start`。
* 不要求用户名必须以 `bot` 结尾，因为部分真实验证机器人使用非 `bot` 后缀用户名。
* 保持普通群/频道链接不被误判为 Bot 私聊验证入口。
* 点击人工接管会话中的该 URL 按钮后，调用现有 `_start_bot_verification`，在当前会话代理展示 Bot 私聊消息和按钮。
* Bot 私聊验证消息包含图片/照片验证码媒体时，应在代理到当前人工接管会话的 `conversation_messages` 上保存有界的 `verification_media` payload，让现有聊天 UI 能在文字和候选按钮旁展示图片。
* Bot 私聊验证码媒体保存需复用现有图片 data URL 展示格式和大小限制；媒体过大或下载不可用时不能崩溃，需保存跳过/空 payload，并保留文字与按钮展示。
* 重复抓取/编辑同一条 Bot 私聊消息时，如果图片媒体变化，应更新已存消息的 `verification_media`。

## Acceptance Criteria

* [ ] `https://t.me/xiaoku?start=...` 这类带 `start` 参数的 Telegram URL 按钮被标记为 `start_bot_verification`。
* [ ] 验证上下文中的 `点我验证 -> t.me/mbot` 裸用户名/链接按钮被标记为 `start_bot_verification`，`bot_username=mbot` 且 `start_payload=""`。
* [ ] 不带 `start` 参数的普通 `https://t.me/example_channel` 仍不被标记为 Bot 验证入口。
* [ ] 现有 `GuardBot?start=...` 行为保持不变。
* [ ] Bot 私聊图片验证码消息被代理到人工接管会话时，`conversation_messages.verification_media` 包含图片 data URL，现有候选按钮仍正常显示。
* [ ] Bot 私聊图片验证码媒体过大或不可下载时不会报错，仍展示 Bot 文本/按钮，并按现有媒体规则保存跳过或空 payload。
* [ ] 后端相关测试通过。

## Definition of Done

* Tests added/updated.
* Relevant backend tests pass.
* No unrelated dirty worktree changes reverted or modified.

## Technical Approach

在 `backend/app/group_verification_runtime.py` 中调整 `normalize_bot_start_url` 和 legacy metadata 识别条件：以 Telegram URL 明确包含 `start` 参数作为 Bot 私聊启动入口判据，保留用户名格式校验，但取消 `endswith("bot")` 限制。对裸 Telegram 用户名/链接只在“验证消息上下文 + 验证按钮文本”同时成立时标记为 Bot 私聊启动入口，避免普通频道/群链接误判。更新 `backend/tests/test_group_verification_runtime.py` 覆盖非 bot 后缀用户名和裸 `mbot` 验证入口。

后续修复：在 `backend/app/api.py` 的 Bot 私聊消息代理追加/更新逻辑中，为带图片媒体的 Bot 消息生成与群验证一致的有界 `verification_media` JSON（小图为 `data:image/...;base64,...`，超限保存 `skipped` 说明，下载失败为空），并在同一 `tg_message_id` 被重新抓取时同步更新该字段。优先复用现有前端 `conversation_messages.verification_media` 展示路径，不改聊天 UI。

## Out of Scope

* 自动识别并点击 Bot 私聊图片验证码答案。
* 更改前端聊天 UI。
* 更改无验证上下文的普通 Telegram URL 行为。

## Technical Notes

* `click_verification_button` 已有 `start_bot_verification` 分支，会调用 `_start_bot_verification` 并复用 Bot 私聊代理。
* 当前误判来自 `normalize_bot_start_url` 要求用户名必须以 `bot` 结尾。
