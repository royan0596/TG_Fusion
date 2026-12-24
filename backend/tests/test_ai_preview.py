import unittest

from app import ai_preview
from app import api


class OpenAiCompatibilityTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_post_json = ai_preview._post_json
        self.original_openai_preview = ai_preview._openai_preview

    async def asyncTearDown(self):
        ai_preview._post_json = self.original_post_json
        ai_preview._openai_preview = self.original_openai_preview

    async def test_retries_5xx_without_optional_parameters(self):
        payloads = []
        timeouts = []

        def fake_post_json(url, headers, payload, *, provider_label, timeout_seconds=30):
            payloads.append(payload)
            timeouts.append(timeout_seconds)
            if len(payloads) == 1:
                raise RuntimeError("AI 提供商 请求失败（HTTP 502）")
            return {"choices": [{"message": {"content": "OK"}}]}

        ai_preview._post_json = fake_post_json

        text = await ai_preview._openai_preview(
            api_key="test-key",
            base_url="https://relay.example/v1",
            model="grok-4.5",
            prompt="Reply only OK.",
            max_tokens=123,
            timeout_seconds=60,
        )

        self.assertEqual(text, "OK")
        self.assertEqual(payloads[0]["temperature"], 0.9)
        self.assertEqual(payloads[0]["max_tokens"], 123)
        self.assertEqual(set(payloads[1]), {"model", "messages"})
        self.assertEqual(timeouts, [60, 60])

    async def test_read_timeout_has_friendly_message(self):
        original_urlopen = ai_preview.request.urlopen

        def timeout_urlopen(_request, *, timeout):
            self.assertEqual(timeout, 60)
            raise TimeoutError("The read operation timed out")

        ai_preview.request.urlopen = timeout_urlopen
        try:
            with self.assertRaisesRegex(RuntimeError, r"响应超时（60 秒）"):
                ai_preview._post_json(
                    "https://relay.example/v1/chat/completions",
                    {},
                    {"model": "grok-4.5"},
                    provider_label="AI 中转站",
                    timeout_seconds=60,
                )
        finally:
            ai_preview.request.urlopen = original_urlopen

    async def test_connection_test_uses_minimal_request(self):
        captured = {}

        async def fake_openai_preview(**kwargs):
            captured.update(kwargs)
            return "OK"

        ai_preview._openai_preview = fake_openai_preview

        result = await ai_preview.test_ai_settings({
            "ai_mode": "custom",
            "ai_provider": "custom",
            "ai_api_key": "test-key",
            "ai_model_name": "grok-4.5",
            "ai_base_url": "https://relay.example/v1",
        })

        self.assertTrue(result["ok"])
        self.assertTrue(captured["minimal_request"])
        self.assertEqual(captured["max_tokens"], 32)

    async def test_generate_ai_text_uses_60_seconds_by_default_for_custom_provider(self):
        captured = {}

        async def fake_fetch_settings():
            return {
                "ai_mode": "custom",
                "ai_provider": "custom",
                "ai_api_key": "test-key",
                "ai_model_name": "grok-4.5",
                "ai_base_url": "https://relay.example/v1",
            }

        async def fake_openai_preview(**kwargs):
            captured.update(kwargs)
            return "OK"

        original_fetch_settings = ai_preview.fetch_settings
        ai_preview.fetch_settings = fake_fetch_settings
        ai_preview._openai_preview = fake_openai_preview
        try:
            self.assertEqual(await ai_preview.generate_ai_text("Reply only OK."), "OK")
        finally:
            ai_preview.fetch_settings = original_fetch_settings

        self.assertEqual(captured["timeout_seconds"], 60)

    async def test_minimal_request_retries_transient_5xx(self):
        payloads = []

        def fake_post_json(url, headers, payload, *, provider_label, timeout_seconds=30):
            payloads.append(payload)
            if len(payloads) < 3:
                raise RuntimeError("AI 提供商 请求失败（HTTP 503）")
            return {"choices": [{"message": {"content": "OK"}}]}

        ai_preview._post_json = fake_post_json

        text = await ai_preview._openai_preview(
            api_key="test-key",
            base_url="https://relay.example/v1",
            model="grok-4.5",
            prompt="Reply only OK.",
            minimal_request=True,
        )

        self.assertEqual(text, "OK")
        self.assertEqual(len(payloads), 3)
        self.assertTrue(all(set(payload) == {"model", "messages"} for payload in payloads))

    async def test_connection_test_identifies_exhausted_upstream_retries(self):
        async def fake_openai_preview(**kwargs):
            raise RuntimeError("AI 提供商 请求失败（HTTP 502）")

        ai_preview._openai_preview = fake_openai_preview

        result = await ai_preview.test_ai_settings({
            "ai_mode": "custom",
            "ai_provider": "custom",
            "ai_api_key": "test-key",
            "ai_model_name": "grok-4.5",
            "ai_base_url": "https://relay.example/v1",
        })

        self.assertFalse(result["ok"])
        self.assertIn("中转站暂时不可用", result["message"])
        self.assertIn("不表示 API Key 或模型配置错误", result["message"])


class AiPreviewCaptchaVisionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_fetch_settings = ai_preview.fetch_settings
        self.original_fetch_license_identity = ai_preview.fetch_license_identity
        self.original_post_license_service_json = ai_preview.post_license_service_json
        self.original_local_ai_env_enabled = ai_preview.LOCAL_AI_ENV_ENABLED

    async def asyncTearDown(self):
        ai_preview.fetch_settings = self.original_fetch_settings
        ai_preview.fetch_license_identity = self.original_fetch_license_identity
        ai_preview.post_license_service_json = self.original_post_license_service_json
        ai_preview.LOCAL_AI_ENV_ENABLED = self.original_local_ai_env_enabled

    async def test_builtin_mode_uses_remote_vision_request(self):
        captured = {}

        async def fake_fetch_settings():
            return {"ai_mode": "builtin"}

        async def fake_fetch_license_identity():
            return {"license_key": "LICENSE-1", "device_id": "DEVICE-1"}

        async def fake_post_license_service_json(path, payload, *, timeout=30):
            captured["path"] = path
            captured["payload"] = payload
            captured["timeout"] = timeout
            return {"ok": True, "text": '{"selected_text":"cadd","confidence":0.96,"reason":"matched"}'}

        ai_preview.fetch_settings = fake_fetch_settings
        ai_preview.fetch_license_identity = fake_fetch_license_identity
        ai_preview.post_license_service_json = fake_post_license_service_json
        ai_preview.LOCAL_AI_ENV_ENABLED = False

        result = await ai_preview.solve_verification_captcha(
            image_data_url="data:image/png;base64,ZmFrZQ==",
            candidate_buttons=["cadd", "8KwC"],
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["selected_text"], "cadd")
        self.assertEqual(result["confidence"], 0.96)
        self.assertEqual(captured["path"], "/api/ai/chat")
        self.assertEqual(captured["payload"]["scenario"], "verification_captcha_vision")
        self.assertEqual(captured["payload"]["candidate_buttons"], ["cadd", "8KwC"])
        self.assertEqual(captured["payload"]["messages"][0]["content"][1]["image_url"]["url"], "data:image/png;base64,ZmFrZQ==")
        self.assertNotEqual(result.get("reason"), "vision_requires_custom_ai_provider")

    async def test_builtin_remote_vision_failure_is_structured(self):
        async def fake_fetch_settings():
            return {"ai_mode": "builtin"}

        async def fake_fetch_license_identity():
            return {"license_key": "LICENSE-1", "device_id": "DEVICE-1"}

        async def fake_post_license_service_json(path, payload, *, timeout=30):
            return {"ok": False, "message": "vision model unavailable"}

        ai_preview.fetch_settings = fake_fetch_settings
        ai_preview.fetch_license_identity = fake_fetch_license_identity
        ai_preview.post_license_service_json = fake_post_license_service_json
        ai_preview.LOCAL_AI_ENV_ENABLED = False

        result = await ai_preview.solve_verification_captcha(
            image_data_url="data:image/png;base64,ZmFrZQ==",
            candidate_buttons=["cadd", "8KwC"],
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "ai_vision_request_failed")
        self.assertEqual(result["message"], "vision model unavailable")


class GroupTagSuggestionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_generate_ai_text = ai_preview.generate_ai_text

    async def asyncTearDown(self):
        ai_preview.generate_ai_text = self.original_generate_ai_text

    async def test_normalizes_deduplicates_matches_and_omits_assigned_tags(self):
        captured = {}

        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            captured.update(prompt=prompt, scenario=scenario, max_tokens=max_tokens)
            return '```json\n{"tags":[" Crypto ","crypto","News","New   Topic","fourth"]}\n```'

        ai_preview.generate_ai_text = fake_generate
        result = await ai_preview.suggest_group_tags(
            group_name="Crypto Group",
            messages=["Bitcoin is moving", "Daily market news"],
            vocabulary=[{"id": 1, "name": "Crypto"}, {"id": 2, "name": "News"}],
            current_tag_ids=[1],
        )

        self.assertEqual(result, [
            {"name": "News", "kind": "existing", "tag_id": 2},
            {"name": "New Topic", "kind": "new", "tag_id": None},
            {"name": "fourth", "kind": "new", "tag_id": None},
        ])
        self.assertEqual(captured["scenario"], "group_tag_suggestions")
        self.assertIn("Crypto Group", captured["prompt"])
        self.assertIn("Bitcoin is moving", captured["prompt"])

    async def test_empty_list_is_valid(self):
        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            return '{"tags":[]}'

        ai_preview.generate_ai_text = fake_generate
        result = await ai_preview.suggest_group_tags(group_name="Empty", messages=[], vocabulary=[], current_tag_ids=[])
        self.assertEqual(result, [])

    async def test_invalid_shape_raises_visible_parse_error(self):
        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            return '{"suggestions":["Tag"]}'

        ai_preview.generate_ai_text = fake_generate
        with self.assertRaisesRegex(ValueError, "返回格式无效"):
            await ai_preview.suggest_group_tags(group_name="Group", messages=[], vocabulary=[], current_tag_ids=[])

    async def test_non_string_tag_is_a_parse_error(self):
        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            return '{"tags":[123]}'

        ai_preview.generate_ai_text = fake_generate
        with self.assertRaisesRegex(ValueError, "返回格式无效"):
            await ai_preview.suggest_group_tags(group_name="Group", messages=[], vocabulary=[], current_tag_ids=[])

    async def test_system_tags_are_never_suggested_for_manual_assignment(self):
        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            self.assertNotIn("System managed", prompt)
            return '{"tags":["System managed","Ordinary"]}'

        ai_preview.generate_ai_text = fake_generate
        result = await ai_preview.suggest_group_tags(
            group_name="Group",
            messages=[],
            vocabulary=[
                {"id": 1, "name": "System managed", "is_system": True},
                {"id": 2, "name": "Ordinary", "is_system": False},
            ],
            current_tag_ids=[],
        )
        self.assertEqual(result, [{"name": "Ordinary", "kind": "existing", "tag_id": 2}])


class GroupTagSuggestionApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_suggest_group_tags = api.suggest_group_tags

    async def asyncTearDown(self):
        api.suggest_group_tags = self.original_suggest_group_tags

    async def test_endpoint_returns_typed_non_mutating_result(self):
        captured = {}

        async def fake_suggest_group_tags(**kwargs):
            captured.update(kwargs)
            return [{"name": "News", "kind": "existing", "tag_id": 2}]

        api.suggest_group_tags = fake_suggest_group_tags
        result = await api.suggest_asset_group_message_tags(api.GroupTagSuggestionPayload(
            group_name="Live name",
            messages=["Recent message"],
            vocabulary=[{"id": 2, "name": "News"}],
            current_tag_ids=[1],
        ))

        self.assertEqual(result, {"ok": True, "items": [{"name": "News", "kind": "existing", "tag_id": 2}], "total": 1})
        self.assertEqual(captured["group_name"], "Live name")
        self.assertEqual(captured["messages"], ["Recent message"])

    async def test_endpoint_exposes_parse_or_provider_failure(self):
        async def fake_suggest_group_tags(**kwargs):
            raise ValueError("invalid AI JSON")

        api.suggest_group_tags = fake_suggest_group_tags
        result = await api.suggest_asset_group_message_tags(api.GroupTagSuggestionPayload())
        self.assertFalse(result["ok"])
        self.assertEqual(result["items"], [])
        self.assertEqual(result["message"], "invalid AI JSON")


class GroupProfileAnalysisTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_generate_ai_text = ai_preview.generate_ai_text

    async def asyncTearDown(self):
        ai_preview.generate_ai_text = self.original_generate_ai_text

    async def test_empty_messages_return_complete_empty_profile_without_ai(self):
        async def fail_generate(*args, **kwargs):
            self.fail("AI must not be called without valid messages")

        ai_preview.generate_ai_text = fail_generate
        result = await ai_preview.analyze_group_profile(["", "   "], "Group")
        self.assertEqual(result, {
            "style": "",
            "tone": "",
            "topics": [],
            "ad_tolerance": "",
            "activity_level": "",
            "summary": "",
        })

    async def test_valid_messages_use_profile_scenario_and_return_complete_profile(self):
        captured = {}

        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            captured.update(prompt=prompt, scenario=scenario, max_tokens=max_tokens)
            return '{"style":"技术讨论","tone":"专业严肃","topics":["AI","开发"],"ad_tolerance":"低","activity_level":"高","summary":"开发者交流技术实践"}'

        ai_preview.generate_ai_text = fake_generate
        result = await ai_preview.analyze_group_profile(["Hi"], "Builders")
        self.assertEqual(captured["scenario"], "group_profile_analysis")
        self.assertIn("Builders", captured["prompt"])
        self.assertIn("Hi", captured["prompt"])
        self.assertEqual(result["style"], "技术讨论")
        self.assertEqual(result["topics"], ["AI", "开发"])
        self.assertEqual(result["summary"], "开发者交流技术实践")

    async def test_profile_prompt_uses_at_most_thirty_messages_and_five_hundred_characters_each(self):
        captured = {}

        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            captured["prompt"] = prompt
            return '{"style":"技术讨论","tone":"专业严肃","topics":["AI"],"ad_tolerance":"低","activity_level":"高","summary":"开发者社区"}'

        ai_preview.generate_ai_text = fake_generate
        await ai_preview.analyze_group_profile(
            [f"sample-{index}-" + ("x" * 600) for index in range(35)],
            "Builders",
        )
        self.assertIn("共 30 条", captured["prompt"])
        self.assertIn("sample-29-", captured["prompt"])
        self.assertNotIn("sample-30-", captured["prompt"])
        self.assertNotIn("x" * 501, captured["prompt"])

    async def test_invalid_profile_shape_raises_instead_of_fabricating_profile(self):
        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            return "not json"

        ai_preview.generate_ai_text = fake_generate
        with self.assertRaisesRegex(ValueError, "群画像返回格式无效"):
            await ai_preview.analyze_group_profile(["A non-empty profile sample"], "Group")

    async def test_non_string_profile_fields_are_rejected(self):
        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            return '{"style":{"value":"技术讨论"},"tone":"专业严肃","topics":["AI"],"ad_tolerance":"低","activity_level":"高","summary":"开发者社区"}'

        ai_preview.generate_ai_text = fake_generate
        with self.assertRaisesRegex(ValueError, "群画像返回格式无效"):
            await ai_preview.analyze_group_profile(["Hi"], "Group")

    async def test_incomplete_profile_raises_instead_of_returning_partial_shape(self):
        async def fake_generate(prompt, *, scenario="general", max_tokens=500):
            return '{"style":"技术讨论","tone":"","topics":[],"ad_tolerance":"低","activity_level":"高","summary":"开发者社区"}'

        ai_preview.generate_ai_text = fake_generate
        with self.assertRaisesRegex(ValueError, "群画像返回格式无效"):
            await ai_preview.analyze_group_profile(["A non-empty profile sample"], "Group")


class GroupChatAdPreviewApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_analyze_group_profile = api.analyze_group_profile
        self.original_generate_group_message_text = api.generate_group_message_text

    async def asyncTearDown(self):
        api.analyze_group_profile = self.original_analyze_group_profile
        api.generate_group_message_text = self.original_generate_group_message_text

    @staticmethod
    def profile_payload(**overrides):
        values = {
            "style": "技术讨论",
            "tone": "专业严肃",
            "topics": ["AI"],
            "ad_tolerance": "低",
            "activity_level": "高",
            "summary": "开发者社区",
        }
        values.update(overrides)
        return api.GroupChatAdProfilePayload(**values)

    async def test_profile_analysis_rejects_whitespace_only_messages_without_ai(self):
        async def fail_call(*args, **kwargs):
            self.fail("AI must not be called for invalid input")

        api.analyze_group_profile = fail_call
        no_text = await api.analyze_asset_group_message_profile(api.GroupChatProfileAnalysisPayload(
            messages=["", "   ", "\n\t"],
        ))
        empty_snapshot = await api.analyze_asset_group_message_profile(api.GroupChatProfileAnalysisPayload(
            messages=[],
        ))
        self.assertFalse(no_text["ok"])
        self.assertIn("没有可用", no_text["message"])
        self.assertFalse(empty_snapshot["ok"])
        self.assertIn("没有可用", empty_snapshot["message"])

    async def test_profile_analysis_accepts_one_message_without_prompt(self):
        async def fake_profile(messages, group_name):
            self.assertEqual(messages, ["Hi"])
            return self.profile_payload().model_dump()

        api.analyze_group_profile = fake_profile
        result = await api.analyze_asset_group_message_profile(api.GroupChatProfileAnalysisPayload(
            messages=["  Hi  "],
        ))
        self.assertTrue(result["ok"])
        self.assertEqual(result["profile"]["summary"], "开发者社区")

    async def test_profile_analysis_bounds_snapshot(self):
        captured = {}
        profile = self.profile_payload().model_dump()

        async def fake_analyze(messages, group_name):
            captured["messages"] = messages
            captured["group_name"] = group_name
            return profile

        api.analyze_group_profile = fake_analyze
        result = await api.analyze_asset_group_message_profile(api.GroupChatProfileAnalysisPayload(
            group_name="Live group",
            messages=[f"Long chat sample number {index} " + ("x" * 600) for index in range(35)],
        ))
        self.assertTrue(result["ok"])
        self.assertEqual(result["profile"], profile)
        self.assertEqual(len(captured["messages"]), 30)
        self.assertTrue(all(len(message) <= 500 for message in captured["messages"]))
        self.assertEqual(captured["group_name"], "Live group")

    async def test_profile_analysis_rejects_incomplete_analyzer_response(self):
        async def fake_analyze(messages, group_name):
            return {
                "style": "技术讨论",
                "tone": "专业严肃",
                "topics": [],
                "ad_tolerance": "低",
                "activity_level": "高",
                "summary": "开发者社区",
            }

        api.analyze_group_profile = fake_analyze
        result = await api.analyze_asset_group_message_profile(
            api.GroupChatProfileAnalysisPayload(messages=["Hi"])
        )
        self.assertFalse(result["ok"])
        self.assertIsNone(result["profile"])
        self.assertIn("格式无效", result["message"])

    async def test_generation_uses_supplied_profile_without_analyzing(self):
        captured = {}

        async def fail_profile(*args, **kwargs):
            self.fail("generation must not implicitly analyze a profile")

        async def fake_generate(**kwargs):
            captured.update(kwargs)
            return "一条可直接发送的广告文案"

        api.analyze_group_profile = fail_profile
        api.generate_group_message_text = fake_generate
        profile = self.profile_payload()
        result = await api.generate_asset_group_message_ad(api.GroupChatAdGenerationPayload(
            prompt="  Natural product introduction  ",
            group_name="Live group",
            group_link="https://t.me/live",
            profile=profile,
            language="  en-US  " + ("x" * 50),
        ))
        self.assertTrue(result["ok"])
        self.assertEqual(result["message"], "一条可直接发送的广告文案")
        self.assertEqual(captured["prompt"], "Natural product introduction")
        self.assertEqual(captured["group_profile"], profile.model_dump())
        self.assertEqual(captured["group_link"], "https://t.me/live")
        self.assertEqual(captured["language"], ("en-US  " + ("x" * 50))[:32])

    async def test_generation_rejects_empty_prompt_without_ai(self):
        async def fail_generate(**kwargs):
            self.fail("AI must not be called without a prompt")

        api.generate_group_message_text = fail_generate
        result = await api.generate_asset_group_message_ad(api.GroupChatAdGenerationPayload(
            prompt="   ",
            profile=self.profile_payload(),
        ))
        self.assertFalse(result["ok"])
        self.assertIn("提示词", result["message"])

    async def test_split_endpoints_preserve_quota_fields(self):
        async def fail_profile(messages, group_name):
            raise ai_preview.AiQuotaError("profile quota exhausted", {"remaining": 0})

        async def fail_generate(**kwargs):
            raise ai_preview.AiQuotaError("quota exhausted", {"remaining": 0})

        api.analyze_group_profile = fail_profile
        api.generate_group_message_text = fail_generate
        profile_result = await api.analyze_asset_group_message_profile(api.GroupChatProfileAnalysisPayload(messages=["Hi"]))
        generation_result = await api.generate_asset_group_message_ad(api.GroupChatAdGenerationPayload(
            prompt="Generate copy",
            profile=self.profile_payload(),
        ))
        self.assertFalse(profile_result["ok"])
        self.assertTrue(profile_result["license_blocked"])
        self.assertEqual(profile_result["ai_usage"], {"remaining": 0})
        self.assertFalse(generation_result["ok"])
        self.assertTrue(generation_result["license_blocked"])
        self.assertEqual(generation_result["message"], "quota exhausted")
        self.assertEqual(generation_result["ai_usage"], {"remaining": 0})


if __name__ == "__main__":
    unittest.main()
