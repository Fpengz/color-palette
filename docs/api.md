# API guide

Interactive documentation for every endpoint is at <http://127.0.0.1:8000/docs>.

Requests that change or calculate something are refused with `403` when a browser sends
them from another website. Scripts that send no `Origin` header are not affected.

## Image and digital formulation

Analyze a complete image or an explicit pixel region. The API uses decoded
content rather than trusting the client MIME type.

```bash
curl -X POST http://127.0.0.1:8000/api/extract \
  -F "file=@example/coral-cup.png" \
  -F "colors=5" \
  -F "roi_x=120" -F "roi_y=80" -F "roi_width=640" -F "roi_height=640"
```

`capture_quality.warnings` lists reasons not to trust the photo: `clipped_pixels`,
`neutral_background_dominant` or `transparent_pixels`.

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
      {"name": "Resin", "color": "#EFE9DB", "available_kg": 10, "resin": true},
      {"name": "Red", "color": "#D92F26", "available_kg": 10, "strength": 10}
    ],
    "constraints": {
      "minimum_dose_kg": 0.001,
      "scale_increment_kg": 0.0001,
      "preferred_ingredient_count": 2,
      "minimum_resin_percent": 90
    }
  }'
```

Mark the plastic that carries the pigments with `"resin": true`. Every recipe keeps at least
`minimum_resin_percent` of it, rounded up to the scale. The default is 90. Without a marked
resin, a request is refused with the code `resin_not_marked`. Send `"minimum_resin_percent": 0`
to mix materials that contain no resin.

`alternatives` lists other recipes of similar quality when there are any. Every response also
carries a `target_reachability` block. When the target cannot be matched it names the causes, each as a stable `code` plus
`params` for localization and an English `message`:

```json
{
  "status": "unreachable",
  "summary": "This target is out of reach for the current inventory; the closest mix is 5.9 Delta E away.",
  "reasons": [
    {
      "code": "resin_share_limited",
      "message": "Keeping at least 90% resin leaves at most 10% for the other materials, which costs 3.6 Delta E.",
      "params": {"minimum_resin_percent": 90, "other_percent": 10.0, "penalty_delta_e": 3.58}
    },
    {
      "code": "inventory_limited",
      "message": "The closest recipe needs more material than is in stock; running out costs 1.9 Delta E. Fully consumed: Carbon black.",
      "params": {"penalty_delta_e": 1.94, "exhausted_materials": ["Carbon black"]}
    }
  ],
  "suggestions": [
    {
      "code": "use_stronger_pigments",
      "message": "Use stronger pigments. Lower the minimum resin share only if the product allows it.",
      "params": {}
    },
    {"code": "restock_materials", "message": "Restock Carbon black.", "params": {"materials": ["Carbon black"]}}
  ],
  "attribution": {
    "material_gamut_delta_e": 0.4,
    "resin_penalty_delta_e": 3.58,
    "inventory_penalty_delta_e": 1.94,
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

A busy or slow engine returns `503` with the code `formulation_busy` or
`formulation_timeout`. `GET /api/health` shows its queue under `formulation`.

`attribution` re-solves the same target under progressively fewer restrictions,
so it separates a color the materials simply cannot make from one blocked only
by the resin share, stock levels, other shop-floor constraints, or the dispensing
scale. The resin share counts before the stock, so a restocking suggestion always
fits that share. Constraint combinations that no recipe can satisfy are rejected
up front with the blocking rule named, rather than returning a bare search failure.

Use `POST /api/target/validate` for source-specific target metadata. It
accepts `spectrophotometer`, `lab`, `controlled_image`, and `hex` payloads and
returns `pending` calibration status until a validated material calibration is
configured.

```bash
curl -X POST http://127.0.0.1:8000/api/target/validate \
  -H 'Content-Type: application/json' \
  -d '{"source": "hex", "hex_color": "#EE4C3A"}'
```

## Assistant runs

`POST /api/agent/runs` answers one message. The model may call several tools first:

```json
{
  "run_id": "0f8fad5b-d9cb-469f-a165-70867728950e",
  "locale": "en",
  "question": "Mix 2 kg of the second color, then check it",
  "history": [],
  "workspace": {
    "palette": {"colors": [{"hex": "#ECE1D8", "share": 60}, {"hex": "#EE4C3A", "share": 25}]},
    "inventory": [
      {"name": "Resin", "color": "#EFE9DB", "available_kg": 230, "resin": true},
      {"name": "Red", "color": "#D92F26", "available_kg": 18, "strength": 10}
    ],
    "batch_kg": 5,
    "minimum_resin_percent": 90,
    "shop": {"resin": "PP", "tolerance": "ΔE00 1.0"}
  }
}
```

The response is a stream with one JSON event per line. Closing the connection stops the run.

| Event | Meaning |
|---|---|
| `start` | The run accepts further messages |
| `text` | The next piece of the answer |
| `tool_start`, `tool_done` | A tool with its `arguments`, then its result in `data` |
| `tool_error` | A refused or failed call. `invalid_call` means the model can correct it. |
| `received` | A message sent during the run was read |
| `retry` | A brief model failure. The run tries again after `seconds`. |
| `done` | The full `answer`. `waiting_for` names a missing input. `withheld` counts sentences left out because they gave an amount or machine setting that came from neither the operator nor a recipe. |
| `error` | The run failed. `code` is a `model_…` code, or `run_failed` for a fault in Chromix. |

Send another message to a running answer with
`POST /api/agent/runs/{run_id}/messages` and `{"text": "Use 3 kg instead"}`.
It returns `202`, or `409` if the run has ended. Runs are kept in memory by one
server process, so do not start several workers.

For a follow-up, send earlier turns in `history` with their `question`, `answer` and
the `facts` returned by `done`.

## Compare readings and plan a trial

These need no model. `POST /api/lab/compare` returns CIEDE2000, the signed differences and
how visible they are (`hidden`, `close`, `clear` or `different`):

```json
{"target": [60, 0, 2], "measured": [57.2, 0.8, 4.1]}
```

```json
{"delta_e_00": 3.306, "visibility": "clear", "delta_lab": [-2.8, 0.8, 2.1]}
```

`POST /api/lab/from-hex` takes a list of two hex colors and also returns their Lab values.

`POST /api/lab/trial` takes the same readings, plus an optional `previous` reading of the
last sample. Each step is a code that the interface translates:

```json
{
  "plan": {
    "steps": ["verify_conditions", "repeat_readings", "correct_darker", "vary_one_factor", "compare_again"],
    "directions": ["increase L*", "decrease a*", "decrease b*"]
  },
  "progress": {"before": 5.828, "after": 3.306, "reduction": 2.522}
}
```

`progress` is `null` without a previous reading. A positive `reduction` means the sample moved
closer. It does not mean the sample is acceptable.

## Shade records

Create a job with its target and measurement conditions. Every reading in the
job shares those conditions. The response includes the job `id`.

```bash
curl -X POST http://127.0.0.1:8000/api/records/jobs \
  -H 'Content-Type: application/json' \
  -d '{
    "code": "G-001", "customer_code": "C-07", "color_name": "Gray", "resin": "PP",
    "tolerance": 1.0, "formula": "de2000",
    "conditions": {"instrument": "Example meter", "illuminant": "D65", "observer": "10", "geometry": "d:8", "sci_sce": "SCI"},
    "target": {"lab": [52.0, -0.4, -1.2]}
  }'
```

| Request | Purpose |
|---|---|
| `GET /api/records/jobs` | List jobs with their latest result |
| `GET`, `PUT`, `DELETE /api/records/jobs/{id}` | Open, edit or delete a job. Finalizing a sample locks its job. Only jobs without samples can be deleted. |
| `POST /api/records/jobs/{id}/samples` | Add a draft sample round |
| `PUT /api/records/samples/{id}` | Replace a draft |
| `POST /api/records/samples/{id}/finalize` | Record the decision and lock the sample |
| `POST /api/records/spectra/parse` | Read reflectance text without saving it |
| `GET /api/records/jobs/{id}/export.csv` | Export one job for Excel |
| `GET /api/records/backup` | Download a copy of the database |
