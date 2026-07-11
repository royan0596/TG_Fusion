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


if __name__ == "__main__":
    unittest.main()
