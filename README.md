# Chromix

Chromix helps a plastics compounding shop match colors. The first release keeps a
traceable record of each shade job: the target, every sample round, what went into
it, how it was processed, how it measured and what the colorist decided.

It runs on one computer. Shade records stay in a local database.

## Run locally

On Windows, the [installer](docs/operations.md#install-on-windows-without-the-command-line) needs no command line.

Install [uv](https://docs.astral.sh/uv/), then run:

```bash
uv sync
uv run chromix
```

The shade records open at <http://127.0.0.1:8000/records>. The first `uv sync`
needs an internet connection. Records, spectra and color differences then work offline.

Use `EN / 中文` in the header to change language.

The assistant also needs a model. Run `uv run chromix --check` to see what is missing, and
read the [operations guide](docs/operations.md) before daily use.

## What it does

**Shade records** (`/records`)

- Keep one job per customer target, with a tolerance and fixed measurement conditions.
- Add numbered sample rounds with materials, lots, weighed masses and process settings.
- Enter Lab readings or import reflectance from 400 to 700 nm.
- Show the average reading, ΔE against the target, the spread between readings and missing information.
- Lock a round when the colorist finalizes it. Rejected rounds stay in the history.
- Export a job to CSV and download a database backup. Chromix also keeps a daily copy.

The [records guide (中文)](docs/records-guide.md) covers daily use, spectrum formats, backup and restore.

**Color assistant** (`/`)

Guides people who know plastics but not color. Pick a target from a photo, check a sample
against it, get a starting recipe and plan the next small trial, all in chat. Every dose it
states comes from the operator or a calculation. See the [assistant guide](docs/assistant.md)
and the [principles](docs/principles.md) behind it.

## What it does not do

Chromix does not yet predict a production recipe. The assistant's recipes come from
an uncalibrated three-channel digital model, and a low digital ΔE says nothing about
a molded or extruded part. Physical prediction needs the measurements described in the
[calibration protocol](docs/physical-calibration-protocol.md). The colorist makes the
final decision on every recipe.

## Data and privacy

| Data | Location |
|---|---|
| Shade records | `Chromix/chromix.db` in your home folder. Set `CHROMIX_DATA` to use another folder. |
| Assistant chats, images, shop setup and notes | This browser profile |
| Visual search weights | `~/.cache/chromix/`, downloaded on first use |

Shade records are never sent to the assistant or a model provider. If you choose a
cloud model for the assistant, your chat goes to that provider.

Chromix has no user accounts. Anyone who can use the computer can open the records.
The server accepts requests addressed to this computer only.

## Documentation

- [Records guide (中文)](docs/records-guide.md)
- [Assistant guide](docs/assistant.md) and [product principles](docs/principles.md)
- [Setup, checks, logs and updates](docs/operations.md)
- [API guide](docs/api.md)
- [Roadmap and first release](docs/system-improvement-roadmap.md)
- [Formulation engine](docs/formulation-engine.md)
- [Calibration protocol](docs/physical-calibration-protocol.md) and [evaluation protocol](docs/evaluation-protocol.md)
- [Decisions](docs/adr/) and [glossary](CONTEXT.md)
- [Contributor guide](AGENTS.md)

## Develop

```bash
uv run uvicorn app.main:app --reload
npm ci
npm run build
npm test
uv run pytest -q
```

FastAPI serves the built interface from `app/static/`, so running Chromix needs only
Python. Edit `frontend/`, then rebuild.
