# Chromix Physical Calibration Protocol

Protocol ID: `spectral-protocol-v1`
Status: ready for laboratory review
Scope: named resin, substrate, pigment/masterbatch system, process, and
surface finish only

This protocol is the entry gate for the calibrated spectral path. A completed
software test or a good RGB-model score cannot substitute for these records.

## Measurement contract

Every sample must record:

- material role, supplier/product identifier, lot, carrier/base resin, and
  exact concentration in declared units;
- substrate, sample-preparation method, process settings, conditioning state,
  thickness, opacity, gloss, and surface texture;
- instrument identifier and calibration-standard check;
- reflectance from 400–700 nm at 10 nm intervals, or a documented resampling
  plan for the instrument's native interval;
- illuminant, observer, geometry, and SCI/SCE mode for every derived Lab value;
- operator, timestamp, environment, replicate number, raw-file URI, and
  immutable sample/batch/recipe identifiers; and
- prediction, model/calibration versions, correction rounds, and acceptance
  decision.

The machine-readable record is defined by
[`app/calibration/contracts.py`](../app/calibration/contracts.py), with the external-storage
schema version `spectral-sample-v1`.

The repository validates this contract and provides spectral K/S, metamerism,
residual, uncertainty, and fallback-serving primitives. Those primitives are
not a calibration artifact: they remain outside the production claim until
the records and validation evidence below exist.

Shade records in the app collect the pilot's materials, lots, process settings and
readings. They accept partial entries and do not replace this contract. Fields such
as the instrument standard check, conditioning and raw file location still need to be
kept with the factory's files.

## Procedure

1. Calibrate the instrument according to the instrument manufacturer's
   procedure and record the standard check before the sample run.
2. Prepare the base and pigment/masterbatch using the named process. Record
   actual weighed quantities, not only nominal settings.
3. Produce and condition the sample at the declared thickness and surface
   finish. Reject samples with visible defects and record the rejection.
4. Measure at least three replicates at the declared geometry and SCI/SCE mode.
   Preserve the raw spectra and calculate the replicate mean and spread.
5. Repeat the ladder across the material lots and process conditions that the
   intended product scope must support.
6. Derive Lab values only with the declared illuminant and observer. Keep the
   full spectrum as the source measurement.
7. Link the sample to the prediction and correction history before deciding
   acceptance.

## Black and gray pilot

首轮建议安排 8–15 个探索样品。使用同批次的一种新树脂、一种钛白粉和一种炭黑，包含基材、白色参考和多个灰阶。师傅根据着色力及称量精度确定浓度，固定挤出、制板和测量条件。第一周确认方案，实际打样按产线排期执行。

| 检查 | 操作 | 记录 |
|---|---|---|
| 仪器重复性 | 同一块色板在相同设置下至少测量三次 | 每次读数、均值和离散程度 |
| 生产重复性 | 选一组灰色配方，独立重新称量、混料、挤出和制板 | 各批次的色板均值及批间差异 |

每个客户目标对应一个任务编号，每轮打样另设样品编号，同板复测用读数序号区分。在[打样记录](records-guide.md)中录入，用样品编号关联以下厂内记录，并按上方测量规范补齐字段。

- 原料牌号、批次、实际称量值及单位。
- 机台、各区温度、螺杆转速、样板厚度和冷却条件。
- 目标及样品光谱、测量设置、色差公式、客户容差和实测结果。保留未合格轮次，注明下一轮调整及原因。

单批探索数据只能检验采集流程和重复性，不能替代下方的跨批次验证。

## Concentration ladders

Each supported material system needs at least three distinct concentrations,
including base/pure states where physically meaningful and multiple intermediate
concentrations. The ladder must expose the bounded range used by the optimizer;
extrapolation outside that range is rejected. A single endpoint or a two-point
line is not a tint-strength calibration.

For translucent samples, fit and serve a finite-layer model with the measured
sample thickness and substrate/backing reflectance. The calibrated formulation
entry point rejects an omitted optical context; the opaque K/S inverse remains
available only as a low-level analysis helper.

`app.calibration.fitting.fit_ks_ladder` fits wavelength-dependent K and S trends only
when scattering is measured or supplied by a validated model. It must not be
fed a display RGB value as a substitute for either coefficient.

## Validation gate

Before a calibration version can be used outside shadow mode, the owner must
attach:

- a repeatability report for instrument and sample preparation;
- a held-out split by time, material lot, and recipe family;
- product-specific Delta E00 tolerances and first-shot/tail-error limits;
- multiple-illuminant metamerism results where relevant;
- an uncertainty calibration report and out-of-domain test set; and
- sign-off identifying the supported material/process scope.

Until all artifacts exist, API responses must remain `uncalibrated` or
`pending`, and the fallback physical baseline must remain available.
