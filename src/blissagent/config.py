"""应用配置：全部通过 `BLISSAGENT_` 前缀的环境变量注入。"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 仓库根目录（src/blissagent/config.py 往上三级），不依赖进程启动时的工作目录
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = _PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    """运行时配置。密钥类配置只能来自环境变量或本地 .env（不入库）。"""

    model_config = SettingsConfigDict(
        env_prefix="BLISSAGENT_",
        env_file=(str(_ENV_FILE), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "BlissAgent"
    environment: str = "development"
    host: str = "127.0.0.1"
    port: int = Field(default=9090, ge=1, le=65535)
    api_prefix: str = "/api/ragent"

    database_url: str = ""

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = Field(default=480, ge=5, le=10080)

    # 生产环境要求不低于 12；测试环境允许下调以加速用例
    bcrypt_rounds: int = Field(default=12, ge=4, le=16)
    login_max_failures: int = Field(default=5, ge=1, le=100)
    login_lockout_minutes: int = Field(default=15, ge=1, le=1440)

    # 首次启动引导管理员（可选，均从环境变量读取）
    bootstrap_admin_username: str = ""
    bootstrap_admin_password: str = ""

    docs_enabled: bool = True
    ai_config_file: str = ""

    # RAG 知识库（M3）：上传、分块、检索与问答限制
    rag_upload_dir: str = "data/uploads"
    rag_max_upload_bytes: int = Field(
        default=10 * 1024 * 1024, ge=1024, le=200 * 1024 * 1024
    )
    rag_chunk_size: int = Field(default=800, ge=200, le=4000)
    rag_chunk_overlap: int = Field(default=100, ge=0, le=1000)
    rag_max_chunks_per_document: int = Field(default=400, ge=1, le=5000)
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_min_similarity: float = Field(default=0.0, ge=-1.0, le=1.0)
    rag_keyword_enabled: bool = False
    rag_rrf_k: int = Field(default=60, ge=1, le=1000)
    rag_max_question_chars: int = Field(default=2000, ge=1, le=20000)
    rag_max_concurrent_questions_per_user: int = Field(default=2, ge=1, le=100)
    rag_answer_timeout_seconds: float = Field(default=60.0, ge=1.0, le=600.0)

    def upload_root(self) -> Path:
        """上传文件根目录：相对路径以仓库根为基准，不依赖进程工作目录。"""
        path = Path(self.rag_upload_dir)
        return path if path.is_absolute() else _PROJECT_ROOT / path

    def validate_runtime(self) -> None:
        if len(self.jwt_secret) < 32:
            raise RuntimeError("BLISSAGENT_JWT_SECRET 未配置或长度不足 32 个字符")
        if not self.database_url.startswith("postgresql+psycopg://"):
            raise RuntimeError(
                "BLISSAGENT_DATABASE_URL 未配置或必须以 postgresql+psycopg:// 开头"
            )
        if self.environment != "test" and self.bcrypt_rounds < 12:
            raise RuntimeError("BLISSAGENT_BCRYPT_ROUNDS 在生产环境不得低于 12")
        if (
            not self.api_prefix.startswith("/")
            or self.api_prefix.endswith("/")
            or self.api_prefix == "/"
        ):
            raise RuntimeError("BLISSAGENT_API_PREFIX 必须以 / 开头、不以 / 结尾")
        if self.rag_chunk_overlap >= self.rag_chunk_size:
            raise RuntimeError(
                "BLISSAGENT_RAG_CHUNK_OVERLAP 必须小于 BLISSAGENT_RAG_CHUNK_SIZE"
            )
