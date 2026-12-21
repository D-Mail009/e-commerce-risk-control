from core.database import execute, query_all, query_one


def find_by_username(conn, username: str) -> dict | None:
    return query_one(conn, """
        SELECT id, username, password_hash, display_name, role, status, token_version, created_at
        FROM users WHERE username = %s LIMIT 1
    """, (username,))


def get_by_id(conn, user_id: int) -> dict | None:
    return query_one(conn, """
        SELECT id, username, display_name, role, status, token_version, created_at
        FROM users WHERE id = %s LIMIT 1
    """, (user_id,))


def list_users(conn, page: int, page_size: int) -> tuple[list[dict], int]:
    rows = query_all(conn, """
        SELECT id, username, display_name, role, status, created_at
        FROM users ORDER BY id ASC LIMIT %s OFFSET %s
    """, (page_size, (page - 1) * page_size))
    return rows, int(query_one(conn, "SELECT COUNT(*) AS total FROM users")["total"])


def increment_token_version(conn, user_id: int) -> int:
    return execute(conn, """
        UPDATE users SET token_version = token_version + 1, updated_at = UTC_TIMESTAMP(3)
        WHERE id = %s
    """, (user_id,))
