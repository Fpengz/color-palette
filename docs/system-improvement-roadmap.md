# Chromix roadmap

Reviewed: 2026-12-25

Chromix is being built for plastics compounding, starting with black and gray shades
in one factory. The colorist makes every final recipe decision.

## Where things stand

| Area | State |
|---|---|
| Shade records | First release, described below |
| Color assistant and digital recipe estimates | Working, uncalibrated. Follows the [product principles](principles.md). See [formulation engine](formulation-engine.md). |
| Spectral K/S, residual correction, evaluation and fallback code | Written and tested with synthetic data only |
| Physical calibration | Not started. It needs factory measurements. |

## First release

The first release records shade jobs. It is useful before any model is accurate, and it
collects the evidence a model needs.

In scope:

1. a job with a coded customer, target, tolerance and fixed measurement conditions;
2. numbered sample rounds with materials, lots, weighed masses and process settings;
3. Lab entry and reflectance import, with every reading kept;
4. color difference, reading spread, illuminant A comparison and missing-field checks;
5. finalizing by a named colorist, which locks the round;
6. CSV export, database backup and a daily copy; and
7. Chinese and English interfaces that work offline.

Out of scope: recipe prediction, correction advice, accounts and permissions, instrument
drivers, sharing between computers and a Windows installer.

It is accepted when the factory records one real black or gray job, finds the recipe,
process and measurement from a sample number, and restores a backup. Until a real job is
recorded, only the software side is complete.

## Physical calibration

This phase needs factory or laboratory measurements. Software changes alone cannot
complete it. Follow the [calibration protocol](physical-calibration-protocol.md).

### Define the measurement contract

Before collecting training data, document and version:

- supported resin, substrate, pigment, and masterbatch roles;
- sample preparation, mixing, molding/printing, conditioning, and thickness;
- instrument make/model, calibration standards, wavelength range and interval;
- illuminant and observer used for derived Lab values;
- measurement geometry and SCI/SCE mode;
- gloss, texture, opacity, and surface-finish descriptors;
- repeat measurements, operator, date, environment, and acceptance tolerance;
  and
- the identifier and revision of the recipe, material lot, and process setup.

### Build concentration ladders

For each supported material system, measure concentration ladders with
replicates across relevant lots and process conditions. Record pure and base
states where physically meaningful. Do not infer tint strength from a display
swatch or from one end-point sample.

### Fit a spectral baseline

Store raw spectra and fit wavelength-dependent absorption/scattering behavior
for the actual material system. Validate the baseline on samples separated by
time, lot, and recipe family. Include mixtures that expose interactions,
opacity limits, and differences between expected and actual scattering.

### Validate the target path

Compare spectrophotometer targets, metadata-complete Lab targets, and controlled
camera targets. Measure matches under every illuminant relevant to the product
and flag metameric recipes rather than selecting only the best score under one
condition.

Gate: the physical baseline has a predeclared evaluation protocol,
held-out samples, product-specific tolerances, and traceable measurements. No
production claim should be made merely because the baseline fits its training
ladder.

## Learning from corrections

Start only when calibration has produced reliable measurements.

1. store predictions, physical outcomes, corrections, and acceptance decisions
   as versioned records outside this source repository;
2. train transparent residual baselines against the spectral physical model;
3. compare Gaussian-process, boosted-tree, and regularized spectral residual
   baselines as appropriate to dataset size and feature types;
4. calibrate uncertainty and detect out-of-domain materials, lots, colors, and
   process conditions;
5. use active learning to select laboratory samples that reduce uncertainty or
   cover weak regions of recipe space; and
6. consider deeper models only if simpler models and the physical baseline have
   been evaluated on the same held-out data and a measurable performance gain
   justifies the operational cost.

Roll out a learned correction in shadow mode first. A fallback to the physical
baseline must remain available, and a model cannot expand its supported domain
without new validation data.

## Target architecture

Use a hybrid physical-and-data forward model. Keep inverse recipe selection as
constrained optimization because many recipes can match one target and plant
constraints change independently of model training.

```text
recipe + material lot + process conditions
                    |
          spectral physical baseline
                    |
          baseline reflectance spectrum
                    |
       learned residual / error correction
                    |
       spectrum + calibrated uncertainty
                    |
       Lab under selected illuminants
                    |
        Delta E00 + metamerism checks
                    |
       constrained recipe optimization
```

Every prediction should carry the target provenance, material and lot
identifiers, process assumptions, physical-model version, residual-model
version, calibration dataset version, optimizer status, and uncertainty or
reason that uncertainty is unavailable.

## Release gates

| Release state | What can be claimed | Minimum evidence |
| --- | --- | --- |
| First release | Traceable shade records and color difference from entered measurements. Digital recipe estimates stay labeled uncalibrated. | Automated tests, a backup restored successfully, and one real job recorded and checked by the factory |
| Calibration pilot | Measured-sample workflow for named material systems under named conditions | Versioned measurement protocol, repeatability study, held-out physical samples, and human review of warnings/fallbacks |
| Production candidate | Validated prediction within declared product scope | Product-specific first-shot and tail-error limits, zero post-rounding constraint violations, calibrated uncertainty/OOD warnings, and end-to-end traceability |

Production readiness is a scoped claim. It must name the supported resin,
material lots or lot policy, process, surface, measurement condition, and
tolerance. Passing one product family does not certify another.

## Machine-learning policy

Machine learning is useful for residual correction, foreground segmentation,
and uncertainty estimation, but it should not be the first answer to missing
measurement data.

Start with models appropriate to the data volume and the required
interpretability:

- Gaussian processes when calibrated uncertainty matters and the dataset is
  small enough for their computational cost;
- gradient-boosted trees for heterogeneous lot and process features;
- a small multi-output model for smooth spectral residuals once sample volume
  justifies it; and
- regularized polynomial or spline residual models as transparent baselines.

Foreground or instance segmentation can be considered for uncontrolled
photographs, separately from spectral forward prediction. A direct
target-color-to-recipe network should not be the first production model: the
inverse is non-unique and the network would handle inventory, cost, dosing,
and safety constraints poorly.

## Risks and decisions to resolve

| Risk / open decision | Why it matters | Decision or mitigation |
| --- | --- | --- |
| Target capture is uncontrolled | Lighting and glare can dominate the target before formulation starts | Define the supported capture protocol and require ROI/card guidance when confidence is low |
| Material semantics are ambiguous | A color swatch plus scalar strength does not identify concentration or hiding power | Version a material-role schema and calibration per resin/process |
| Spectral data is sparse or correlated | A model can appear accurate while failing on new lots or recipe regions | Use lot/time/family splits, replicates, uncertainty, and active-learning selection |
| The inverse recipe is non-unique | Several formulations can have similar color but different cost, robustness, or manufacturability | Optimize with explicit operational constraints and treat cost as a secondary objective within a color tolerance |
| Dispensing resolution changes the recipe | A mathematically feasible continuous solution can be infeasible on the shop floor | Model minimum doses and scale increments before a production claim |
| Customer and production data leaks | Images and recipes may be proprietary | Keep sensitive records outside the repository and sanitize telemetry |
| One-illuminant matches are metameric | A match can fail under the customer's viewing condition | Evaluate multiple relevant illuminants and report metamerism |

Open product decisions are the supported material system, target
measurement source, instrument/protocol owner, required dispensing precision,
and product-specific acceptance tolerances. These decisions unblock calibration;
they should not be guessed by the software team.

## Success criteria

Chromix may be described as production-ready only within a declared scope and
only when held-out physical samples demonstrate:

- repeatable measurement and sample preparation;
- product-specific first-shot pass rates and tail-error limits;
- no recipe-constraint violations after dispensing-unit rounding;
- calibrated warnings for unfamiliar materials and process conditions;
- tested behavior under the illuminants relevant to the product; and
- traceability from every prediction to its model, calibration, material lot,
  recipe, process, and measurement versions.

Until those criteria are met, the correct product language is "estimated
digital match" or "prototype formulation proposal," not a guaranteed
manufacturing recipe.
