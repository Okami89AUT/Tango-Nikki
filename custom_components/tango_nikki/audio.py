"""Aussprache als Audiodatei – ohne Home-Assistant-Anteile.

So machen es Lern-Apps (Anki-Decks, WaniKani, Duolingo): Die Aussprache liegt als fertige MP3-Datei vor und wird
mit dem Audio-Element des Browsers abgespielt. Das funktioniert in jedem Browser, unabhängig davon, welche Stimmen
auf dem Gerät installiert sind. Die Sprachausgabe des Browsers bleibt in der App nur Ersatz.

GET /api/tango_nikki/audio?t=<Lesung>
  1. eigene Aufnahme:   <Datenordner>/audio/eigene/<Lesung>.mp3   (von Hand abgelegt, hat immer Vorrang)
  2. schon erzeugt:     <Datenordner>/audio/<Schlüssel>.<Endung>
  3. sonst einmal erzeugen (Sprachausgabe von Home Assistant), speichern, ausliefern.
Erzeugte Dateien ändern sich nie; der Browser darf sie deshalb dauerhaft zwischenspeichern.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import pathlib
import re
import time
import unicodedata
from typing import Awaitable, Callable

from aiohttp import web

from .limits import SlidingLog

_LOGGER = logging.getLogger(__name__)

AUDIO_PATH = "audio"
MAX_TEXT_LEN = 40
MAX_AUDIO_BYTES = 2 * 1024 * 1024
LIMIT_GEN_IP = 60          # neu erzeugte Dateien je Adresse und Minute
LIMIT_GEN_TOTAL = 600      # neu erzeugte Dateien insgesamt je Stunde
_TYPES = {"mp3": "audio/mpeg", "ogg": "audio/ogg", "wav": "audio/wav", "flac": "audio/flac", "m4a": "audio/mp4"}
# Hiragana, Katakana (auch Halbbreite), Kanji, Wiederholungszeichen, Langvokal, Mittelpunkt, Welle
_ALLOWED = re.compile(r"^[぀-ヿㇰ-ㇿ㐀-䶿一-鿿豈-﫿ｦ-ﾟ々〆ー・〜～]+$")

Provider = Callable[[str], Awaitable["tuple[bytes, str]"]]


class AudioUnavailable(Exception):
    """Die Sprachausgabe kann gerade keine Datei liefern (Grund steht in der Meldung)."""


def audio_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def clean_text(raw: str) -> str | None:
    text = unicodedata.normalize("NFC", (raw or "").strip())
    if not text or len(text) > MAX_TEXT_LEN or not _ALLOWED.match(text):
        return None
    return text


def _json(status: int, code: str, message: str, headers=None) -> web.Response:
    body = json.dumps({"ok": False, "code": code, "error": message}, ensure_ascii=False).encode("utf-8")
    h = {"Cache-Control": "no-store"}
    h.update(headers or {})
    return web.Response(status=status, body=body, content_type="application/json", headers=h)


class AudioService:
    def __init__(self, data_dir: str, provider: Provider | None, *, clock=time.time) -> None:
        self.dir = pathlib.Path(data_dir) / "audio"
        self.own_dir = self.dir / "eigene"
        self._provider = provider
        self._clock = clock
        self._locks: dict[str, asyncio.Lock] = {}
        self._gen_ip = SlidingLog(LIMIT_GEN_IP, 60, 10000)
        self._gen_total = SlidingLog(LIMIT_GEN_TOTAL, 3600, 10)

    # ---- Dateien ----
    def _find(self, text: str) -> pathlib.Path | None:
        own = self.own_dir / f"{text}.mp3"
        if own.is_file():
            return own
        key = audio_key(text)
        for ext in _TYPES:
            p = self.dir / f"{key}.{ext}"
            if p.is_file():
                return p
        return None

    def _write(self, text: str, data: bytes, ext: str) -> pathlib.Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        target = self.dir / f"{audio_key(text)}.{ext}"
        tmp = target.with_suffix(target.suffix + ".tmp")
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
        return target

    @staticmethod
    def _read(path: pathlib.Path) -> bytes:
        return path.read_bytes()

    async def _respond(self, path: pathlib.Path, request: web.Request) -> web.Response:
        loop = asyncio.get_running_loop()
        data = await loop.run_in_executor(None, self._read, path)
        ext = path.suffix.lstrip(".").lower()
        etag = '"' + hashlib.sha256(data).hexdigest()[:20] + '"'
        own = path.parent == self.own_dir
        headers = {
            # eigene Aufnahmen können ersetzt werden -> kurz zwischenspeichern; erzeugte nie geändert -> dauerhaft
            "Cache-Control": "public, max-age=3600" if own else "public, max-age=31536000, immutable",
            "ETag": etag,
        }
        if request.headers.get("If-None-Match") == etag:
            return web.Response(status=304, headers=headers)
        return web.Response(body=data, content_type=_TYPES.get(ext, "application/octet-stream"), headers=headers)

    # ---- Aufruf ----
    async def handle(self, request: web.Request) -> web.Response:
        text = clean_text(request.query.get("t", ""))
        if text is None:
            return _json(400, "bad_text", f"„t“ muss 1 bis {MAX_TEXT_LEN} japanische Zeichen (Kana oder Kanji) enthalten.")
        loop = asyncio.get_running_loop()
        found = await loop.run_in_executor(None, self._find, text)
        if found:
            return await self._respond(found, request)
        if self._provider is None:
            return _json(503, "no_tts", "Auf dem Home Assistant ist keine Sprachausgabe mit Japanisch eingerichtet.")
        key = audio_key(text)
        lock = self._locks.setdefault(key, asyncio.Lock())
        try:
            async with lock:
                found = await loop.run_in_executor(None, self._find, text)
                if found:
                    return await self._respond(found, request)
                now = self._clock()
                ip = request.remote or "unbekannt"
                wait = max(self._gen_ip.retry_after(ip, now), self._gen_total.retry_after("alle", now))
                if wait:
                    return _json(429, "rate_limited", "Zu viele neue Audiodateien auf einmal – bitte kurz warten.", {"Retry-After": str(wait)})
                self._gen_ip.add(ip, now)
                self._gen_total.add("alle", now)
                try:
                    data, ext = await self._provider(text)
                except AudioUnavailable as err:
                    return _json(503, "no_tts", str(err))
                except Exception:  # noqa: BLE001 – Fehler der Sprachausgabe dürfen die App nicht stören
                    _LOGGER.exception("Tango-Nikki: Audio für „%s“ konnte nicht erzeugt werden", text)
                    return _json(502, "tts_failed", "Die Sprachausgabe von Home Assistant hat keine Audiodatei geliefert.")
                ext = (ext or "mp3").lower().lstrip(".")
                if ext not in _TYPES or not data or len(data) > MAX_AUDIO_BYTES:
                    return _json(502, "tts_failed", "Die Sprachausgabe hat eine unbrauchbare Datei geliefert.")
                path = await loop.run_in_executor(None, self._write, text, data, ext)
                return await self._respond(path, request)
        finally:
            if not lock.locked() and self._locks.get(key) is lock:
                self._locks.pop(key, None)


def add_audio_route(app: web.Application, service: AudioService, prefix: str) -> None:
    app.router.add_get(f"{prefix}/{AUDIO_PATH}", service.handle)
