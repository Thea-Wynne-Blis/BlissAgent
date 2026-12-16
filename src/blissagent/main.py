"""应用入口：仅负责加载配置并启动 ASGI 服务。"""

from __future__ import annotations

import uvicorn

from blissagent.application import create_app
from blissagent.config import Settings


def main() -> None:
    settings = Settings()
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
