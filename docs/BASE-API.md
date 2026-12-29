# Base API notes

Reviewed in December 2026 against a live account.

No local interface is known. All data comes from `https://dashboard.baseapis.net`
as `POST /dashboard.mobile.v2.<Service>/<Method>` with JSON, the service behind
the phone app. The groundwork is by
[jerrit/ha-base-power](https://github.com/jerrit/ha-base-power) and
[heidrickla/ha-base-power](https://github.com/heidrickla/ha-base-power), whose
`docs/API.md` and `proto/` list the fields.

## Calls used

| Call | Gives |
|---|---|
| `BatteryService/GetSnapshot` | State, power flow, backup hours, Wi-Fi, generator |
| `UsageService/GetRecentGridVoltage` | Last 5 minutes of voltage, every 2 seconds |
| `UsageService/GetDailyOverview` | Last 24 hours: energy, cost, grid support |
| `UsageService/GetDailyEnergy` | Daily energy and cost, about a month back |
| `LocationsService/GetLocation` | Time zone, battery model, solar |
| `BillingService/ListAccounts`, `GetAccount`, `GetCurrentBillingCycle` | Bill, plan, rate |
| `BatteryService/ListWifiNetworks` | Signal strength |

Login is Clerk with an emailed code. A long-lived client token is exchanged for a
session token that lasts about a minute.

## Quirks

- **Zeros are left out.** An idle battery has no `fromStorageKw` at all. Inside a
  `powerFlow` that means 0. A day before service began has no `energyToHomeKwh`,
  and that means no data.
- **No charge percent on grid.** Base sends it only off grid. Otherwise it is
  estimated as `6.4 + hours_at_750W * 0.75 / size * 100`. The 6.4% reserve is
  another project's measurement, so the result can be a few percent out.
- `fromStorageKw` is positive when discharging and negative when charging.
- Grid support intervals use `intervalStart` and `intervalEnd`.
- A home without solar still reports a few thousandths of a kWh of it. Go by
  `capabilities.hasSolar`.
- The daily overview runs up to about an hour behind.
- No outage history was found. That is why this dashboard keeps its own.
