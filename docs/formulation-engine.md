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
4. searches with SLSQP on squared CIE76, which is smoother than CIEDE2000;
5. rounds each candidate to the dispensing scale, then ranks it by CIEDE2000; and
6. derives mass, share and cost from the rounded doses.

Reflectance is inverted as `1 / (1 + k + sqrt(k² + 2k))`. The textbook form loses
precision at the K/S of dark pigments.

`strength` is a model parameter, not a measured tint strength. Three display channels
cannot represent wavelength-dependent absorption and scattering.

Recipes can also respect minimum doses, scale increments, locked or mutually exclusive
materials, ingredient count, correction doses and cost within a color tolerance.
Small sets of materials are searched exhaustively. Larger sets are screened first, and
the response reports how many combinations were considered and refined.

`app/formulation/reachability.py` explains a miss by solving again with fewer
restrictions. It separates limits of the materials, stock, constraints and scale. The
explanation describes the digital model only.

## Serving

A solve holds Python's GIL for most of its run, so `app/formulation/runtime.py` uses
worker processes. It limits how many requests wait and returns `503` with
`Retry-After` beyond that. This protects one machine. It is not rate limiting for
untrusted callers.

## One search on every computer

Every computer runs the same SciPy search, so a recipe does not depend on how Chromix
was installed. SLSQP expects an objective near 1, so the squared color difference is
scaled down first. Unscaled, most solves stopped early.

Recipes no longer use the Rust crate in `app/native/`. It screened material sets with a
first-order method that could drop the best one. In one test the recipe then missed by
ΔE00 7.0, where the SciPy search matches the target. The price is speed: with twelve
materials and a minimum dose, a recipe takes a few seconds.

A GPU does not suit this workload. Each evaluation is tiny, and the steps within a
start depend on each other. Reconsider if the model moves to measured spectra across
many recipes at once.
