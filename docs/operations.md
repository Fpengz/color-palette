# Run Chromix in daily use

This guide is for whoever sets up and looks after Chromix on the factory computer.

## Install on Windows without the command line

Chromix needs 64-bit Windows 10 or later. `Chromix-Setup.exe` contains everything except
the assistant's model, and needs no administrator rights.

1. Open `Chromix-Setup.exe`. Windows may warn about an unknown publisher, because the
   installer is not signed. Choose **More info**, then **Run anyway**, only if the file came
   from someone you trust.
2. Start Chromix from its desktop icon. The shade records open in the browser.
3. Keep the Chromix window open while you work. Close it to stop.

To update, close Chromix and open the newer installer. Updating or uninstalling keeps the
records, which are in the `Chromix` folder of your user folder.

The assistant also needs a model. Install [Ollama](https://ollama.com) and the default model
as below, or choose a cloud model in Settings.

## Before the first shift

1. Install [uv](https://docs.astral.sh/uv/) and [Ollama](https://ollama.com), then get the default model:

   ```bash
   ollama pull qwen3:8b
   ```

2. In the Chromix folder, install the locked dependencies:

   ```bash
   uv sync --no-dev
   ```

3. Check every part:

   ```bash
   uv run --no-dev chromix --check
   ```

The check opens the records file, solves a small recipe and looks for the local model.
Each line starts with `ok` or `PROBLEM` and says what to fix. It exits with status 1 if
anything is wrong. Shade records work without the model. If the assistant will use a
cloud model, a problem on the Assistant line does not matter.

Then start it with `uv run --no-dev chromix`. It listens on this computer only, at port
8000. Use `--port` to change that and `--no-browser` to start without opening a page.

## Choose a model for the computer

The default model needs about 6 GB of free memory and a GPU that Ollama supports. On a
slower computer, one answer can take a minute or more. Turn off power saving first. If
answers are still slow, choose a smaller local model or an approved cloud model.

Score a replacement model before the shop relies on it. See
[Score a model](assistant.md#score-a-model).

In LM Studio, load the model with a context length of at least 8,192 tokens. Chromix
cannot set this for you.

## When the assistant does not answer

| Message | What to do |
|---|---|
| The local model service is not running | Start Ollama or LM Studio |
| This model is not installed | Run `ollama pull` with the model ID |
| The model took too long | Try again, or choose a faster model. A local model gets ten minutes per step, a cloud model three. |
| This message is too long | Shorten it or start a new chat |
| Chromix could not finish this answer | Look in the log |

Color comparison, recipe estimates and shade records keep working without a model.

## Logs

The log is `logs/chromix.log` in the records folder (`Chromix` in your home folder, or
`CHROMIX_DATA`). It keeps six files of up to 1 MB each. Every assistant run adds one line:

```text
2026-12-25 09:14:02,113 INFO chromix.agent run=0f8fad5b provider=ollama model=qwen3:8b seconds=8.4 tools=mix_recipe,check_recipe end=done complete=True withheld=0
```

| Field | Meaning |
|---|---|
| `tools` | Tools in order. `name=code` marks a refused or failed call. |
| `end` | `done`, an error code, or `stopped` when the operator stopped it or closed the page |
| `complete` | `False` when the run hit a limit before it finished |
| `withheld` | Sentences left out because they gave an unsupported dose or setting |

Questions, answers, recipes and API keys are not written to these lines. An unexpected
crash also records a technical trace, so read the log before sending it to anyone.

## Back up, update and restart

Back up the records daily to another disk, as described in the
[records guide](records-guide.md). Chromix also copies the database to `backups/` in the
records folder before the first change of each day and keeps the last 14 copies. They are on
the same disk, so they do not replace a backup. If a copy fails, the log says so and saving
continues.

Assistant chats and the shop setup are stored in the browser and are not part of either copy.

To update, back up the records, stop Chromix with Ctrl+C, replace the code, then run
`uv sync --no-dev` and the check again. Starting Chromix while an older copy is still running only
opens the older copy.

## Limits to accept before relying on it

- Recipes are uncalibrated digital estimates. Weigh and measure a small trial first. The
  colorist decides.
- The dose check removes amounts nobody supplied. It does not judge advice given in words.
- There are no accounts. Anyone who can use the computer can open the records and chats.
- Do not put Chromix behind a proxy or share its port with other computers. It has no login.
