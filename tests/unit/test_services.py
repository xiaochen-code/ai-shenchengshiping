from video_director.models import ProductAnalysis
from video_director.services import ProductService


class FakeProducts:
    def __init__(self):
        self.saved = None

    def get(self, product_id):
        return {
            "id": product_id,
            "name": "B3",
            "user_notes": "不得编造密封性",
            "dimension_length": 10,
            "dimension_width": 10,
            "dimension_height": 5,
            "dimension_unit": "cm",
            "dimension_profile": "round",
            "dimension_labels_json": '["直径","直径","高度"]',
            "dimension_notes": "",
        }

    def has_dimensions(self, product_id):
        return True

    def save_analysis(self, product_id, analysis):
        self.saved = analysis


class FakeOpenAI:
    def structured(self, schema_type, instructions, text, image_paths):
        self.instructions = instructions
        self.text = text
        return ProductAnalysis(
            dimensions={"length": 10, "width": 10, "height": 5, "unit": "cm"},
            scale_constraints=["model supplied text"],
            category="食品容器",
            use_cases=["收纳食物"],
            shape_and_structure=["圆形盒体"],
            colors_and_materials=["银色金属"],
            brand_text=["B3"],
            identifying_parts=["上盖"],
            allowed_selling_points=["分离式上盖"],
            forbidden_claims=["不得声称完全密封"],
            appearance_lock="保持圆形银色盒体、上盖、材质和原始外观比例完全一致。",
        )


def test_analysis_prompt_is_chinese_and_uses_semantic_dimensions():
    products = FakeProducts()
    provider = FakeOpenAI()

    result = ProductService(products, provider).analyze("p1", [])

    assert "默认使用简体中文" in provider.instructions
    assert "品牌、型号和图片中可见文字保留原文" in provider.instructions
    assert "圆形产品：直径 10 cm，高度 5 cm" in provider.text
    assert result.scale_constraints == [
        "圆形产品：直径 10 cm，高度 5 cm；人物手持和场景比例必须遵守该尺寸。"
    ]
