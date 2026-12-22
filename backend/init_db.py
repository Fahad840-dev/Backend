from app.core.migrations import run_migrations

if __name__ == "__main__":
    applied = run_migrations()
    if applied:
        print("Applied migrations:", ", ".join(applied))
    else:
        print("Database already up to date.")
