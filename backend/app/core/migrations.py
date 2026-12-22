from pathlib import Path

from psycopg import ClientCursor

from app.core.database import get_connection

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
MIGRATION_LOCK_ID = 918_273_645


def run_migrations() -> list[str]:
    applied_now: list[str] = []
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not migration_files:
        return applied_now

    with get_connection() as connection:
        with connection.transaction():
            connection.execute(
                "SELECT pg_advisory_xact_lock(%s)",
                (MIGRATION_LOCK_ID,),
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    filename TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            applied = {
                row["filename"]
                for row in connection.execute(
                    "SELECT filename FROM schema_migrations"
                ).fetchall()
            }
            cursor = ClientCursor(connection)
            for path in migration_files:
                if path.name in applied:
                    continue
                sql = path.read_text(encoding="utf-8")
                cursor.execute(sql)
                connection.execute(
                    "INSERT INTO schema_migrations (filename) VALUES (%s)",
                    (path.name,),
                )
                applied_now.append(path.name)
    return applied_now


if __name__ == "__main__":
    names = run_migrations()
    if names:
        print("Applied migrations:", ", ".join(names))
    else:
        print("Database already up to date.")
