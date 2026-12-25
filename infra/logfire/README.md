# Logfire definitions

Dashboard and alert definitions for the Coolhunter Logfire project (US region, org `mancebo`, project `coolhunter`). **These files are the source of truth**; the live project is reconciled to them, so changes are reviewed as diffs here.

| File | Live object |
| --- | --- |
| `dashboard-shopper-observability.json` | Dashboard "Coolhunter Shopper Observability" (`shopper-observability`), Perses format |
| `alert-production-errors.json` | Alert "Coolhunter \| Production errors" |
| `alert-slow-production-requests.json` | Alert "Coolhunter \| Slow production requests or turns" |
| `alert-gateway-spend-daily.json` | Alert "Coolhunter \| Gateway spend reaches 1 USD per day" |

Server-assigned IDs, timestamps, version and last-run state were stripped from the exports.

## Reconciling the live project

Manual for now. Edit the JSON here, then apply it to the live project through the Logfire MCP tools (`dashboard_update`, `alert_update`; `dashboard_create`/`alert_create` if missing), the Logfire UI, or the API. To check for drift, fetch the live object (`dashboard_get`, `alert_get`) and diff it against the file. If someone edits in the UI, export the result back into this directory.

## Caveats

- `alert-production-errors.json` only matches bridged structlog events (`otel_scope_name LIKE '%structlog%'`, error level or `shopper_turn_failed`) once the structlog bridge deploys. Until then it fires on HTTP 5xx server spans alone. The "Structured warnings and errors" dashboard panel is likewise empty until then.
- The alerts have no notification channel (`channels` and `channel_assignments` are empty; the project has none configured). They evaluate and record matches in Logfire but notify nobody. Add a channel and assign it to deliver notifications.
- Thresholds are initial operational settings. Frequencies respect the plan's 10-minute minimum and maximum 4:1 window-to-frequency ratio.
