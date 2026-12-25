from __future__ import annotations

import base64
import hashlib
import time
from dataclasses import dataclass
from typing import Protocol

import httpx
from common.model_usage import TokenUsageRecorder

DEFAULT_WHISPER_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_WHISPER_TIMEOUT_SECONDS = 4.0
CIRCUIT_OPEN_FAILURES = 3
CIRCUIT_RESET_SECONDS = 30.0
MAX_TRANSCRIPT_CHARS = 512
WHISPER_MODEL_ID = "whisper-bn-lora"
WHISPER_PROMPT_VERSION = "asr-transcribe-v1"


class WhisperError(RuntimeError):
    """Base error for the cloud ASR path (never affects local P1/P2)."""


class WhisperTimeout(WhisperError):
    """Raised on a strict ASR timeout so callers degrade deterministically."""


class WhisperUnavailable(WhisperError):
    """Raised when the circuit is open or the endpoint is unhealthy."""


class WhisperTransportError(WhisperError):
    """Raised for malformed payloads or non-200 responses."""


@dataclass(frozen=True)
class WhisperTranscript:
    transcript_bn: str
    confidence: float


def zeroize_audio(buffer: bytearray | memoryview) -> None:
    """Overwrite transient audio bytes in place before dropping the reference."""
    view = memoryview(buffer)
    for index in range(len(view)):
        view[index] = 0


class WhisperClientProtocol(Protocol):
    async def transcribe(
        self, audio: bytearray, locale_hint: str, dialect_hint: str
    ) -> WhisperTranscript: ...


class WhisperClient:
    """Async OpenAI-compatible client for the regional fine-tuned Whisper endpoint."""

    def __init__(
        self,
        base_url: str = DEFAULT_WHISPER_BASE_URL,
        *,
        timeout_seconds: float = DEFAULT_WHISPER_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
        usage_recorder: TokenUsageRecorder | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.transport = transport
        self._failure_count = 0
        self._opened_at = 0.0
        self.usage_recorder = (
            usage_recorder if usage_recorder is not None else TokenUsageRecorder()
        )

    def _circuit_open(self, now: float) -> bool:
        if self._failure_count < CIRCUIT_OPEN_FAILURES:
            return False
        if now - self._opened_at >= CIRCUIT_RESET_SECONDS:
            self._failure_count = 0
            return False
        return True

    def _record_failure(self) -> None:
        self._failure_count += 1
        if self._failure_count == CIRCUIT_OPEN_FAILURES:
            self._opened_at = time.monotonic()

    def _record_success(self) -> None:
        self._failure_count = 0

    async def transcribe(
        self, audio: bytearray, locale_hint: str, dialect_hint: str
    ) -> WhisperTranscript:
        now = time.monotonic()
        if self._circuit_open(now):
            raise WhisperUnavailable("voice ASR circuit is open")

        # Raw audio must never enter logs: only its digest and size are recorded.
        audio_digest = hashlib.sha256(bytes(audio)).hexdigest()
        audio_bytes = len(audio)
        try:
            payload = {
                "audio_base64": base64.b64encode(audio).decode("ascii"),
                "locale_hint": locale_hint,
                "dialect_hint": dialect_hint,
                "task": "transcribe",
                "language": "bn",
            }
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self.transport
            ) as client:
                response = await client.post(
                    f"{self.base_url}/v1/audio/transcriptions", json=payload
                )
        except httpx.TimeoutException as exc:
            self._record_failure()
            raise WhisperTimeout("whisper ASR timed out") from exc
        except httpx.HTTPError as exc:
            self._record_failure()
            raise WhisperUnavailable("whisper ASR endpoint unreachable") from exc
        finally:
            zeroize_audio(audio)

        if response.status_code >= 500:
            self._record_failure()
            raise WhisperUnavailable(f"whisper ASR upstream error: {response.status_code}")
        if response.status_code != 200:
            self._record_failure()
            raise WhisperTransportError(f"whisper ASR rejected request: {response.status_code}")

        try:
            payload = response.json()
            transcript = str(payload["text"]).strip()
            confidence = float(payload.get("confidence", 0.0))
        except (KeyError, TypeError, ValueError) as exc:
            self._record_failure()
            raise WhisperTransportError("whisper ASR returned a malformed payload") from exc

        if not transcript or len(transcript) > MAX_TRANSCRIPT_CHARS:
            self._record_failure()
            raise WhisperTransportError("whisper transcript missing or over length")

        confidence = min(max(confidence, 0.0), 1.0)
        self._record_success()
        self.usage_recorder.record(
            service="voice_asr_pipeline",
            model=WHISPER_MODEL_ID,
            prompt_version=WHISPER_PROMPT_VERSION,
            evidence={
                "audio_sha256": audio_digest,
                "locale_hint": locale_hint,
                "dialect_hint": dialect_hint,
            },
            input_text=(
                f"audio_sha256={audio_digest}; bytes={audio_bytes}; "
                f"locale={locale_hint}; dialect={dialect_hint}"
            ),
            output_text=transcript,
            latency_ms=(time.monotonic() - now) * 1000.0,
            template_used=False,
            real_model_ran=True,
        )
        return WhisperTranscript(transcript_bn=transcript, confidence=confidence)
