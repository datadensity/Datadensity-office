"""Developer and operator commands.

uv run python -m app.cli keys        Print freshly generated SECRET_KEY and
                                     TOKEN_ENCRYPTION_KEYS lines for backend/.env
uv run python -m app.cli reencrypt   Re-encrypt every stored token with the first
                                     key in TOKEN_ENCRYPTION_KEYS (key rotation,
                                     docs/operations.md)
uv run python -m app.cli feedback [days]       Feedback from pilot users (default 30 days)
uv run python -m app.cli pilot-report [days]   Organisations, active people, background
                                               work and feedback (default 7 days)
"""

import asyncio
import sys

from app.core.security import generate_encryption_key, new_token


def keys() -> None:
    print(f"SECRET_KEY={new_token(48)}")
    print(f"TOKEN_ENCRYPTION_KEYS={generate_encryption_key()}")


def reencrypt() -> None:
    from app.core.config import get_settings
    from app.core.security import TokenCipher
    from app.db.session import create_engine, create_session_factory
    from app.services.maintenance.keys import reencrypt_all

    async def run() -> int:
        settings = get_settings()
        engine = create_engine(settings.database_url)
        try:
            async with create_session_factory(engine)() as db:
                return await reencrypt_all(db, TokenCipher(settings.token_encryption_keys))
        finally:
            await engine.dispose()

    print(f"Re-encrypted {asyncio.run(run())} stored values with the newest key.")


def _with_db(work):
    from app.core.config import get_settings
    from app.db.session import create_engine, create_session_factory

    async def run():
        engine = create_engine(get_settings().database_url)
        try:
            async with create_session_factory(engine)() as db:
                return await work(db)
        finally:
            await engine.dispose()

    return asyncio.run(run())


def feedback(days: int = 30) -> None:
    from app.services.pilot import recent_feedback

    lines = _with_db(lambda db: recent_feedback(db, days=days))
    if not lines:
        print(f"No feedback in the last {days} days.")
    for f in lines:
        print(f"{f.created_at:%Y-%m-%d %H:%M}  {f.kind:<10}  {f.organization}  {f.email or '-'}")
        if f.page:
            print(f"  on {f.page}")
        for line in f.message.splitlines():
            print(f"  {line}")
        print()


def pilot_report(days: int = 7) -> None:
    from app.services.pilot import usage_report

    r = _with_db(lambda db: usage_report(db, days=days))
    print(f"Last {r.days} days")
    print(f"  Organisations     {r.organizations} ({r.with_spreadsheet} with a spreadsheet)")
    print(f"  People            {r.users} ({r.active_users} active)")
    print("  Background work   succeeded / failed")
    for name, c in sorted(r.jobs.items()):
        print(f"    {name:<32} {c.succeeded:>5} / {c.failed}")
    if not r.jobs:
        print("    none")
    print("  Feedback          " + (", ".join(f"{k} {n}" for k, n in r.feedback.items()) or "none"))


COMMANDS = {
    "keys": keys,
    "reencrypt": reencrypt,
    "feedback": feedback,
    "pilot-report": pilot_report,
}

if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] not in COMMANDS or len(args) > 2:
        sys.exit(f"usage: python -m app.cli [{'|'.join(COMMANDS)}] [days]")
    COMMANDS[args[0]](*(int(a) for a in args[1:]))
