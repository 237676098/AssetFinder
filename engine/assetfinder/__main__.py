import logging
from logging.handlers import RotatingFileHandler

import uvicorn

from .app import create_app
from .config import Settings, load_settings


def _setup_logging(settings: Settings) -> None:
    """把引擎日志同时写到数据目录，安装版没有终端也能事后排查。"""
    file_handler = RotatingFileHandler(
        settings.logs_dir / "engine.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[file_handler, logging.StreamHandler()],
    )


def main() -> None:
    settings = load_settings()
    _setup_logging(settings)
    uvicorn.run(
        create_app(settings),
        host="127.0.0.1",
        port=settings.port,
        log_level="info",
        log_config=None,
    )


if __name__ == "__main__":
    main()