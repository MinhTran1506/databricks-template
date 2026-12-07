# s04 — Streaming: Event Hubs through the Kafka endpoint

Telemetry from smart coolers in outlets (temperature and door state every minute) arrives on an
Event Hub. The pipeline reads it with the Kafka source, authenticated by a Unity Catalog service
credential:

| Dataset | Kind | Role |
|---|---|---|
| `<bronze_events>.s04_cooler_events` | streaming table | every event as received: payload (`value`), key, partition, offset, enqueued time, audit columns |
| `s04_cooler_readings` | temporary view | typed readings (`utilities/telemetry.py`); drops events without cooler or time, counts implausible temperatures |
| `s04_cooler_temperature_5min` | streaming table | readings, average and maximum temperature, door-open readings per cooler and 5-minute window |

**Use when** producers already publish to Event Hubs (IoT Hub routes, applications, CDC tools) or
you need replay from a retention window.

**Avoid when**
- producers can push straight into a table: **Zerobus Ingest** writes records into a Delta table
  over gRPC/REST without a message bus (fewer moving parts; check its release status for your region);
- the source is a Kafka cluster (Confluent, MSK): the same code works, with that cluster's
  bootstrap servers and SASL/mTLS settings instead of the service credential.

**Runs on** serverless Lakeflow Spark Declarative Pipelines, triggered (`reference_s04_streaming`).
For latency in seconds, keep the pipeline triggered and run it from a continuous job (resource-library
`continuous_pipeline.job.yml`, always-on compute): the job allows standard mode, restarts and
notifications, where the pipeline's own `continuous` flag is discouraged for new pipelines (not removed).

## Settings (pipeline configuration)

| Key | Meaning |
|---|---|
| `bronze_schema` | schema of the bronze table, in the pipeline's catalog |
| `eventhubs_namespace`, `eventhubs_name` | namespace (bootstrap server `<namespace>.servicebus.windows.net:9093`) and Event Hub (Kafka topic) |
| `service_credential` | Unity Catalog service credential with "Azure Event Hubs Data Receiver" (layer 30 `service_credentials`) |

## Things to know

- **No secrets.** `databricks.serviceCredential` (Databricks Runtime 16.1+, serverless) uses the
  access connector's managed identity. Setting `kafka.sasl.*` or `kafka.security.protocol` as well
  breaks the connection; Event Hubs connection strings are not needed anywhere.
- **Watermark and late data.** A window is final, and written, once a reading 10 minutes past its
  end has arrived (`LATENESS`); later readings for it are dropped. In triggered mode the newest
  windows therefore appear in a later update. A longer lateness keeps more state.
- **Device clocks.** The watermark follows `reading_at`, the coolers' own clocks, and is shared by
  all coolers: one clock running ahead would move it and drop everyone else's readings as late. The
  drop rule `reading_not_ahead_of_hub` rejects readings dated more than 5 minutes after the Event Hub
  received them (`enqueued_at`). The alternative, a watermark on `enqueued_at`, is immune to device
  clocks but assigns readings that a cooler buffered while offline to the window of their arrival.
- **Expectation counts.** The rules sit on the temporary view `s04_cooler_readings`. Databricks
  reports metrics of a view only when a dataset reads it (here exactly one, the windows table); a
  view read by several datasets reports one set of counts per reader.
- **Exactly once into bronze.** The checkpoint records the offsets per partition, so a restart
  neither loses nor repeats events. Duplicates sent by a producer retry are still two events: they
  share content, not offset. Deduplicate in silver on a business key if producers retry.
- **Retention.** Event Hubs keeps events for its retention period (1 to 90 days by tier). A pipeline
  paused longer loses the oldest events; with `failOnDataLoss = false` the stream logs a warning
  (driver log) and continues instead of failing every update until a full refresh.
- **Consumer groups.** Spark tracks offsets itself and does not commit them to Event Hubs; give
  other consumers their own consumer group.
