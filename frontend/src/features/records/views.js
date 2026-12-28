import { html, svg, nothing } from "lit-html";
import { live } from "lit-html/directives/live.js";
import { t, currentLocale, fillTemplate } from "../../i18n/index.js";
import {
  blankMaterial, blankReading, formatShare, labToHex, labTriple, recipeRows, shares, signed,
} from "./draft.mjs";

const say = (key, params) => fillTemplate(t(key), params);
const swatch = lab => html`<i class="swatch" style=${"background:" + labToHex(lab)} title=${t("recScreenColor")}></i>`;
const formulaName = formula => formula === "de76" ? "ΔE*ab" : "ΔE00";
const day = value => new Date(value).toLocaleDateString(currentLocale === "zh" ? "zh-CN" : "en-GB", { dateStyle: "medium" });
const status = decision => html`<span class="status" data-decision=${decision ?? "draft"}>${t("rec_" + (decision ?? "draft"))}</span>`;
const choice = (values, selected) => values.map(([value, label]) =>
  html`<option value=${value} ?selected=${value === selected}>${label}</option>`);

// Bind one input to a key of the form state.
function field(label, target, key, app, options = {}) {
  const { type = "text", required = false, max = 80, min, limit, placeholder = "", list, wide } = options;
  const numeric = type === "number";
  return html`<label class=${wide ? "wide" : ""}><span>${label}${required ? html`<em>${t("recRequired")}</em>` : nothing}</span>
    <input type=${type} .value=${live(String(target[key]))} ?required=${required} placeholder=${placeholder}
      step=${numeric ? "any" : nothing} min=${min ?? nothing} max=${limit ?? nothing}
      maxlength=${numeric ? nothing : max} list=${list ?? nothing} autocomplete="off"
      @input=${event => { target[key] = event.target.value; app.edited(); }}></label>`;
}

function select(label, target, key, values, app) {
  return html`<label><span>${label}</span>
    <select @change=${event => { target[key] = event.target.value; app.edited(); }}>${choice(values, target[key])}</select></label>`;
}

function area(label, target, key, app, placeholder = "") {
  return html`<label class="wide"><span>${label}</span>
    <textarea rows="2" maxlength="1000" placeholder=${placeholder} .value=${live(target[key])}
      @input=${event => { target[key] = event.target.value; app.edited(); }}></textarea></label>`;
}

function curve({ wavelengths_nm: nm, reflectance }) {
  const top = Math.max(...reflectance, 1e-6);
  const points = nm.map((x, index) => [x, reflectance[index]]).filter(([x]) => x >= 400 && x <= 700)
    .map(([x, y]) => `${((x - 400) / 3).toFixed(1)},${(29 - y / top * 26).toFixed(1)}`).join(" ");
  return html`<svg class="curve" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true">
    ${svg`<polyline points=${points}></polyline>`}</svg>`;
}

function readingRow(reading, app, { required = false, name, lab, remove }) {
  const paste = event => {
    const values = labTriple(event.clipboardData.getData("text"));
    if (!values) return;
    event.preventDefault();
    reading.lab = values;
    app.edited();
  };
  return html`<div class="reading" role="group" aria-label=${name}>
    <b>${name}</b>
    ${reading.spectrum
      ? html`<div class="spectrum">${curve(reading.spectrum)}<span>${reading.label || t("recSpectrum")}
          <small>${say("recSpectrumRange", { start: reading.spectrum.wavelengths_nm[0], end: reading.spectrum.wavelengths_nm.at(-1) })}</small></span>
          ${lab ? html`<output>${lab.map(value => value.toFixed(2)).join(", ")}</output>` : nothing}</div>`
      : html`<div class="lab">${["L*", "a*", "b*"].map((axis, index) => html`<label><span>${axis}</span>
          <input type="number" step="any" min=${index ? -200 : 0} max=${index ? 200 : 100} .value=${live(reading.lab[index])}
            ?required=${required || reading.lab.some(value => String(value).trim())} @paste=${paste}
            @input=${event => { reading.lab[index] = event.target.value; app.edited(); }}></label>`)}</div>`}
    ${remove ? html`<button type="button" class="quiet" @click=${remove}>${t("recRemove")}</button>` : nothing}
  </div>`;
}

const page = (title, back, content, actions = nothing) => html`
  ${back ? html`<a class="back" href=${back.href}>← ${back.label}</a>` : nothing}
  <div class="heading"><h1 tabindex="-1">${title}</h1><div class="actions">${actions}</div></div>${content}`;

export function jobsView(state, app) {
  const query = state.query.trim().toLowerCase();
  const jobs = state.jobs.filter(job =>
    [job.code, job.customer_code, job.color_name, job.resin].join(" ").toLowerCase().includes(query));
  const backup = html`<a class="button" href="/api/records/backup" download>${t("recBackup")}</a>`;
  if (!state.jobs.length) {
    return page(t("recTitle"), null, html`<section class="empty">
      <h2>${t("recEmptyTitle")}</h2><p>${t("recEmptyText")}</p>
      <a class="button primary" href="#/new">${t("recNewJob")}</a></section>`);
  }
  return page(t("recTitle"), null, html`
    <input class="search" type="search" .value=${live(state.query)} aria-label=${t("recSearch")} placeholder=${t("recSearch")}
      @input=${event => { state.query = event.target.value; app.draw(); }}>
    ${jobs.length ? html`<div class="scroll"><table class="jobs">
      <thead><tr><th>${t("recCode")}</th><th>${t("recCustomer")}</th><th>${t("recColor")}</th><th>${t("recResin")}</th>
        <th class="n">${t("recRounds")}</th><th class="n">${t("recLatest")}</th><th>${t("recStatus")}</th><th>${t("recCreated")}</th></tr></thead>
      <tbody>${jobs.map(job => html`<tr>
        <th scope="row"><a href=${"#/job/" + job.id}>${job.code}</a></th><td data-label=${t("recCustomer")}>${job.customer_code || "—"}</td>
        <td data-label=${t("recColor")}>${job.color_name || "—"}</td><td data-label=${t("recResin")}>${job.resin || "—"}</td>
        <td class="n" data-label=${t("recRounds")}>${job.sample_count}</td>
        <td class="n" data-label=${t("recLatest")}>${job.latest_delta_e === null ? "—" : html`${job.latest_delta_e.toFixed(2)} <small>/ ${job.tolerance}</small>`}</td>
        <td class="job-status"><span class="status" data-decision=${job.accepted ? "accepted" : "draft"}>${t(job.accepted ? "rec_accepted" : "recOpen")}</span></td>
        <td data-label=${t("recCreated")}>${day(job.created_at)}</td></tr>`)}</tbody></table></div>`
      : html`<p class="note">${t("recNoMatch")}</p>`}`,
  html`${backup}<a class="button primary" href="#/new">${t("recNewJob")}</a>`);
}

const GEOMETRIES = [["d:8", "d/8°"], ["45:0", "45°/0°"]];
const conditionText = ({ conditions: c }) => [c.instrument, c.illuminant + " / " + c.observer + "°", Object.fromEntries(GEOMETRIES)[c.geometry],
  c.sci_sce === "unspecified" ? t("recUnspecified") : c.sci_sce].filter(Boolean).join(" · ");

function comparison(job) {
  const link = sample => `#/job/${job.id}/sample/${sample.id}`;
  const row = (label, cell, name = "") => html`<tr class=${name}><th scope="row">${label}</th>${job.samples.map((sample, index) =>
    html`<td>${cell(sample, index) ?? "—"}</td>`)}</tr>`;
  const result = pick => sample => sample.result ? pick(sample.result) : null;
  return html`<div class="scroll"><table class="rounds">
    <thead><tr><th>${t("recRound")}</th>${job.samples.map(sample => html`<th scope="col">
      <a href=${link(sample)}>${sample.code}</a>${status(sample.decision)}</th>`)}</tr></thead>
    <tbody>
      ${row(formulaName(job.formula), result(r => html`<strong data-within=${r.within_tolerance}>${swatch(r.mean_lab)}${r.delta_e.toFixed(2)}</strong>
        <small>${t(r.within_tolerance ? "recWithin" : "recOutside")}</small>`), "score")}
      ${["ΔL*", "Δa*", "Δb*"].map((axis, index) => row(axis, result(r => signed(r.delta_lab[index]))))}
      ${row(t("recSpread"), result(r => r.spread === null ? "—" : r.spread.toFixed(2)))}
      ${job.samples.some(sample => sample.result?.other_illuminant)
        ? row(say("recUnder", { name: job.conditions.illuminant === "D65" ? "A" : "D65" }), result(r => r.other_illuminant?.delta_e.toFixed(2))) : nothing}
      <tr class="group"><th colspan=${job.samples.length + 1} scope="rowgroup">${t("recRecipeShare")}</th></tr>
      ${recipeRows(job.samples).map(material => row(material.name, (_, index) => {
        const { share, change } = material.cells[index];
        return html`<span class=${change ? "changed" : ""}>${formatShare(share)}${change
          ? html`<small>${signed(change, Math.abs(change) < 1 ? 4 : 2)}</small>` : nothing}</span>`;
      }))}
      <tr class="group"><th colspan=${job.samples.length + 1} scope="rowgroup">${t("recNotesGroup")}</th></tr>
      ${row(t("recAdjustment"), sample => sample.adjustment || null, "words")}
      ${row(t("recMissing"), sample => sample.missing.length || t("recComplete"))}
    </tbody></table></div>`;
}

export function jobView(job, app) {
  return page(job.code, { href: "#/", label: t("recTitle") }, html`
    <dl class="facts">
      <div>${swatch(job.target_lab)}<dt>${t("recTarget")} L*, a*, b*</dt><dd>${job.target_lab.map(value => value.toFixed(2)).join(", ")}</dd></div>
      <div><dt>${t("recTolerance")}</dt><dd>${formulaName(job.formula)} ≤ ${job.tolerance}</dd></div>
      <div><dt>${t("recCustomer")}</dt><dd>${job.customer_code || "—"}</dd></div>
      <div><dt>${t("recColor")}</dt><dd>${job.color_name || "—"}</dd></div>
      <div><dt>${t("recResin")}</dt><dd>${job.resin || "—"}</dd></div>
      <div><dt>${t("recConditions")}</dt><dd>${conditionText(job)}</dd></div>
    </dl>
    ${job.notes ? html`<p class="note">${job.notes}</p>` : nothing}
    ${job.samples.length ? comparison(job) : html`<section class="empty"><h2>${t("recNoRounds")}</h2><p>${t("recNoRoundsText")}</p></section>`}
    <p class="note">${t(job.locked ? "recLockedJob" : "recToleranceNote")}</p>`,
  html`${job.samples.length ? html`<a class="button" href=${`/api/records/jobs/${job.id}/export.csv?lang=${currentLocale}`} download>${t("recExport")}</a>`
      : html`<button class="danger" @click=${app.askDelete}>${t("recDelete")}</button>`}
    ${job.locked ? nothing : html`<a class="button" href=${`#/job/${job.id}/edit`}>${t("recEdit")}</a>`}
    <a class="button primary" href=${`#/job/${job.id}/sample/new`}>${t("recNewRound")}</a>`);
}

export function jobForm(state, app) {
  const { draft, job } = state;
  const conditions = draft.conditions;
  return page(t(job ? "recEditJob" : "recNewJob"), job ? { href: "#/job/" + job.id, label: job.code } : { href: "#/", label: t("recTitle") }, html`
    <form @submit=${app.saveJob}>
      <section><h2>${t("recJob")}</h2><div class="fields">
        ${field(t("recCode"), draft, "code", app, { required: true, max: 40, placeholder: "G-001" })}
        ${field(t("recCustomer"), draft, "customer_code", app, { placeholder: "C-07" })}
        ${field(t("recColor"), draft, "color_name", app)}
        ${field(t("recResin"), draft, "resin", app, { placeholder: "PP" })}
        ${select(t("recFormula"), draft, "formula", [["de2000", "ΔE00 (CIEDE2000)"], ["de76", "ΔE*ab (CIE76)"]], app)}
        ${field(t("recTolerance"), draft, "tolerance", app, { type: "number", required: true, min: 0.01, limit: 50 })}
      </div><p class="note">${t("recCodeHelp")}</p></section>
      <section><h2>${t("recConditions")}</h2><p class="note">${t("recConditionsHelp")}</p><div class="fields">
        ${field(t("recInstrument"), conditions, "instrument", app)}
        ${select(t("recIlluminant"), conditions, "illuminant", [["D65", "D65"], ["A", "A"]], app)}
        ${select(t("recObserver"), conditions, "observer", [["10", "10°"], ["2", "2°"]], app)}
        ${select(t("recGeometry"), conditions, "geometry", GEOMETRIES, app)}
        ${select("SCI / SCE", conditions, "sci_sce", [["SCI", "SCI"], ["SCE", "SCE"], ["unspecified", t("recUnspecified")]], app)}
      </div></section>
      <section><h2>${t("recTarget")}</h2>
        ${readingRow(draft.target, app, { required: true, name: t("recTarget"),
          remove: draft.target.spectrum ? () => { draft.target = blankReading(); app.edited(); } : null })}
        <button type="button" @click=${() => app.importSpectrum("target")}>${t("recImport")}</button></section>
      <section>${area(t("recNotes"), draft, "notes", app)}</section>
      <div class="save"><button class="primary" ?disabled=${state.busy}>${t("recSaveJob")}</button></div>
    </form>`);
}

function resultCard(sample, job) {
  const result = sample.result;
  if (!result) return nothing;
  return html`<section class="result">
    <div class="pair">${swatch(result.target_lab)}${swatch(result.mean_lab)}<small>${t("recTarget")} / ${t("recSampleColor")}</small></div>
    <div><span>${formulaName(result.formula)}</span><strong data-within=${result.within_tolerance}>${result.delta_e.toFixed(2)}</strong>
      <small>${say(result.within_tolerance ? "recWithinLimit" : "recOutsideLimit", { tolerance: result.tolerance })}</small></div>
    ${["ΔL*", "Δa*", "Δb*"].map((axis, index) => {
      const value = result.delta_lab[index];
      const words = [["recDarker", "recLighter"], ["recGreener", "recRedder"], ["recBluer", "recYellower"]][index];
      return html`<div><span>${axis}</span><b>${signed(value)}</b><small>${Math.abs(value) < 0.005 ? t("labEven") : t(words[value > 0 ? 1 : 0])}</small></div>`;
    })}
    <div><span>${t("recSpread")}</span><b>${result.spread === null ? "—" : result.spread.toFixed(2)}</b><small>${say("recReadingCount", { count: sample.readings.length })}</small></div>
    ${result.other_illuminant ? html`<div><span>${say("recUnder", { name: result.other_illuminant.name })}</span><b>${result.other_illuminant.delta_e.toFixed(2)}</b><small>${t("recMetamerism")}</small></div>` : nothing}
  </section>
  <p class="note">${say("recSavedResult", { conditions: conditionText(job) })}</p>`;
}

export function sampleView(state, app) {
  const { draft, job, sample } = state;
  const locked = Boolean(sample?.decision);
  const total = [...shares(draft.materials).values()].reduce((sum, item) => sum + item.mass, 0);
  return page(sample?.code ?? t("recNewRound"), { href: "#/job/" + job.id, label: job.code }, html`
    ${sample ? html`<p class="state">${status(sample.decision)}${locked
      ? say("recDecided", { name: sample.decided_by, date: day(sample.decided_at) }) : nothing}</p>` : nothing}
    ${sample && !state.dirty ? resultCard(sample, job) : nothing}
    ${sample && !state.dirty && sample.missing.length ? html`<section class="missing"><h2>${t("recMissing")}</h2>
      <ul>${sample.missing.map(code => html`<li>${t("missing_" + code)}</li>`)}</ul></section>` : nothing}
    <form @submit=${app.saveSample}><fieldset ?disabled=${locked}>
      <section><h2>${t("recRecipe")}</h2>
        ${job.samples.length && !sample ? html`<p class="note">${t("recCopied")}</p>` : nothing}
        ${area(t("recAdjustment"), draft, "adjustment", app, t("recAdjustmentHint"))}
        <div class="materials"><div class="material-head" aria-hidden="true"><span>${t("recMaterial")}</span><span>${t("recLot")}</span><span>${t("recMass")}</span><span>${t("share")}</span><span></span></div>
        ${draft.materials.map((item, index) => {
          const filled = item.material.trim() || item.lot.trim() || String(item.mass_g).trim();
          const bind = key => event => { item[key] = event.target.value; app.edited(); };
          const mass = Number(item.mass_g);
          return html`<div class="material" role="group" aria-label=${t("recMaterial") + " " + (index + 1)}>
            <label><span>${t("recMaterial")}</span><input maxlength="80" ?required=${Boolean(filled)} .value=${live(item.material)} @input=${bind("material")} autocomplete="off" aria-label=${t("recMaterial")}></label>
            <label><span>${t("recLot")}</span><input maxlength="80" .value=${live(item.lot)} @input=${bind("lot")} autocomplete="off" aria-label=${t("recLot")}></label>
            <label><span>${t("recMass")}</span><input type="number" step="any" min="0.000001" ?required=${Boolean(filled)} .value=${live(item.mass_g)} @input=${bind("mass_g")} aria-label=${t("recMass")}></label>
            <output data-label=${t("share")}>${mass > 0 && total ? formatShare(mass / total * 100) : "—"}</output>
            ${locked ? nothing : html`<button type="button" class="quiet" aria-label=${t("recRemove") + " " + (item.material || index + 1)}
              @click=${() => { draft.materials.splice(index, 1); if (!draft.materials.length) draft.materials.push(blankMaterial()); app.edited(); }}>×</button>`}</div>`;
        })}
        <div class="total"><span>${t("recTotal")}</span><b>${total ? Number(total.toFixed(4)) + " g" : "—"}</b></div></div>
        ${locked ? nothing : html`<button type="button" @click=${() => { draft.materials.push(blankMaterial()); app.edited(); }}>${t("addMaterial")}</button>`}
      </section>
      <section><h2>${t("recProcess")}</h2><div class="fields">
        ${field(t("recMachine"), draft.process, "machine", app)}
        ${field(t("recTemperatures"), draft.process, "zone_temperatures", app, { placeholder: "180 / 190 / 200 / 205" })}
        ${field(t("recScrew"), draft.process, "screw_rpm", app, { type: "number", min: 0.01, limit: 10000 })}
        ${field(t("recThickness"), draft.process, "thickness_mm", app, { type: "number", min: 0.001, limit: 1000 })}
        ${field(t("recCooling"), draft.process, "cooling", app)}
        ${field(t("recOperator"), draft, "operator", app)}
      </div></section>
      <section><h2>${t("recReadings")}</h2>${locked ? nothing : html`<p class="note">${t("recReadingsHelp")}</p>`}
        ${draft.readings.map((reading, index) => readingRow(reading, app, {
          name: say("recReadingNumber", { number: index + 1 }),
          lab: state.dirty ? null : sample?.result?.reading_labs[index],
          remove: locked ? null : () => { draft.readings.splice(index, 1); if (!draft.readings.length) draft.readings.push(blankReading()); app.edited(); },
        }))}
        ${locked ? nothing : html`<div class="actions">
          <button type="button" ?disabled=${draft.readings.length >= 20} @click=${() => { draft.readings.push(blankReading()); app.edited(); }}>${t("recAddReading")}</button>
          <button type="button" @click=${() => app.importSpectrum("sample")}>${t("recImport")}</button></div>`}
      </section></fieldset>
      ${locked ? nothing : html`<div class="save"><button class="primary" ?disabled=${state.busy}>${t("recSaveDraft")}</button>
        <span>${state.dirty ? t("settingsDirty") : ""}</span></div>`}
    </form>
    ${sample && !locked ? html`<section class="finalize"><h2>${t("recFinalize")}</h2><p class="note">${t("recFinalizeHelp")}</p>
      <form @submit=${app.askFinalize}><label><span>${t("recDecidedBy")}</span>
        <input required maxlength="80" pattern=".*\\S.*" .value=${live(state.decidedBy)} @input=${event => { state.decidedBy = event.target.value; }}></label>
        <button value="rejected" ?disabled=${state.dirty || state.busy}>${t("recReject")}</button>
        <button value="accepted" class="primary" ?disabled=${state.dirty || state.busy}>${t("recAccept")}</button></form>
      ${state.dirty ? html`<p class="note">${t("recSaveFirst")}</p>` : nothing}</section>` : nothing}`);
}

export function importView(state, app) {
  return html`<form method="dialog" @submit=${app.readSpectrum}>
    <h2>${t("recImport")}</h2><p class="note">${t("recImportHelp")}</p>
    <label><span>${t("recFile")}</span><input type="file" accept=".csv,.txt,.tsv" @change=${app.readFile}></label>
    <label><span>${t("recPaste")}</span><textarea rows="7" required maxlength="500000" spellcheck="false"
      placeholder=${"400, 4.12\n410, 4.18\n…"} .value=${live(state.importText)} @input=${event => { state.importText = event.target.value; }}></textarea></label>
    <label><span>${t("recUnit")}<em>${t("recRequired")}</em></span><select required .value=${live(state.importUnit)} @change=${event => { state.importUnit = event.target.value; }}>
      <option value="">${t("recChooseUnit")}</option><option value="percent">${t("recPercent")}</option><option value="fraction">${t("recFraction")}</option></select></label>
    <p class="note">${t("recUnitHelp")}</p><p class="error" role="alert">${state.importError}</p>
    <div class="actions"><button type="button" @click=${app.closeDialog}>${t("cancelDelete")}</button>
      <button class="primary" ?disabled=${state.busy}>${t("recAddSpectrum")}</button></div></form>`;
}

export function confirmView({ title, message, action, danger, run }, app) {
  return html`<form method="dialog"><h2>${title}</h2><p>${message}</p><div class="actions">
    <button type="button" autofocus @click=${app.closeDialog}>${t("cancelDelete")}</button>
    <button type="button" class=${danger ? "danger" : "primary"} @click=${run}>${action}</button></div></form>`;
}
