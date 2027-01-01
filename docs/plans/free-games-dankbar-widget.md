# DMS-Plugin "Gratis-Spiele": Entwurf

## Ziel und Warum
Alle Gratis-Angebote in DMS auf einen Blick, nach Plattform und "abgeholt" filterbar. Nichts verpassen, ohne etwas doppelt zu pflegen.

## Ziele
- Pill in der DankBar mit Anzahl offener Angebote, Popout mit Liste (Titel, Plattform, Restzeit, Link)
- Filter: Alle / GOG / Epic / Steam, "nur nicht abgeholte"
- Abgeholt-Status automatisch aus den lokalen Bibliotheken, manueller Haken als Fallback

## Nicht-Ziele
- Kein Auto-Claim
- Kein Auslesen von Passwörtern, Cookies oder Tokens
- Kein eigener Server
- Amazon vorerst nicht

## Vorgaben
- FOSS, datensparsam
- Repo-Änderungen als Pull Request, Review und Merge durch Niklas

## Betrachtete Ansätze
1. **Fertiges RSS-Plugin mit LootScraper-Feed:** kein Aufwand, aber kein Abgeholt-Status.
2. **Eigenes Plugin, Abgleich mit Heroic-Bibliothek:** etwas Code, dafür Status ohne Logins im Plugin. **Gewählt.**
3. **Eigenes Plugin mit Browser-Sitzung oder Auto-Claim:** verworfen, Risiko für die Accounts.

## Daten
- Angebote: `https://feed.eikowagenknecht.com/lootscraper_{gog,epic,steam}_game.xml` (Atom; Titel "Quelle (Game, PC) - Name", Gültigkeit im Inhalt, Link zum Store)
- GOG: `~/.config/heroic/store_cache/gog_library.json` -> `games[].title`
- Epic: `~/.config/heroic/store_cache/legendary_library.json` -> `library[].title`
- Steam: Web API mit eigenem API-Key, zweiter Schritt, vorher prüfen

## Verhalten
- Abgleich über normalisierten Titel (Kleinschreibung, ohne ™ ® und Satzzeichen), nur innerhalb derselben Plattform, nur exakte Treffer
- Kein Treffer heißt "offen"; der manuelle Haken überschreibt
- Der Status ist so aktuell wie Heroics letzte Bibliotheks-Synchronisation; deren Zeitstempel wird angezeigt
- Feed oder Datei nicht lesbar: Hinweis im Popout, letzter Stand bleibt

## Dem Umsetzer überlassen
Abrufintervall, Layout-Details, Speicherung der manuellen Haken.

## Umsetzungsplan
1. `FreeGames/backend/freegames.py` mit Offline-Tests (`FreeGames/tests/test_backend.py`).
   - `status` -> `{ok, offers:[{key,platform,title,url,validTo,claimed,source}], libraries:{gog,epic:{found,updatedAt}}, errors:[]}`; `source` ist `library`, `manual` oder leer
   - `mark <key> <0|1>` speichert den manuellen Haken
2. QML: `Widget.qml`, `components/{Backend,BarPill,Panel}.qml`; Lint gegen den DMS-Quellcode.
3. Registry-Eintrag, READMEs, PR.

Abweichung zum Entwurf: Steam-Angebote werden angezeigt, der Abgeholt-Status dafür ist vorerst nur manuell.

## Review-Schwerpunkte
1. Feed nicht erreichbar oder kaputt: letzter Stand bleibt, Hinweis im Popout.
2. Heroic fehlt oder Datei halb geschrieben: Angebote bleiben sichtbar.
3. Abgelaufene Angebote erscheinen nicht.
4. Titel mit ™/®/Editionszusatz werden gefunden, DLCs oder Fortsetzungen nicht fälschlich.
5. Fremde Feed-Inhalte: nur https-Links, Titel als Klartext.

Nachtrag nach dem ersten Test: GamerPower als zweite Quelle (nur PC-Vollspiele für GOG, Epic, Steam; Link zu GamerPower im Popout), weil LootScraper viele Angebote nicht führt.
