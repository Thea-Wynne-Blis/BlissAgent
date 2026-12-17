"""离线管理命令。"""

from __future__ import annotations

import argparse
import getpass
import sys

from blissagent.common.errors import AppError
from blissagent.config import Settings
from blissagent.container import build_container
from blissagent.system.composition import build_user_service


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blissagent-admin", description="BlissAgent 管理命令"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create-user", help="创建一个用户")
    create.add_argument("--username", required=True)
    create.add_argument("--password", help="不传时交互式输入")
    create.add_argument(
        "--role", choices=("admin", "user", "platform_admin"), default="user"
    )
    create.add_argument("--tenant", default="default")
    create.add_argument("--avatar")
    return parser


def _create_user(args: argparse.Namespace) -> int:
    settings = Settings()
    if settings.environment != "test" and settings.bcrypt_rounds < 12:
        print("错误：BLISSAGENT_BCRYPT_ROUNDS 不得低于 12", file=sys.stderr)
        return 2
    password = args.password
    if password is None:
        password = getpass.getpass("口令（至少 8 位）：")

    container = build_container(settings)
    try:
        container.database.create_all()
        session = container.database.session()
        try:
            user = build_user_service(container, session).create_user(
                username=args.username,
                password=password,
                tenant_id=args.tenant,
                role=args.role,
                avatar=args.avatar,
            )
        finally:
            session.close()
    finally:
        container.database.dispose()
    print(
        f"已创建用户 id={user.id} username={user.username} "
        f"tenant={user.tenant_id} role={user.role}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "create-user":
            return _create_user(args)
    except AppError as exc:
        print(f"错误：{exc.message}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
