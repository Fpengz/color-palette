# Formulation engine

How the digital recipe estimate works, and why it is built this way. The model is
uncalibrated. See the [roadmap](system-improvement-roadmap.md) for what physical
prediction requires.

## Color capture

`app/color/extraction.py` decodes PNG, JPEG and WebP by content, not by the declared
MIME type. Uploads are read in bounded chunks up to 12 MB. The code applies EXIF
orientation, converts embedded ICC profiles to sRGB, uses the first frame of an
animation and ignores nearly transparent pixels.

It clusters a downsized image with deterministic k-means. A caller can analyze the
full frame or a region. The largest cluster is often the background, so the interface
requires an explicit target.

## Digital model

`app/formulation/digital.py`:

1. treats three linear RGB channels as reflectance and derives K/S for each material;
2. scales K/S by the material's relative `strength`;
3. mixes K/S with an opaque Kubelka–Munk approximation;
4. searches with SLSQP on squared CIEDE2000, the formula that also ranks the recipes;
5. puts the doses on the dispensing scale, as described below; and
6. derives mass, share and cost from the rounded doses.

Reflectance is inverted as `1 / (1 + k + sqrt(k² + 2k))`. The textbook form loses
precision at the K/S of dark pigments.

`strength` is a model parameter, not a measured tint strength. Three display channels
cannot represent wavelength-dependent absorption and scattering.

Every recipe also keeps a minimum share of resin, described below. Recipes can respect
minimum doses, scale increments, locked or mutually exclusive materials, ingredient count,
correction doses and cost within a color tolerance.
Small sets of materials are searched exhaustively. Larger sets are screened first, by
color or, with a tolerance, by cost. The response reports how many combinations were
considered and refined.

`app/formulation/reachability.py` explains a miss by solving again with fewer
restrictions. It separates limits of the materials, resin share, stock, other constraints
and scale. The explanation describes the digital model only.

## Resin share

To the model, every material is a color with a strength. A white pigment then looks like a
better light base than the resin, and a deep pigment like a better dark one. Without a rule, 48 of
78 small recipes tested with a white pigment in stock contained no resin at all.

One material is therefore marked as the resin, and every recipe keeps a minimum share of it.
The API and the page use 90% unless it is changed. The search treats the resin as a required
material whose lowest dose is that share, rounded up to the scale. With a minimum above 0,
one material must be marked. The engine does not guess it from names or colors.

A share this high can put some targets out of reach, mostly deep, very saturated or very light
colors. The explanation then names the resin share and how much it costs. It counts the resin
share before the stock, so it suggests restocking only where that share leaves room for more.

Deep and saturated colors need stronger pigments. Light colors come out worse than in a real
mix: the model gives every material the same scattering, so a little white pigment barely
brightens the resin, while a real one covers strongly. Check light colors with a small trial.

## Rounding to the scale

One scale step of a strong pigment can change the color visibly. Rounding every dose at
once can therefore lose a match that the search has found. In one test it cost ΔE00 5.6.

`app/formulation/optimization/rounding.py` makes rounding part of the search. It holds
the most sensitive dose on the step below or above and solves the rest again, so the
other materials make up for it. It repeats this until rounding no longer matters. On a
coarse scale it tries many combinations, which can take about a second.

Nobody sees a difference of ΔE00 0.05, so among recipes that close to the best one, the
one with the fewest materials wins. Every further material has to make a visible
difference.

With a color tolerance, the engine returns the cheapest recipe inside it. That recipe
lies on the edge of the tolerance, where plain rounding can tip it over. Prices count
only relative to each other, so the recipe is the same in every currency.

## Serving

A solve holds Python's GIL for most of its run, so `app/formulation/runtime.py` uses
worker processes. It limits how many requests wait and returns `503` with
`Retry-After` beyond that. This protects one machine. It is not rate limiting for
untrusted callers.

## One search on every computer

Every computer runs the same SciPy search, so a recipe does not depend on how Chromix
was installed. SLSQP expects an objective near 1, so the squared color difference is
scaled down first. Unscaled, most solves stopped early.

It also needs shares that matter about equally. A strong pigment acts at a millionth of
the share a resin needs, so each share is counted in a unit that fits its material. In
plain shares, most solves stalled on colors that no mix can match.

An earlier Rust solver screened material sets faster. It was removed because its
first-order method could drop the best set. In one test the recipe then missed by
ΔE00 7.0, where the SciPy search matches the target. The price is speed: with twelve
materials and a minimum dose, a recipe takes a few seconds.

A GPU does not suit this workload. Each evaluation is tiny, and the steps within a
start depend on each other. Reconsider if the model moves to measured spectra across
many recipes at once.
