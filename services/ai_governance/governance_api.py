from __future__ import annotations

import hashlib
import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fairness_audit import SubgroupFairnessAuditor
from fastapi import FastAPI, HTTPException, Request
from neo4j_projector import Neo4jProjector
from pydantic import BaseModel

_SERVICES_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICES_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICES_ROOT))

from common.consent import ConsentStore as PgConsentStore  # noqa: E402
from crypto_shredding import erase_patient_dek  # noqa: E402
from nightly_summary import NightlyRestlessnessSummary, load_saved_nights  # noqa: E402

CONSENT_ACTIVE = "ACTIVE"
CONSENT_REVOKED = "REVOKED"
CONSENT_REDIS_TTL_S = 30
CRYPTO_SHRED_ROLES = frozenset({"privacy_officer", "admin"})


def _require_crypto_shred_role(request: Request) -> str:
    role = request.headers.get("x-role", "").strip().lower()
    if role not in CRYPTO_SHRED_ROLES:
        raise HTTPException(status_code=403, detail="role is not authorised to crypto-shred")
    return role


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _hash(timestamp: str, prev_hash: str, entry: dict[str, Any]) -> str:
    payload = json.dumps(
        {"timestamp": timestamp, "prev_hash": prev_hash, "entry": entry},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class WormAuditLog:
    """Append-only WORM audit log for consent governance records."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _last_hash(self) -> str:
        if not self.path.exists():
            return "0" * 64
        last = ""
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    last = line
        if not last:
            return "0" * 64
        return json.loads(last)["hash"]

    def append(self, entry: dict[str, Any]) -> str:
        timestamp = _now_iso()
        prev_hash = self._last_hash()
        record: dict[str, Any] = {
            "timestamp": timestamp,
            "prev_hash": prev_hash,
            "entry": entry,
            "hash": _hash(timestamp, prev_hash, entry),
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        return record["hash"]


class ConsentStore:
    def __init__(
        self,
        redis_client: Any | None = None,
        pg_pool: Any | None = None,
    ) -> None:
        self.redis = redis_client
        self.pg_pool = pg_pool
        self._memory: dict[str, str] = {}

    async def _write_redis(self, patient_id: str, status: str) -> None:
        if self.redis is not None:
            await self.redis.set(f"consent:{patient_id}", status, ex=CONSENT_REDIS_TTL_S)

    async def record_active(
        self,
        patient_id: str,
        elder_consent_recorded_at: str,
        guardian_cosign_recorded_at: str,
        profiling_opt_out: bool,
    ) -> dict[str, Any]:
        self._memory[patient_id] = CONSENT_ACTIVE
        await self._write_redis(patient_id, CONSENT_ACTIVE)
        if self.pg_pool is not None:
            async with self.pg_pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO patient_consent (
                        patient_id, elder_consent_recorded_at,
                        guardian_cosign_recorded_at, consent_status,
                        profiling_opt_out, updated_at
                    )
                    VALUES ($1, $2, $3, $4, $5, $6)
                    ON CONFLICT (patient_id) DO UPDATE SET
                        elder_consent_recorded_at = EXCLUDED.elder_consent_recorded_at,
                        guardian_cosign_recorded_at = EXCLUDED.guardian_cosign_recorded_at,
                        consent_status = EXCLUDED.consent_status,
                        profiling_opt_out = EXCLUDED.profiling_opt_out,
                        updated_at = EXCLUDED.updated_at
                    """,
                    patient_id,
                    datetime.fromisoformat(elder_consent_recorded_at),
                    datetime.fromisoformat(guardian_cosign_recorded_at),
                    CONSENT_ACTIVE,
                    profiling_opt_out,
                    datetime.now(UTC),
                )
        return {
            "patient_id": patient_id,
            "consent_status": CONSENT_ACTIVE,
            "elder_consent_recorded_at": elder_consent_recorded_at,
            "guardian_cosign_recorded_at": guardian_cosign_recorded_at,
            "profiling_opt_out": profiling_opt_out,
        }

    async def revoke(self, patient_id: str) -> dict[str, Any]:
        self._memory[patient_id] = CONSENT_REVOKED
        await self._write_redis(patient_id, CONSENT_REVOKED)
        if self.pg_pool is not None:
            async with self.pg_pool.acquire() as conn:
                await conn.execute(
                    """
                    UPDATE patient_consent
                       SET consent_status = $2, updated_at = $3
                     WHERE patient_id = $1
                    """,
                    patient_id,
                    CONSENT_REVOKED,
                    datetime.now(UTC),
                )
        return {"patient_id": patient_id, "consent_status": CONSENT_REVOKED}

    async def status(self, patient_id: str) -> str:
        if self.redis is not None:
            raw = await self.redis.get(f"consent:{patient_id}")
            if raw is not None:
                value = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
                return value.upper()
        return self._memory.get(patient_id, CONSENT_ACTIVE)


class ConsentRecordRequest(BaseModel):
    elder_consent_recorded_at: str
    guardian_cosign_recorded_at: str
    profiling_opt_out: bool = False


class GraphDraftRequest(BaseModel):
    text: str


class GraphConfirmRequest(BaseModel):
    confirmed_by: str


def create_app(
    store: ConsentStore | None = None,
    auditor: SubgroupFairnessAuditor | None = None,
    audit: WormAuditLog | None = None,
    pg_pool: Any | None = None,
    neo4j_driver: Any | None = None,
) -> FastAPI:
    store = store or ConsentStore()
    auditor = auditor or SubgroupFairnessAuditor()
    audit = audit or WormAuditLog("data/governance_worm_audit.jsonl")
    latest_fairness_report: dict[str, Any] = {}
    summarizer = NightlyRestlessnessSummary()
    projector = Neo4jProjector()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = pg_pool
        owns_pool = False
        if pool is None:
            database_url = os.getenv("DATABASE_URL", "")
            if database_url:
                import asyncpg

                pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
                owns_pool = True
        if store.pg_pool is None:
            store.pg_pool = pool
        app.state.pg_pool = pool
        app.state.nightly_consent = PgConsentStore(None, pool)
        try:
            yield
        finally:
            if owns_pool and pool is not None:
                await pool.close()

    app = FastAPI(title="Arbor Guardian AI Governance", version="3.6.0", lifespan=lifespan)
    app.state.neo4j_driver = neo4j_driver
    app.state.projector = projector

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/v1/nightly-summary/{patient_id}")
    async def nightly_summary(patient_id: str) -> dict[str, Any]:
        pool = getattr(app.state, "pg_pool", None)
        if pool is None:
            raise HTTPException(status_code=503, detail="nightly summary requires PostgreSQL")
        consent = await app.state.nightly_consent.status(patient_id)
        nights, t_i95 = await load_saved_nights(pool, patient_id)
        try:
            result = await summarizer.run(
                patient_id,
                nights,
                consent_status=consent,
                t_i95_minutes=t_i95,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        body = json.loads(json.dumps(asdict(result), default=str))
        draft_note = None
        if neo4j_driver is not None and result.brief is not None and not result.suppressed:
            text = str(result.brief.get("summary_bn") or result.brief.get("summary_en") or "")
            draft_note = projector.write_track_b_note(neo4j_driver, patient_id, text)
            audit.append(
                {
                    "action": "GRAPH_DRAFT_CREATED",
                    "patient_id": patient_id,
                    "note_id": draft_note["note_id"],
                    "source": "model_suggestion",
                }
            )
        body["draft_note"] = draft_note
        return body

    @app.post("/api/v1/graph/replay")
    async def graph_replay() -> dict[str, Any]:
        pool = getattr(app.state, "pg_pool", None)
        if pool is None:
            raise HTTPException(status_code=503, detail="graph replay requires PostgreSQL")
        stats = await projector.replay_track_a(pool, app.state.neo4j_driver)
        return {"rebuilt_from": "event_records", "stats": stats}

    @app.post("/api/v1/graph/drafts/{patient_id}")
    async def graph_draft(patient_id: str, body: GraphDraftRequest) -> dict[str, Any]:
        note = projector.write_track_b_note(app.state.neo4j_driver, patient_id, body.text)
        audit.append(
            {
                "action": "GRAPH_DRAFT_CREATED",
                "patient_id": patient_id,
                "note_id": note["note_id"],
                "source": "model_suggestion",
            }
        )
        return note

    @app.post("/api/v1/graph/drafts/{note_id}/confirm")
    async def graph_confirm(note_id: str, body: GraphConfirmRequest) -> dict[str, Any]:
        try:
            note = projector.confirm_track_b_note(
                app.state.neo4j_driver, note_id, body.confirmed_by
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="unknown draft note") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        audit.append(
            {
                "action": "GRAPH_DRAFT_CONFIRMED",
                "note_id": note_id,
                "confirmed_by": body.confirmed_by,
            }
        )
        return note

    @app.post("/api/v1/consent/{patient_id}")
    async def record_consent(patient_id: str, body: ConsentRecordRequest) -> dict[str, Any]:
        result = await store.record_active(
            patient_id,
            body.elder_consent_recorded_at,
            body.guardian_cosign_recorded_at,
            body.profiling_opt_out,
        )
        audit.append(
            {
                "action": "CONSENT_RECORDED",
                "patient_id": patient_id,
                "consent_status": CONSENT_ACTIVE,
            }
        )
        return result

    @app.post("/api/v1/consent/{patient_id}/revoke")
    async def revoke_consent(patient_id: str) -> dict[str, Any]:
        result = await store.revoke(patient_id)
        audit.append(
            {
                "action": "CONSENT_REVOKED",
                "patient_id": patient_id,
                "consent_status": CONSENT_REVOKED,
            }
        )
        return result

    @app.get("/api/v1/consent/{patient_id}")
    async def consent_status(patient_id: str) -> dict[str, Any]:
        status = await store.status(patient_id)
        if status == CONSENT_REVOKED:
            raise HTTPException(status_code=403, detail="consent is REVOKED")
        return {"patient_id": patient_id, "consent_status": CONSENT_ACTIVE}

    @app.post("/api/v1/patients/{patient_id}/crypto-shred")
    async def crypto_shred_patient(patient_id: str, request: Request) -> dict[str, Any]:
        role = _require_crypto_shred_role(request)
        pool = getattr(app.state, "pg_pool", None)
        if pool is None:
            raise HTTPException(status_code=503, detail="crypto-shredding requires PostgreSQL")
        # Shredding deletes only the patient DEK and search rows; the safety_gate_audit
        # WORM ledger must stay byte-for-byte unchanged.
        async with pool.acquire() as conn:
            erased = await erase_patient_dek(conn, patient_id)
        audit.append(
            {
                "action": "CRYPTO_SHRED",
                "patient_id": patient_id,
                "role": role,
                "dek_erased": erased,
            }
        )
        return {"patient_id": patient_id, "status": "shredded", "dek_erased": erased}

    @app.get("/api/v1/governance/fairness-report")
    async def fairness_report() -> dict[str, Any]:
        return latest_fairness_report

    app.state.consent_store = store
    app.state.fairness_auditor = auditor
    app.state.latest_fairness_report = latest_fairness_report
    return app


def main() -> None:
    import uvicorn

    port = int(os.getenv("AI_GOVERNANCE_PORT", "8100"))
    uvicorn.run(create_app(), host="0.0.0.0", port=port)  # noqa: S104


if __name__ == "__main__":
    main()
