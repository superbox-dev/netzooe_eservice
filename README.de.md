# Netz OÖ eService

[English](README.md) · **Deutsch**

Eine Home-Assistant-Integration, um Energiedaten aus dem [Netz OÖ eService-Portal](https://eservice.netzooe.at)
auszulesen.

> [!NOTE]
> Dies ist eine inoffizielle Integration. Sie steht in keiner Verbindung zur Netz Oberösterreich GmbH und wird von ihr
> nicht unterstützt. Für Hilfe eröffne ein [Issue](https://github.com/superbox-dev/netzooe_eservice/issues/new/choose).

![dashboard.png](assets/dashboard.png)

## Installation

[![Das Repository im Marketplace deines Home Assistant öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)][redirect-hacs]

1. Gehe zu **Einstellungen** → **Marketplace**, suche nach **Netz OÖ eService** und wähle **Installieren**.
2. Folge der Einrichtung, die nach der Installation startet.

Benötigt ein Konto für das Netz OÖ eService-Portal. Alle Parameter stehen im Abschnitt
[Konfiguration](https://superbox-dev.github.io/netzooe_eservice/#configuration) (Englisch).

[redirect-hacs]: https://my.home-assistant.io/redirect/hacs_repository/?owner=superbox-dev&repository=netzooe_eservice&category=integration

## Funktionen

- **Zählpunkte:** Zählerstände, Energie des aktuellen und vorherigen Monats und Jahres, Spitzenleistung des letzten
  Tages und des Vormonats, zulässige Bezugs- und Einspeiseleistung, letzte Abrechnungsperiode und SNAP-Status
- **Energiegemeinschaften:** Anteil, Anteil des Energielieferanten, Teilnahmefaktor und Teilnahmestatus
- **Energie-Dashboard:** stündliche Statistiken jedes Zählpunkts, jeder Energiegemeinschaft und jedes
  Energielieferanten seit Beginn der Profildaten
  ([Einrichtung](https://superbox-dev.github.io/netzooe_eservice/#set-up-the-energy-dashboard), Englisch)
- **Aktualisierung:** alle 3 Stunden, optional alle 15 Minuten
- **Sprachen:** Englisch und Deutsch

![energy_dashboard.png](assets/energy_dashboard.png)

## Dokumentation

**[Zur Dokumentation](https://superbox-dev.github.io/netzooe_eservice/)** (Englisch) mit Optionen, Entitäten,
Beispielen und Fehlerbehebung.

## Änderungsprotokoll

Das [Änderungsprotokoll](https://superbox-dev.github.io/netzooe_eservice/changelog) (Englisch) listet die neuen
Funktionen, Änderungen und Fehlerbehebungen jeder Version. Lies es vor einem Update.

## Mitmachen

[![CI](https://github.com/superbox-dev/netzooe_eservice/actions/workflows/ci.yml/badge.svg?branch=main)][workflow-ci]
![coverage-badge](https://raw.githubusercontent.com/superbox-dev/netzooe_eservice/main/coverage-badge.svg)
![Typing: strict][typing-strict]
![Code style: Ruff][code-ruff]

Einen Fehler gefunden oder eine Idee?
[Eröffne ein Issue](https://github.com/superbox-dev/netzooe_eservice/issues/new/choose). Übersetzungen und Code sind
ebenfalls willkommen, der [Leitfaden für Beiträge](https://superbox-dev.github.io/netzooe_eservice/contributing)
(Englisch) zeigt, wie du anfängst.

[workflow-ci]: https://github.com/superbox-dev/netzooe_eservice/actions/workflows/ci.yml
[typing-strict]: https://img.shields.io/badge/typing-strict-green.svg
[code-ruff]: https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/charliermarsh/ruff/main/assets/badge/v1.json

## Spende

<!--start-donation-->

Ich stecke viel Zeit in dieses Projekt. Wenn es dir gefällt, kannst du mich mit einer Spende unterstützen.

[![GitHub Sponsors](https://img.shields.io/badge/GitHub-Sponsor-EA4AAA?style=for-the-badge&logo=githubsponsors&logoColor=white)][sponsors]
[![Ko-fi](https://img.shields.io/badge/Ko--fi-Support-FF5E5B?style=for-the-badge&logo=kofi&logoColor=white)][kofi]
[![PayPal](https://img.shields.io/badge/PayPal-Donate-003087?style=for-the-badge&logo=paypal&logoColor=white)][paypal]

[sponsors]: https://github.com/sponsors/superbox-dev
[kofi]: https://ko-fi.com/superbox
[paypal]: https://www.paypal.biz/superboxdev

<!--end-donation-->
