# Tango-Nikki

単語日記 (*tango nikki*, „Vokabel-Tagebuch“): **Japanisch täglich**, ein kleiner Vokabeltrainer mit Lernkarten und Wiederholung in wachsenden Abständen, zusammen mit einem **zentralen Speicher auf deinem Home Assistant**. Der Lernstand ist damit auf iPhone und PC derselbe.

Gleiche Bauweise wie [Aiki-Nikki](https://github.com/Okami89AUT/Aiki-Nikki): Der Server-Baustein stammt von dort, mit eigenem Namen, eigener Adresse und eigenem Datenordner. Beide laufen nebeneinander auf demselben Home Assistant, ohne sich zu stören.

## Was drin ist

* **Die App** `japanisch-taeglich.html`: tägliches Minimum von 5 Karten, Serienzähler, Vorlesen in japanischer Sprache, Symbole zur Bedeutung. Stapel: „Unsere Wörter“ und Grundwortschatz JLPT N5.
* **Server-Baustein** („Custom Integration“) für Home Assistant: eine Datei je Person, Anmeldung mit Name und Zugangscode, Anlegen neuer Personen nur mit Einladungscode, Konflikterkennung, Tagessicherungen, Sperren gegen Raten von Zugangscodes. Läuft innerhalb von Home Assistant: kein Add-on, kein zweiter Port.

**Stand 0.3.0:** Server-Baustein und App mit Abgleich sind fertig. Eingerichtet für **eine Person** (mich); weitere Personen lassen sich später freigeben, indem man `max_persons` erhöht.

## Installation

1. In Home Assistant **HACS** öffnen, oben rechts die drei Punkte, **Benutzerdefinierte Repositories**. Adresse `https://github.com/Okami89AUT/Tango-Nikki`, Typ **Integration**.
2. **Tango-Nikki** in HACS suchen und **herunterladen**.
3. Einladungscode in `/config/secrets.yaml` ergänzen (6 bis 64 Zeichen):

   ```yaml
   tango_invite_code: mein-einladungscode-2026
   ```

4. In `/config/configuration.yaml` ergänzen:

   ```yaml
   tango_nikki:
     invite_code: !secret tango_invite_code
     max_persons: 1          # nur ich; später erhöhen, um weitere Personen freizugeben
   ```

5. Home Assistant neu starten.

Die App ist danach unter `http://homeassistant.local:8123/japanisch` erreichbar (bzw. deine Adresse, aus dem Internet nur über **https**). Test des Servers: `…/api/tango_nikki/ping`.

Beim ersten Öffnen unten bei „Speicher auf dem Home Assistant“ auf **Erstes Mal? Zugang anlegen** tippen: Name, Zugangscode und Einladungscode. Auf jedem weiteren Gerät nur noch mit Name und Zugangscode anmelden. Der Lernstand wird zusammengeführt, nicht überschrieben: je Karte gilt die neuere Antwort, die Tageszähler werden je Gerät gezählt und zusammengezählt.

Die Schnittstelle ist dieselbe wie bei Aiki-Nikki ([Beschreibung dort](https://github.com/Okami89AUT/Aiki-Nikki/blob/main/docs/SCHNITTSTELLE.md)), nur unter `/api/tango_nikki/…`. Daten liegen in `/config/tango_nikki`.

## Aussprache

Wie bei Anki-Decks, WaniKani oder Duolingo kommt die Aussprache als **fertige Audiodatei** und nicht von den Stimmen des Browsers. Damit klingt sie auf jedem Gerät gleich und funktioniert auch in Firefox.

* Beim ersten Abruf eines Wortes erzeugt der Baustein die Datei über die **Sprachausgabe von Home Assistant** (z. B. *Google Translate TTS*, kann Japanisch) und legt sie in `/config/tango_nikki/audio/` ab. Jedes Wort wird nur einmal erzeugt.
* Welche Sprachausgabe: ohne Einstellung die erste, die Japanisch kann; sonst `tts_engine: tts.<deine_engine>` unter `tango_nikki:`.
* **Eigene Aufnahmen** (z. B. von einer Muttersprachlerin) haben Vorrang: als `/config/tango_nikki/audio/eigene/<Lesung in Kana>.mp3` ablegen, etwa `みず.mp3`.
* Ist der Home Assistant nicht erreichbar, liest die App mit der Stimme des Browsers vor, sofern eine japanische installiert ist.

## Für Entwickler

```
pip install aiohttp pyyaml
python tests/test_server.py
python tests/test_audio.py
```

## Quellen und Lizenz

* Wortschatz JLPT N5 aus [Open Anki JLPT Decks](https://github.com/jamsinclair/open-anki-jlpt-decks) (MIT-Lizenz, © 2020 Jamie Sinclair; Daten ursprünglich von tanos.co.uk).
* Server-Baustein aus [Aiki-Nikki](https://github.com/Okami89AUT/Aiki-Nikki) (MIT).
* Dieses Projekt: [MIT-Lizenz](LICENSE). Nutzung ohne jede Gewähr.
