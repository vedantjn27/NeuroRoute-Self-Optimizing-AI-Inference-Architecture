"""Small NumPy logistic calibrator trained only from observed feedback."""

import asyncio
from typing import Any

import numpy as np
import structlog

from app.core.confidence import SIGNALS
from app.services import Services

log = structlog.get_logger()


def fit(rows: list[dict[str, Any]], minimum: int, max_ece: float) -> dict[str, Any]:
    if len(rows) < minimum:
        return {
            "status": "insufficient_data",
            "sample_size": len(rows),
            "required_samples": minimum,
        }
    ordered = sorted(rows, key=lambda row: row["timestamp"])
    x = np.asarray(
        [
            [
                2 * row["signals"][name] - 1 if row["signals"].get(name) is not None else 0
                for name in SIGNALS
            ]
            for row in ordered
        ],
        dtype=np.float64,
    )
    y = np.asarray([row["label"] for row in ordered], dtype=np.float64)
    split = max(1, min(len(rows) - 20, int(len(rows) * 0.8)))
    if split < 20 or len(set(y[:split])) < 2 or len(set(y[split:])) < 2:
        return {"status": "insufficient_label_balance", "sample_size": len(rows)}
    weights = np.zeros(x.shape[1], dtype=np.float64)
    bias = 0.0
    for _ in range(500):
        probabilities = 1 / (1 + np.exp(-np.clip(x[:split] @ weights + bias, -30, 30)))
        residual = probabilities - y[:split]
        weights -= 0.15 * (x[:split].T @ residual / split + 0.01 * weights)
        bias -= 0.15 * float(np.mean(residual))
    predicted = 1 / (1 + np.exp(-np.clip(x[split:] @ weights + bias, -30, 30)))
    labels = y[split:]
    ece = 0.0
    for index in range(10):
        selected = (predicted >= index / 10) & (
            predicted < (index + 1) / 10 if index < 9 else predicted <= 1
        )
        if np.any(selected):
            ece += float(
                np.mean(selected) * abs(np.mean(predicted[selected]) - np.mean(labels[selected]))
            )
    result: dict[str, Any] = {
        "status": "validated" if ece <= max_ece else "rejected_ece",
        "sample_size": len(rows),
        "train_count": split,
        "validation_count": len(rows) - split,
        "expected_calibration_error": ece,
        "maximum_ece": max_ece,
    }
    if result["status"] == "validated":
        result["weights"] = dict(zip(SIGNALS, map(float, weights), strict=True))
        result["bias"] = bias
    return result


async def worker(services: Services) -> None:
    while True:
        if (
            services.database_ready
            and services.runtime.jobs_allowed.is_set()
            and services.runtime.inflight == 0
        ):
            try:
                row = await services.jobs.lease_calibration(300)
                if row:
                    async with services.runtime.job_slot():
                        try:
                            settings = services.orchestration
                            training = await services.calibration.training_rows(
                                settings.analytics_sample_cap
                            )
                            result = fit(
                                training,
                                settings.calibration_min_samples,
                                settings.calibration_max_ece,
                            )
                            if result["status"] == "validated":
                                result["version"] = await services.calibration.publish(
                                    result.pop("weights"),
                                    result.pop("bias"),
                                    result["sample_size"],
                                    result["expected_calibration_error"],
                                    result["train_count"],
                                    result["validation_count"],
                                )
                                await services.reload_orchestration()
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            log.warning("calibration_job_failed", error_type=type(exc).__name__)
                            result = {"status": "failed", "reason": type(exc).__name__}
                        await services.jobs.finish_calibration(row, result)
                    continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("calibration_worker_error", error_type=type(exc).__name__)
        await asyncio.sleep(10)
