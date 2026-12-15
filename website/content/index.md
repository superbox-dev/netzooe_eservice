---
sidebar_position: 0
sidebar_label: Integration
slug: /
title: Home Assistant integration for Netz OÖ eService
description: >-
  Show the meter readings, consumption trends, peak power and energy communities of your electricity meter points
  from the Netz OÖ eService portal in Home Assistant.
---

The **Netz OÖ eService** integration reads the energy data of your electricity meter points from the
[Netz OÖ eService portal](https://eservice.netzooe.at). Netz Oberösterreich is the grid operator in Upper Austria.

The integration provides:

- meter readings, monthly and yearly energy, peak power and billing periods of the meter points
- the shares of your energy communities (Energiegemeinschaften)
- [hourly statistics](#statistics-for-the-energy-dashboard) for the energy dashboard

:::note[Unofficial integration]

This is an unofficial integration. It is not affiliated with or supported by Netz Oberösterreich GmbH. For support,
open an [issue](https://github.com/superbox-dev/netzooe_eservice/issues/new/choose).

:::

![Dashboard with the sensors of a meter point and its energy communities](../../assets/dashboard.png)

## Use cases

- Show the meter reading and the consumption of the current and previous month or year on a dashboard.
- See how much of your consumption comes from your energy community and how much from your supplier.
- Track how much energy your photovoltaics system shares with the energy community.
- Get notified when the participation in an energy community changes, e.g. when it is revoked.
- Check the peak power of the previous month, e.g. to plan a heat pump or a wallbox.
- Show the hourly energy of the grid in the energy dashboard.

## Supported devices

| Device           | Description                                                         |
|------------------|---------------------------------------------------------------------|
| Household        | Meter point that imports energy from the grid                       |
| Photovoltaics    | Meter point that exports energy to the grid                         |
| Energy community | One device per energy community, linked to the meter point's device |

Every meter point has the import or export sensors depending on its energy direction, also measured ones of companies.
Their meter reading is unknown if the portal has no readings.

A meter point device has the name of the meter point in the portal and the meter point number without leading zeros,
e.g. "Electricity (12345)". Without an own name in the portal, it is named after its energy direction like in the
portal: "Electricity" for import and "Generation" for export, in the language of Home Assistant (in German "Strom" and
"Erzeugung"). After renaming a meter point in the portal (**Anlage umbenennen**), reload the integration to take over
the new name. A name changed in Home Assistant stays.

## Prerequisites

- Home Assistant 2026.9.4 or newer.
- An account for the [Netz OÖ eService portal](https://eservice.netzooe.at).
- Log in once in the browser and check that your meter points are shown there.

## Installation

[![Open the repository in the Marketplace of your Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)][redirect-hacs]

1. Go to **Settings** → **Marketplace**.
2. Search for **Netz OÖ eService** and select **Install**.
3. Follow the setup that starts after the installation.

[redirect-hacs]: https://my.home-assistant.io/redirect/hacs_repository/?owner=superbox-dev&repository=netzooe_eservice&category=integration

## Configuration

To add the integration to your Home Assistant instance, use this My button:

[![Open your Home Assistant instance and start setting up a new integration](https://my.home-assistant.io/badges/config_flow_start.svg)][redirect-config-flow]

Or go to **Settings** → **Devices & services**, select **+ Add integration** and search for **Netz OÖ eService**.

| Parameter | Description                                   |
|-----------|-----------------------------------------------|
| Email     | Email address of your eService portal account |
| Password  | Password of your eService portal account      |

- To change the email address or the password, select **Reconfigure** in the menu of the integration entry.
- If the portal rejects the credentials, e.g. after a password change, Home Assistant asks for the email address and
  the password.
- Since the portal migration in December 2026, the login needs the email address. If you set up the integration with
  a username, enter your email address there.

[redirect-config-flow]: https://my.home-assistant.io/redirect/config_flow_start/?domain=netzooe_eservice

## Options

Go to **Settings** → **Devices & services** → **Netz OÖ eService** and select **Configure**. The options are grouped
in sections.

| Section                             | Option                                        | Default  | Description                                                                                                       |
|-------------------------------------|-----------------------------------------------|----------|-------------------------------------------------------------------------------------------------------------------|
| Devices and sensors                 | Show revoked energy communities               | Disabled | Shows revoked energy communities as devices and includes them in the total sensors                                |
| Devices and sensors                 | Include data from before the current contract | Enabled  | Counts the data from before the current contract, e.g. before a supplier change, in the import and export sensors |
| Devices and sensors                 | Show inactive meter points                    | Disabled | Shows meter points without an active contract, e.g. after moving out                                              |
| Updates                             | Frequent updates (every 15 minutes)           | Disabled | Refreshes the contribution factors and statuses of the energy communities every 15 minutes                        |
| Statistics for the energy dashboard | Only import complete days into the statistics | Enabled  | All statistics end at the last day that all meter points, suppliers and energy communities have complete          |

Without **Frequent updates**, all data is refreshed every 3 hours.

**Show revoked energy communities** and **Include data from before the current contract** do not change the
[statistics for the energy dashboard](#statistics-for-the-energy-dashboard), they always have all data.

## Supported functionality

Numbers in the attributes are rounded to 2 decimal places.

### Sensors of a meter point

| Sensor                                            | Description                                                         |
|---------------------------------------------------|---------------------------------------------------------------------|
| Meter reading                                     | Last meter reading in kWh                                           |
| Maximum import/export power (previous month)      | Peak power of the previous month in kW                              |
| Maximum import/export power (last day)            | Highest quarter-hour power of the last day in kW, see below         |
| Maximum permitted import/export power             | Permitted power of the connection in kW, unknown if `0` (household) |
| Monthly/Yearly trend (current/previous period)    | Energy of the current and previous period in kWh                    |
| Monthly/Yearly trend                              | Change between the current and previous period in %                 |
| Import/Export (last billing period)               | Energy of the last billing period in kWh, see below                 |
| Supplier                                          | Supplier name, market partner ID in `id`, start in `contract_start` |
| Type                                              | Type of the meter point, e.g. "EEG 7ngem"                           |
| SNAP status                                       | Status of the summer low energy price (SNAP), households only       |
| Profile data available until                      | Last day with profile data in the portal (diagnostic)               |
| Energy community / Supplier import/export (total) | Total of all energy communities (disabled by default, see below)    |
| Import/Export L1                                  | Energy of all profile data in kWh                                   |
| Import/Export L1 (previous month)                 | Energy of the previous calendar month in kWh                        |
| Import/Export L1 (last day)                       | Energy of the last day with data (usually yesterday) in kWh         |
| Reactive energy                                   | Reactive energy of all profile data in kvarh, see below             |
| Reactive energy (previous month)                  | Reactive energy of the previous calendar month in kvarh             |
| Reactive energy (last day)                        | Reactive energy of the last day with data in kvarh                  |

#### Maximum power of the previous month

The import sensor has the attribute `timeline` with one entry per month of the meter, sorted by `from`:

| Attribute    | Description                       |
|--------------|-----------------------------------|
| `from`, `to` | First and last day of the month   |
| `peak`       | Highest power of the month in kW  |

- Months before the current contract only count if **Include data from before the current contract** is enabled.
- The timeline grows every month, so it is not recorded in the database.

#### Last billing period

- The state is the energy of the billing period with the latest end in kWh, as in the portal.
- `from` and `to` are the first and last day, `days` the number of days and `per_day` the energy per day in kWh.
- Periods that start before the current contract only count if **Include data from before the current contract** is
  enabled.
- It is unknown if the portal has no billing period.

#### Maximum power of the last day

- The state is the highest quarter-hour value (L1) of the last day in kWh times 4, the average power of this
  quarter of an hour in kW.
- `timestamp` is the start of this quarter of an hour in local time.
- It is unknown if the portal has no quarter-hour values for the last day, e.g. without a smart meter.

#### SNAP status sensor

The SNAP status ("Sommer-Niedrig-Arbeitspreis", summer low energy price) has one of these states:
`active`, `activation_possible`, `activation_in_progress`, `activation_impossible` or `hide`.
Other values of the portal are shown as unknown.

#### L1 sensors

- They include all contracts of the meter point.
- Data from before the current contract only counts if **Include data from before the current contract** is enabled.
- They are unavailable if the portal has no profile data for their time range.
- The state is the sum of all sections.

The `timeline` attribute has one entry per section of the profile. A section is like a "Zählpunktinformationen"
box in the portal. A new section starts e.g. after a change from daily to quarter-hourly values.

| Attribute                                | Description                                           |
|------------------------------------------|-------------------------------------------------------|
| `from`, `to`                             | First and last day of the section                     |
| `resolution`                             | Resolution of the values, e.g. `year`, `month`, `day` |
| `sum`                                    | Energy of the section in kWh                          |
| `average`                                | Average energy per resolution in kWh                  |
| `maximum`, `minimum`                     | Highest and lowest energy per resolution in kWh       |
| `maximum_timestamp`, `minimum_timestamp` | Start of the highest and lowest value in local time   |

The portal chooses the resolution from the length of the time range:

| Sensor           | Resolution                              |
|------------------|-----------------------------------------|
| All profile data | `year` (`month` if the data is shorter) |
| Previous month   | `day`                                   |
| Last day         | `quarter_of_an_hour`                    |

This timeline is small. It is recorded in the database, so the values stay in the history.

#### Reactive energy sensors

- Only meter points with reactive energy in the portal have them, e.g. measured meter points of companies
  (Strom → Zu den Details → Darstellungsoptionen → Profil → Blind).
- They work like the L1 sensors, with the same `timeline` attribute in kvarh.

#### Total sensors

- The energy community and supplier totals are disabled by default.
- Enable them in the entity settings if your meter point takes part in several energy communities.
- They only include energy communities with the status "active", unless **Show revoked energy communities** is
  enabled.
- They have no `timeline` attribute.

### Sensors of an energy community

| Sensor                                                | Description                                                          |
|-------------------------------------------------------|----------------------------------------------------------------------|
| Energy community import/export L1/L2/L3               | Energy shared with the energy community, with the latest L3 data     |
| Energy community import/export L1/L2                  | Energy shared with the energy community, final values (16-day delay) |
| Energy community import/export L1/L2/L3 (prev. month) | Same for the whole previous month                                    |
| Energy community import/export L1/L2 (prev. month)    | Same for the previous month, final values (16-day delay)             |
| Supplier import/export                                | Energy from or to the energy supplier, for the same time ranges      |
| Contribution factor                                   | Contribution factor (Teilnahmefaktor) of the meter point in %        |
| Status                                                | Participation status, e.g. active or revoked, start in `valid_from`  |

The energy sensors count the energy since the start of the participation. The energy community and supplier sensors
"L1/L2/L3 (previous month)" of all energy communities of a meter point add up to "Import/Export L1 (previous month)".

The `timeline` attribute has one entry per timeslice of the energy community:

- Every entry has `from` and `to`.
- **Energy community import** and **Supplier export** also have `resolution`, `sum`, `average`, `maximum`,
  `minimum` and the timestamps. They are the same attributes as for the L1 sensors.
- **Supplier import** and **Energy community export** only have `from` and `to`. They are the difference of two
  values of the portal, and the portal returns no average, maximum or minimum for a difference.
- Each timeslice is requested separately, so the resolution can differ between entries, e.g. `day` for the previous
  month and `month` or `year` for the totals.
- This timeline grows with every timeslice. It is not recorded in the database.

#### Data levels L1, L2 and L3

The portal marks each value with a level. The sensor names show which levels they can contain.

| Level | Portal                                   | Meaning                                       |
|-------|------------------------------------------|-----------------------------------------------|
| L1    | Echtwert gemessen (`VALID`)              | Measured value, final                         |
| L2    | Ersatzwert belastbar (`CALCULATED`)      | Substitute value, final                       |
| L3    | Ersatzwert nicht belastbar (`STATUS_98`) | Substitute value, not final, likely to change |
| L0    | Wert nicht vorhanden                     | No value, e.g. the meter does not respond     |

L1 and L2 values are final and are used for billing. They only change in rare cases, e.g. after a measuring error.

- The measured consumption and generation per contribution factor are L1 without delay.
- The split of an energy community is only final if all values of all members are available for the day. A single
  missing quarter-hour value of one member makes the whole day of the energy community not final.
- For the split, missing values count as L3 with the value 0 for at most 15 days. After that, the portal changes
  their level. This is why the sensors "L1/L2" end 16 days ago.
- The split of a regional energy community (EEG) is mostly L1 without delay, single days can be L2.
- The split of a citizen energy community (BEG) is L2 up to 16 days ago and L3 after that.
- The sensors "L1/L2/L3" include the L3 values. Their split between energy community and supplier can still change
  during the last 15 days, their sum stays the same.
- The sensors "L1/L2" end 16 days ago for all energy communities, so all of them cover the same time range.
- A monthly or yearly value in the portal has the lowest level of its days.

### Statistics for the energy dashboard

Every meter point has a statistic with its hourly energy (L1) for the energy dashboard:

| Meter point   | Statistic ID                                   | Name                               | Energy dashboard |
|---------------|------------------------------------------------|------------------------------------|------------------|
| Household     | `netzooe_eservice:<meter point number>_import` | Statistic grid import - `<device>` | Grid consumption |
| Photovoltaics | `netzooe_eservice:<meter point number>_export` | Statistic grid export - `<device>` | Return to grid   |

The meter point number is in lower case, e.g. `netzooe_eservice:at0000000000000000000000000000001_import`. All names
start with "Statistic" in the language of Home Assistant (in German "Statistik").

With energy communities, the energy is split into the energy of every energy community (the energy community share
of its sensors "L1/L2/L3") and the energy of the supplier:

| Meter point   | Statistic ID                                          | Name                                           |
|---------------|-------------------------------------------------------|------------------------------------------------|
| Household     | `netzooe_eservice:<…>_<code>_energy_community_import` | Statistic energy community import - `<device>` |
|               | `netzooe_eservice:<…>_supplier_import`                | Statistic supplier import - `<device>`         |
| Photovoltaics | `netzooe_eservice:<…>_<code>_energy_community_export` | Statistic energy community export - `<device>` |
|               | `netzooe_eservice:<…>_supplier_export`                | Statistic supplier export - `<device>`         |

`<…>` is the meter point number, the code is the one in the entity IDs of the energy community, e.g. `cc100001`,
and `<device>` is the name of the device. Every energy community has its own statistic, the meter point has one
statistic of the supplier: its hourly energy (L1) minus the energy of all energy communities. To track the costs
separately, add the statistics of the energy communities and of the supplier, each with its price.

Revoked energy communities also have statistics if they are hidden, so the supplier never counts their energy.

#### Set up the energy dashboard

Go to **Settings** → **Dashboards** → **Energy** and add the statistics under **Electricity grid**. Every grid
source has a field for the energy imported from the grid and one for the energy exported to it. Search for `netzooe`
in these fields, the search does not find the statistics by their names.

**Import (household meter point):** add one grid source with the imported energy for every statistic:

| Setup                    | Imported energy                                                                                                  |
|--------------------------|------------------------------------------------------------------------------------------------------------------|
| Without energy community | "Statistic grid import - Electricity (…)"                                                                        |
| With energy communities  | "Statistic supplier import - Electricity (…)" and every "Statistic energy community import - Electricity: … (…)" |

**Export (photovoltaics meter point):** add one grid source with the exported energy for every statistic:

| Setup                    | Exported energy                                                                                                |
|--------------------------|----------------------------------------------------------------------------------------------------------------|
| Without energy community | "Statistic grid export - Generation (…)"                                                                       |
| With energy communities  | "Statistic supplier export - Generation (…)" and every "Statistic energy community export - Generation: … (…)" |

- With energy communities, every source gets its own price, e.g. the price of the supplier and the price of each
  energy community. The names of the sources in the energy dashboard can be changed, e.g. to "Supplier", "BEG" and
  "EEG".
- Never add the statistic of a meter point together with the ones of its supplier and energy communities, its energy
  would count twice. The supplier and all energy communities together are the energy of the meter point.
- The statistic of a photovoltaics meter point is the energy exported to the grid, not the production of the system.
  Add the production of the system with a sensor of the inverter under **Solar panels**.

![Energy dashboard with the import and export of the supplier and an energy community](../../assets/energy_dashboard.png)

#### Imported days

- Only quarter-hour values are imported, as hourly values. Days with only a daily value in the portal, e.g. before a
  smart meter, are left out.
- The statistics go back to the start of the profile data, also from before the current contract.
- Every full update rewrites the last 30 days and loads at most 100 single days, the newest first. The remaining
  requests load the older days of all statistics evenly. The portal only returns quarter-hour values for a single day,
  so every day needs its own request. With several years of data and energy communities this takes a few days.
- The values are usually available up to yesterday. The share of an energy community is usually complete a day later.
- With **Only import complete days into the statistics** (default), all statistics of import and export end at the
  last day that every meter point, supplier and energy community has complete, so the energy dashboard is consistent
  on every day. Statistics that ended before, e.g. of a revoked energy community, do not hold back the others. When
  disabled, the statistics of an energy community and of its supplier end before the meter point while the share is
  not complete.
- If the portal fails, the sensors are still updated and the statistics catch up with the next full update.

## Examples

The entity IDs consist of:

1. `sensor.netzooe_eservice_`
2. the meter point number
3. the energy community ID (only for sensors of an energy community)
4. the sensor key

Replace the ID in the examples with the one of your device. You find it in the entity settings.

### Maximum of the last day

This template returns the highest quarter-hourly value of the last day with data:

```jinja
{% set entity_id = 'sensor.netzooe_eservice_at0000000000000000000000000000001_last_day_import_l1' %}
{{ state_attr(entity_id, 'timeline')[-1].maximum }}
```

### Notification when a participation ends

This automation sends a notification when the status of an energy community changes from active to another status,
e.g. revoked:

```yaml
automation:
  - alias: "Energy community participation changed"
    triggers:
      - trigger: state
        entity_id: sensor.netzooe_eservice_at0000000000000000000000000000001_cc100001_status
        from: "active"
    conditions:
      - condition: template
        value_template: "{{ trigger.to_state.state not in ['unknown', 'unavailable'] }}"
    actions:
      - action: notify.notify
        data:
          title: "Energy community"
          message: >
            The status of {{ device_attr(trigger.entity_id, 'name') }}
            is now {{ state_translated(trigger.entity_id) }}.
```

### Daily energy of the supplier and the energy communities

The [statistics](#statistics-for-the-energy-dashboard) have the energy at the right day and hour, unlike sensors whose
history shows a value at the time of the update. This statistics graph card shows the daily import of a household
from the supplier and from two energy communities. Replace the statistic IDs with yours, you find them under
**Developer tools** → **Statistics** when you search for `netzooe`.

```yaml
type: statistics-graph
title: Household import
chart_type: bar
period: day
days_to_show: 30
stat_types:
  - change
entities:
  - entity: netzooe_eservice:at0000000000000000000000000000001_supplier_import
    name: Supplier
  - entity: netzooe_eservice:at0000000000000000000000000000001_cc100001_energy_community_import
    name: BEG
  - entity: netzooe_eservice:at0000000000000000000000000000001_rc100002_energy_community_import
    name: EEG
```

Use `period: hour` and fewer `days_to_show` for the hourly energy, or `period: month` for the monthly energy.

## Data updates

| Update                        | Interval         | Data                                                        |
|-------------------------------|------------------|-------------------------------------------------------------|
| Full update                   | Every 3 hours    | All data                                                    |
| Frequent updates (if enabled) | Every 15 minutes | Contribution factors and statuses of the energy communities |

- The requests of an update run in parallel, at most 4 at the same time.
- New meter points and energy communities are added after an update, without a restart.
- Devices that the portal no longer returns are removed.
- A full update also loads the statistics for the energy dashboard, with one request per meter point and energy
  community and at most 100 additional requests.

## Known limitations

- The portal provides the final split of citizen energy communities (BEG) with a delay of 16 days. Sensors with
  "16-day delay" in their name end 16 days ago for all energy communities and only contain final values (L1/L2).
- The portal updates the meter readings and trends only once a day.
- The L1 profile data is usually available up to yesterday. The L1 sensors show the last complete day and the
  previous month, not today.
- If the portal is not available, the sensors keep their last values until the next successful update.
- The portal is not designed for automated access. The integration can stop working if Netz Oberösterreich changes
  the portal.

## Troubleshooting

| Problem                  | Solution                                                                                                  |
|--------------------------|-----------------------------------------------------------------------------------------------------------|
| Invalid authentication   | Check that you can log in to the [eService portal](https://eservice.netzooe.at) with the same credentials |
| Failed to connect        | The portal may be in maintenance. Home Assistant retries the setup automatically                          |
| Missing energy community | It is only shown if the portal returns a consent. Revoked ones need **Show revoked energy communities**   |
| Missing meter point      | Meter points without an active contract need **Show inactive meter points**                               |

If the problem persists:

1. [Enable debug logging][debug-logs].
2. Reproduce the problem.
3. Open an [issue](https://github.com/superbox-dev/netzooe_eservice/issues/new/choose) with the log and the
   [diagnostics][diagnostics] of the integration.

Credentials and customer numbers are removed from the diagnostics. They also contain the type and energy direction of
every electricity meter point in the portal, including meter points without a device.

[debug-logs]: https://www.home-assistant.io/docs/configuration/troubleshooting/#debug-logs-and-diagnostics
[diagnostics]: https://www.home-assistant.io/docs/configuration/troubleshooting/#download-diagnostics

## Removing the integration

This integration follows standard integration removal.

1. Go to **Settings** → **Devices & services** and select **Netz OÖ eService**.
2. Select the three dots ⋮ of the entry and select **Delete**.
3. To remove the files as well, remove the integration in the Marketplace and restart Home Assistant.
