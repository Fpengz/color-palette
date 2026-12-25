# Color assistant

The assistant at `/` works with photos, Lab readings, emission spectra and digital
recipe estimates. It does not read or change the shade records described in the
[records guide](records-guide.md).

Ask in chat, or drop a photo or spectrum CSV onto the message box. Chromix runs
the matching tool inline and asks for missing inputs in the conversation. Try
“Compare #D8503F and #D0362B”, “Mix 5 kg of #D8503F”, or “Compare Lab 60, 0, 2 vs
57.2, 0.8, 4.1” followed by “Plan a trial”.

Press **⌘ K** on Mac or **Ctrl K** elsewhere to search skills. Use the arrow
keys and Enter to open a tool. In chat, Shift+Enter adds a line. You can
also paste a photo directly.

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

## Multi-step requests

Try “Extract a palette from this image, mix 5 kg of the second color and
compare the predicted color with the target.” Attach the image now or when
Chromix asks for it. Each step displays its status and results. Missing inputs
pause the sequence. Failure and cancellation stop subsequent steps.

Chromix answers a request by itself, instantly and offline, only when it understands
every word, such as “Mix 5 kg of #D8503F”. Anything else goes to the selected model.
The model calls one tool, reads the result, then calls another or answers. It can ask
you for a missing photo, color, reading or amount, and continues once you reply.

Text and results appear as they arrive. You can keep typing while Chromix works:

- A message sent while the model is working joins the same run.
- A message sent during an instant request waits for it to finish.
- **Stop waiting** ends the run and puts your text back in the message box.

Answers can use bold text, lists, tables and code. Links appear as plain addresses and
images are never loaded. Your own messages appear exactly as you typed them.

Dropped connections, rate limits and server errors are retried twice. If the
connection is lost halfway through an answer, the text so far stays on screen.

A long chat is shortened to fit the model. The oldest turns are left out first, then
excerpts from other chats, then earlier tool results. The rules and your message always
stay. See the [operations guide](operations.md) for time limits and error messages.

### Where the numbers come from

The model chooses tools and inputs, but Chromix checks each input before a tool runs.
A color, batch size or Lab reading must come from your messages, the open workspace or
an earlier tool result. If it does not, the call is refused and the model has to
correct it or ask you.

Answers are checked too. A number about a material or a machine setting is shown only
if it came from you or from a recipe. That covers masses, percentages, parts, ratios,
temperatures, speeds, pressures and times, in digits or in words. Your notes and
confirmed trials count as yours, but earlier assistant replies do not. A measured color
difference is not a dose. Both "reduce carbon black by 1.2" and "reduce it by the L*
difference" are left out, even when the sample is 1.2 too dark. A note says when
something was left out.

The check reads English and Chinese wording, so it can miss an unusual phrase or leave
out a correct sentence. It does not judge advice in words. Treat every suggestion as a
hypothesis for a controlled trial.

Mixes use the current inventory, and its batch size unless you give one. After
uploading a photo, name a swatch by number, select it, or describe it.

The model receives palette values, the peak of a spectrum, and recipe estimates
including ingredient names and masses. It sees how many materials are in the inventory
but not their names, stock or prices until a recipe uses them. Images go to FastAPI
for extraction, so the model does not receive pixels. The comparison uses unrounded
Lab values from the solver. Swatch hex codes are rounded for display.

### Score a model

`evals/cases.json` holds 66 realistic requests, half of them in Chinese. Each is
scored on the tools used, their inputs and the answer:

```bash
uv run python -m evals.agent --model qwen3:8b
```

Add `--only swatch` for part of the set, `--show` for every call and `--save results.json`
to keep the events. To score a cloud model, pass `--provider` and set `CHROMIX_EVAL_KEY`.
That sends the test requests to the provider and may be billed. Run the set before
changing the prompt, a tool or the default model.

## Models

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

If chat is unavailable, the numerical reports still work.

### Default local setup

Run Ollama on the same computer as FastAPI. Start it with
`OLLAMA_NO_CLOUD=1 ollama serve` if it is not running. Run `uv run chromix --check`
to see whether the model is missing, then `ollama pull qwen3:8b` once if it is.
Chromix keeps the model in memory for 30 minutes after each answer.

### Prompt, saved notes and earlier turns

The system prompt in **Settings** customizes role and response style within fixed
measurement rules. The background in **Memory** provides unverified context, not
evidence about a particular batch. Each holds up to 800 characters, persists in
browser local storage for this origin and is sent with each question.

The browser sends up to three earlier turns; choose 0–3 in **Settings**. Zero
excludes earlier turns but still includes the saved background.

Deleting a chat leaves saved notes and confirmed trials intact. **Clear notes and
all trial memories** removes those shared records. Delete individual chats to remove
any copies shown in their transcripts. Keep the app bound to localhost and avoid
identifying customer data.

## Light emission

**Light emission** accepts a two-column CSV with increasing wavelengths in nm
(380–780) and nonnegative relative intensities. The example is synthetic.
The peak is the strongest sampled point. It is independent of the image palette.

## Lab comparison

Open **Lab comparison** and enter target and measured Lab values under identical
measurement conditions. Ask a question or select a prompt. FastAPI recomputes
CIEDE2000 and signed differences before calling the selected model. Changing the
readings resets the recent turns sent to the model.

To compare trials, pin the measured Lab, keep the same target and enter the
next measured Lab. Ask “Did the color improve? Plan the next trial.” The agent
can run both tools and show a comparison and a checkable trial plan. Editing the
target or loading an example removes the baseline. The checklist and pinned
baseline are saved with the conversation.

Treat model suggestions as hypotheses for controlled trials. No recipe is applied
automatically.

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
Matching records accompany local model questions.
Cloud models receive them only when recall sharing is enabled in **Settings**.
They do not change measurement math, trigger training or authorize dosing.

The [API examples](api.md#assistant-runs) show how to send these questions directly.
