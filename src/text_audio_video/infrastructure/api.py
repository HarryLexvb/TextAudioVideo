"""Existing Gemini/Groq/Whisper adapters with bounded, cancellable HTTP."""
from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path
from collections.abc import Callable
from typing import TypeVar

import requests

from ..domain.execution import JobCancelled, checkpoint, current_execution
from ..config import GEMINI_URL, GROQ_URL, GROQ_MODEL
from ..domain.errors import UserFacingError

T = TypeVar("T")
logger = logging.getLogger(__name__)


class ApiError(RuntimeError):
    def __init__(self, status: int | None, transient: bool):
        self.status = status
        self.transient = transient
        super().__init__(f"API request failed ({status or 'connection/timeout'})")


class ApiClient:
    # Safety valve, not a normal operational timeout: requests' read-timeout only bounds
    # gaps between socket reads, so a peer that trickles bytes can hold `_gate` past any
    # legitimate call duration. Without this bound, a second stuck caller would wait on the
    # gate forever, wedging every future Gemini/Groq/Whisper call for the rest of the process.
    _GATE_TIMEOUT = 120.0

    def __init__(self, gemini_keys=(), groq_key="", timeout=(5, 15)):
        self.gemini_keys = list(gemini_keys)
        self.groq_key = groq_key
        self.timeout = timeout
        self.session = requests.Session()
        self._gate = threading.Lock()
        self._slots = threading.BoundedSemaphore(2)

    def _wait(self, operation: Callable[[], T]) -> T:
        # At most two outstanding requests, including a request whose job was
        # cancelled. Network workers only return data; never finalize a video.
        while not self._slots.acquire(timeout=0.05):
            checkpoint()
        result: queue.Queue = queue.Queue(maxsize=1)

        def work():
            acquired = self._gate.acquire(timeout=self._GATE_TIMEOUT)
            try:
                if not acquired:
                    raise ApiError(None, True)
                result.put((True, operation()))
            except Exception as error:
                result.put((False, error))
            finally:
                if acquired:
                    self._gate.release()
                self._slots.release()

        threading.Thread(target=work, daemon=True, name="api-request").start()
        while True:
            checkpoint()
            try:
                ok, value = result.get(timeout=0.05)
            except queue.Empty:
                continue
            if not ok:
                raise value
            return value

    def request(self, url, *, attempts=2, **kwargs):
        def fetch():
            response = self.session.post(url, timeout=self.timeout, **kwargs)
            try:
                if response.status_code >= 400:
                    raise ApiError(response.status_code, response.status_code == 429 or response.status_code >= 500)
                return response.json()
            finally:
                response.close()

        for attempt in range(attempts):
            checkpoint()
            try:
                return self._wait(fetch)
            except ApiError as failure:
                error = failure
            except requests.RequestException:
                error = ApiError(None, True)
            if not error.transient or attempt + 1 >= attempts:
                raise error
            execution = current_execution.get()
            if execution:
                if execution.cancelled.wait(0.5 * 2**attempt):
                    raise JobCancelled("processing cancelled")
            else:
                time.sleep(0.5 * 2**attempt)
        raise ApiError(None, False)

    def transcribe(self, audio_path, api_key):
        if not api_key:
            raise ValueError("Configure an OpenAI API key to synchronize audio")
        # Bounded upload bytes (Whisper's 25 MB limit), not a live job tempfile.
        # Cancellation may clean the job directory while the HTTP worker unwinds.
        source = Path(audio_path)
        if source.stat().st_size > 25 * 1024 * 1024:
            raise UserFacingError("Whisper upload exceeds 25 MiB", code="AUDIO_FILE_TOO_LARGE")
        audio_bytes = source.read_bytes()
        def upload():
            response = self.session.post(
                    "https://api.openai.com/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    files={"file": (source.name, audio_bytes)},
                    data={"model": "whisper-1", "response_format": "verbose_json",
                          "timestamp_granularities[]": "word"}, timeout=self.timeout)
            try:
                if response.status_code >= 400:
                    raise ApiError(response.status_code, response.status_code == 429 or response.status_code >= 500)
                return response.json()
            finally:
                response.close()
        return self._wait(upload)

    def gemini_order(self, raw: str) -> str:
        prompt = (
            "Eres un editor de texto profesional. "
            "El texto que recibes puede estar desordenado, con párrafos mezclados, "
            "saltos de línea mal ubicados o errores de formato. "
            "Reorganiza el texto de manera coherente siguiendo estas reglas: "
            "(1) elimina saltos de línea innecesarios DENTRO de un párrafo; "
            "cada párrafo debe ser un bloque continuo de texto sin saltos internos; "
            "(2) separa párrafos con exactamente UNA línea en blanco; "
            "(3) conserva íntegramente todo el contenido original "
            "sin agregar ni omitir ideas, datos ni frases. "
            "Devuelve ÚNICAMENTE el texto reorganizado, "
            "sin explicaciones, comentarios ni encabezados.\n\n"
            f"TEXTO:\n{raw}"
        )
    
    
        for key in self.gemini_keys:
            try:
                result = self.request(GEMINI_URL, json={"contents": [{"parts": [{"text": prompt}]}]}, headers={"X-goog-api-key": key})
                return result["candidates"][0]["content"]["parts"][0]["text"].strip()
            except JobCancelled:
                raise
            except (ApiError, KeyError, IndexError, ValueError):
                logger.warning("Gemini failed; trying next configured provider")
        if self.groq_key:
            try:
                result = self.request(GROQ_URL, json={"model": GROQ_MODEL, "messages": [{"role": "user", "content": prompt}], "temperature": 0.1}, headers={"Authorization": f"Bearer {self.groq_key}"})
                return result["choices"][0]["message"]["content"].strip()
            except JobCancelled:
                raise
            except (ApiError, KeyError, IndexError, ValueError):
                logger.warning("Groq failed; original text retained")
        return raw.strip()
