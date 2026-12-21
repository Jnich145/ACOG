# ACOG

**Automated Content Orchestration & Generation** · [Justin Nichols](https://github.com/Jnich145)

What happens when a worker fails halfway through producing an episode? ACOG saves each stage separately. In this demo, a failed narration job can resume from its saved plan. The dashboard keeps both scripting attempts visible and shows the three finished files.

[Watch the recovery tour](docs/images/recovery-tour.mp4) · [View the interruption](docs/images/interrupted.png) · [Validation and architecture](docs/demo.md) · [Continuous integration](https://github.com/Jnich145/ACOG/actions/workflows/checks.yml)

![The transit episode after recovery, showing a single plan, two scripting attempts and one metadata job](docs/images/recovered.png)

## Run the example

With Docker and Docker Compose v2 or newer, start from a checkout of this revision. Image builds download dependencies. No account, API key or local environment file is needed for the demo.

```sh
docker compose -f compose.demo.yml up -d --build --wait
```

Open [the Stage 1 demo](http://127.0.0.1:3137/demo). The API is available on [port 8137](http://127.0.0.1:8137/docs). Both ports bind to loopback.

1. Choose **Run all three stages** to create a fictional transit channel and episode.
2. Choose **Simulate a scripting failure** to start a second episode. The plan finishes before scripting stops.
3. Select **Resume from Scripting**. Check that planning appears only once in the history.
4. Download the generated files from the stage cards or open **Inspect 3 artifacts** to read the plan, script and metadata. Reload to verify persistence.

Stop with `docker compose -f compose.demo.yml down`. For a clean reset, add `--volumes` to that command. This deletes the demo database, broker data and generated files. Each new run creates a separate synthetic episode.

## How it works

The [Next.js dashboard](apps/dashboard) calls [FastAPI](apps/api/src/acog/api/v1/pipeline.py). The API reserves a job in PostgreSQL and queues it through Redis. A [Celery worker](apps/api/src/acog/workers/tasks/orchestrator.py) executes the planning, scripting, and metadata services. It checks the saved stage state on retry. PostgreSQL holds the results and job history. A named volume holds the generated files.

The demo uses [fixed structured responses](apps/api/src/acog/integrations/fixtures.py) validated against the application schemas. It exercises orchestration, persistence and recovery. It cannot evaluate model quality, live media generation or publishing. The dashboard’s **Ready for review** state means the three text stages have finished.

## Development

- [Reproduce the checks and inspect the data](docs/demo.md)
- [Request a read-only code review](docs/review.md)
- [API development](apps/api/README.md) and [Dashboard development](apps/dashboard/README.md)

The original [development stack](docker-compose.yml) has different defaults. It starts infrastructure, publishes development ports and configures anonymous asset downloads. Use synthetic data only. Live text mode requires credentials and can incur charges even with `MEDIA_MODE=fake`. The fixture stack uses its own project, network, database and artifact storage.
