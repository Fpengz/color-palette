# Repository Guidelines

## Project Structure & Module Organization

Chromix is a Python 3.12 FastAPI application with a browser frontend. Read
`docs/principles.md` and the first release scope in `docs/system-improvement-roadmap.md`
before adding features.

### Backend

- `app/main.py` assembles FastAPI, mounts static files, and serves the home and health endpoints.
- `app/api/` contains routes, request schemas, dependencies, and HTTP error handling.
- `app/color/` handles color conversions, color differences, image extraction, and spectral calculations. `guidance.py` holds the fixed expert advice: how visible a difference is and what to try next.
- `app/formulation/` exposes `formulate()`. It contains digital recipe search, physical models, optimization, recipe policy, reachability explanations, and worker management.
- `app/calibration/` contains measurement contracts, calibration records, K/S fitting, residual corrections, evaluation, and fallback policies.
- `app/records/` stores shade jobs and samples in SQLite, keeps a daily copy, reads reflectance text and calculates results. `app/__main__.py` is the `chromix` launcher and its `--check`.
- `app/agent/` runs the assistant. `prompt.py` holds its rules, `loop.py` streams model turns and tool calls, `toolbox.py` holds the tools, `grounding.py` ties every number to the operator, workspace or a tool result, `amounts.py` reads doses and machine settings in English and Chinese text for it, `advice.py` catches advice that points the wrong way or skips the trial, `names.py` keeps the shop's material names, `resin.py` answers questions about the minimum resin share, `complaint.py` asks for readings when a part looks off, `swatches.py` reads which photo color is meant, `trial_notes.py` drafts trial notes, and `model_client.py` handles providers. Score changes to prompts, tools or models with `evals/`. `app/vision.py` handles local image descriptors and optional captions.
- `app/logs.py` writes the local log. Log codes, counts and timings, never questions, answers, recipes or keys.
- `packaging/windows/` builds `Chromix-Setup.exe`, which carries its own Python. `check.py` tries an installed copy.
- `example/` holds sample images and materials. `docs/` holds user guides, the roadmap, decisions and protocols.

Keep color science and optimization in domain modules. Routes validate input,
call domain functions, and translate known failures into HTTP responses.
The assistant uses digital formulation by default. The spectral path remains opt-in.

Keep shade records out of assistant and model requests. Finalized samples are
immutable. When the stored shape changes, raise the schema version in
`app/records/store.py` and migrate existing files.

### Frontend and localization

Edit `frontend/*.html` and `frontend/src/`. The entry points are
`frontend/src/main.js` for the assistant and `frontend/src/records.js` for shade records. Under `frontend/src/`, put workflow logic in `features/`,
shared views in `components/`, HTTP helpers in `api/`, browser persistence in
`storage/`, and CSS in `styles/`.

Keep user-facing text bilingual. For domain errors, raise `CodedError` from
`app/errors.py` with a stable code and parameters. Add matching `error_<code>`,
`reason_<code>`, or `suggestion_<code>` entries to both
`frontend/src/i18n/en.json` and `frontend/src/i18n/zh.json`. Keep placeholders
consistent with the parameters the server sends.

## Build, Test, and Development Commands

Run commands from the repository root. Use `uv` for all Python environment and
dependency operations. The prebuilt interface lets you run Chromix with Python alone.

```bash
uv sync                              # Install locked runtime and dev dependencies
uv run chromix                       # Start Chromix and open the shade records
uv run uvicorn app.main:app --reload # Start the local development server
uv run pytest -q                     # Run Python tests, including localization
uv build                             # Build source and wheel distributions
```

For frontend development, install dependencies on first setup and after lockfile
changes. Rebuild after editing the frontend, before browser checks or packaging.

```bash
npm ci
npm run build
npm test
uv run pytest -q tests/test_localization.py
```

`frontend/build.mjs` uses esbuild to bundle JavaScript and translations, copies
HTML, CSS, and the font, and writes dependency licenses. FastAPI serves the
generated files in `app/static/`. Include rebuilt assets with source changes.
Do not edit generated files directly. Uvicorn reload does not run the frontend build.

## Formulation Runtime

`app/formulation/runtime.py` runs CPU-bound solves in worker processes and
bounds the queue. Keep solver work picklable and free of process-global state.
Preserve process dispatch because threads measured slower than serial execution.

Every recipe comes from the SciPy SLSQP search, so results do not depend on the
computer. Keep each SLSQP objective near 1, because larger ones stop early. Do not
screen material sets with a first-order method. An earlier Rust solver did, and it
could drop the best set.

## Coding Style & Naming Conventions

Use four-space indentation, type hints, and concise docstrings for non-obvious Python functions. Follow PEP 8 naming: `snake_case` for functions and variables, `PascalCase` for classes, and uppercase module constants. Prefer small pure functions and explicit boundary validation.

Frontend code uses two-space indentation, `camelCase` JavaScript identifiers, semantic HTML, and kebab-case CSS classes. No automated formatter or linter is configured, so preserve the surrounding style and run `git diff --check` before committing.

## Testing Guidelines

Group Python tests by capability under `tests/`. Use pytest and FastAPI's `TestClient`. Name files `test_<module>.py` and functions `test_<behavior>`. Add focused tests for color conversions, optimizer constraints, upload edge cases, and API validation. Keep the cross-cutting localization checks in `tests/test_localization.py`.

Place Node tests in `tests/frontend/` using the `*.test.mjs` suffix. Import
editable modules from `frontend/src/`. Run both `uv run pytest -q` and `npm test`
for the full suite. All tests must pass.

## Commit & Pull Request Guidelines

History uses short, imperative commit subjects such as `Fix formulation defects and rework solver serving`. Keep each commit scoped to one coherent change.

Pull requests should explain the purpose and user impact, list validation commands, and link relevant issues. Include screenshots for interface changes and example request/response payloads for API changes. Call out any modification to color-model assumptions or production-calibration requirements.

## Continuous Integration

`.github/workflows/ci.yml` runs the Python tests on each supported version, runs the
frontend tests, fails when `app/static/` does not match a fresh build, and starts the
built wheel. `windows.yml` builds the Windows installer, installs it, uses it and removes
it. Pushing a tag such as `v0.1.0` also drafts a release with the installer. Keep the tag
equal to `version` in `pyproject.toml`. `codeql.yml` scans the code. Dependabot proposes weekly updates. When one
changes a frontend package, rebuild and commit `app/static/` on its branch. Pin actions
to a full commit SHA with the version in a comment.

## Security & Data Handling

Preserve upload size, pixel-count, MIME-type, and numeric-bound validation. Do not commit customer images, proprietary pigment recipes, credentials, databases, or production measurement data. Point `CHROMIX_DATA` at a temporary folder when testing. Treat formulation output as an estimate unless it is calibrated against measured samples.
