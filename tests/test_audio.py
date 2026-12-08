"""Prüfungen für audio.py (Aussprache als Datei) – ohne Home Assistant.

Aufruf: python3 tests/test_audio.py
"""
import asyncio
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import load_modules  # noqa: E402  (hängt das Paket ein)

load_modules()
import importlib  # noqa: E402

AUDIO = importlib.import_module("tango_nikki.audio")
from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

ok = 0
fail = 0


def check(name, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FEHLER {name}: erwartet {want!r}, bekommen {got!r}")


class FakeTTS:
    def __init__(self, delay=0.0):
        self.calls = []
        self.delay = delay
        self.mode = "ok"

    async def __call__(self, text):
        self.calls.append(text)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.mode == "unavailable":
            raise AUDIO.AudioUnavailable("keine Sprachausgabe")
        if self.mode == "boom":
            raise RuntimeError("kaputt")
        if self.mode == "empty":
            return b"", "mp3"
        return b"ID3" + text.encode("utf-8"), "mp3"


async def client_for(service):
    app = web.Application()
    AUDIO.add_audio_route(app, service, "/api/tango_nikki")
    c = TestClient(TestServer(app))
    await c.start_server()
    return c


async def main():
    d = tempfile.mkdtemp(prefix="tango-audio-")
    tts = FakeTTS()
    clock = [1000.0]
    svc = AUDIO.AudioService(d, tts, clock=lambda: clock[0])
    c = await client_for(svc)
    try:
        # Eingaben
        for bad in ["", "abc", "a" * 3, "水" * 41, "<b>", "../x", "みず.mp3", "みず/x"]:
            r = await c.get("/api/tango_nikki/audio", params={"t": bad})
            check(f"T1 ungültig {bad[:10]!r}", r.status, 400)
        check("T1 keine Erzeugung bei ungültigen Eingaben", tts.calls, [])

        # erzeugen, speichern, zweites Mal aus der Datei
        r = await c.get("/api/tango_nikki/audio", params={"t": "みず"})
        check("T2 Status", r.status, 200)
        check("T2 Typ", r.headers.get("Content-Type"), "audio/mpeg")
        check("T2 Inhalt", await r.read(), b"ID3" + "みず".encode())
        check("T2 Zwischenspeicher", r.headers.get("Cache-Control"), "public, max-age=31536000, immutable")
        etag = r.headers.get("ETag")
        r = await c.get("/api/tango_nikki/audio", params={"t": "みず"})
        check("T2 zweiter Abruf", r.status, 200)
        check("T2 nur einmal erzeugt", tts.calls, ["みず"])
        files = sorted(p.name for p in pathlib.Path(d, "audio").iterdir())
        check("T2 Datei liegt im Ordner", files, [AUDIO.audio_key("みず") + ".mp3"])
        r = await c.get("/api/tango_nikki/audio", params={"t": "みず"}, headers={"If-None-Match": etag})
        check("T2 304 bei gleichem ETag", r.status, 304)

        # Kanji, Katakana, Langvokal, NFC
        for t in ["温泉", "コーヒー", "面倒くさい", "々"]:
            r = await c.get("/api/tango_nikki/audio", params={"t": t})
            check(f"T3 erlaubt {t}", r.status, 200)

        # gleichzeitige Anfragen erzeugen nur einmal
        slow = FakeTTS(delay=0.05)
        svc2 = AUDIO.AudioService(tempfile.mkdtemp(), slow)
        c2 = await client_for(svc2)
        rs = await asyncio.gather(*[c2.get("/api/tango_nikki/audio", params={"t": "はしる"}) for _ in range(5)])
        check("T4 alle 200", [r.status for r in rs], [200] * 5)
        check("T4 einmal erzeugt", slow.calls, ["はしる"])
        await c2.close()

        # eigene Aufnahme hat Vorrang
        own = pathlib.Path(d, "audio", "eigene")
        own.mkdir(parents=True, exist_ok=True)
        (own / "みず.mp3").write_bytes(b"EIGENE")
        r = await c.get("/api/tango_nikki/audio", params={"t": "みず"})
        check("T5 eigene Aufnahme", await r.read(), b"EIGENE")
        check("T5 kurz zwischenspeichern", r.headers.get("Cache-Control"), "public, max-age=3600")

        # Fehler der Sprachausgabe
        tts.mode = "unavailable"
        r = await c.get("/api/tango_nikki/audio", params={"t": "あるく"})
        check("T6 keine Sprachausgabe -> 503", r.status, 503)
        check("T6 Code", (await r.json())["code"], "no_tts")
        tts.mode = "boom"
        r = await c.get("/api/tango_nikki/audio", params={"t": "あせ"})
        check("T6 Ausnahme -> 502", r.status, 502)
        tts.mode = "empty"
        r = await c.get("/api/tango_nikki/audio", params={"t": "からだ"})
        check("T6 leere Datei -> 502", r.status, 502)
        check("T6 nichts Kaputtes gespeichert", AUDIO.audio_key("からだ") + ".mp3" in [p.name for p in pathlib.Path(d, "audio").iterdir()], False)
        tts.mode = "ok"
        r = await c.get("/api/tango_nikki/audio", params={"t": "からだ"})
        check("T6 danach klappt es", r.status, 200)

        # ohne Sprachausgabe überhaupt
        svc3 = AUDIO.AudioService(tempfile.mkdtemp(), None)
        c3 = await client_for(svc3)
        r = await c3.get("/api/tango_nikki/audio", params={"t": "みず"})
        check("T7 ohne Anbieter -> 503", r.status, 503)
        await c3.close()

        # Grenze für neue Dateien je Adresse
        tts4 = FakeTTS()
        svc4 = AUDIO.AudioService(tempfile.mkdtemp(), tts4, clock=lambda: clock[0])
        c4 = await client_for(svc4)
        kana = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをんがぎぐげござじずぜぞだぢづでど"
        codes = []
        for i in range(AUDIO.LIMIT_GEN_IP + 1):
            r = await c4.get("/api/tango_nikki/audio", params={"t": kana[i % len(kana)] + kana[i // len(kana)]})
            codes.append(r.status)
        check("T8 bis zur Grenze 200", codes[:-1], [200] * AUDIO.LIMIT_GEN_IP)
        check("T8 danach 429", codes[-1], 429)
        r = await c4.get("/api/tango_nikki/audio", params={"t": kana[0] + kana[0]})
        check("T8 vorhandene Datei trotz Grenze", r.status, 200)
        clock[0] += 61
        r = await c4.get("/api/tango_nikki/audio", params={"t": "ぱぴ"})
        check("T8 nach einer Minute wieder frei", r.status, 200)
        await c4.close()
    finally:
        await c.close()
    print(f"\nAudio: {ok} von {ok + fail} Prüfungen bestanden" + (" — alles grün" if not fail else ""))
    return fail


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
