from .db import Database

DEFAULTS = {
    "watch_enabled": True,
    "auto_scan_on_start": True,
}


def get_bool(db: Database, key: str, default: bool = True) -> bool:
    with db.connect() as conn:
        row = conn.execute("select value from settings where key = ?", (key,)).fetchone()
    if row is None:
        return default
    return str(row["value"]).lower() == "true"


def set_bool(db: Database, key: str, value: bool) -> None:
    with db.connect() as conn:
        conn.execute(
            "insert into settings (key, value) values (?, ?)"
            " on conflict(key) do update set value = excluded.value",
            (key, "true" if value else "false"),
        )


def get_str(db: Database, key: str, default: str | None = None) -> str | None:
    with db.connect() as conn:
        row = conn.execute("select value from settings where key = ?", (key,)).fetchone()
    return str(row["value"]) if row is not None else default


def set_str(db: Database, key: str, value: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "insert into settings (key, value) values (?, ?)"
            " on conflict(key) do update set value = excluded.value",
            (key, value),
        )


def read_settings(db: Database) -> dict:
    return {
        key: get_bool(db, key, default)
        for key, default in DEFAULTS.items()
    }