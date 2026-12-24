# Chromix Evaluation Protocol

Protocol ID: `evaluation-protocol-v1`

Use `app.calibration.evaluation.split_by_time_lot_family` to construct leakage-resistant
train/validation/test partitions and `evaluate_observations` to calculate the
release metrics. Timestamps are parsed as timezone-aware UTC instants, and all
observations from a material lot remain in one partition even when that lot is
used by multiple recipe families. A report is valid only when its sample counts
and group keys are retained with the artifact.

## Required metrics

- median, 90th-percentile, and worst-case CIEDE2000;
- first-shot pass rate at each product-specific tolerance, using only samples
  marked first-shot (later correction shots are not denominator failures);
- correction rounds and time to an accepted sample;
- recipe cost, ingredient count, and availability;
- pre- and post-dispensing constraint violations;
- performance by color region, resin, substrate, lot, machine, and finish;
- uncertainty coverage and interval sharpness; and
- OOD detection recall on deliberately unfamiliar material/process inputs.

## Factory trial

The goal is fewer physical trials per black/gray job than with the factory's usual
process. Establish current trial counts, elapsed time and material cost first.

- On matched held-out targets, compare the operator's usual workflow, calibrated
  K-M alone and K-M with residual correction. Use the same material constraints,
  preparation and customer acceptance criteria. Blind the assessor to the method.
- Count the initial batch and each independently prepared correction until
  acceptance. Repeat readings on one plaque count as no additional trials.
  Agree a stopping limit before testing. Report unfinished jobs and their
  consumed trials separately alongside completion rates.
- Report paired trial savings for targets completed by both methods, sample
  counts, uncertainty, cost, time and operator adoption. Do not infer savings
  from simulated spectra or shadow predictions. A lower completion rate or
  worse quality requires review even if completed jobs take fewer trials.

## Release rules

Compare every residual model with the spectral physical baseline on the same
untouched test set. Report sample counts and bootstrap confidence intervals.
Do not promote a model because its mean error improves if its tail error,
constraint violations, or OOD behavior regresses.

Residual corrections are enabled in `shadow` mode first. The serving policy in
`app/calibration/serving.py` returns the baseline in shadow mode and falls back to the
baseline for an out-of-domain residual in active mode.

The current repository contains deterministic software fixtures for these
metrics and policies, but no production measurement dataset. Evaluation
reports must therefore be generated from externally stored, versioned samples
before any calibration or manufacturing claim is made.
