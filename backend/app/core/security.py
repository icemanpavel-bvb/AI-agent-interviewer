"""Пароли рекрутеров, токены входа и токены ссылок кандидата (НФТ-01).

Только стандартная библиотека: PBKDF2-SHA256 для паролей, случайные токены, в БД — их хэши.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

PBKDF2_ROUNDS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ROUNDS).hex()
    return f"pbkdf2${PBKDF2_ROUNDS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, rounds, salt, digest = stored.split("$")
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)).hex()
    return hmac.compare_digest(check, digest)


def new_token() -> tuple[str, str]:
    """(токен для ссылки или заголовка, sha256-хэш для БД). Сам токен в БД не хранится."""
    token = secrets.token_urlsafe(24)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
