"""Tango-Nikki – zentraler Speicher für den „Japanisch täglich“ (Anbindung an Home Assistant).

Die eigentliche Arbeit steckt in store.py (Speicherung) und api.py (Schnittstelle); beide kennen Home Assistant nicht.
Diese Datei richtet nur ein: Einstellungen lesen, Speicher laden, die Aufrufe unter /api/tango_nikki/… anmelden.
"""
from __future__ import annotations

import logging
import os
from datetime import timedelta

import voluptuous as vol

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.discovery import async_load_platform
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .api import PREFIX, ROUTES, Api
from .audio import AUDIO_PATH, AudioService, AudioUnavailable
from .const import (
    CONF_DATA_DIR,
    CONF_HISTORY_DAYS,
    CONF_INVITE_CODE,
    CONF_MAX_PERSONS,
    CONF_PAGE_FILE,
    CONF_TTS_ENGINE,
    DEFAULT_DATA_DIRNAME,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_MAX_PERSONS,
    DOMAIN,
    MAX_CODE_LEN,
    MIN_CODE_LEN,
)
from .identity import InvalidName, normalize_name
from .page import PAGE_URL, make_page_handler, resolve_page_path
from .store import NotFound, PersonStore, StoreError, is_inside

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Any(
            None,
            vol.Schema(
                {
                    vol.Optional(CONF_INVITE_CODE): vol.All(cv.string, vol.Length(min=MIN_CODE_LEN, max=MAX_CODE_LEN)),
                    vol.Optional(CONF_MAX_PERSONS, default=DEFAULT_MAX_PERSONS): vol.All(vol.Coerce(int), vol.Range(min=1, max=200)),
                    vol.Optional(CONF_HISTORY_DAYS, default=DEFAULT_HISTORY_DAYS): vol.All(vol.Coerce(int), vol.Range(min=0, max=365)),
                    vol.Optional(CONF_DATA_DIR): cv.string,
                    vol.Optional(CONF_PAGE_FILE): cv.string,
                    vol.Optional(CONF_TTS_ENGINE): cv.string,
                }
            ),
        )
    },
    extra=vol.ALLOW_EXTRA,
)

SERVICE_DELETE_PERSON = "person_loeschen"
_SERVICE_SCHEMA = vol.Schema({vol.Required("name"): cv.string})

_PRUNE_EVERY = timedelta(hours=6)
_PURGE_EVERY = timedelta(hours=1)   # fällige Löschungen (24-Stunden-Frist) einsammeln


def _make_view(method: str, path: str, handler) -> type[HomeAssistantView]:
    """Eine Ansicht je Aufruf; die Anmeldung läuft über Name + Zugangscode, nicht über Home Assistant."""

    async def respond(self, request):
        return await handler(request)

    return type(
        f"TangoNikki_{path.replace('-', '_')}_View",
        (HomeAssistantView,),
        {
            "url": f"{PREFIX}/{path}",
            "name": f"api:{DOMAIN}:{path}",
            "requires_auth": False,
            "cors_allowed": False,
            method.lower(): respond,
        },
    )


_JA_LANGUAGES = ("ja", "ja-JP", "ja_JP")


def _make_tts_provider(hass: HomeAssistant, configured: str | None):
    """Erzeugt Audio über die Sprachausgabe von Home Assistant (tts). Ohne Einstellung: erste Engine, die Japanisch kann."""
    chosen: dict[str, tuple[str, str]] = {}

    async def _generate(engine: str, language: str, text: str) -> tuple[bytes, str]:
        from homeassistant.components import tts  # erst hier: tts muss beim Start nicht geladen sein

        media_id = tts.generate_media_source_id(hass, text, engine=engine, language=language, cache=False)
        ext, data = await tts.async_get_media_source_audio(hass, media_id)
        return data, ext

    async def provide(text: str) -> tuple[bytes, str]:
        if "tts" not in hass.config.components:
            raise AudioUnavailable("Auf dem Home Assistant ist keine Sprachausgabe (tts) eingerichtet.")
        if "x" in chosen:
            engine, language = chosen["x"]
            return await _generate(engine, language, text)
        engines = [configured] if configured else sorted(hass.states.async_entity_ids("tts"))
        last = None
        for engine in engines:
            for language in _JA_LANGUAGES:
                try:
                    result = await _generate(engine, language, text)
                except Exception as err:  # noqa: BLE001 – nächste Engine/Sprache probieren
                    last = err
                    continue
                chosen["x"] = (engine, language)
                _LOGGER.info("Tango-Nikki: Aussprache kommt von %s (Sprache %s)", engine, language)
                return result
        _LOGGER.warning("Tango-Nikki: keine Sprachausgabe mit Japanisch gefunden (%s); letzte Meldung: %s", engines, last)
        raise AudioUnavailable("Keine Sprachausgabe auf dem Home Assistant kann Japanisch. Tipp: Google Translate TTS einrichten.")

    return provide


def _make_audio_view(handler) -> type[HomeAssistantView]:
    async def get(self, request):
        return await handler(request)

    return type(
        "TangoNikkiAudioView",
        (HomeAssistantView,),
        {
            "url": f"{PREFIX}/{AUDIO_PATH}",
            "name": f"api:{DOMAIN}:{AUDIO_PATH}",
            "requires_auth": False,
            "cors_allowed": False,
            "get": get,
        },
    )


def _make_page_view(path_getter) -> type[HomeAssistantView]:
    """Die App-Seite unter /japanisch (mit Zwischenspeicher-Regeln, die Updates sofort sichtbar machen)."""
    handler = make_page_handler(path_getter)

    async def get(self, request):
        return await handler(request)

    return type(
        "TangoNikkiPageView",
        (HomeAssistantView,),
        {
            "url": PAGE_URL,
            "extra_urls": [PAGE_URL + "/"],
            "name": f"{DOMAIN}:page",
            "requires_auth": False,
            "cors_allowed": False,
            "get": get,
        },
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    conf = config.get(DOMAIN) or {}
    package_dir = os.path.dirname(os.path.abspath(__file__))
    data_dir = hass.config.path(conf.get(CONF_DATA_DIR) or DEFAULT_DATA_DIRNAME)
    if is_inside(data_dir, package_dir):
        # HACS ersetzt bei jeder Aktualisierung den ganzen Ordner des Bausteins – Daten darin wären danach weg.
        _LOGGER.error(
            "Tango-Nikki: Der Datenordner %s liegt im Ordner des Bausteins (%s). Bei einer Aktualisierung "
            "über HACS würden die Daten gelöscht. Bitte data_dir ändern (Standard: tango_nikki neben custom_components).",
            data_dir,
            package_dir,
        )
        return False
    history_days = conf.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS)
    max_persons = conf.get(CONF_MAX_PERSONS, DEFAULT_MAX_PERSONS)
    store = PersonStore(data_dir, history_days=history_days, max_persons=max_persons)
    try:
        await store.async_load()
    except StoreError as err:
        _LOGGER.error("Tango-Nikki: Datenordner %s nicht nutzbar: %s", data_dir, err)
        return False

    invite = conf.get(CONF_INVITE_CODE)
    api = Api(store, invite_code=invite)
    for method, path, handler_name in ROUTES:
        hass.http.register_view(_make_view(method, path, getattr(api, handler_name)))
    audio = AudioService(data_dir, _make_tts_provider(hass, conf.get(CONF_TTS_ENGINE)))
    hass.http.register_view(_make_audio_view(audio.handle))
    page_file = resolve_page_path(hass.config.config_dir, conf.get(CONF_PAGE_FILE), package_dir)
    hass.http.register_view(_make_page_view(lambda: page_file))

    async def _prune(_now) -> None:
        try:
            await store.prune()
        except StoreError as err:
            _LOGGER.warning("Tango-Nikki: Aufräumen der Tagessicherungen fehlgeschlagen: %s", err)

    async_track_time_interval(hass, _prune, _PRUNE_EVERY)

    async def _purge(_now) -> None:
        try:
            await store.purge_due()
        except StoreError as err:
            _LOGGER.warning("Tango-Nikki: fällige Löschungen konnten nicht ausgeführt werden: %s", err)

    async_track_time_interval(hass, _purge, _PURGE_EVERY)

    # Übersicht der angelegten Personen: ein Sensor fürs Dashboard, dazu ein Dienst zum Entfernen einer Person.
    # Der Dienst löscht SOFORT (ohne die 24-Stunden-Frist): Er ist für dich als Betreiber gedacht, nicht für den,
    # der den Zugang benutzt – und genau für den Fall, dass ein Zugangscode verloren ist.
    hass.data[DOMAIN] = {"store": store, "max_persons": max_persons}

    async def _delete_person(call) -> None:
        roh = call.data["name"]
        try:
            pid = normalize_name(roh)[0]
        except InvalidName as err:
            _LOGGER.error("Tango-Nikki: „%s“ ist kein gültiger Name (%s)", roh, err)
            return
        try:
            await store.delete(pid)
        except NotFound:
            _LOGGER.warning("Tango-Nikki: Es gibt keine Person „%s“ (Kennung %s)", roh, pid)
            return
        except StoreError as err:
            _LOGGER.error("Tango-Nikki: Person %s konnte nicht gelöscht werden: %s", pid, err)
            return
        _LOGGER.warning("Tango-Nikki: Person %s wurde über den Dienst gelöscht (Sicherungen bleiben %d Tage)", pid, history_days)

    hass.services.async_register(DOMAIN, SERVICE_DELETE_PERSON, _delete_person, schema=_SERVICE_SCHEMA)
    hass.async_create_task(async_load_platform(hass, "sensor", DOMAIN, {}, config))

    if invite is None:
        _LOGGER.warning(
            "Tango-Nikki: kein invite_code eingestellt – neue Personen können nicht angelegt werden (vorhandene bleiben nutzbar)"
        )
    _LOGGER.info("Tango-Nikki bereit: %d Person(en), Daten in %s, App-Seite aus %s", store.count(), data_dir, page_file)
    return True
