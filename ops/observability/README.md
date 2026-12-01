# Contract review traces and queue monitoring

Add `compose.observability.yaml` after the client and end-to-end Compose files. Build and run the combined stack with the same private demo credentials and PDF seeding steps documented in the root README. Jaeger is at localhost:16686, Grafana at localhost:3000 and Prometheus at localhost:9090. The overlay installs OpenTelemetry into the instrumented API and worker images.

Temporal's tracing interceptor propagates API context through child workflows and activities. Model spans record the configured model, duration and Temporal attempt. The queue gauge is read from Temporal's task queue statistics rather than a per-process counter. A queue age above eight seconds for four seconds fires the local demonstration alert. Set thresholds from a service objective for other deployments.

Run `python tests/e2e/observe.py` against the seeded isolated fixture. It pauses the worker, starts a real workflow, records the firing alert, injects one model-provider failure, restarts the worker and captures the retry trace and recovery sample. CI uploads the raw Jaeger responses, Prometheus samples and screenshots of the running interfaces as temporal-traces-and-alerts.
