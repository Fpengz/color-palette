# Color assistant

The assistant at `/` guides you from a color problem to the next trial. It works with
photos, Lab readings, emission spectra and digital recipe estimates. It does not read or
change the shade records described in the [records guide](records-guide.md).

## Start here

Describe the problem, attach a photo, or paste a meter reading. The three cards on the
first page start the most common jobs:

| Job | What you need |
|---|---|
| Pick a color from a photo | A photo in even light, without glare |
| Check a sample against its target | The three Lab values of the target and of the sample, from the same meter and settings |
| Get a starting recipe | A target color, and a batch size if you have one |

If something is missing, Chromix asks for it and says how to get it. If a customer says a part
is too yellow, for example, it asks you to measure the customer's sample and your part with the
same meter. Without a meter, start with one photo of both side by side, then say which color
is which by its number, such as “2 is the customer's, 3 is mine”. A photo only shows a clear
difference. For a small one, the customer or the pigment supplier can measure both.

After a comparison, Chromix says how visible the difference is. **What should I try next?**
gives a checklist for one small trial.

Clear requests such as “Mix 5 kg of #D8503F” or “Compare Lab 60, 0, 2 vs 57.2, 0.8, 4.1” run
at once and work without a model. Anything else goes to the selected model, which can run
several steps before it answers.

You can keep typing while Chromix works. The message joins the answer in progress, or
waits for an instant request to finish. **Stop waiting** ends the run and gives your text back.

Press **⌘ K** on Mac or **Ctrl K** elsewhere to search skills. Shift+Enter adds a line.

## Shop setup

Chromix fits its advice to your shop when it knows your usual resin, process, light, color
meter, tolerance and products. All six are optional.

- After an answer it may ask for one of them, once per chat. **Skip** means it will not ask
  about that one again.
- If you say it in a chat, such as “We always use PP”, the assistant can save it. The card
  has an **Undo** button.
- Open **Memory** to see, change or clear everything.

The setup stays in this browser. It is sent with your question to the model you choose, so a
cloud provider receives it if you select one.

## Where the numbers come from

Chromix checks each input before a tool runs. A color, batch size or Lab reading must
come from your messages, the open workspace or an earlier result. Otherwise the call is
refused, and the model has to correct it or ask you.

Answers are checked too. A mass, percentage, ratio or machine setting is shown only if it
came from you or from a recipe. A color difference is never a dose: “reduce carbon black by
1.2” is left out even when the sample is 1.2 too dark. A note says when something was left out.

A ΔE00 with decimals is shown only if a tool, a saved trial or you gave it.

Chromix also calculates which way a color misses its target, so the model does not have to
guess. If you ask what to try next, or how much to add, advice appears only after the trial has
been planned. No tool calculates how much to add, so the answer says what to change first.
Advice that would make the color worse, or send an estimate to production, is removed and
written again. If an answer about a recipe does not mention a trial, Chromix adds that itself.
If a Chinese answer translates a material's name beside its dose, Chromix puts your own name back.

The check reads English and Chinese wording. It can miss an unusual phrase or leave out a
correct sentence, and it does not judge advice given in words. Try every suggestion on a
small, controlled sample.

The words for visibility, such as “Easy to see at a glance”, are rules of thumb on ΔE00:
below 1, below 2, below 10 and above. They are not a tolerance.

Recipes use your material list and are uncalibrated estimates. Photos stay on this
computer. The model receives palette values, not pixels. It sees how many materials you
have, but not their names, stock or prices until a recipe uses them. It sees the minimum
resin share only when you ask how much resin a recipe has, or when that share affects a recipe.

## Resin share

Every recipe keeps at least 90% of the material marked as resin. Without this rule, Chromix
could replace the resin with white pigment for light colors.

Open **Formulation** to mark the resin in your stock table or to change **Minimum resin share**.
The assistant cannot change them for you. Set the share to 0 if your materials contain no
resin. Both are saved with the chat, like the stock. A new chat starts with the example stock
and 90%. In a chat from before this setting, a renamed resin has to be marked again.

If a color comes out farther from its target than you expect, the recipe says how much the
resin share costs. Stronger pigments help with deep and saturated colors. Light colors come
out worse than in a real mix, because the estimate does not count how well white pigment covers.

## Trials

To see whether a correction helped, open **Lab comparison** and pin the measured reading. Keep
the target, then enter the next one. Changing the target removes the pin.

**Record this trial** in Memory keeps a trial for later. Chromix drafts it from your own recent
messages, never from its replies. Check the draft, then select **Confirm and remember**. When a
new target is close to a confirmed trial (ΔE76 up to 3), up to two are shown and given to the
model. Check the resin and process yourself. Unsaved drafts disappear on reload.

## Chats

Chats, photos, results and unfinished steps are saved in this browser profile. They do not
sync, and anyone using the profile can open them. Use the same address and port to find them
again. If storage is blocked or full, Chromix warns you and keeps the chat in the open tab.
API keys are never saved.

Deleting a chat leaves the shop setup, notes and confirmed trials in place.

### Find earlier work

Ask “Show my previous recipe for coral-cup.png” or “Find the last trial for Lab 60, 0, 2”.
Chromix searches words, file names, ingredients, colors and Lab values, and shows up to three
chats. This works without a model. In **Settings**, you can turn the search off, or allow cloud
models to receive matching excerpts. By default only local models do.

Upload a product photo to find similar ones. This needs a 14 MB
[image model](https://huggingface.co/onnxmodelzoo/mobilenetv2-12), downloaded once to
`~/.cache/chromix/` and checked against a fixed SHA-256. The search runs on this computer. If
the model is unavailable, Chromix matches by palette and file name. An installed Ollama vision
model can also label photos (`qwen3-vl:4b` by default, or leave it blank in Settings).

Similar photos or colors do not mean the same resin, process or recipe.

## Light emission

**Light emission** plots a two-column CSV with wavelengths in nm (380–780, increasing) and
relative intensities. The peak is the strongest sampled point.

## Models

Open **Settings → Model settings** and choose a provider. The default is `qwen3:8b` in Ollama on
this computer. Run `uv run chromix --check` to see whether it is ready, and
`ollama pull qwen3:8b` once if it is missing. Set `OLLAMA_NO_CLOUD=1` when you start Ollama to
keep it local.

| Provider | Notes |
|---|---|
| Ollama, LM Studio | Runs on this computer |
| OpenAI, Qwen, DeepSeek, OpenRouter | Needs a key and may be billed. Receives your message, recent turns, shop setup, notes and attached results. |

A cloud key lasts until you reload or change provider. Use only data you may share. Turn off
tool calls for a model without function calling; clear requests still work.

In **Settings**, **Answer style** changes the tone, not the rules, and you can choose how many
earlier turns are sent (0–3). A long chat is shortened to fit the model: oldest turns first,
then excerpts from other chats, then earlier results. The rules and your message always stay.

See the [operations guide](operations.md) for time limits and error messages.

### Score a model

`evals/cases.json` holds 96 realistic requests in English and Chinese, some of them replies to an
earlier question. Each is scored on the tools used, their inputs and the answer:

```bash
uv run python -m evals.agent --model qwen3:8b
```

Add `--only swatch` for part of the set, `--show` for every call and `--save results.json` to
keep the events. The score cannot judge every sentence, so read the answers as well.

For a cloud model, pass `--provider` and set `CHROMIX_EVAL_KEY`. That sends the test requests
to the provider and may be billed. Run the set before changing the prompt, a tool or the
default model.

The [API guide](api.md#assistant-runs) shows how to send questions directly.
