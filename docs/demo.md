# Stage 1 verification

## What gets exercised

The fixture replaces two boundaries, structured text generation and object storage. The application still builds prompts, validates responses, runs the real service and worker code, persists jobs and artifacts, and renders them in the browser. Requests use the normal Stage 1 endpoint with a fixture-only flag. The API rejects that flag in live mode. A worker configured differently from the API rejects the task before generation.

The demo requires `TEXT_MODE=fixture`, `MEDIA_MODE=fake` and the development environment. It rejects provider credentials, uses an internal Docker network for the worker, Redis and PostgreSQL, and permits only the Stage 1 pipeline trigger. The API and dashboard have additional network connections for loopback access. Keep the demo on a trusted development machine.

The demo uses a loopback-only API and a fixture-specific request limit of 300 per minute for repeat browser scenarios. Other development and live settings retain their existing limits. Download links read only known Stage 1 filenames from the demo volume. Real storage links are unavailable in fixture mode.

For the interrupted episode, the tag `fail-scripting-once` triggers a synthetic failure before the scripting service runs. The failed job persists in PostgreSQL. Retrying queues a new parent job. The worker reuses the completed plan, records a second scripting job and writes metadata. The bootstrap uses a solo worker. This exercise covers sequential retries and duplicate requests. It does not simulate a broker outage after delivery or promise exactly-once execution after a process crash.

## Reproduce from a clean checkout

Use Docker Compose, Node 24, npm and Python 3.11 or newer for the review helper. The API container includes Python 3.12. The following commands assume a fresh demo volume. If the test database already exists, skip the database creation command.

```sh
export COMPOSE_FILE=compose.demo.yml
docker compose up -d --wait --build
docker compose exec -T postgres createdb -U demo demo_test
docker compose exec -T api pytest
python3 -B -m unittest discover -s .github/scripts

cd apps/dashboard
npm ci --ignore-scripts
npm audit
npm run type-check
npm run lint
npm run build
npx playwright install chromium
npm run test:e2e
cd ../..
docker compose exec -T worker ls -R /artifacts
```

The browser suite creates synthetic records in the demo database. The Python suite uses a separate disposable database whose name must end in `_test`. Never point that suite at real data. For screenshots run `CAPTURE_SCREENSHOTS=1 npm run test:e2e` under `apps/dashboard` and inspect the files in `test-results`.

## Local results · 2026-12-21

After a clean reset, the API suite passed 59 tests. The dashboard passed type checking, ESLint, production build, full npm audit and four Chromium scenarios. Eight review-helper tests and workflow syntax checks passed. The hosted model path was tested with stubs only.

| Scenario | Planning jobs | Scripting jobs | Metadata jobs | Final files |
| --- | ---: | ---: | ---: | ---: |
| Uninterrupted | 1 | 1 | 1 | 3 |
| Interrupted and retried | 1 | 2 | 1 | 3 |
| Delayed status update | 1 | 1 | 1 | 3 |

The browser checked the original plan ID, downloaded and read the formatted narration, reloaded the saved episode and verified that a repeat request did not create new assets. Direct inspection of the worker volume found nonempty `plan.json`, `script.md` and `metadata.json` files for each episode. Job records reported zero provider tokens and cost. A delayed status test exercises the episode view after an initially empty job list. The mobile check uses a 375-pixel Chromium viewport.

The API’s separate repository-wide static checks remain open. Against the same dependency set, `ruff check src tests` reported 89 findings on the original revision and 77 here. `mypy src` dropped from 79 errors to 77. These checks are tracked separately from the passing runtime suite. No external generation, publishing, deployment or hosted model billing was tested.
