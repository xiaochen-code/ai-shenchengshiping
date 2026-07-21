from pathlib import Path

from video_director.catalog import ProductDimensions
from video_director.models import ProductAnalysis

PRODUCT_RULES = """Analyze only visible facts and explicit user notes.
Never invent capacity, certifications, leak resistance, insulation, medical effects,
materials or functions. Put uncertain claims in forbidden_claims. Preserve visible shape,
proportions, colors, parts, packaging and existing brand text in appearance_lock."""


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
        size = f"{dimensions.length:g} × {dimensions.width:g} × {dimensions.height:g} {dimensions.unit}"
        result = self.openai.structured(
            ProductAnalysis,
            PRODUCT_RULES,
            f"Product name: {product['name']}\nUser notes: {product['user_notes']}\n"
            f"Product dimensions (authoritative; return unchanged): {size}",
            image_paths,
        )
        if result.dimensions != dimensions:
            raise ValueError("AI 返回的产品尺寸与用户填写不一致")
        self.products.save_analysis(product_id, result)
        return result
