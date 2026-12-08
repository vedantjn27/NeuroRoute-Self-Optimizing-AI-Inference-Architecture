"""Password accounts and revocable, hash-only browser sessions."""

import asyncio
import hashlib
import hmac
import secrets
from datetime import timedelta
from typing import Any

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.db.client import Database
from app.db.models import Identity
from app.utils.ids import new_id
from app.utils.time import utcnow

SESSION_DAYS = 7
HASH_ALGORITHM = "scrypt:16384:8:1"


def password_digest(password: str, salt: bytes) -> str:
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return digest.hex()


def verify_password(password: str, stored: str, salt_hex: str) -> bool:
    try:
        return hmac.compare_digest(password_digest(password, bytes.fromhex(salt_hex)), stored)
    except (ValueError, TypeError):
        return False


class AccountRepository:
    def __init__(self, db: Database) -> None:
        self.accounts = db["accounts"]
        self.sessions = db["account_sessions"]
        self.attempts = db["auth_attempts"]

    async def throttle(self, scope: str, fingerprint: str, limit: int = 6) -> bool:
        now = utcnow()
        period = int(now.timestamp()) // 900
        key = hashlib.sha256(f"{scope}:{fingerprint}:{period}".encode()).hexdigest()
        row = await self.attempts.find_one_and_update(
            {"_id": key},
            {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": now + timedelta(minutes=30)}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return bool(row and row["count"] > limit)

    async def signup(self, email: str, name: str, password: str) -> dict[str, Any]:
        salt = secrets.token_bytes(16)
        digest = await asyncio.to_thread(password_digest, password, salt)
        account = {
            "account_id": new_id(),
            "tenant_id": new_id(),
            "email": email,
            "name": name,
            "password_scheme": HASH_ALGORITHM,
            "password_salt": salt.hex(),
            "password_digest": digest,
            "created_at": utcnow(),
            "disabled": False,
        }
        try:
            await self.accounts.insert_one(account)
        except DuplicateKeyError:
            raise ValueError("email_registered") from None
        return account

    async def login(self, email: str, password: str) -> dict[str, Any] | None:
        account = await self.accounts.find_one({"email": email, "disabled": False})
        # Spend the same password work for an unknown address.
        salt = account["password_salt"] if account else "00" * 16
        stored = account["password_digest"] if account else "00" * 32
        valid = await asyncio.to_thread(verify_password, password, stored, salt)
        return (
            account
            if valid and account and account.get("password_scheme") == HASH_ALGORITHM
            else None
        )

    async def create_session(self, account: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        raw = "nrs_" + secrets.token_urlsafe(48)
        now = utcnow()
        session = {
            "session_id": new_id(),
            "account_id": account["account_id"],
            "tenant_id": account["tenant_id"],
            "token_hash": hashlib.sha256(raw.encode()).hexdigest(),
            "created_at": now,
            "expires_at": now + timedelta(days=SESSION_DAYS),
            "revoked": False,
        }
        await self.sessions.insert_one(session)
        return raw, session

    async def authenticate(self, raw: str) -> tuple[Identity, dict[str, Any]] | None:
        if not raw.startswith("nrs_") or len(raw) > 160:
            return None
        session = await self.sessions.find_one(
            {
                "token_hash": hashlib.sha256(raw.encode()).hexdigest(),
                "expires_at": {"$gt": utcnow()},
                "revoked": False,
            }
        )
        if not session:
            return None
        account = await self.accounts.find_one(
            {"account_id": session["account_id"], "disabled": False}
        )
        if not account:
            return None
        identity = Identity(
            key_id=f"account:{account['account_id']}",
            tenant_id=account["tenant_id"],
            name=account["name"],
            role="user",
            created_at=session["created_at"],
        )
        return identity, account

    async def revoke(self, raw: str) -> None:
        await self.sessions.update_one(
            {"token_hash": hashlib.sha256(raw.encode()).hexdigest()},
            {"$set": {"revoked": True, "revoked_at": utcnow()}},
        )
