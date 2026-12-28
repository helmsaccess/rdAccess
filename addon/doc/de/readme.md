# RD Access Orca Mod

RD Access Orca Mod ist ein Fork von [RDAccess (Remote Desktop Accessibility)][rdaccess] von [Leonard de Ruijter][leonard].
Die gesamte Remotedesktop-Unterstützung dieses Add-ons ist seine Arbeit: Client- und Serveraufbau, die Remote-Treiber für Sprache und Braille, das Protokoll, die Citrix-Unterstützung und die Einbindung von RD Pipe, der Bibliothek, die NVDA mit dem Remotedesktop-Client verbindet.
Herzlichen Dank an Leonard für Entwicklung und Pflege von RDAccess und für die Veröffentlichung unter der GPL, die diesen Fork erst möglich macht.

RDAccess ist ein eigenständiges Projekt und selbst kein Fork.
Es baut auf weiteren Arbeiten auf, denen ebenfalls Dank gilt:

* [RD Pipe][rdpipe], ebenfalls von Leonard de Ruijter, stellt den virtuellen Kanal im Remotedesktop-Client bereit.
* Aufbau und Build-System stammen aus der [NVDA-Add-on-Vorlage][template] der NVDA-Add-on-Gemeinschaft, gepflegt von NV Access.
* Das Protokoll folgt dem Nachrichtenformat von NVDAs Fernzugriff, der aus dem Add-on [NVDA Remote][nvdaremote] von Tyler Spivey und Christopher Toth hervorgegangen ist.

Dieser Fork wird von Emanuel Helms (<emanuel@helmsaccess.de>) gepflegt.
Er steht in keiner Verbindung zum ursprünglichen Autor und wird nicht von ihm unterstützt.
Fehler in diesem Fork bitte [hier][issues] melden, nicht beim RDAccess-Projekt.

* Autor dieses Forks: Emanuel Helms
* Ursprünglicher Autor: [Leonard de Ruijter][leonard]
* Linux-Gegenstück: [Orca Remote][orcaremote]
* NVDA-Kompatibilität: 2026.1 und neuer
* Lizenz: GNU General Public License, Version 2 oder neuer

## Was dieser Fork ergänzt

RDAccess lässt NVDA in einer Remotesitzung über NVDA auf dem Computer sprechen und Braille ausgeben, von dem aus man sich verbindet.
Dieser Fork lässt Orca auf dem anderen Computer die Rolle von NVDA übernehmen, in beide Richtungen:

* NVDA auf diesem Computer verbindet sich über den Microsoft-Remotedesktop-Client (oder Citrix Workspace und ähnliche Clients) mit einem Linux-Desktop, zum Beispiel über xrdp, auf dem Orca läuft.
  Auf diesem Linux-Computer wird die Erweiterung [Orca Remote][orcaremote] in Orca installiert.
  NVDA gibt Orcas Sprache mit Ihrer lokalen Stimme aus und zeigt Orcas Braille auf Ihrer lokalen Braillezeile.
* Orca auf einem Linux-Computer verbindet sich mit FreeRDP mit einem Windows-Computer, auf dem NVDA mit diesem Add-on in der Remotesitzung läuft.
  Auf dem Linux-Computer werden die Erweiterung [Orca Remote][orcaremote] und ihr FreeRDP-Add-in installiert.
  Orca spricht und zeigt Braille für das, was NVDA in der Sitzung sendet.

Beide Erweiterungen sprechen Protokollversion 4, die im Projekt Orca Remote in `docs/protokoll.md` festgelegt ist.
Beide Seiten prüfen beim Verbindungsaufbau die genaue Version; die Erweiterungen müssen daher in zueinander passenden aktuellen Versionen installiert sein.
Passen sie nicht zusammen, wird die Remotesitzung abgelehnt und NVDA meldet, welche Erweiterung zu aktualisieren ist.

Sprache von Orca auf dem Remotecomputer:

* Jede Äußerung hat eine eigene Kennung. Fortschrittsmarken, Ende und Abbruch werden der richtigen Äußerung zugeordnet.
* Der Client meldet, wann er sprechen kann, damit die ersten Ansagen nach dem Verbinden nicht verloren gehen.
* Satzzeichenstufe, Tastennamen und einzelne Zeichen verarbeitet NVDA in der Sprache des Textes wie seine eigene Sprachausgabe.
* Gesprochen wird mit Geschwindigkeit, Tonhöhe und Lautstärke Ihres Synthesizers. Orca sendet nur, wie weit seine Werte vom gespeicherten globalen Stimmensatz des Remotecomputers abweichen; NVDA addiert diesen Unterschied zu Ihren Werten. Das braucht keine Erlaubnis und ändert Ihre Einstellungen nicht.
* Orca kann eine NVDA-Stimme wählen, wenn Sie es in den Einstellungen erlauben, oder NVDAs aktueller Stimme folgen.
* Sprache mehrerer verbundener Sitzungen wird je Verbindung eingereiht. Abbruch oder Pause einer Sitzung betrifft weder andere Sitzungen noch lokale NVDA-Sprache.

Braille von Orca auf dem Remotecomputer:

* Orca sendet fertige Braillezellen, NVDA zeigt sie unverändert.
* Weiterblättern, Zeilennavigation, Routing, Braillepunkte und einfache Bearbeitungstasten der Zeile gehen als benannte Aktionen an Orca.
* Die Zeilengröße wird als ein Wert übertragen.
* Beim Verlassen und Zurückkehren in die Remotesitzung erscheint der letzte Brailleinhalt sofort wieder.

Robustheit:

* Arbeit einer geschlossenen Verbindung wird verworfen; eine alte Sitzung kann in einer neuen weder sprechen noch abbrechen noch Einstellungen ändern.
* Das Ändern der Berechtigung für Treibereinstellungen beendet keine laufende Ansage.

## Installation

RD Access Orca Mod hat eine eigene Add-on-Kennung.
Es ersetzt RDAccess und darf nicht daneben installiert sein, weil beide denselben Kanal und dieselben Treiber registrieren.

1. Ist RDAccess installiert, im NVDA-Add-on-Store entfernen und NVDA neu starten.
1. Die `.nvda-addon`-Datei von RD Access Orca Mod installieren und NVDA neu starten.
1. Die RDAccess-Einstellungen bleiben erhalten; beide Add-ons nutzen denselben Konfigurationsabschnitt.

Das Add-on ist nicht im NVDA-Add-on-Store. Updates werden ebenso aus einer neueren `.nvda-addon`-Datei installiert.

Für einen Linux-Desktop mit Orca als Remotecomputer [Orca Remote][orcaremote] für den Benutzer installieren, der sich dort anmeldet, und in Orca „Orca Remote“ als Sprachsynthesizer wählen.
Für Orca auf einem Linux-Computer, der sich mit Windows verbindet, dort Orca Remote und das FreeRDP-Add-in installieren.

## Erste Schritte

1. Das Add-on auf diesem Computer installieren, und auf dem Remotecomputer entweder ebenfalls das Add-on (wenn dort NVDA läuft) oder Orca Remote (wenn dort Orca läuft; verbindet sich ein Linux-Computer mit Windows, wird auch das FreeRDP-Add-in benötigt).
1. Die Remotesitzung sollte automatisch mit der Stimme des Computers sprechen, von dem aus Sie sich verbinden. Falls nicht, im NVDA der Remotesitzung im Dialog zur Synthesizerauswahl den Remote-Synthesizer wählen.
1. Für Braille im Dialog zur Braillezeilenauswahl die automatische Erkennung aktivieren.

## Wenn sich Orca unter Linux mit diesem Computer verbindet

Orca baut die Verbindung selbst auf; der Microsoft-Remotedesktop-Client ist nicht beteiligt.

1. Orca+Strg+R öffnet Orcas Liste der Remoteverbindungen; dort den Computer einmal hinzufügen und Verbinden wählen.
1. Orca sagt den Namen der Sitzung und die Tasten, die sie verlassen und beenden. NVDA in der Sitzung spricht und zeigt Braille über Orca.
1. Tasten gehen an NVDA in der Sitzung. Umschalt+Alt+Bild ab verlässt die Sitzung, Umschalt+Alt+Rücktaste beendet sie, Umschalt+Alt+Eingabe schaltet das Vollbild um, Umschalt+Alt+S sagt den Zustand der Sitzung an.
   Die rechte Strg-Taste allein gibt die Tastatur frei; danach wechselt Alt+Tab die Fenster auf dem Linux-Computer.

Im NVDA der Sitzung die Braillezeile auf automatische Erkennung stellen, damit Orcas Braillezeile verwendet wird.
Bricht die Verbindung ab und verbindet sich Orca erneut mit der Sitzung, findet NVDA Remote-Sprache und -Braille selbst wieder.

## Einstellungen

Die Einstellungen stehen in NVDAs Einstellungsdialog unter der Kategorie „Zugänglichkeit von Remote-Desktop“:

* **Erweiterung aktivieren für:** „Eingehende Remotesitzungen (dieser Computer ist der Remotecomputer)“ und „Ausgehende Remotesitzungen (dieser Computer verbindet sich mit einem Remotecomputer)“. Für einen Linux-Desktop mit Orca als Remotecomputer genügen unter Windows die ausgehenden Remotesitzungen.
* **Feststelltaste mit dem Remotecomputer synchronisieren:** hält den Zustand der Feststelltaste auf beiden Computern gleich. Funktioniert mit einem Remotecomputer, auf dem NVDA läuft; Orca meldet den Zustand nicht.
* **Automatisch zur Remote-Sprachausgabe wechseln, sobald verfügbar:** gehört zu den eingehenden Remotesitzungen; aktiviert die Remote-Sprachausgabe, sobald der Computer, von dem aus Sie sich verbinden, sie anbietet.
* **Dem Remotecomputer erlauben, Sprach- und Brailleeinstellungen einschließlich der Stimme zu ändern:** gehört zu den ausgehenden Remotesitzungen; der Remotecomputer kann Einstellungen von Sprachausgabe und Braillezeile dieses Computers lesen und ändern, zum Beispiel Stimme und Tonhöhe. Nur dann kann Orca aus den Stimmen dieses Computers wählen; sonst spricht Orca mit der aktuellen Stimme. Eine von Orca gewählte Stimme gilt nur für dessen eigene Sprache, danach wird Ihre Stimme wiederhergestellt. Unterschiede bei Geschwindigkeit, Tonhöhe und Lautstärke, die Orca sendet, wirken auch ohne diese Erlaubnis.
* **Unterstützung für ausgehende Remotesitzungen nach dem Beenden von NVDA beibehalten:** hält die Anbindung an den Remotedesktop-Client auch ohne laufendes NVDA geladen; nur bei installierten NVDA-Kopien.
* **Microsoft-Remotedesktop-Unterstützung aktivieren** und **Citrix-Workspace-Unterstützung aktivieren:** laden die Anbindung in mstsc bzw. Citrix Workspace.
* **Benachrichtigung über Verbindungsänderungen mit:** aus, Nachrichten, Töne oder beides.
* **Tonhöhenänderung für Sprache vom Remotecomputer (Prozent):** unterscheidet entfernte von lokaler Sprache, −100 bis 100 Prozent, Standard 10.
* **Protokollstufe der Verbindungskomponente** und **Protokoll der Verbindungskomponente öffnen…:** Protokoll der Komponente, die NVDA mit dem Remotedesktop-Client verbindet.
* **Diagnosebericht öffnen…:** JSON-Bericht für Fehlermeldungen.

## Kompatibilität

* Die Erweiterung auf diesem Computer und die Gegenstelle auf dem Remotecomputer, NVDA mit diesem Add-on oder Orca mit Orca Remote, müssen in zueinander passenden aktuellen Versionen installiert sein: Diese Version arbeitet mit Orca Remote 0.5.0. Beide Seiten zusammen aktualisieren. RDAccess und frühere Versionen dieses Add-ons sind nicht kompatibel.
* Eine abgelehnte Gegenstelle wird einmal gemeldet, dieselbe Ablehnung frühestens nach fünf Minuten erneut. Als Remotecomputer versucht NVDA einen abgelehnten Kanal so lange nicht erneut, außer ein Client verbindet sich wieder mit der Sitzung.
* Voraussetzungen und geprüfte Versionen unter Linux stehen im Projekt [Orca Remote][orcaremote].

## Externe Komponenten

Das Add-on nutzt [RD Pipe][rdpipe], eine in Rust geschriebene Bibliothek von Leonard de Ruijter, unter den Bedingungen der [GNU Affero General Public License Version 3][rdpipelicense].

[rdaccess]: https://github.com/leonardder/rdAccess
[leonard]: https://github.com/leonardder/
[rdpipe]: https://github.com/leonardder/rd_pipe-rs
[rdpipelicense]: https://github.com/leonardder/rd_pipe-rs/blob/master/LICENSE
[template]: https://github.com/nvdaaddons/AddonTemplate
[nvdaremote]: https://github.com/NVDARemote/NVDARemote
[orcaremote]: https://github.com/helmsaccess/orca-remote
[issues]: https://github.com/helmsaccess/rdAccess/issues
