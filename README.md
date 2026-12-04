# Netz OÖ eService

A Home Assistant integration to read energy data from the [Netz OÖ eService portal](https://eservice.netzooe.at).

> [!NOTE]
> This is an unofficial integration. It is not affiliated with or supported by Netz Oberösterreich GmbH.

![dashboard.png](assets/dashboard.png)

## Features

- Household and photovoltaics meter points with meter readings and the energy of the current and previous month and
  year
- Peak power of the last day and the previous month, permitted import and export power, last billing period and
  SNAP status
- Energy communities with their share, the part of the supplier, the contribution factor and the participation status
- Statistics for the energy dashboard with the hourly energy of every meter point, energy community and supplier,
  optionally since the start of the profile data, see
  [how to set up the energy dashboard](https://superbox-dev.github.io/netzooe_eservice/#set-up-the-energy-dashboard)
- Updates every 3 hours, optionally every 15 minutes
- English and German

## Installation

[![Open the repository in the Marketplace of your Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)][redirect-hacs]

1. Go to **Settings** → **Marketplace**, search for **Netz OÖ eService** and select **Install**.
2. Follow the setup that starts after the installation.

Requires an account for the Netz OÖ eService portal. See the
[configuration](https://superbox-dev.github.io/netzooe_eservice/#configuration) section for all parameters.

[redirect-hacs]: https://my.home-assistant.io/redirect/hacs_repository/?owner=superbox-dev&repository=netzooe_eservice&category=integration

## Documentation

**[Read the documentation](https://superbox-dev.github.io/netzooe_eservice/)** for options, sensors, examples and
troubleshooting.

## Changelog

The [changelog](https://superbox-dev.github.io/netzooe_eservice/changelog) lists the new features, changes and fixes of
every release. Check it before you update the integration.

## Get involved

[![CI](https://github.com/superbox-dev/netzooe_eservice/actions/workflows/ci.yml/badge.svg?branch=main)][workflow-ci]
![coverage-badge](https://raw.githubusercontent.com/superbox-dev/netzooe_eservice/main/coverage-badge.svg)
![Typing: strict][typing-strict]
![Code style: Ruff][code-ruff]

Found a bug or have an idea? [Open an issue](https://github.com/superbox-dev/netzooe_eservice/issues/new/choose).
Translations and code are welcome too, the
[contribution guide](https://superbox-dev.github.io/netzooe_eservice/contributing) shows how to start.

[workflow-ci]: https://github.com/superbox-dev/netzooe_eservice/actions/workflows/ci.yml
[typing-strict]: https://img.shields.io/badge/typing-strict-green.svg
[code-ruff]: https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/charliermarsh/ruff/main/assets/badge/v1.json

## Donation

<!--start-donation-->

I put a lot of time into this project. If you like it, you can support me with a donation.

[![GitHub Sponsors](https://img.shields.io/badge/GitHub-Sponsor-EA4AAA?style=for-the-badge&logo=githubsponsors&logoColor=white)][sponsors]
[![Ko-fi](https://img.shields.io/badge/Ko--fi-Support-FF5E5B?style=for-the-badge&logo=kofi&logoColor=white)][kofi]
[![PayPal](https://img.shields.io/badge/PayPal-Donate-003087?style=for-the-badge&logo=paypal&logoColor=white)][paypal]

[sponsors]: https://github.com/sponsors/superbox-dev
[kofi]: https://ko-fi.com/superbox
[paypal]: https://www.paypal.biz/superboxdev

<!--end-donation-->
