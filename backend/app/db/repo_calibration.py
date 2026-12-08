"""Validated calibrator versions and bounded, explicit-feedback training rows."""

from typing import Any

from app.core.confidence import SIGNALS, Calibrator
from app.core.policy import OrchestrationSettings
from app.db.client import Database
from app.utils.time import utcnow


class CalibrationRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["calibration"]
        self.db = db

    async def training_rows(self, limit: int) -> list[dict[str, Any]]:
        cursor = await self.db["feedback"].aggregate(
            [
                {
                    "$group": {
                        "_id": {"tenant_id": "$tenant_id", "trace_id": "$trace_id"},
                        "rating": {"$avg": "$rating"},
                        "updated_at": {"$max": "$updated_at"},
                    }
                },
                {"$sort": {"updated_at": -1}},
                {"$limit": limit},
                {
                    "$lookup": {
                        "from": "traces",
                        "let": {"tenant": "$_id.tenant_id", "trace": "$_id.trace_id"},
                        "pipeline": [
                            {
                                "$match": {
                                    "$expr": {
                                        "$and": [
                                            {"$eq": ["$tenant_id", "$$tenant"]},
                                            {"$eq": ["$trace_id", "$$trace"]},
                                        ]
                                    }
                                }
                            },
                            {"$project": {"_id": 0, "confidence.raw_signals": 1, "chaos": 1}},
                        ],
                        "as": "traces",
                    }
                },
            ]
        )
        rows = []
        async for row in cursor:
            trace = (row.get("traces") or [None])[0]
            if not trace or trace.get("chaos") or row["rating"] == 0:
                continue
            signals = (trace.get("confidence") or {}).get("raw_signals") or {}
            if not any(signals.get(name) is not None for name in SIGNALS):
                continue
            rows.append(
                {
                    "signals": {name: signals.get(name) for name in SIGNALS},
                    "label": float(row["rating"] > 0),
                    "timestamp": row["updated_at"],
                }
            )
        return rows

    async def publish(
        self,
        weights: dict[str, float],
        bias: float,
        sample_size: int,
        ece: float,
        train_count: int,
        validation_count: int,
    ) -> int:
        latest = await self.collection.find_one({}, {"version": 1}, sort=[("version", -1)])
        version = (latest["version"] if latest else 0) + 1
        await self.collection.insert_one(
            {
                "version": version,
                "status": "validated",
                "weights": weights,
                "bias": bias,
                "sample_size": sample_size,
                "expected_calibration_error": ece,
                "train_count": train_count,
                "validation_count": validation_count,
                "label_source": "explicit_feedback",
                "trained_at": utcnow(),
            }
        )
        return version

    async def active(self, settings: OrchestrationSettings) -> Calibrator | None:
        document = await self.collection.find_one(
            {"status": "validated"},
            projection={
                "_id": 0,
                "version": 1,
                "status": 1,
                "weights": 1,
                "bias": 1,
                "sample_size": 1,
                "expected_calibration_error": 1,
            },
            sort=[("version", -1)],
        )
        if not document:
            return None
        model = Calibrator.model_validate(document)
        return (
            model
            if (
                model.sample_size >= settings.calibration_min_samples
                and model.expected_calibration_error <= settings.calibration_max_ece
            )
            else None
        )
