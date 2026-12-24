# Chromix

A local color agent for exploring image palettes, comparing Lab measurements, plotting emission spectra and estimating inventory-aware material recipes.

## Run locally

```bash
uv sync
uv run uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. Use the `EN / 中文` switch in the demo header, or open
<http://127.0.0.1:8000/?lang=zh> directly for the Chinese version. Interactive API
documentation is available at <http://127.0.0.1:8000/docs>.

Pitch-ready product photos and a matching material inventory are available in [`example/`](example/README.md).

## Project layout

- `app/main.py` assembles FastAPI. Routes, request schemas and HTTP errors live in `app/api/`.
- `app/color/` handles conversion, color difference, image extraction and spectrum operations.
- `app/formulation/` exposes `formulate()`. The digital and spectral solvers share the request interface. Worker admission and process dispatch live in `runtime.py`.
- `app/calibration/` contains measurement contracts, fitting, evaluation and residual serving.
- `app/agent/` handles model requests and validated tools. `app/vision.py` handles local image descriptors.
- `tests/` groups Python tests by capability. Run `uv run pytest -q` from the repository root.

## Working on the interface

FastAPI serves the prebuilt files in `app/static/`, so running Chromix only requires Python.
Edit `frontend/index.html` and `frontend/src/`. The entry point is `main.js`, shared views
live in `components/`, and browser workflows live in `features/`. Update both JSON files
in `i18n/` when adding user-facing text.

```bash
npm ci
npm run build
npm test
```

Keep the generated files in `app/static/` with the source changes. Run
`uv run pytest -q tests/test_localization.py` to check bilingual server messages.

Press **⌘ K** on Mac or **Ctrl K** elsewhere to search skills. Use the arrow
keys and Enter to open a tool. In chat, Shift+Enter adds a line. You can
paste a photo directly or drag an image or CSV onto the composer.

## Conversation history

**New chat** starts a separate workspace. Open **Recent chats** in the sidebar
to return to an earlier one. Use the three-dot button beside a title to rename
or delete a conversation. Reopening the same site restores the last selected chat.

IndexedDB stores messages, uploaded images, tool results, checklists, the
composer draft, attached data, inventory, Lab readings and pinned baseline
in the current browser profile. Conversations waiting for input can continue
after reload. Switching conversations stops a running request. Opening a chat
does not replay requests. Model settings and confirmed memories are shared
across conversations. API keys are excluded from chat records.

Use the same protocol, hostname and port to find your chats. Anyone using
that browser profile can view them. Clearing site data removes local history.
If storage is blocked or full, Chromix warns you and keeps affected chats in
the open tab where possible. History does not sync between devices.

### Automatic recall

Ask “Show my previous recipe for coral-cup.png” or “Find the last trial for
Lab 60, 0, 2”. **From previous chats** shows up to three matches. Select a
title to jump to its original result. After recalling a palette, try “Mix
2 kg of the second color” to run a fresh estimate with the current inventory.

Chromix searches other chats in this browser by words, filenames, ingredients,
swatches and Lab values. Similar colors do not establish material equivalence.
Direct lookups work without a model. **Settings** lets you disable automatic
search or opt in to sharing retrieved excerpts and matching trial notes with
cloud models. Local models may use these excerpts by default. Search excludes
drafts and credentials from model settings. The original image stays in browser
history and is never included in a recalled model excerpt.

### Visual product search

Upload a product photo or ask “Find similar products and compare their palettes,
recipes and trials.” With automatic recall on, Chromix searches the other chats
in this browser. The first search indexes older images. The browser caches
vectors and removes them with the source chat. A title opens the original photo.

The local FastAPI service downloads [MobileNetV2](https://huggingface.co/onnxmodelzoo/mobilenetv2-12)
weights on first use (14 MB, SHA-256 verified, cached under
`~/.cache/chromix/`). Images go to the app server for processing. The selected
cloud chat provider receives no image from visual search. In **Settings**,
choose an installed local Ollama vision model for optional image labels
(default `qwen3-vl:4b`) or leave it blank. Labels can arrive after results.
If weights are unavailable, search falls back to palette and filename matches.

Visual similarity is cosine similarity between 1,280-dimensional image
embeddings. The 0.72 cutoff and three-chat limit are retrieval heuristics.
A similar shape or background can match unrelated products. Check the original
chat before reusing results. The comparison uses the latest recipe targeting
a swatch from that photo and shows trial evidence recorded before the next
photo. Ingredient shares use the recorded masses. Missing measurements stay
blank or are marked unavailable. Visual similarity cannot verify resin,
process conditions or suitability of a recipe.

## Agent and models

Try “Extract a palette from this image, mix 5 kg of the second color and
compare the predicted color with the target.” Attach the image now or when
Chromix asks for it. Each step displays its status and results. Missing inputs
pause the sequence. Failure and cancellation stop subsequent steps.
The comparison uses unrounded Lab values from the solver. Swatch hex codes
are rounded for display.

Select the model at the bottom of the sidebar or open **Settings → Model settings**.
Choose a provider and enter its model ID. Ollama lists installed models.
LM Studio uses its local server at port 1234. OpenAI, Qwen (international or
China), DeepSeek and OpenRouter use their respective Chat Completions
endpoints. Enter a key for the selected service and region. Disable model
tool calls for models without function calling. Explicit requests still run
through the built-in tool planner.

Local model preferences persist in browser storage. The cloud selection and key
last until you reload or change provider. The browser passes that key to FastAPI
in a request header. Use localhost or HTTPS and keep request headers out of logs.
Cloud requests may be billed and include conversation context, notes,
trial details, and attached tool results. Use only approved data. Extraction,
formulation and numeric comparisons run locally.

### Default local setup

Run Ollama on the same computer as FastAPI. Start it with
`OLLAMA_NO_CLOUD=1 ollama serve` if it is not running. Check `ollama list`
and run `ollama pull qwen3:8b` only if the model is missing (one-time download).

Ask in chat or drop a photo or spectrum CSV into the composer. Chromix runs
the selected tool inline and asks for missing inputs in the conversation.
Try “Compare #D8503F and #D0362B”, “Mix 5 kg of #D8503F”, or
“Compare Lab 60, 0, 2 vs 57.2, 0.8, 4.1” followed by “Plan a trial”.
Common requests run without inference. For other questions the selected model can
request a sequence of tools. The client takes numeric inputs from your request and workspace.
Mixes use the current inventory and batch size unless you specify a mass.
After uploading a photo, select a swatch or use the most prevalent color by
default. The agent receives palette values, a sampled spectrum with its first
maximum, or recipe estimates including ingredient names and masses. Images go
to FastAPI for extraction. The model does not receive image pixels.

**Light emission** accepts a two-column CSV with increasing wavelengths in nm
(380–780) and nonnegative relative intensities. The example is synthetic.
The peak is the strongest sampled point. It is independent of the image palette.

For measured comparisons, open **Lab comparison** and enter target and measured
Lab values under identical measurement conditions.
Ask a question or select a prompt. Changing the readings resets the recent turns sent to the model. The browser sends up to three prior
turns (select 0–3 in AI settings). Zero excludes previous turns but still
includes explicitly saved background. Optional `system_prompt` and `memory`
fields accept 800 characters each. The former customizes role and response
style within fixed measurement rules. The latter provides unverified context,
not evidence about a particular batch. Both persist in browser local storage
for this origin and are sent with each question. Deleting a chat leaves saved notes and confirmed trials
intact. **Clear notes and all trial memories** removes those shared records.
Delete individual chats to remove any copies shown in their transcripts. Keep the app bound to localhost and avoid identifying customer data.

`POST /api/lab/chat` accepts, for example:

```json
{"locale":"zh","target":[60,0,2],"measured":[57.2,0.8,4.1],"question":"如何排查偏黄？","history":[]}
```

### Operator-confirmed trial memory

Select **Record this trial** before changing the measured values. Each draft
captures the current target, measured Lab, ΔE00, and the previous recorded
score for the same target in this session, if present. The previous score is
measurement evidence even if its draft was discarded. The separate pinned
baseline is for explicit agent comparisons.

The selected model can receive up to eight recent operator messages
since the last chat reset, independently of the conversational history depth.
AI replies are excluded. Check the source messages and edit omissions before
selecting **Confirm and remember**. Offline or without conversation facts,
add the actual intervention by hand. Unsaved drafts disappear on reload.

Confirmed records stay in this browser's local storage, accessible to other
users of the same profile. Delete individual entries under **Confirmed
experiences**. On a new reading the page surfaces up to two confirmed trials
within a target ΔE76 of 3, nearest first and newest on ties. This is a search
heuristic, not a pass threshold. Check the resin and process manually.
Matching records accompany local model questions in the `experience` field.
Cloud models receive them only when recall sharing is enabled in **Settings**.
They do not change measurement math, trigger training or authorize dosing.

To compare trials, pin the measured Lab, keep the same target and enter the
next measured Lab. Ask “Did the color improve? Plan the next trial.” The agent
can run both tools and show a comparison and a checkable trial plan. Editing the
target or loading an example removes the baseline. The checklist and pinned
baseline are saved with the conversation.

Optional `previous` holds the prior measured Lab for the same target. Use
`action` to explicitly select `compare_previous` or `plan_trial`, or omit it
for model selection. Each tool runs at most once per request, using only
validated readings. The response includes `tools` when tools ran. Positive
`reduction` means a smaller ΔE00, which does not establish acceptance.

It returns an `answer` string. Previous turns use `question` and `answer` pairs.
FastAPI recomputes CIEDE2000 and signed differences before calling the selected model.
If chat is unavailable (503), the numerical report still works. Treat model
suggestions as hypotheses for controlled trials. No recipe is applied automatically.

## What the demo does

- Extracts 1–8 colors from PNG, JPG, or WebP images, with full-frame and explicit region analysis.
- Reports RGB, RGBA hex, and CIE Lab color values.
- Requires an explicit swatch, manual hex value, or selected image region before using a captured color as the target.
- Matches a target from a user-defined material palette.
- Observes per-material inventory limits, relative tint-strength parameters, and a total batch-mass constraint.
- Shows ingredient mass, percentage, estimated cost, predicted color, and CIEDE2000 (ΔE00).
- Explains any target it cannot match, attributing the color gap to the material set, the stocked quantities, the recipe constraints, or scale rounding.
- The API also supports shop-floor constraints such as minimum doses, scale increments, locked or mutually exclusive materials, correction masses, and cost within a color tolerance.

The browser demo uses a three-channel digital reflectance proxy for visual
interpolation. It is not a physically identifiable pigment-formulation model:
real production behavior requires measured wavelength-dependent spectra,
finite thickness, substrate/process context, and held-out validation.

Formulation is CPU-bound and GIL-bound, so each solve runs in a worker process
and a semaphore bounds how many callers queue for one. Past that queue the API
returns `503` with `Retry-After` rather than accepting work nobody is waiting
for. On an 8-core machine, 24 concurrent worst-case solves went from 155s to 14s
wall and from a 154s to a 10s median, and `/api/health` stayed at 5ms instead of
degrading to 591ms.

An optional Rust accelerator screens candidate ingredient sets. It is not
required and is not built by default:

```bash
uv run python -m app.native   # needs cargo; safe to skip
```

It speeds up large palettes (2.6x on twelve materials) and leaves small ones
unchanged. SLSQP still refines the recipe that gets shipped, so the accelerator
cannot change the answer's quality -- only how quickly the search narrows to it.
Without `cargo`, the SciPy path runs and remains the reference.

All formulation results are marked `uncalibrated` and include model, optimizer,
metric, provenance, uncertainty, and telemetry fields. Image-derived targets
remain digital estimates until they are linked to measured material data.

## API examples

Analyze a complete image or an explicit pixel region. The API uses decoded
content rather than trusting the client MIME type.

```bash
curl -X POST http://127.0.0.1:8000/api/extract \
  -F "file=@example/coral-cup.png" \
  -F "colors=5" \
  -F "roi_x=120" -F "roi_y=80" -F "roi_width=640" -F "roi_height=640"
```

Submit a target and inventory to the digital formulation engine. The
`target_source` value records how the target was selected; it does not imply
physical calibration.

```bash
curl -X POST http://127.0.0.1:8000/api/mix \
  -H 'Content-Type: application/json' \
  -d '{
    "target": "#EE4C3A",
    "target_source": "roi",
    "batch_kg": 1,
    "ingredients": [
      {"name": "Resin", "color": "#EFE9DB", "available_kg": 10},
      {"name": "Red", "color": "#D92F26", "available_kg": 10, "strength": 10}
    ],
    "constraints": {
      "minimum_dose_kg": 0.001,
      "scale_increment_kg": 0.0001,
      "preferred_ingredient_count": 2
    }
  }'
```

Every `/api/mix` response carries a `target_reachability` block. When the
target cannot be matched it names the causes, each as a stable `code` plus
`params` for localization and an English `message`:

```json
{
  "status": "unreachable",
  "summary": "This target is out of reach for the current inventory; the closest mix is 5.1 Delta E away.",
  "reasons": [
    {
      "code": "inventory_limited",
      "message": "The closest recipe needs more material than is in stock; running out costs 4.7 Delta E. Fully consumed: Carbon black.",
      "params": {"penalty_delta_e": 4.68, "exhausted_materials": ["Carbon black"]}
    }
  ],
  "suggestions": [{"code": "restock_materials", "message": "Restock Carbon black.", "params": {"materials": ["Carbon black"]}}],
  "attribution": {
    "material_gamut_delta_e": 0.4,
    "inventory_penalty_delta_e": 4.68,
    "constraint_penalty_delta_e": 0.0,
    "dispensing_penalty_delta_e": 0.0
  }
}
```

Failures follow the same pattern. A rejected request returns `detail.message`
in English plus a `reason_code` and `reason_params`, so a client can render the
failure in its own language:

```json
{
  "code": "formulation_failed",
  "message": "Only 248.000 kg is available for a 500.000 kg batch",
  "reason_code": "insufficient_inventory",
  "reason_params": {"available_kg": 248.0, "batch_kg": 500.0}
}
```

`attribution` re-solves the same target under progressively fewer restrictions,
so it separates a color the materials simply cannot make from one blocked only
by stock levels, shop-floor constraints, or the dispensing scale. Constraint
combinations that no recipe can satisfy are rejected up front with the blocking
rule named, rather than returning a bare search failure.

Use `POST /api/target/validate` for source-specific target metadata. It
accepts `spectrophotometer`, `lab`, `controlled_image`, and `hex` payloads and
returns `pending` calibration status until a validated material calibration is
configured.

```bash
curl -X POST http://127.0.0.1:8000/api/target/validate \
  -H 'Content-Type: application/json' \
  -d '{"source": "hex", "hex_color": "#EE4C3A"}'
```

## Production roadmap

The first deliverable is one traceable black/gray sample record. Keep customer
recipes and raw spectra at the factory. Photos support digital previews only.

1. Measure reflectance under documented conditions and quantify instrument and preparation variability.
2. Fit concentration ladders within the measured range using validated scattering information.
3. Retain all correction rounds locally. Use only authorized, quality-reviewed records for training.
4. Compare the physical baseline and residual model on held-out jobs before enabling corrections.

See [`docs/system-improvement-roadmap.md`](docs/system-improvement-roadmap.md) for the detailed technical review, prioritized engineering refinements, calibration plan, and machine-learning strategy.
The executable measurement contract is in [`docs/physical-calibration-protocol.md`](docs/physical-calibration-protocol.md), with evaluation guidance in [`docs/evaluation-protocol.md`](docs/evaluation-protocol.md).

## Test

```bash
uv run pytest -q
```
