from video_director.models import CreativePlan, ProductAnalysis, Storyboard

FIXED_RULES = (
    "The story takes place in Malaysia.",
    "All spoken dialogue is natural conversational Bahasa Melayu used in Malaysia.",
    "Generate dialogue, ambience, sound effects and music, but no subtitles, titles, "
    "stickers, captions, corner labels or watermarks.",
    "Preserve existing physical product text; do not add new screen text.",
    "Shots 1 and 2 must not show the target product. The target product first appears in shot 3.",
    "The cartoon production board guides continuity; the final video is realistic live action.",
)


def compile_board_prompt(plan: CreativePlan, product: ProductAnalysis) -> str:
    return "\n".join(
        [
            "Create a 16:9 professional production board with cartoon people and a 3x3 layout.",
            f"Theme: {plan.theme}",
            f"Plot: {plan.plot}",
            f"Protagonist: {plan.protagonist}",
            f"Locations: {', '.join(plan.locations)}",
            f"Style: {plan.film_style}",
            f"Product lock: {product.appearance_lock}",
        ]
    )


def compile_seedance_prompt(
    storyboard: Storyboard,
    product: ProductAnalysis,
    creative_request: str,
) -> str:
    lines = [
        f"Creative preference: {creative_request}",
        f"Product lock: {product.appearance_lock}",
    ]
    lines.extend(f"Forbidden claim: {claim}" for claim in product.forbidden_claims)
    for shot in storyboard.shots:
        lines.append(
            f"Shot {shot.number} {shot.start_seconds:.1f}-{shot.end_seconds:.1f}s: "
            f"{shot.framing}; {shot.action}; {shot.camera_move}; "
            f"dialogue={shot.dialogue_ms_my}; sound={shot.sound}; "
            f"assets={','.join(shot.asset_aliases)}"
        )
    lines.extend(FIXED_RULES)
    return "\n".join(lines)
