import json
from pathlib import Path

from video_director.catalog import ProductDimensions
from video_director.dimension_profiles import selection_from_stored
from video_director.models import ProductAnalysis

PRODUCT_RULES = """只分析图片中可见事实和用户明确提供的资料，所有供用户审核的说明默认使用简体中文。
JSON 字段结构保持 Schema 不变。category、use_cases、shape_and_structure、
colors_and_materials、identifying_parts、allowed_selling_points、forbidden_claims 和
appearance_lock 的所有说明必须使用简体中文，不得输出英文说明句。
品牌、型号和图片中可见文字保留原文，尺寸单位也保留原值。
不得编造容量、认证、防漏、保温、医疗效果、材质或功能。
allowed_selling_points 只能包含图片、用户事实或已确认资料可支持的卖点；
不确定或不可支持的内容写入 forbidden_claims。
保持可见外形、比例、颜色、部件、包装和原有品牌文字。
尺寸标签必须使用输入中的中文语义，不得擅自改回长、宽、高。"""


class ProductService:
    def __init__(self, products, openai_provider) -> None:
        self.products = products
        self.openai = openai_provider

    def analyze(self, product_id: str, image_paths: list[Path]) -> ProductAnalysis:
        product = self.products.get(product_id)
        if not self.products.has_dimensions(product_id):
            raise ValueError("请先填写产品长、宽、高和单位")
        dimensions = ProductDimensions(
            length=product["dimension_length"],
            width=product["dimension_width"],
            height=product["dimension_height"],
            unit=product["dimension_unit"],
        )
        try:
            labels = tuple(json.loads(str(product.get("dimension_labels_json") or "[]")))
        except json.JSONDecodeError:
            labels = ("长", "宽", "高")
        selection = selection_from_stored(
            dimensions,
            str(product.get("dimension_profile") or "standard"),
            labels,  # type: ignore[arg-type]
            str(product.get("dimension_notes") or ""),
        )
        result = self.openai.structured(
            ProductAnalysis,
            PRODUCT_RULES,
            f"产品名称：{product['name']}\n用户事实与禁用声明：{product['user_notes']}\n"
            f"产品尺寸（权威事实，数值原样返回）：{selection.summary}\n"
            f"比例约束：{selection.scale_constraint}",
            image_paths,
        )
        if result.dimensions != dimensions:
            raise ValueError("AI 返回的产品尺寸与用户填写不一致")
        result = result.model_copy(update={"scale_constraints": [selection.scale_constraint]})
        self.products.save_analysis(product_id, result)
        return result
