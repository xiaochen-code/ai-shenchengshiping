from pathlib import Path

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
        result = self.openai.structured(
            ProductAnalysis,
            PRODUCT_RULES,
            f"Product name: {product['name']}\nUser notes: {product['user_notes']}",
            image_paths,
        )
        self.products.save_analysis(product_id, result)
        return result
