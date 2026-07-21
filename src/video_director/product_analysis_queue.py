import uuid

from video_director.db import Database
from video_director.repos import ProductRepository, now
from video_director.services import ProductService


class ProductAnalysisQueue:
    def __init__(
        self,
        db: Database,
        product_service: ProductService,
        products: ProductRepository,
    ) -> None:
        self.db = db
        self.product_service = product_service
        self.products = products

    def enqueue(self, product_id: str) -> str:
        self.products.get(product_id)
        with self.db.transaction() as connection:
            existing = connection.execute(
                """SELECT id FROM product_analysis_jobs
                   WHERE product_id=? AND status IN ('queued','running')
                   ORDER BY created_at DESC LIMIT 1""",
                (product_id,),
            ).fetchone()
            if existing is not None:
                return str(existing["id"])
            job_id = str(uuid.uuid4())
            timestamp = now()
            connection.execute(
                """INSERT INTO product_analysis_jobs(
                   id,product_id,status,created_at,updated_at
                   ) VALUES(?,?,?,?,?)""",
                (job_id, product_id, "queued", timestamp, timestamp),
            )
        return job_id

    def run_one(self) -> bool:
        with self.db.transaction() as connection:
            job = connection.execute(
                """SELECT id,product_id FROM product_analysis_jobs
                   WHERE status='queued' ORDER BY created_at,id LIMIT 1"""
            ).fetchone()
            if job is None:
                return False
            changed = connection.execute(
                """UPDATE product_analysis_jobs SET status='running',updated_at=?
                   WHERE id=? AND status='queued'""",
                (now(), job["id"]),
            ).rowcount
            if changed != 1:
                return False
        try:
            self.product_service.analyze(
                str(job["product_id"]),
                self.products.image_paths(str(job["product_id"])),
            )
        except Exception as error:
            with self.db.transaction() as connection:
                connection.execute(
                    """UPDATE product_analysis_jobs SET status='failed',
                       error_message=?,updated_at=? WHERE id=?""",
                    (str(error), now(), job["id"]),
                )
            return True
        with self.db.transaction() as connection:
            connection.execute(
                """UPDATE product_analysis_jobs SET status='succeeded',
                   error_message=NULL,updated_at=? WHERE id=?""",
                (now(), job["id"]),
            )
        return True
