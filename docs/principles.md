# Product principles

Chromix is for people who know resins, machines and customers, but were never trained in
color. It does the color work and guides them, the way a good colorist would.

When a feature, a screen or an answer is in doubt, decide with these. Earlier ones win.

1. **The plaque decides, then the colorist.** A calculation suggests a trial. Only a molded,
   measured sample shows whether it worked, and only a person accepts it.
2. **Every number has a source.** A color, dose or setting comes from the operator, the
   shop's data or a calculation. If there is no source, say what to measure.
3. **Factory data stays in the factory.** Work locally by default. Say plainly what leaves
   the computer, and only send it when the operator chose that.
4. **Guide, do not wait.** Say what the result means and the one thing to do next.
5. **Ask for one thing at a time.** Say how to get it. Never ask for what is already known,
   and never ask again after a skip.
6. **Change one thing at a time.** One factor per trial, so its result teaches something.
7. **Speak plainly.** "A little too dark", not "ΔL* is negative". Show the number beside the
   words, and explain a term the first time.
8. **Never lose work.** Save as it goes, keep going offline, and say so when something fails.

## How the assistant follows them

| Principle | Where it lives |
|---|---|
| Doses need a source | `app/agent/grounding.py` checks each input and each sentence, whatever the model says |
| Expert advice is fixed, not improvised | `app/color/guidance.py` holds the trial steps and first corrections |
| Tone and working order | `app/agent/prompt.py` |
| What the shop usually works with | The shop setup, kept in the browser |
| Proof that a change helps | `evals/`, scored before a prompt, tool or model changes |

## Writing the prompt

- Put a rule in code when code can check it. The prompt is for judgment.
- Say what to do and when. Add a reason only when the rule looks odd without it.
- Keep it short. A small local model reads all of it on every turn.
- Put tools before tone. When the prompt opened with style rules, the default model
  answered instead of calculating.
- Add a scored case for every mistake you fix.
