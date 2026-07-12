import unittest

from app import ai_preview
from app import api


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

    async def test_rejects_empty_prompt_and_whitespace_only_messages_without_ai(self):
        async def fail_call(*args, **kwargs):
            self.fail("AI must not be called for invalid input")

        api.analyze_group_profile = fail_call
        api.generate_group_message_text = fail_call
        empty_prompt = await api.preview_asset_group_message_ad(api.GroupChatAdPreviewPayload(
            messages=["Hi"],
        ))
        no_text = await api.preview_asset_group_message_ad(api.GroupChatAdPreviewPayload(
            prompt="Write a natural introduction",
            messages=["", "   ", "\n\t"],
        ))
        empty_snapshot = await api.preview_asset_group_message_ad(api.GroupChatAdPreviewPayload(
            prompt="Write a natural introduction",
            messages=[],
        ))
        self.assertFalse(empty_prompt["ok"])
        self.assertIn("提示词", empty_prompt["message"])
        self.assertFalse(no_text["ok"])
        self.assertIn("没有可用", no_text["message"])
        self.assertFalse(empty_snapshot["ok"])
        self.assertIn("没有可用", empty_snapshot["message"])

    async def test_accepts_one_non_empty_message(self):
        async def fake_profile(messages, group_name):
            self.assertEqual(messages, ["Hi"])
            return {
                "style": "技术讨论",
                "tone": "专业严肃",
                "topics": ["AI"],
                "ad_tolerance": "低",
                "activity_level": "高",
                "summary": "开发者社区",
            }

        async def fake_generate(**kwargs):
            return "single message"

        api.analyze_group_profile = fake_profile
        api.generate_group_message_text = fake_generate
        result = await api.preview_asset_group_message_ad(api.GroupChatAdPreviewPayload(
            prompt="Generate copy",
            messages=["  Hi  "],
        ))
        self.assertTrue(result["ok"])

    async def test_generates_exactly_one_message_from_bounded_snapshot_and_profile(self):
        captured = {}
        profile = {
            "style": "技术讨论",
            "tone": "专业严肃",
            "topics": ["AI"],
            "ad_tolerance": "低",
            "activity_level": "高",
            "summary": "开发者社区",
        }

        async def fake_analyze(messages, group_name):
            captured["analysis_messages"] = messages
            captured["analysis_group_name"] = group_name
            return profile

        async def fake_generate(**kwargs):
            captured["generation"] = kwargs
            return "一条可直接发送的广告文案"

        api.analyze_group_profile = fake_analyze
        api.generate_group_message_text = fake_generate
        result = await api.preview_asset_group_message_ad(api.GroupChatAdPreviewPayload(
            prompt="  Natural product introduction  ",
            group_name="Live group",
            group_link="https://t.me/live",
            messages=[f"Long chat sample number {index} " + ("x" * 600) for index in range(35)],
            language="en-US",
        ))
        self.assertTrue(result["ok"])
        self.assertEqual(result["profile"], profile)
        self.assertEqual(result["message"], "一条可直接发送的广告文案")
        self.assertEqual(len(captured["analysis_messages"]), 30)
        self.assertTrue(all(len(message) <= 500 for message in captured["analysis_messages"]))
        self.assertEqual(captured["analysis_group_name"], "Live group")
        self.assertEqual(captured["generation"]["prompt"], "Natural product introduction")
        self.assertEqual(captured["generation"]["group_profile"], profile)
        self.assertEqual(captured["generation"]["group_link"], "https://t.me/live")
        self.assertEqual(captured["generation"]["language"], "en-US")

    async def test_profile_failure_returns_no_partial_result(self):
        async def fail_profile(messages, group_name):
            raise RuntimeError("provider unavailable")

        async def fail_generate(**kwargs):
            self.fail("copy generation must not run after profile failure")

        api.analyze_group_profile = fail_profile
        api.generate_group_message_text = fail_generate
        result = await api.preview_asset_group_message_ad(api.GroupChatAdPreviewPayload(
            prompt="Generate copy",
            messages=["Hi"],
        ))
        self.assertFalse(result["ok"])
        self.assertIsNone(result["profile"])
        self.assertEqual(result["message"], "provider unavailable")

    async def test_generation_quota_error_returns_no_partial_profile(self):
        profile = {
            "style": "技术讨论",
            "tone": "专业严肃",
            "topics": ["AI"],
            "ad_tolerance": "低",
            "activity_level": "高",
            "summary": "开发者社区",
        }

        async def fake_profile(messages, group_name):
            return profile

        async def fail_generate(**kwargs):
            raise ai_preview.AiQuotaError("quota exhausted", {"remaining": 0})

        api.analyze_group_profile = fake_profile
        api.generate_group_message_text = fail_generate
        result = await api.preview_asset_group_message_ad(api.GroupChatAdPreviewPayload(
            prompt="Generate copy",
            messages=["Hi"],
        ))
        self.assertFalse(result["ok"])
        self.assertIsNone(result["profile"])
        self.assertTrue(result["license_blocked"])
        self.assertEqual(result["message"], "quota exhausted")
        self.assertEqual(result["ai_usage"], {"remaining": 0})


if __name__ == "__main__":
    unittest.main()
