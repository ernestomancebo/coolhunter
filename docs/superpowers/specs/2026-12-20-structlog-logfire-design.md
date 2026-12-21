# Bridge shopper structlog events to Logfire

## Intent and scope

Operators should be able to search the shopper container's structured application logs alongside its existing request and agent traces in Logfire. The initial scope is structlog from the shopper API and the migration subprocess launched by its container. Standard library logging (including Uvicorn and Alembic output) and platform/build log drains are future coverage. This change fulfills the structured-logging deliverable of [issue #6](https://github.com/ernestomancebo/coolhunter/issues/6) and preserves the existing tracing and spend attribution needed for its wider observability goals.

## Approaches

- **Selected: native Logfire structlog processor.** Add the SDK's `StructlogProcessor` to the existing processor chain. The same structured events reach Logfire and the container's JSON stream, and logs emitted inside a trace are associated with that trace. The installed `logfire-sdk` 6.2.0 already provides this integration.
- Standard library bridge using a logging handler and a different structlog logger factory. This would also accommodate library logging, with additional formatter, severity and routing changes.
- Vercel log drains to a collector. This would accommodate broader platform output, with additional pipeline infrastructure and trace-context reconstruction.

## Design

Preserve the existing `configure_logging(level, stream)` interface in `platform/logging.py` and add an explicit keyword-only export switch, off by default. With export enabled, run the existing context merge, severity, UTC timestamp and redaction processors followed by `logfire.StructlogProcessor(console_log=False)` before the JSON renderer. Preserve stdout/stderr selection and effective log level, including HTTPX/HTTPCore suppression. Reconfiguration replaces the processor chain; repeated startup adds exactly one forwarding processor.

Harden the redaction boundary for remotely exported structured attributes, including nested maps and sequences, secret values, bytes and existing sensitive field names. Normalize sensitive key checks; drop payload-bearing fields (including chat text, profile, request/response content, credentials and headers) and avoid serializing arbitrary objects containing such data. Existing event names and safe operational fields, numeric counts, error class names and correlation IDs remain searchable. Audit the runtime and migration structlog call sites to ensure event names and positional arguments themselves contain no shopper text. Forward existing decision_answered fields (model, latency_ms and cost), catalog/store failures and migration events at their configured levels. Keep numeric cost fields as diagnostic log attributes; the existing invoke_agent span's operation.cost remains the source of aggregated Gateway spend, counted once. Export only sanitized attributes and stable event messages. Keep raw exception messages, tracebacks and stack data out of the forwarded event. Logfire's built-in scrubbing remains enabled. An export or processor failure must leave local JSON emission and application behavior intact.

The shopper ASGI entrypoint already initializes Logfire in `entrypoints/telemetry.py` before lifespan. Enable the bridge explicitly from `shopper_main.py` through the real app's lifespan, preserving the factory's default local-only behavior for tests and other callers. Reuse the `coolhunter-shopper-api` service, existing Vercel environment label, credential precedence and `send_to_logfire="if-token-present"`. Preserve the LangChain tracing and content-hiding policy, correlation middleware, cold-start and first-use events. Use the SDK's existing buffered exporter; avoid a network call or force-flush on each log or request. Flush with a bounded SDK timeout on orderly process shutdown, including the short migration process.

The migration subprocess runs before Uvicorn. Reuse the same lightweight Logfire configuration in that subprocess when invoked by the shopper container (the existing `COOLHUNTER_BOOT_EPOCH` marker identifies that path), binding an operational `component="migration"` attribute. Retain its stderr JSON and exit behavior, and emit a sanitized failure event with the exception class if migration raises. Keep Alembic stdout/stderr and standalone migration invocation behavior. With absent credentials, export is disabled by the SDK and both commands continue locally. Use bounded best-effort shutdown/flush on success and failure, without changing the migration outcome.

## Alignment with issue #6

| Issue expectation | Coverage |
| --- | --- |
| Request, graph-node and model-call spans, with model, latency and cost | Existing FastAPI and LangSmith/OpenTelemetry instrumentation, decision spans and turn/model attribution remain in place. Verify correlation and cost in the representative trace after enabling the bridge. Per-chat-model-call cost is currently accumulated at turn level; verify model-call usage and attribution separately before declaring the broader requirement complete. |
| Bridge existing structlog output | The selected processor covers both shopper container processes. Preserve event names, severity, correlation ID and safe structured fields, recording one exported log per emitted event. |
| No user text | Mandatory for all newly exported structlog events in any environment. Existing tracing includes a developer-local content capture policy and environment overrides; its broader privacy compliance needs its own review if local or overridden tracing sends telemetry to the project. Check representative deployed traces for the absence of user message or profile content during staging verification. |
| Metrics, dashboards and alerts for errors, latency and Gateway spend | Existing span attributes and structured log fields provide telemetry for the deployed dashboard and active alert rules below. Verify bridged log ingestion in staging and select a delivery channel for external notifications if desired. Issue #6 stays open until the wider coverage is verified. |

## Dashboard and alerts

Provisioned directly in the confirmed [Coolhunter Logfire project (US)](https://logfire-us.pydantic.dev/mancebo/coolhunter) after the user requested dashboard and alert coverage. The initial project inventory had zero dashboards, alert rules and notification channels.

**Dashboard:** Coolhunter Shopper Observability (`shopper-observability`), default seven-day window, seven panels: API health by environment, request and HTTP 5xx trends, API p50/p95 latency, agent-turn p95 latency, hourly Gateway spend, Gateway spend and cost per turn by environment, and a table of structlog warning/error event names. Request and agent latency panels show deployed environments; the Gateway panels include all shopper API environments and exclude the separate eval service. Spend uses only completed `invoke_agent` spans' `operation.cost` values to prevent double-counting decision/model events.

| Active alert | Trigger | Evaluation |
| --- | --- | --- |
| Coolhunter \| Production errors | At least one distinct production trace containing HTTP 5xx, a bridged error-level log, or a bridged shopper_turn_failed event within the previous 15 minutes | Every 10 minutes |
| Coolhunter \| Slow production requests or turns | At least one production request or agent turn taking 10 seconds or longer within the previous 30 minutes | Every 10 minutes |
| Coolhunter \| Gateway spend reaches 1 USD per day | Summed shopper agent-turn Gateway spend of USD 1 or more across all shopper API environments within a rolling 24 hours | Every six hours |

Thresholds are initial operational settings. Frequencies respect the project's Logfire plan (10-minute minimum and maximum 4:1 time-window-to-frequency ratio). Alert rules notify when starting to match; they are active with no notification channel because the project has none configured. External notification delivery requires a channel to be selected. All seven panel queries and all three alert queries were exercised against the Coolhunter project. The three alert rules were confirmed active and evaluated successfully with no matches at setup time. The structured-warning panel will populate when the bridge is deployed. Keep bridge staging verification as an acceptance condition.

## Acceptance

- One structlog INFO or WARNING event creates one local JSON record and one Logfire log with the equivalent severity, stable event name, safe structured fields and request correlation ID. A log within a request span has the same trace ID and parent span.
- Filtering is applied before forwarding; DEBUG records follow the configured threshold. Secrets and payload fields, including nested values, never reach the exporter, and logs cannot fail an otherwise successful request or migration. Test synthetic unique user-text, profile and credential sentinels in nested attributes and exception values; assert none appear in the exported message, span name, attributes or exception details. Verify all bridged paths across INFO, WARNING and ERROR without user text.
- Repeated configuration never duplicates Logfire events or stdout output. Existing explicitly emitted cold-start and first-use telemetry remains intact.
- No-credential startup, local test app construction, standard library HTTP logger suppression, migration exit codes and existing local-only commands retain their behavior.
- Use Logfire's in-memory capture/exporter and the existing logging, telemetry, correlation and migration tests without sending test data to a remote project. Confirm fresh sanitized records and trace correlation in the existing staging project after a representative request and a migration-enabled start; check that each produces one log rather than duplicate copies. Check that decision logs expose model, latency and known cost, error events are filterable by severity, and the associated invoke_agent operation.cost and model usage remain unchanged. Keep spend aggregation on turn spans to prevent double-counting log costs.

Reference: [Logfire structlog integration](https://pydantic.dev/docs/logfire/integrations/logging/structlog/).
