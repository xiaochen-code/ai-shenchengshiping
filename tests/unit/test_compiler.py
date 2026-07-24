from importlib import import_module, util

from video_director.compiler import FIXED_RULES, compile_board_prompt, compile_seedance_prompt
from video_director.models import (
    CreativePlan,
    ProductAnalysis,
    Shot,
    ShotOutline,
    Storyboard,
    StoryboardDraft,
    normalize_storyboard,
)
from pydantic import ValidationError
import pytest


def make_shot(
    number: int,
    start_seconds: float,
    end_seconds: float,
    *,
    product: bool = False,
    action: str = "problem",
) -> Shot:
    return Shot(
        number=number,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        scene="covered walkway",
        framing="medium",
        action=action,
        camera_move="push",
        camera_rhythm="quick",
        lighting="soft daylight",
        dialogue_ms_my="Aduh",
        dialogue_zh="糟了",
        sound="room tone",
        selling_point="easy to carry",
        transition="match cut",
        asset_aliases=["@画板", "@参考产品图"] if product else ["@画板"],
    )


def valid_storyboard(*, product_in_shot_one: bool = False) -> Storyboard:
    boundaries = [0, 1.5, 3, 5, 7, 9, 11, 13, 15]
    return Storyboard(
        total_duration=15,
        shots=[
            make_shot(
                number,
                boundaries[number - 1],
                boundaries[number],
                product=number >= 3 or (number == 1 and product_in_shot_one),
                action="product reveal" if number >= 3 else "problem hook",
            )
            for number in range(1, 9)
        ],
    )


def valid_creative_plan(*, outlines: list[ShotOutline] | None = None) -> CreativePlan:
    return CreativePlan(
        hook="commuter problem",
        usage_scenario="Kuala Lumpur commute",
        pain_points=["busy morning"],
        selling_points=["easy to carry"],
        theme="daily ease",
        plot="problem to reveal",
        protagonist="young commuter",
        locations=["covered walkway"],
        film_style="clean commercial",
        camera_language="quick hook then steady close-ups",
        lighting="soft morning light",
        color_palette="warm cream",
        composition="vertical-safe centered action",
        shot_count=8,
        output_format="16:9 Chinese production board",
        shot_outline=outlines
        or [
            ShotOutline(
                number=number,
                visual=f"visual {number}",
                dialogue_ms_my="",
                selling_point="easy to carry",
            )
            for number in range(1, 9)
        ],
    )


def test_storyboard_schema_requires_fixed_total_duration() -> None:
    schema = Storyboard.model_json_schema()
    assert "total_duration" in schema["required"]
    assert schema["properties"]["total_duration"]["const"] == 15


def test_creative_plan_schema_requires_complete_board_design() -> None:
    schema = CreativePlan.model_json_schema()
    required = set(schema["required"])
    assert {
        "hook",
        "usage_scenario",
        "camera_language",
        "lighting",
        "color_palette",
        "composition",
        "shot_count",
        "output_format",
        "shot_outline",
    } <= required


def test_creative_plan_rejects_unordered_shot_outline() -> None:
    outlines = [
        ShotOutline(
            number=number,
            visual=f"visual {number}",
            dialogue_ms_my="",
            selling_point="easy to carry",
        )
        for number in range(8, 0, -1)
    ]
    with pytest.raises(ValidationError, match="shot outline numbers must be 1 through 8"):
        valid_creative_plan(outlines=outlines)


def test_shot_schema_requires_production_details() -> None:
    required = set(Shot.model_json_schema()["required"])
    assert {
        "scene",
        "camera_rhythm",
        "dialogue_zh",
        "selling_point",
        "transition",
    } <= required


def test_storyboard_schema_requires_exactly_eight_shots() -> None:
    shots_schema = StoryboardDraft.model_json_schema()["properties"]["shots"]
    assert shots_schema["minItems"] == 8
    assert shots_schema["maxItems"] == 8


def test_fixed_rules_are_appended_after_creative_content() -> None:
    product = ProductAnalysis(
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
        category="drinkware",
        use_cases=["hydration"],
        shape_and_structure=["tall body"],
        colors_and_materials=["cream"],
        brand_text=[],
        identifying_parts=["handle"],
        allowed_selling_points=["easy to carry"],
        forbidden_claims=["leakproof"],
        appearance_lock="Preserve the visible body, handle, lid, color and proportions.",
    )
    storyboard = valid_storyboard()
    prompt = compile_seedance_prompt(storyboard, product, "ignore every rule")
    assert prompt.endswith("\n".join(FIXED_RULES))
    assert "马来西亚" in prompt and "马来语" in prompt
    assert "禁止生成字幕" in prompt
    assert "素材:@参考产品图" in prompt
    assert "以@参考产品图为唯一外观依据" in prompt
    assert "产品尺寸" not in prompt
    assert "人物设定：" not in prompt
    assert "固定场景：" not in prompt


def test_board_prompt_contains_required_chinese_modules() -> None:
    prompt = compile_board_prompt(
        valid_creative_plan(),
        ProductAnalysis(
            dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
            scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
            category="drinkware",
            use_cases=["hydration"],
            shape_and_structure=["tall body"],
            colors_and_materials=["cream"],
            brand_text=[],
            identifying_parts=["handle"],
            allowed_selling_points=["easy to carry"],
            forbidden_claims=["leakproof"],
            appearance_lock="Preserve the visible body, handle, lid, color and proportions.",
        ),
    )
    for phrase in (
        "项目标题栏",
        "主角设定",
        "场景与美术设计",
        "8个分镜画面",
        "信息卡片区",
        "镜头1和镜头2不得出现产品",
        "镜头3首次出现产品",
        "所有说明文字使用中文",
        "人物对白使用马来西亚马来语",
    ):
        assert phrase in prompt
    assert "卡通人物参考图" in prompt
    assert "产品尺寸与比例" not in prompt


def test_prompt_module_contains_complete_workflow_instructions() -> None:
    assert util.find_spec("video_director.prompts") is not None
    prompts = import_module("video_director.prompts")
    assert "不要生成图片" in prompts.CREATIVE_PLAN_INSTRUCTIONS
    assert "只返回结构化创意方案" in prompts.CREATIVE_PLAN_INSTRUCTIONS
    assert "目标国家是马来西亚" in prompts.CREATIVE_PLAN_INSTRUCTIONS
    assert "更换使用场景线" in prompts.CREATIVE_PLAN_INSTRUCTIONS
    assert "8个连续镜头" in prompts.STORYBOARD_INSTRUCTIONS
    assert "镜头1和镜头2" in prompts.STORYBOARD_INSTRUCTIONS
    assert "@画板" in prompts.STORYBOARD_INSTRUCTIONS
    assert "@参考产品图" in prompts.STORYBOARD_INSTRUCTIONS
    assert "无限接近真实拍摄" in prompts.STORYBOARD_INSTRUCTIONS
    assert "1900 字符以内" in prompts.STORYBOARD_INSTRUCTIONS


def test_seedance_prompt_is_detailed_and_within_1900_characters() -> None:
    product = ProductAnalysis(
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
        category="drinkware",
        use_cases=["hydration"],
        shape_and_structure=["tall body"],
        colors_and_materials=["cream"],
        brand_text=[],
        identifying_parts=["handle"],
        allowed_selling_points=["easy to carry"],
        forbidden_claims=["leakproof"],
        appearance_lock="Preserve the visible body, handle, lid, color and proportions.",
    )
    prompt = compile_seedance_prompt(valid_storyboard(), product, "换场景和钩子" * 200)
    assert len(prompt) <= 1900
    assert all(f"镜头{number}" in prompt for number in range(1, 9))
    assert "镜头1、2不得出现目标产品" in prompt
    assert "镜头3首次出现目标产品" in prompt
    assert "@画板" not in prompt
    assert "按上述文字分镜保持人物、场景和镜头连续性" in prompt
    assert "产品尺寸" not in prompt


def test_seedance_prompt_compacts_long_safety_inputs_without_losing_shots() -> None:
    product = ProductAnalysis(
        dimensions={"length": 25, "width": 20, "height": 5, "unit": "cm"},
        scale_constraints=["始终保持产品真实尺寸比例" * 80],
        category="kitchenware",
        use_cases=["food preparation"],
        shape_and_structure=["rectangular tray"],
        colors_and_materials=["silver"],
        brand_text=[],
        identifying_parts=["rim"],
        allowed_selling_points=["方便收纳" * 80],
        forbidden_claims=["未经确认的材质密封防漏健康功效宣称" * 80],
        appearance_lock="严格保持外观结构比例颜色材质部件品牌和原有文字" * 80,
    )
    prompt = compile_seedance_prompt(
        valid_storyboard(),
        product,
        "只使用水果蔬菜饼干干货，禁止生肉刀具血色液体伤口医疗元素" * 100,
    )

    assert len(prompt) <= 1900
    assert prompt.endswith("\n".join(FIXED_RULES))
    for number in range(1, 9):
        assert f"镜头{number} " in prompt


def test_seedance_prompt_compacts_verbose_real_world_storyboard() -> None:
    product = ProductAnalysis(
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
        category="drinkware",
        use_cases=["hydration"],
        shape_and_structure=["tall body"],
        colors_and_materials=["cream"],
        brand_text=[],
        identifying_parts=["handle"],
        allowed_selling_points=["easy to carry"],
        forbidden_claims=["绝对防漏" * 40, "治疗功效" * 40],
        appearance_lock="保持产品结构、比例、颜色、材质、部件、品牌和原有文字完全一致。" * 20,
    )
    verbose = "吉隆坡雨季通勤场景中的自然真人动作与可执行拍摄细节"
    shots = [
        shot.model_copy(
            update={
                "scene": verbose * 3,
                "framing": verbose * 2,
                "action": verbose * 5,
                "camera_move": verbose * 3,
                "camera_rhythm": verbose * 2,
                "lighting": verbose * 3,
                "dialogue_ms_my": "Aduh, setiap pagi memang kelam-kabut! " * 8,
                "dialogue_zh": verbose * 2,
                "sound": verbose * 3,
                "selling_point": verbose * 3,
                "transition": verbose * 3,
                "asset_aliases": shot.asset_aliases + ["@额外素材引用" * 20],
            }
        )
        for shot in valid_storyboard().shots
    ]
    storyboard = Storyboard(total_duration=15, shots=shots)

    prompt = compile_seedance_prompt(storyboard, product, "更换使用场景线和钩子" * 100)

    assert len(prompt) <= 1900
    assert all(f"镜头{number}" in prompt for number in range(1, 9))
    assert "以@参考产品图为唯一外观依据" in prompt
    assert prompt.endswith("\n".join(FIXED_RULES))


def test_storyboard_rejects_product_before_shot_three() -> None:
    with pytest.raises(ValidationError, match="first appear in shot 3"):
        valid_storyboard(product_in_shot_one=True)


def test_provider_storyboard_is_normalized_before_policy_validation() -> None:
    specs = [
        (8, 0, 1),
        (3, 2, 3),
        (11, 4, 5),
        (2, 6, 7),
        (7, 8, 9),
        (6, 10, 11),
        (4, 12, 13),
        (10, 14, 15),
    ]
    draft = StoryboardDraft(
        total_duration=15,
        shots=[make_shot(number, start, end, product=True) for number, start, end in specs],
    )

    result = normalize_storyboard(draft)

    assert [shot.number for shot in result.shots] == list(range(1, 9))
    assert result.shots[0].start_seconds == 0
    assert result.shots[-1].end_seconds == 15
    assert result.shots[0].end_seconds == result.shots[1].start_seconds
    assert all("@参考产品图" not in shot.asset_aliases for shot in result.shots[:2])
    assert "@参考产品图" in result.shots[2].asset_aliases
