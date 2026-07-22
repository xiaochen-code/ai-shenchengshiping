import json
from dataclasses import dataclass
from typing import Protocol

from qdrant_client import QdrantClient, models

from video_director.repos import ProductRepository


@dataclass(frozen=True)
class VectorHit:
    product_id: str
    score: float


class EmbeddingProvider(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class VectorTransport(Protocol):
    def reset(self, vector_size: int) -> None: ...
    def upsert(self, product_id: str, vector: list[float], payload: dict[str, object]) -> None: ...
    def search(self, vector: list[float], limit: int) -> list[VectorHit]: ...
    def delete(self, product_id: str) -> None: ...


class QdrantTransport:
    def __init__(self, client: QdrantClient, collection: str) -> None:
        self.client = client
        self.collection = collection

    def reset(self, vector_size: int) -> None:
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            collection_name=self.collection,
            vectors_config=models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
        )

    def upsert(self, product_id: str, vector: list[float], payload: dict[str, object]) -> None:
        self.client.upsert(
            collection_name=self.collection,
            wait=True,
            points=[models.PointStruct(id=product_id, vector=vector, payload=payload)],
        )

    def search(self, vector: list[float], limit: int) -> list[VectorHit]:
        response = self.client.query_points(
            collection_name=self.collection, query=vector, limit=limit, with_payload=True
        )
        return [VectorHit(product_id=str(point.id), score=float(point.score)) for point in response.points]

    def delete(self, product_id: str) -> None:
        self.client.delete(
            collection_name=self.collection,
            points_selector=models.PointIdsList(points=[product_id]),
            wait=True,
        )


class ProductVectorIndex:
    def __init__(self, products: ProductRepository, embedder: EmbeddingProvider, transport: VectorTransport, vector_size: int) -> None:
        self.products = products
        self.embedder = embedder
        self.transport = transport
        self.vector_size = vector_size

    @staticmethod
    def _text(record: dict[str, object]) -> str:
        analysis = json.loads(str(record["analysis_json"]))
        attributes = json.loads(str(record["variant_attributes_json"]))
        values = [
            record["sku"], *record["aliases"], record["family_brand"], record["family_name"],
            record["name"], record["model_number"], record["color"],
            *[f"{key}:{value}" for key, value in sorted(attributes.items())],
            *json.loads(str(record["shared_selling_points_json"])),
            *json.loads(str(record["shared_forbidden_claims_json"])),
            *analysis.get("allowed_selling_points", []), *analysis.get("forbidden_claims", []),
        ]
        return " | ".join(str(value) for value in values if value)

    def upsert(self, product_id: str) -> None:
        record = self.products.index_record(product_id)
        if record is None:
            raise ValueError("only confirmed SKU products can be indexed")
        vector = self.embedder.embed([self._text(record)])[0]
        if len(vector) != self.vector_size:
            raise ValueError("embedding vector size mismatch")
        payload = {
            "product_id": product_id,
            "sku": record["sku"],
            "brand": record["family_brand"],
            "model_number": record["model_number"],
            "color": record["color"],
        }
        self.transport.upsert(product_id, vector, payload)
        self.products.mark_index_status(product_id, "current")

    def search(self, text: str, limit: int = 5) -> list[VectorHit]:
        vector = self.embedder.embed([text])[0]
        if len(vector) != self.vector_size:
            raise ValueError("embedding vector size mismatch")
        return self.transport.search(vector, min(limit, 5))

    def delete(self, product_id: str) -> None:
        self.transport.delete(product_id)

    def rebuild(self) -> int:
        self.transport.reset(self.vector_size)
        records = self.products.index_records()
        for record in records:
            self.upsert(str(record["id"]))
        return len(records)
