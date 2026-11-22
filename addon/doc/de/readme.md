# RD Access Orca Mod

RD Access Orca Mod ist ein Fork von [RDAccess (Remote Desktop Accessibility)][rdaccess] von [Leonard de Ruijter][leonard].
Die gesamte Remotedesktop-Unterstützung dieses Add-ons ist seine Arbeit: Client- und Serveraufbau, die Remote-Treiber für Sprache und Braille, das Protokoll, die Citrix-Unterstützung und die Einbindung von RD Pipe, der Bibliothek, die NVDA mit dem Remotedesktop-Client verbindet.
Herzlichen Dank an Leonard für Entwicklung und Pflege von RDAccess und für die Veröffentlichung unter der GPL, die diesen Fork erst möglich macht.

RDAccess ist ein eigenständiges Projekt und selbst kein Fork.
Es baut auf weiteren Arbeiten auf, denen ebenfalls Dank gilt:

* [RD Pipe][rdpipe], ebenfalls von Leonard de Ruijter, stellt den virtuellen Kanal im Remotedesktop-Client bereit.
* Aufbau und Build-System stammen aus der [NVDA-Add-on-Vorlage][template] der NVDA-Add-on-Gemeinschaft, gepflegt von NV Access.
* Protokollversion 2 folgt dem Nachrichtenformat von NVDAs Fernzugriff, der aus dem Add-on [NVDA Remote][nvdaremote] von Tyler Spivey und Christopher Toth hervorgegangen ist.

Dieser Fork wird von Emanuel Helms (<emanuel@helmsaccess.de>) gepflegt.
Er steht in keiner Verbindung zum ursprünglichen Autor und wird nicht von ihm unterstützt.
Fehler in diesem Fork bitte [hier][issues] melden, nicht beim RDAccess-Projekt.

* Autor dieses Forks: Emanuel Helms
* Ursprünglicher Autor: [Leonard de Ruijter][leonard]
* Linux-Gegenstück: [Orca Remote][orcaremote]
* NVDA-Kompatibilität: 2026.1 und neuer
* Lizenz: GNU General Public License, Version 2 oder neuer

## Was dieser Fork ergänzt

RDAccess lässt NVDA auf einem Remotedesktop-Server über NVDA auf dem Client sprechen und Braille ausgeben.
Dieser Fork ergänzt eine zweite Art von Server: einen Linux-Desktop mit dem Bildschirmleser Orca, erreichbar über xrdp.
Auf Linux sendet die Erweiterung [Orca Remote][orcaremote] Orcas Sprache und Braille über denselben virtuellen Kanal.
Unter Windows spricht NVDA mit diesem Add-on sie mit deiner lokalen Stimme und zeigt sie auf deiner lokalen Braillezeile.

Die Erweiterungen sind optionale Protokollfähigkeiten.
Ein Server nutzt sie nur, wenn er sie anfragt; Verbindungen zu gewöhnlichen NVDA-Servern verhalten sich wie mit RDAccess.

Sprache von Orca:

* Jede Äußerung hat eine eigene Kennung. Fortschrittsmarken, Ende und Abbruch werden der richtigen Äußerung zugeordnet.
* Der Client meldet, wann er sprechen kann, damit die ersten Ansagen nach dem Verbinden nicht verloren gehen.
* Satzzeichenstufe, Tastennamen und einzelne Zeichen verarbeitet NVDA in der Sprache des Textes wie seine eigene Sprachausgabe.
* Orca kann eine NVDA-Stimme wählen oder NVDAs aktueller Stimme folgen.
* Sprache mehrerer verbundener Sitzungen wird je Verbindung eingereiht. Abbruch oder Pause einer Sitzung betrifft weder andere Sitzungen noch lokale NVDA-Sprache.

Braille von Orca:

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

Für einen Linux-Server [Orca Remote][orcaremote] für den Benutzer installieren, der sich über xrdp anmeldet, und in Orca „Orca Remote“ als Sprachsynthesizer wählen.

## Erste Schritte mit NVDA-Servern

1. Das Add-on auf Client und Server mit NVDA installieren.
1. Das entfernte System sollte automatisch mit der lokalen Stimme sprechen. Falls nicht, im NVDA des Servers im Dialog zur Synthesizerauswahl den Remote-Synthesizer wählen.
1. Für Braille im Dialog zur Braillezeilenauswahl die automatische Erkennung aktivieren.

## Einstellungen

Die Einstellungen stehen in NVDAs Einstellungsdialog unter der Kategorie Remote Desktop. Nicht übersetzte Optionen erscheinen dort auf Englisch:

* **Aktivieren Sie die Zugänglichkeit von Remote-Desktop für:** „Eingehende Verbindungen (Server via Remote Desktop)“ und „Ausgehende Verbindungen (Client via Remote Desktop)“. Für Linux-Server mit Orca genügt unter Windows der Clientmodus.
* **Automatically switch to remote speech when available:** nur im Servermodus; aktiviert Remote-Sprache, sobald ein Client sie anbietet.
* **Steuerung der Treiber-Einstellungen durch ein Remote-System zulassen:** Stimme, Tonhöhe usw. vom entfernten System aus steuern. Nur dann kann Orca aus NVDAs Stimmen wählen; sonst spricht Orca mit NVDAs aktueller Stimme.
* **Client-Unterstützung beim NVDA-Beenden beibehalten:** hält den Clientteil im Remotedesktop-Client auch ohne laufendes NVDA geladen.
* **Enable default Remote Desktop support** und **Enable Citrix Workspace support:** laden den Clientteil in mstsc bzw. Citrix Workspace.
* **Benachrichtigung über Verbindungsänderungen mit:** aus, Meldungen, Klänge oder beides.
* **Incoming speech pitch change percentage:** unterscheidet entfernte von lokaler Sprache, −100 bis 100 Prozent, Standard 10.
* **Diagnosebericht öffnen…:** JSON-Bericht für Fehlermeldungen.

## Kompatibilität

* NVDA-Server und -Clients mit RDAccess 2.0 oder neuer bzw. mit diesem Add-on funktionieren in beide Richtungen.
* Brailleeingaben an Server mit RDAccess 1.x werden nicht unterstützt.
* Die Linux-Erweiterungen sind mit Orca 51.1, Speech Dispatcher 0.12.1 und xrdp 0.10.6.1 unter openSUSE Tumbleweed geprüft, über den Windows-Remotedesktop-Client (mstsc) mit NVDA 2026.3.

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
