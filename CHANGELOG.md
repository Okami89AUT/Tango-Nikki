# Änderungsprotokoll

## 0.2.2 – 2026-12-08

* Hinweis bei fehlender japanischer Stimme passend zum Gerät (iPhone, Windows, Android), mit Tipp auf Chrome/Edge, die ohne Installation vorlesen.

## 0.2.1 – 2026-12-08

* Vorlesen robuster: kein Abbrechen direkt vor dem Sprechen mehr (Safari/Chrome verschluckten dabei die Ausgabe), angehaltene Sprachausgabe wird fortgesetzt.
* Kommt kein Ton, zeigt die App jetzt einen Hinweis: fehlende japanische Stimme, Lautlos-Schalter oder die Fehlermeldung des Browsers.

## 0.2.0 – 2026-12-08

* App v0.4: Abgleich mit dem Home Assistant. Einmal anmelden (oder Zugang mit Einladungscode anlegen), danach gleicht die App beim Öffnen und kurz nach jeder Antwort ab.
* Zusammenführen statt Überschreiben: je Karte gewinnt die neuere Antwort, Tageszähler und neue Karten werden je Gerät gezählt, Einstellungen nach Zeitstempel.
* Kennungen der N5-Karten auf Wort + Lesung umgestellt (alte Stände werden umgerechnet).
* Ausgelegt auf eine Person: Anleitung mit `max_persons: 1`.

## 0.1.0 – 2026-12-08

* Server-Baustein aus Aiki-Nikki 1.6.1 übernommen und umbenannt: Domain `tango_nikki`, Schnittstelle `/api/tango_nikki/…`, App-Seite `/japanisch`, Datenordner `/config/tango_nikki`, Einladungscode `tango_invite_code`. Alle 273 Server-Prüfungen grün.
* App „Japanisch täglich“ v0.3 beigelegt: Tagesminimum 5 Karten, Wiederholung nach 1/3/7/14/30/60 Tagen, Serienzähler, Vorlesen (ja-JP), Symbole, Stapel „Unsere Wörter“ und JLPT N5. Speichert vorerst nur im Browser.
