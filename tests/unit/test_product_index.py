from pathlib import Path
from types import SimpleNamespace

from pydantic import SecretStr

from video_director.db import Database
from video_director.catalog import ProductDimensions
from video_director.models import ProductAnalysis
from video_director.product_index import ProductVectorIndex, VectorHit
from video_director.providers.openai_provider import OpenAIProvider
from video_director.repos import ProductRepository
from video_director.config import Settings


class FakeEmbedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.texts.extend(texts)
        return [[1.0, 0.0, 0.0] for _ in texts]


class FakeTransport:
    def __init__(self) -> None:
        self.points: dict[str, dict[str, object]] = {"stale": {}}
        self.reset_calls = 0

    def reset(self, vector_size: int) -> None:
        assert vector_size == 3
        self.reset_calls += 1
        self.points.clear()

    def upsert(self, product_id: str, vector: list[float], payload: dict[str, object]) -> None:
        self.points[product_id] = payload

    def search(self, vector: list[float], limit: int) -> list[VectorHit]:
        return [VectorHit(product_id=key, score=0.9) for key in list(self.points)[:limit]]


def analysis() -> ProductAnalysis:
    return ProductAnalysis(
        dimensions={"length": 25, "width": 8, "height": 10, "unit": "cm"},
        scale_constraints=["人物手持时保持约25厘米长度的真实比例"],
        category="dryer",
        use_cases=["travel"],
        shape_and_structure=["compact"],
        colors_and_materials=["pink"],
        brand_text=["ORIGO"],
        identifying_parts=["handle"],
        allowed_selling_points=["portable"],
        forbidden_claims=["silent"],
        appearance_lock="Preserve the visible product identity and proportions.",
    )


def test_rebuild_indexes_only_confirmed_skus_and_removes_stale_points(tmp_path: Path) -> None:
    database = Database(tmp_path / "app.db")
    database.migrate()
    products = ProductRepository(database)
    product_id = products.create(
        "Pink Dryer",
        "",
        sku="HD-PINK-01",
        family_name="Portable Dryer",
        brand="ORIGO",
        model_number="HD01",
        color="Pink",
        family_selling_points=["便携"],
        family_forbidden_claims=["禁止编造功率"],
    )
    products.replace_aliases(product_id, ["PINK-DRYER"])
    products.set_dimensions(product_id, ProductDimensions(length=25, width=8, height=10, unit="cm"))
    products.save_analysis(product_id, analysis())
    products.confirm(product_id)
    products.create("Legacy Product", "")
    embedder = FakeEmbedder()
    transport = FakeTransport()

    indexed = ProductVectorIndex(products, embedder, transport, vector_size=3).rebuild()

    assert indexed == 1
    assert transport.reset_calls == 1
    assert list(transport.points) == [product_id]
    assert transport.points[product_id]["sku"] == "HD-PINK-01"
    assert "PINK-DRYER" in embedder.texts[0]
    assert "禁止编造功率" in embedder.texts[0]
    assert products.get(product_id)["index_status"] == "current"


def test_openai_embedder_uses_configured_model_and_dimensions(tmp_path: Path) -> None:
    calls: list[dict[str, object]] = []

    class Embeddings:
        def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                data=[
                    SimpleNamespace(index=1, embedding=[0.0, 1.0, 0.0]),
                    SimpleNamespace(index=0, embedding=[1.0, 0.0, 0.0]),
                ]
            )

    client = SimpleNamespace(embeddings=Embeddings())
    settings = Settings(
        data_dir=tmp_path,
        openai_api_key=SecretStr("test"),
        ark_api_key=SecretStr("test"),
        embedding_model="text-embedding-3-small",
        embedding_vector_size=3,
        _env_file=None,
    )

    vectors = OpenAIProvider(settings, client=client).embed(["first", "second"])

    assert vectors == [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    assert calls == [
        {
            "input": ["first", "second"],
            "model": "text-embedding-3-small",
            "dimensions": 3,
            "encoding_format": "float",
        }
    ]
