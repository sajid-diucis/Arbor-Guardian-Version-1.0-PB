"""CI driver: nightly restlessness P4 summary against the running ai-governance service."""

from __future__ import annotations

from typing import Any

import httpx

BASE_URL = "http://127.0.0.1:8100"
ART50_DISCLOSURE = "AI-generated wellness summary — not a medical diagnosis"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"nightly summary check failed: {message}")


def summarize(client: httpx.Client, patient_id: str) -> dict[str, Any]:
    response = client.post(f"{BASE_URL}/api/v1/nightly-summary/{patient_id}")
    require(
        response.status_code == 200,
        f"{patient_id} status {response.status_code}: {response.text}",
    )
    body: dict[str, Any] = response.json()
    require(body["severity"] == "P4", f"{patient_id} severity: {body}")
    require(body["patient_id"] == patient_id, f"patient mismatch: {body}")
    return body


def main() -> None:
    with httpx.Client(timeout=30.0) as client:
        stable = summarize(client, "p-night")
        require(stable["code"] == "NIGHTLY_RESTLESSNESS_STABLE", f"stable: {stable}")
        require(stable["nights_used"] == 28, f"stable nights_used: {stable}")
        require(stable["cusum_triggered"] is False, f"stable triggered: {stable}")
        require(stable["reason"] == "no_important_change", f"stable reason: {stable}")
        require(stable["suppressed"] is False, f"stable suppressed: {stable}")
        require(stable["brief"]["fallback_used"] is True, f"stable brief: {stable}")
        require(
            stable["brief"]["provenance_tag"] == "DETERMINISTIC_TEMPLATE_FALLBACK",
            f"stable provenance: {stable}",
        )
        require(
            stable["brief"]["art50_disclosure"] == ART50_DISCLOSURE,
            f"stable art50: {stable}",
        )

        drift = summarize(client, "p-drift")
        require(drift["code"] == "NIGHTLY_RESTLESSNESS_P4_BRIEF", f"drift: {drift}")
        require(drift["cusum_triggered"] is True, f"drift triggered: {drift}")
        require(drift["cusum_value"] >= 4.0, f"drift cusum: {drift}")
        require(drift["reason"] == "client_unconfigured", f"drift reason: {drift}")
        require(drift["brief"]["fallback_used"] is True, f"drift brief: {drift}")
        require(
            drift["brief"]["art50_disclosure"] == ART50_DISCLOSURE,
            f"drift art50: {drift}",
        )

        flagged = summarize(client, "p-flag")
        require(flagged["skipped_flagged"] == 14, f"flagged: {flagged}")
        require(flagged["cusum_triggered"] is False, f"flagged triggered: {flagged}")
        require(flagged["code"] == "NIGHTLY_RESTLESSNESS_STABLE", f"flagged code: {flagged}")

        short = client.post(f"{BASE_URL}/api/v1/nightly-summary/p-short")
        require(short.status_code == 422, f"short status {short.status_code}: {short.text}")

        revoked = client.post(f"{BASE_URL}/api/v1/consent/p-night/revoke")
        require(revoked.status_code == 200, f"revoke: {revoked.text}")
        blocked = summarize(client, "p-night")
        require(blocked["suppressed"] is True, f"blocked: {blocked}")
        require(blocked["brief"] is None, f"blocked brief: {blocked}")
        require(
            blocked["reason"] == "SUPPRESSED_PROFILING_OPT_OUT",
            f"blocked reason: {blocked}",
        )

    print("nightly summary e2e OK: stable, drift, flagged, short, revoked")


if __name__ == "__main__":
    main()
