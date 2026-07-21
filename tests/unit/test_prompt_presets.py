from unittest.mock import ANY

import pytest

from video_director.prompt_presets import PromptPresetRepository


def test_prompt_preset_soft_delete_allows_recreation(local_system) -> None:
    repo = PromptPresetRepository(local_system.services.db)
    first = repo.remember("character", "主角", " 穆斯林卡通女性 ")
    assert repo.remember("character", "重复", "穆斯林卡通女性") == first
    repo.delete(first)
    assert repo.remember("character", "主角 2", "穆斯林卡通女性") != first


def test_prompt_preset_lists_active_values_and_rejects_blanks(local_system) -> None:
    repo = PromptPresetRepository(local_system.services.db)
    preset_id = repo.remember("scene", "棚拍", "  纯色背景  ")

    assert repo.list_active("scene") == [
        {
            "id": preset_id,
            "kind": "scene",
            "label": "棚拍",
            "value": "纯色背景",
            "created_at": ANY,
            "last_used_at": ANY,
            "deleted_at": None,
        }
    ]
    with pytest.raises(ValueError, match="blank"):
        repo.remember("scene", "空白", "  \t ")
