from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import aiosqlite


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import db as app_db
from app import prompt_templates


def test_prompt_template_draft_publish_and_rollback(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "prompt-templates.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        items = await prompt_templates.list_prompt_templates("zh-CN")
        assert len(items) == len(prompt_templates.SCENARIOS)
        template = next(item for item in items if item["scenario_key"] == "group_engagement")
        natural = next(item for item in items if item["scenario_key"] == "group_engagement_natural")
        proactive = next(item for item in items if item["scenario_key"] == "group_engagement_proactive")
        assert template["published_version"] == 1
        assert template["has_unpublished_changes"] is False
        assert template["draft_template"] != "{{base_prompt}}"
        assert "群组互动决策器" in template["draft_template"]
        assert "{{base_prompt}}" in template["draft_template"]
        assert "账号人设" in natural["draft_template"]
        assert "不要求话题与业务知识相关" in natural["draft_template"]
        assert "产品提及开关" in natural["draft_template"]
        assert "risk_level" in proactive["output_contract"]
        assert "knowledge_grounded" in proactive["output_contract"]
        expected_persona_keys = list(prompt_templates.PERSONA_RUNTIME_KEYS)
        for group_template in (template, natural, proactive):
            schema = group_template["runtime_context_schema"]
            assert schema["injection_variable"] == "base_prompt"
            assert [field["key"] for field in schema["persona_fields"]] == expected_persona_keys
            assert "产品提及开关" in group_template["draft_template"]
            assert "最高优先级" in group_template["draft_template"]
            assert "禁止行为" in group_template["draft_template"]
            assert "特殊限制" in group_template["draft_template"]

        group_message = next(item for item in items if item["scenario_key"] == "group_message")
        assert "runtime_context_schema" not in group_message

        invalid = await prompt_templates.update_prompt_template_draft(template["id"], "没有基础变量")
        assert invalid["ok"] is False
        assert "{{base_prompt}}" in invalid["message"]

        saved = await prompt_templates.update_prompt_template_draft(template["id"], "管理员规则 A\n{{base_prompt}}")
        assert saved["ok"] is True
        before_publish = await prompt_templates.render_prompt_for_scenario("group_engagement", "BASE", language="zh-CN")
        assert "管理员规则 A" not in before_publish

        published = await prompt_templates.publish_prompt_template(template["id"])
        assert published["ok"] is True
        assert published["item"]["published_version"] == 2
        after_publish = await prompt_templates.render_prompt_for_scenario("group_engagement", "BASE", language="zh-CN")
        assert "管理员规则 A\nBASE" in after_publish
        assert "系统保护协议" in after_publish

        await prompt_templates.update_prompt_template_draft(template["id"], "管理员规则 B\n{{base_prompt}}")
        second_publish = await prompt_templates.publish_prompt_template(template["id"])
        assert second_publish["item"]["published_version"] == 3

        rolled_back = await prompt_templates.rollback_prompt_template(template["id"], 2)
        assert rolled_back["ok"] is True
        assert rolled_back["item"]["published_version"] == 4
        rendered = await prompt_templates.render_prompt_for_scenario("group_engagement", "BASE", language="zh-CN")
        assert "管理员规则 A" in rendered
        assert "管理员规则 B" not in rendered
        versions = await prompt_templates.list_prompt_template_versions(template["id"])
        assert [item["version"] for item in versions] == [4, 3, 2, 1]

    asyncio.run(run_test())


def test_prompt_template_language_and_preview(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "prompt-language.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        english = await prompt_templates.list_prompt_templates("en-US")
        group_message = next(item for item in english if item["scenario_key"] == "group_message")
        group_templates = [item for item in english if item["scenario_key"] in prompt_templates.GROUP_ENGAGEMENT_SCENARIOS]
        assert len(group_templates) == 3
        for item in group_templates:
            assert "product-mention switch has highest priority" in item["draft_template"]
            assert "prohibited behaviors" in item["draft_template"]
            assert "special restrictions" in item["draft_template"]
            assert "AI customer service" not in item["draft_template"]
        await prompt_templates.update_prompt_template_draft(group_message["id"], "English admin rule\n{{base_prompt}}\nScenario={{scenario}}")
        preview = await prompt_templates.preview_prompt_template(group_message["id"], "Generate one message")
        assert preview["ok"] is True
        assert "English admin rule" in preview["rendered_prompt"]
        assert "Scenario=group_message" in preview["rendered_prompt"]
        assert "Generate one message" in preview["rendered_prompt"]

    asyncio.run(run_test())


def test_wrapper_only_defaults_are_migrated_without_overwriting_admin_content(monkeypatch, tmp_path):
    async def run_test():
        db_path = tmp_path / "prompt-migration.sqlite3"
        monkeypatch.setattr(app_db, "DATA_DIR", tmp_path)
        monkeypatch.setattr(app_db, "DB_PATH", db_path)
        await app_db.initialize_database()

        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                "SELECT id FROM ai_prompt_templates WHERE scenario_key = 'group_engagement' AND language = 'zh-CN'"
            )
            migration_id = int((await cursor.fetchone())[0])
            await cursor.close()
            cursor = await db.execute(
                "SELECT id FROM ai_prompt_templates WHERE scenario_key = 'account_nurture' AND language = 'zh-CN'"
            )
            custom_id = int((await cursor.fetchone())[0])
            await cursor.close()
            cursor = await db.execute(
                "SELECT id FROM ai_prompt_templates WHERE scenario_key = 'group_engagement_natural' AND language = 'zh-CN'"
            )
            custom_group_id = int((await cursor.fetchone())[0])
            await cursor.close()
            await db.execute(
                "UPDATE ai_prompt_templates SET draft_template = ?, published_template = ?, published_version = 1 WHERE id = ?",
                ("{{base_prompt}}", "{{base_prompt}}", migration_id),
            )
            await db.execute(
                "UPDATE ai_prompt_template_versions SET template_text = ? WHERE template_id = ? AND version = 1",
                ("{{base_prompt}}", migration_id),
            )
            custom = "管理员自定义角色\n{{base_prompt}}"
            await db.execute(
                "UPDATE ai_prompt_templates SET draft_template = ?, published_template = ?, published_version = 1 WHERE id = ?",
                (custom, custom, custom_id),
            )
            custom_group = "管理员自定义群互动规则\n{{base_prompt}}"
            await db.execute(
                "UPDATE ai_prompt_templates SET draft_template = ?, published_template = ?, published_version = 1 WHERE id = ?",
                (custom_group, custom_group, custom_group_id),
            )
            await db.commit()

            await prompt_templates.ensure_default_prompt_templates(db)
            await db.commit()

            cursor = await db.execute(
                "SELECT draft_template, published_template FROM ai_prompt_templates WHERE id = ?",
                (migration_id,),
            )
            migrated = await cursor.fetchone()
            await cursor.close()
            assert migrated[0] != "{{base_prompt}}"
            assert "群组互动决策器" in migrated[0]
            assert migrated[1] == migrated[0]

            cursor = await db.execute(
                "SELECT template_text FROM ai_prompt_template_versions WHERE template_id = ? AND version = 1",
                (migration_id,),
            )
            assert "群组互动决策器" in str((await cursor.fetchone())[0])
            await cursor.close()

            cursor = await db.execute(
                "SELECT draft_template, published_template FROM ai_prompt_templates WHERE id = ?",
                (custom_id,),
            )
            preserved = await cursor.fetchone()
            await cursor.close()
            assert preserved == (custom, custom)

            cursor = await db.execute(
                "SELECT draft_template, published_template FROM ai_prompt_templates WHERE id = ?",
                (custom_group_id,),
            )
            preserved_group = await cursor.fetchone()
            await cursor.close()
            assert preserved_group == (custom_group, custom_group)

        await prompt_templates.update_prompt_template_draft(migration_id, "临时修改\n{{base_prompt}}")
        reset = await prompt_templates.reset_prompt_template_draft(migration_id)
        assert reset["ok"] is True
        assert reset["item"]["draft_template"] != "{{base_prompt}}"
        assert "群组互动决策器" in reset["item"]["draft_template"]

    asyncio.run(run_test())
