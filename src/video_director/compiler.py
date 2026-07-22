from video_director.models import CreativePlan, ProductAnalysis, Storyboard

FIXED_RULES = (
    "固定规则：故事发生在马来西亚，人物说自然口语化的马来西亚马来语。",
    "镜头1、2不得出现目标产品；镜头3首次出现目标产品。",
    "最终视频为9:16 TikTok竖屏、真人实拍质感，按上述文字分镜保持人物、场景和镜头连续性。",
    "人物使用真人中景、侧面、肩后、半身裁切和手部操作；允许自然说话和微笑，但禁止眼睛、五官或正脸大特写以及证件照式构图。",
    "生成对白、环境声、音效和音乐；禁止生成字幕、标题、贴纸、角标、信息条或水印。",
    "以@产品图为唯一外观依据，保持结构、比例、颜色、材质、部件、品牌和原有文字。",
    "不得添加新的屏幕文字，不得使用禁用宣称。",
)

REFERENCE_RULES = (
    "画板已转为下述文字分镜；人物、服装、场景、光影和镜头连续性按文字执行。",
    "唯一输入参考图为@产品图，产品外观与比例必须一致。",
)

MAX_VIDEO_PROMPT_CHARS = 1900

_DEFAULT_VIDEO_LIMITS = {
    "creative": 48,
    "character": 72,
    "fixed_scene": 72,
    "appearance": 150,
    "scale": 90,
    "allowed": 72,
    "forbidden": 64,
    "scene": 12,
    "framing": 8,
    "action": 28,
    "camera_move": 12,
    "camera_rhythm": 8,
    "lighting": 12,
    "dialogue_ms_my": 24,
    "dialogue_zh": 12,
    "sound": 16,
    "transition": 10,
    "selling_point": 16,
    "asset_aliases": 32,
}

_TIGHT_VIDEO_LIMITS = {
    "creative": 32,
    "character": 48,
    "fixed_scene": 48,
    "appearance": 80,
    "scale": 50,
    "allowed": 42,
    "forbidden": 36,
    "scene": 9,
    "framing": 5,
    "action": 18,
    "camera_move": 7,
    "camera_rhythm": 4,
    "lighting": 7,
    "dialogue_ms_my": 22,
    "dialogue_zh": 6,
    "sound": 5,
    "transition": 5,
    "selling_point": 10,
    "asset_aliases": 16,
}


def _compact(value: str, limit: int) -> str:
    compact = " ".join(value.split())
    return compact if len(compact) <= limit else compact[: limit - 1] + "…"


def _character_constraint(value: str, limit: int) -> str:
    compact = " ".join(value.split())
    if len(compact) <= limit:
        return compact
    markers = (
        "30至40岁",
        "马来西亚",
        "成年女性",
        "头巾",
        "端庄",
        "面容成熟自然",
        "真人",
        "电商广告摄影",
    )
    required = "、".join(marker for marker in markers if marker in compact)
    suffix = f"；人物要点：{required}" if required else ""
    head_limit = max(1, limit - len(suffix) - 1)
    return f"{compact[:head_limit]}…{suffix}"


def compile_board_prompt(
    plan: CreativePlan,
    product: ProductAnalysis,
    *,
    fixed_scene_prompt: str = "",
) -> str:
    protagonist = plan.protagonist.strip()
    if not protagonist:
        raise RuntimeError("creative plan protagonist missing")
    dimensions = product.dimensions
    lines = [
        "【任务】根据输入的产品原图，生成一张16:9电影级画板/分镜脚本板/影视项目提案板。",
        "【重要】这不是普通海报，也不是单张产品图，而是一张完整、专业、真实可拍的画板。",
        f"【产品外观锁定】输入的产品原图是唯一外观依据。{product.appearance_lock}",
        f"【产品尺寸与比例】{dimensions.length:g}×{dimensions.width:g}×{dimensions.height:g}{dimensions.unit}；{'；'.join(product.scale_constraints)}",
        "不得改色、改形、改变结构比例、材质、包装、部件数量、品牌标识或可见文字；不得用相似产品替代。",
        "【市场与语言】目标国家：马来西亚。所有说明文字使用中文；人物对白使用马来西亚马来语。",
        f"【前三秒钩子】{plan.hook}",
        f"【新使用场景线】{plan.usage_scenario}",
        f"【用户痛点】{'；'.join(plan.pain_points)}",
        f"【产品卖点】{'；'.join(plan.selling_points)}",
        f"【已确认可用卖点】{'；'.join(product.allowed_selling_points)}",
        f"【禁止宣称】{'；'.join(product.forbidden_claims) or '无'}",
        f"【主题/剧情】{plan.theme}；{plan.plot}",
        f"【主角设定】{protagonist}",
        f"【场景】{'；'.join(plan.locations)}",
        f"【电影类型】{plan.film_style}",
        f"【镜头语言】{plan.camera_language}",
        f"【光影】{plan.lighting}",
        f"【色调】{plan.color_palette}",
        f"【构图】{plan.composition}",
        "【8个分镜画面】每个镜头必须有独立画面缩略图，并清楚标注“镜头1”至“镜头8”。",
    ]
    if fixed_scene_prompt.strip():
        lines.insert(8, f"【固定场景】{fixed_scene_prompt.strip()}。保持主要环境一致，可改变机位、构图和人物动作。")
    lines.extend(
        f"镜头{shot.number}｜画面：{shot.visual}｜对白：{shot.dialogue_ms_my or '无'}｜卖点：{shot.selling_point}"
        for shot in plan.shot_outline
    )
    lines.extend(
        [
            "【产品登场规则】镜头1和镜头2不得出现产品、包装、轮廓、品牌文字或可识别替代物；镜头3首次出现产品。",
            "【画板结构】顶部为项目标题栏；左侧为主角设定，展示真人写实商业广告人物设定；中间为场景与美术设计，展示环境参考图、氛围图和简单平面示意；右侧为8个分镜画面；底部为信息卡片区。",
            "【信息卡片区】必须包含：主题/剧情、主角设定、场景、电影类型、镜头语言、光影、色调、构图、分镜数量、输出格式。",
            "【视觉风格】高级电影提案板、导演分镜感、production board感、图文混排、多模块网格化、大量清晰缩略图、真人写实商业广告分镜参考图、可读性强。",
            "【排版限制】所有栏目标题、镜头标签、说明和信息卡使用简洁中文；对白只写马来语。避免长段文字、乱码、重复模块和装饰性假文字。",
            "【输出】只输出一张完整画板图片，不输出纯文字说明，不拆成多张图。",
        ]
    )
    return "\n".join(lines)


def compile_seedance_prompt(
    storyboard: Storyboard,
    product: ProductAnalysis,
    creative_request: str,
    *,
    protagonist: str,
    fixed_scene_prompt: str = "",
) -> str:
    final_character = protagonist.strip()
    if not final_character:
        raise RuntimeError("creative plan protagonist missing")
    prompt = _render_seedance_prompt(
        storyboard,
        product,
        creative_request,
        final_character,
        fixed_scene_prompt,
        _DEFAULT_VIDEO_LIMITS,
    )
    if len(prompt) <= MAX_VIDEO_PROMPT_CHARS:
        return prompt

    prompt = _render_seedance_prompt(
        storyboard,
        product,
        creative_request,
        final_character,
        fixed_scene_prompt,
        _TIGHT_VIDEO_LIMITS,
    )
    if len(prompt) > MAX_VIDEO_PROMPT_CHARS:
        raise AssertionError("compact video prompt unexpectedly exceeds 1900 characters")
    return prompt


def _render_seedance_prompt(
    storyboard: Storyboard,
    product: ProductAnalysis,
    creative_request: str,
    protagonist: str,
    fixed_scene_prompt: str,
    limits: dict[str, int],
) -> str:
    lines = [
        f"创意偏好：{_compact(creative_request, limits['creative'])}",
        f"产品外观锁定：{_compact(product.appearance_lock, limits['appearance'])}",
        f"产品尺寸：{product.dimensions.length:g}×{product.dimensions.width:g}×{product.dimensions.height:g}{product.dimensions.unit}",
        f"产品尺寸与比例：{_compact('；'.join(product.scale_constraints), limits['scale'])}",
        f"允许卖点：{_compact('；'.join(product.allowed_selling_points), limits['allowed'])}",
    ]
    lines.extend(REFERENCE_RULES)
    lines.append(
        f"人物设定：{_character_constraint(protagonist, limits['character'])}；"
        "全片保持人物类型与造型一致"
    )
    if fixed_scene_prompt.strip():
        lines.append(f"固定场景：{_compact(fixed_scene_prompt, limits['fixed_scene'])}；保持主环境，可变化机位构图动作")
    if product.forbidden_claims:
        lines.append(
            f"禁用宣称：{_compact('；'.join(product.forbidden_claims), limits['forbidden'])}"
        )
    for shot in storyboard.shots:
        aliases = ",".join(alias for alias in shot.asset_aliases if alias != "@画板") or "无"
        lines.append(
            f"镜头{shot.number} {shot.start_seconds:g}-{shot.end_seconds:g}秒｜"
            f"场景:{_compact(shot.scene, limits['scene'])}/"
            f"{_compact(shot.framing, limits['framing'])}｜"
            f"画面:{_compact(shot.action, limits['action'])}｜"
            f"运镜:{_compact(shot.camera_move, limits['camera_move'])}/"
            f"{_compact(shot.camera_rhythm, limits['camera_rhythm'])}｜"
            f"光:{_compact(shot.lighting, limits['lighting'])}｜"
            f"对白:{_compact(shot.dialogue_ms_my, limits['dialogue_ms_my'])}"
            f"({_compact(shot.dialogue_zh, limits['dialogue_zh'])})｜"
            f"声音:{_compact(shot.sound, limits['sound'])}｜"
            f"转场:{_compact(shot.transition, limits['transition'])}｜"
            f"卖点:{_compact(shot.selling_point, limits['selling_point'])}｜"
            f"素材:{_compact(aliases, limits['asset_aliases'])}"
        )
    lines.extend(FIXED_RULES)
    return "\n".join(lines)
