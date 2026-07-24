import argparse
import shutil
from pathlib import Path

import uvicorn

from video_director.config import Settings
from video_director.db import Database
from video_director.web import build_services, create_app


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(prog="video-director")
    value.add_argument(
        "command",
        choices=(
            "migrate",
            "worker",
            "web",
            "doctor",
            "rebuild-index",
            "scheduler-tick",
            "mcp",
        ),
    )
    value.add_argument(
        "--host",
        default="127.0.0.1",
        help="Web bind address. Use 0.0.0.0 to allow access from the local network.",
    )
    value.add_argument("--port", type=int, default=8765, help="Web server port.")
    return value


def doctor(settings: Settings) -> dict[str, object]:
    """Return safe local diagnostics without exposing secret configuration."""
    env = Path(".env")
    env_secure = not env.exists() or env.stat().st_mode & 0o077 == 0
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    database = Database(settings.data_dir / "app.db")
    database.migrate()
    with database.connect() as connection:
        database_ok = connection.execute("SELECT 1").fetchone()[0] == 1
    return {
        **settings.public_summary(),
        "database": database_ok,
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
        "env_permissions_secure": env_secure,
        "disk_free_bytes": shutil.disk_usage(settings.data_dir).free,
    }


def main() -> None:
    arguments = parser().parse_args()
    command = arguments.command
    settings = Settings.load()
    if command == "migrate":
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        Database(settings.data_dir / "app.db").migrate()
        return
    if command == "doctor":
        for key, value in doctor(settings).items():
            print(f"{key}: {value}")
        return
    if command == "mcp":
        from video_director.mcp_server import run_stdio

        run_stdio()
        return

    services = build_services(settings)
    if command == "rebuild-index":
        print(f"indexed_products: {services.product_index.rebuild()}")
        return
    if command == "scheduler-tick":
        print(f"reconciled_items: {services.batch_scheduler.reconcile()}")
        print(f"scheduled_runs: {len(services.batch_scheduler.tick())}")
        return
    if command == "worker":
        services.worker.run_forever()
        return
    uvicorn.run(create_app(services), host=arguments.host, port=arguments.port)


if __name__ == "__main__":
    main()
