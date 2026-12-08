"""Hash-only key storage. Revocation is checked on every authenticated request."""

from app.db.client import Database
from app.db.models import Identity, KeyCreate, KeyCreated
from app.utils.ids import new_id
from app.utils.security import generate_api_key, hash_api_key
from app.utils.time import utcnow


class ApiKeyRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["api_keys"]

    async def bootstrap(self, raw_key: str) -> None:
        # Stable ID prevents resurrection of a revoked key on restart.
        await self.collection.update_one(
            {"_id": "bootstrap"},
            {
                "$set": {"key_hash": hash_api_key(raw_key)},
                "$setOnInsert": {
                    "key_id": "bootstrap",
                    "tenant_id": new_id(),
                    "name": "Bootstrap administrator",
                    "role": "admin",
                    "created_at": utcnow(),
                    "revoked": False,
                },
            },
            upsert=True,
        )

    async def authenticate(self, raw_key: str) -> Identity | None:
        doc = await self.collection.find_one({"key_hash": hash_api_key(raw_key), "revoked": False})
        return None if doc is None else Identity.model_validate(doc)

    async def create(self, request: KeyCreate) -> KeyCreated:
        raw_key = generate_api_key()
        identity = Identity(
            key_id=new_id(),
            tenant_id=new_id(),
            name=request.name,
            role=request.role,
            created_at=utcnow(),
        )
        await self.collection.insert_one(
            {**identity.model_dump(), "key_hash": hash_api_key(raw_key)}
        )
        return KeyCreated(**identity.model_dump(exclude={"created_at", "revoked"}), api_key=raw_key)

    async def revoke(self, key_id: str) -> bool:
        result = await self.collection.update_one(
            {"key_id": key_id}, {"$set": {"revoked": True, "revoked_at": utcnow()}}
        )
        return result.matched_count == 1
