# Bridge shopper structlog events to Logfire

## Intent and scope

Operators should be able to search the shopper container's structured application logs alongside its existing request and agent traces in Logfire. The initial scope is structlog from the shopper API and the migration subprocess launched by its container. Standard library logging (including Uvicorn and Alembic output) and platform/build log drains are future coverage.

## Approaches

- **Selected: native Logfire structlog processor.** Add the SDK's `StructlogProcessor` to the existing processor chain. The same structured events reach Logfire and the container's JSON stream, and logs emitted inside a trace are associated with that trace. The installed `logfire-sdk` 6.2.0 already provides this integration.
- Standard library bridge using a logging handler and a different structlog logger factory. This would also accommodate library logging, with additional formatter, severity and routing changes.
- Vercel log drains to a collector. This would accommodate broader platform output, with additional pipeline infrastructure and trace-context reconstruction.

## Design

Preserve the existing `configure_logging(level, stream)` interface in `platform/logging.py` and add an explicit keyword-only export switch, off by default. With export enabled, run the existing context merge, severity, UTC timestamp and redaction processors followed by `logfire.StructlogProcessor(console_log=False)` before the JSON renderer. Preserve stdout/stderr selection and effective log level, including HTTPX/HTTPCore suppression. Reconfiguration replaces the processor chain; repeated startup adds exactly one forwarding processor.

Harden the redaction boundary for remotely exported structured attributes, including nested maps and sequences, secret values, bytes and existing sensitive field names. Normalize sensitive key checks; drop payload-bearing fields (including chat text, profile, request/response content, credentials and headers) and avoid serializing arbitrary objects containing such data. Existing event names and safe operational fields, numeric counts, error class names and correlation IDs remain searchable. Export only sanitized attributes and stable event messages. Keep raw exception messages, tracebacks and stack data out of the forwarded event. Logfire's built-in scrubbing remains enabled. An export or processor failure must leave local JSON emission and application behavior intact.

The shopper ASGI entrypoint already initializes Logfire in `entrypoints/telemetry.py` before lifespan. Enable the bridge explicitly from `shopper_main.py` through the real app's lifespan, preserving the factory's default local-only behavior for tests and other callers. Reuse the `coolhunter-shopper-api` service, existing Vercel environment label, credential precedence and `send_to_logfire="if-token-present"`. Preserve the LangChain tracing and content-hiding policy, correlation middleware, cold-start and first-use events. Use the SDK's existing buffered exporter; avoid a network call or force-flush on each log or request. Flush with a bounded SDK timeout on orderly process shutdown, including the short migration process.

The migration subprocess runs before Uvicorn. Reuse the same lightweight Logfire configuration in that subprocess when invoked by the shopper container (the existing `COOLHUNTER_BOOT_EPOCH` marker identifies that path), binding an operational `component="migration"` attribute. Retain its stderr JSON and exit behavior, and emit a sanitized failure event with the exception class if migration raises. Keep Alembic stdout/stderr and standalone migration invocation behavior. With absent credentials, export is disabled by the SDK and both commands continue locally. Use bounded best-effort shutdown/flush on success and failure, without changing the migration outcome.

## Acceptance

- One structlog INFO or WARNING event creates one local JSON record and one Logfire log with the equivalent severity, stable event name, safe structured fields and request correlation ID. A log within a request span has the same trace ID and parent span.
- Filtering is applied before forwarding; DEBUG records follow the configured threshold. Secrets and payload fields, including nested values, never reach the exporter, and logs cannot fail an otherwise successful request or migration.
- Repeated configuration never duplicates Logfire events or stdout output. Existing explicitly emitted cold-start and first-use telemetry remains intact.
- No-credential startup, local test app construction, standard library HTTP logger suppression, migration exit codes and existing local-only commands retain their behavior.
- Use Logfire's in-memory capture/exporter and the existing logging, telemetry, correlation and migration tests without sending test data to a remote project. Confirm fresh sanitized records and trace correlation in the existing staging project after a representative request and a migration-enabled start; check that each produces one log rather than duplicate copies.

Reference: [Logfire structlog integration](https://pydantic.dev/docs/logfire/integrations/logging/structlog/).
