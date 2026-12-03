const TOTAL_STEPS = 3;

const el = {
  inputDir: document.getElementById("inputDir"),
  outputDir: document.getElementById("outputDir"),
  modelSelect: document.getElementById("modelSelect"),
  modelNote: document.getElementById("modelNote"),
  statFound: document.getElementById("statFound"),
  statProcessed: document.getElementById("statProcessed"),
  statRemaining: document.getElementById("statRemaining"),
  rescanBtn: document.getElementById("rescanBtn"),
  startBtn: document.getElementById("startBtn"),
  cancelBtn: document.getElementById("cancelBtn"),
  browseInput: document.getElementById("browseInput"),
  browseOutput: document.getElementById("browseOutput"),
  addPapersBtn: document.getElementById("addPapersBtn"),
  paperLabel: document.getElementById("paperLabel"),
  paperCount: document.getElementById("paperCount"),
  etaLabel: document.getElementById("etaLabel"),
  stepLabel: document.getElementById("stepLabel"),
  console: document.getElementById("console"),
  statusPill: document.getElementById("statusPill"),
  statusText: document.getElementById("statusText"),
  progressTrack: document.querySelector(".progress-bar-track"),
  envelopeInput: document.getElementById("envelopeInput"),
  synthModelSelect: document.getElementById("synthModelSelect"),
  runSynthBtn: document.getElementById("runSynthBtn"),
  synthNote: document.getElementById("synthNote"),
  openBriefBtn: document.getElementById("openBriefBtn"),
  themeToggle: document.getElementById("themeToggle"),
  themeIcon: document.getElementById("themeIcon"),
  packSelect: document.getElementById("packSelect"),
  packApplicationNote: document.getElementById("packApplicationNote"),
  packIdInput: document.getElementById("packIdInput"),
  packNameInput: document.getElementById("packNameInput"),
  packApplicationInput: document.getElementById("packApplicationInput"),
  packMetricsInput: document.getElementById("packMetricsInput"),
  packRelevanceInput: document.getElementById("packRelevanceInput"),
  packComplianceModeSelect: document.getElementById("packComplianceModeSelect"),
  packComplianceTextInput: document.getElementById("packComplianceTextInput"),
  packEnvelopeInput: document.getElementById("packEnvelopeInput"),
  newPackBtn: document.getElementById("newPackBtn"),
  savePackBtn: document.getElementById("savePackBtn"),
  activatePackBtn: document.getElementById("activatePackBtn"),
  deletePackBtn: document.getElementById("deletePackBtn"),
  packSaveNote: document.getElementById("packSaveNote"),
  packReqDir: document.getElementById("packReqDir"),
  packReqList: document.getElementById("packReqList"),
  addReqFilesBtn: document.getElementById("addReqFilesBtn"),
};

let lastMarkdownPath = null;

// ---------------------------------------------------------------------
// Theme (persisted in localStorage -- pure UI preference)
// ---------------------------------------------------------------------

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  el.themeIcon.innerHTML = theme === "light" ? "&#9788;" : "&#9789;";
  localStorage.setItem("theme", theme);
}

el.themeToggle.addEventListener("click", () => {
  const current = document.documentElement.dataset.theme === "light" ? "light" : "dark";
  applyTheme(current === "light" ? "dark" : "light");
});

// ---------------------------------------------------------------------
// Progress segments
// ---------------------------------------------------------------------

let segments = [];

function buildSegments() {
  el.progressTrack.innerHTML = "";
  segments = [];
  for (let i = 0; i < TOTAL_STEPS; i++) {
    const seg = document.createElement("div");
    seg.className = "segment";
    el.progressTrack.appendChild(seg);
    segments.push(seg);
  }
}

function setSegments(currentStep) {
  segments.forEach((seg, i) => {
    seg.classList.remove("active", "complete");
    if (i < currentStep - 1) seg.classList.add("complete");
    else if (i === currentStep - 1) seg.classList.add("active");
  });
}

function completeAllSegments() {
  segments.forEach((seg) => {
    seg.classList.remove("active");
    seg.classList.add("complete");
  });
}

function resetSegments() {
  segments.forEach((seg) => seg.classList.remove("active", "complete"));
}

function log(message, cls = "") {
  const line = document.createElement("div");
  line.className = "line" + (cls ? " " + cls : "");
  const time = new Date().toLocaleTimeString([], { hour12: false });
  line.textContent = `[${time}] ${message}`;
  el.console.appendChild(line);
  el.console.scrollTop = el.console.scrollHeight;
}

function setStatus(state, text) {
  el.statusPill.className = "status-pill" + (state ? " " + state : "");
  el.statusText.textContent = text;
}

function fmtETA(seconds) {
  if (seconds == null || isNaN(seconds)) return "";
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return `ETA ${m}:${String(s).padStart(2, "0")}`;
}

function setRunningUI(running) {
  el.startBtn.disabled = running;
  el.cancelBtn.disabled = !running;
  el.rescanBtn.disabled = running;
  el.browseInput.disabled = running;
  el.browseOutput.disabled = running;
  el.modelSelect.disabled = running;
  el.runSynthBtn.disabled = running;
  el.saveModelsBtn.disabled = running;
  el.resetModelsBtn.disabled = running;
}

// ---------------------------------------------------------------------
// Events pushed live from the Python worker thread -- extraction and
// synthesis share this one console/status area rather than separate
// panels, since only one runs at a time (mutually disabled).
// ---------------------------------------------------------------------

window.onPipelineEvent = function (event, payload) {
  switch (event) {
    case "scan":
      el.statFound.textContent = payload.found;
      el.statProcessed.textContent = payload.processed;
      el.statRemaining.textContent = payload.remaining;
      break;

    case "model_fallback":
      el.modelNote.textContent =
        `Auto-switched: "${payload.requested.replace("models/", "")}" ` +
        `unavailable (${payload.reason}) -> using "${payload.used.replace("models/", "")}"`;
      log(
        `MODEL SWITCH: ${payload.requested} unavailable -- ` +
        `now using ${payload.used} instead`,
        "accent"
      );
      break;

    case "paper_start":
      el.paperLabel.textContent = payload.filename;
      el.paperCount.textContent = `Paper ${payload.index} / ${payload.total}`;
      el.stepLabel.textContent = "Starting...";
      resetSegments();
      log(`Processing ${payload.filename}`, "hd");
      break;

    case "step":
      el.stepLabel.textContent = `[${payload.step}/${payload.step_total}] ${payload.label}`;
      setSegments(payload.step);
      log(`  [${payload.step}/${payload.step_total}] ${payload.label}`);
      break;

    case "paper_done":
      completeAllSegments();
      el.etaLabel.textContent = payload.eta_seconds > 0 ? fmtETA(payload.eta_seconds) : "";
      log(`Done in ${payload.seconds}s -> ${payload.filename}`, "ok");
      break;

    case "paper_error":
      log(`FAILED: ${payload.filename} -- ${payload.message}`, "err");
      break;

    case "cancelled":
      setStatus("", "Cancelled");
      setRunningUI(false);
      log(payload.message, "err");
      break;

    case "error":
      setStatus("error", "Error");
      setRunningUI(false);
      log(payload.message, "err");
      break;

    case "done":
      setStatus("done", "Completed");
      setRunningUI(false);
      el.stepLabel.textContent = "Idle";
      el.etaLabel.textContent = "";
      log(payload.message, "accent");
      scan();
      break;

    case "papers_added":
      if (payload.copied?.length) log(`Added: ${payload.copied.join(", ")}`, "ok");
      if (payload.skipped?.length) log(`Skipped: ${payload.skipped.join(", ")}`, "err");
      scan();
      break;

    case "synthesis_start":
      el.startBtn.disabled = true;
      el.paperLabel.textContent = "Building Knowledge Base";
      el.paperCount.textContent = "";
      el.stepLabel.textContent = `Running (${payload.model_key})...`;
      resetSegments();
      el.openBriefBtn.style.display = "none";
      el.synthNote.style.color = "var(--accent)";
      el.synthNote.textContent = `Running (${payload.model_key})... this can take a few minutes, especially for "pro".`;
      log(`Knowledge base synthesis started (${payload.model_key}).`, "hd");
      break;

    case "synthesis_done": {
      el.runSynthBtn.disabled = false;
      el.startBtn.disabled = false;
      el.stepLabel.textContent = "Idle";
      completeAllSegments();
      const warn = payload.unverified_count > 0
        ? ` -- ${payload.unverified_count} unverified, check log`
        : "";
      el.synthNote.style.color = payload.unverified_count > 0 ? "var(--error)" : "var(--success)";
      el.synthNote.textContent =
        `${payload.model_used.replace("models/", "")}: ${payload.ranked_count} material(s) ranked, ` +
        `${payload.contradiction_count} contradiction(s), ${payload.gap_count} gap(s)${warn}`;
      log(`Knowledge base built -> ${payload.markdown_path}`, "ok");
      if (payload.unverified_count > 0) {
        log(`${payload.unverified_count} recommendation(s) failed the citation grounding check -- review before trusting.`, "err");
      }
      lastMarkdownPath = payload.markdown_path;
      el.openBriefBtn.style.display = "block";
      break;
    }

    case "synthesis_error":
      el.runSynthBtn.disabled = false;
      el.startBtn.disabled = false;
      el.stepLabel.textContent = "Idle";
      el.synthNote.style.color = "var(--error)";
      el.synthNote.textContent = "Failed: " + payload.message;
      log(`Knowledge base synthesis failed: ${payload.message}`, "err");
      break;
  }
};

// ---------------------------------------------------------------------
// UI wiring
// ---------------------------------------------------------------------

async function scan() {
  const result = await pywebview.api.scan(el.inputDir.value, el.outputDir.value);
  if (result.error) {
    log(result.error, "err");
    el.statFound.textContent = "--";
    el.statProcessed.textContent = "--";
    el.statRemaining.textContent = "--";
    return;
  }
  el.statFound.textContent = result.found;
  el.statProcessed.textContent = result.processed;
  el.statRemaining.textContent = result.remaining;
}

async function persistSettings() {
  await pywebview.api.save_settings(el.inputDir.value, el.outputDir.value, el.modelSelect.value);
}

async function persistSynthSettings() {
  await pywebview.api.save_settings(
    el.inputDir.value, el.outputDir.value, el.modelSelect.value,
    el.synthModelSelect.value, el.envelopeInput.value
  );
}

el.browseInput.addEventListener("click", async () => {
  const chosen = await pywebview.api.browse_folder(el.inputDir.value);
  if (chosen) {
    el.inputDir.value = chosen;
    await persistSettings();
    scan();
  }
});

el.browseOutput.addEventListener("click", async () => {
  const chosen = await pywebview.api.browse_folder(el.outputDir.value);
  if (chosen) {
    el.outputDir.value = chosen;
    await persistSettings();
    scan();
  }
});

el.modelSelect.addEventListener("change", persistSettings);

el.rescanBtn.addEventListener("click", scan);

el.addPapersBtn.addEventListener("click", async () => {
  const paths = await pywebview.api.pick_papers();
  if (!paths || paths.length === 0) return;
  await copyPapersIn(paths);
});

async function copyPapersIn(paths) {
  log(`Copying ${paths.length} file(s) into input folder...`, "hd");
  const result = await pywebview.api.upload_papers(el.inputDir.value, paths);
  if (result.copied?.length) log(`Added: ${result.copied.join(", ")}`, "ok");
  if (result.skipped?.length) log(`Skipped (not PDF or copy failed): ${result.skipped.join(", ")}`, "err");
  scan();
}

el.synthModelSelect.addEventListener("change", persistSynthSettings);
el.envelopeInput.addEventListener("blur", persistSynthSettings);

el.runSynthBtn.addEventListener("click", async () => {
  await persistSynthSettings();
  el.runSynthBtn.disabled = true;
  el.startBtn.disabled = true;
  el.openBriefBtn.style.display = "none";
  el.synthNote.style.color = "var(--text-muted)";
  el.synthNote.textContent = "Starting...";
  const result = await pywebview.api.run_synthesis(
    el.outputDir.value, el.synthModelSelect.value, el.envelopeInput.value
  );
  if (result.error) {
    el.runSynthBtn.disabled = false;
    el.startBtn.disabled = false;
    el.synthNote.style.color = "var(--error)";
    el.synthNote.textContent = "Failed: " + result.error;
  }
});

el.openBriefBtn.addEventListener("click", () => {
  if (lastMarkdownPath) pywebview.api.open_folder(lastMarkdownPath);
});

// ---------------- Research Topic (domain packs) ----------------
// See src/packs/ -- which metrics get extracted, what counts as
// "relevant," and what the PFAS/fluoropolymer flag means for this run.

let packsCache = [];

async function refreshPackList(selectId) {
  const { packs, active_id } = await pywebview.api.list_packs();
  packsCache = packs;
  el.packSelect.innerHTML = packs
    .map((p) => `<option value="${p.id}">${p.name}</option>`)
    .join("");
  el.packSelect.value = selectId || active_id;
  await loadPackIntoForm(el.packSelect.value);
}

async function loadPackIntoForm(packId) {
  const pack = await pywebview.api.get_pack(packId);
  el.packIdInput.value = pack.id;
  el.packNameInput.value = pack.name;
  el.packApplicationInput.value = pack.application;
  el.packMetricsInput.value = pack.metrics.join(", ");
  el.packRelevanceInput.value = pack.relevance_targets.join(", ");
  el.packComplianceModeSelect.value = pack.compliance.mode;
  el.packComplianceTextInput.value = pack.compliance.prompt_text;
  el.packEnvelopeInput.value = pack.envelope;

  const short = pack.application.length > 140 ? pack.application.slice(0, 140) + "..." : pack.application;
  el.packApplicationNote.textContent = short;

  await refreshRequirementFiles(packId);
}

async function refreshRequirementFiles(packId) {
  const { dir, files } = await pywebview.api.list_requirement_files(packId);
  el.packReqDir.textContent = dir;
  el.packReqList.innerHTML = files.length
    ? files.map((f) => `<div>${f}</div>`).join("")
    : `<span class="req-empty">No reference documents added yet -- the AI will fall back to the envelope text above.</span>`;
}

el.packSelect.addEventListener("change", () => loadPackIntoForm(el.packSelect.value));

el.newPackBtn.addEventListener("click", () => {
  el.packIdInput.value = "";
  el.packNameInput.value = "";
  el.packApplicationInput.value = "";
  el.packMetricsInput.value = "";
  el.packRelevanceInput.value = "";
  el.packComplianceModeSelect.value = "note";
  el.packComplianceTextInput.value = "";
  el.packEnvelopeInput.value = "";
  el.packSaveNote.className = "pack-note";
  el.packSaveNote.textContent = "Fill in a topic id and the fields above, then Save.";
});

el.savePackBtn.addEventListener("click", async () => {
  const packId = el.packIdInput.value.trim();
  if (!packId) {
    el.packSaveNote.className = "pack-note warn";
    el.packSaveNote.textContent = "A topic id is required (short, no spaces -- e.g. pfas-corrosion).";
    return;
  }
  const result = await pywebview.api.save_pack({
    id: packId,
    name: el.packNameInput.value,
    application: el.packApplicationInput.value,
    metrics: el.packMetricsInput.value,
    relevance_targets: el.packRelevanceInput.value,
    compliance: {
      mode: el.packComplianceModeSelect.value,
      prompt_text: el.packComplianceTextInput.value,
    },
    envelope: el.packEnvelopeInput.value,
  });
  if (result.error) {
    el.packSaveNote.className = "pack-note warn";
    el.packSaveNote.textContent = "Couldn't save: " + result.error;
    return;
  }
  el.packSaveNote.className = "pack-note ok";
  el.packSaveNote.textContent = `Saved "${packId}". Use "Make Active" to switch to it.`;
  await refreshPackList(packId);
});

el.activatePackBtn.addEventListener("click", async () => {
  const packId = el.packIdInput.value.trim() || el.packSelect.value;
  await pywebview.api.set_active_pack(packId);
  el.packSaveNote.className = "pack-note warn";
  el.packSaveNote.textContent =
    `"${packId}" is now active. The Knowledge Base step already uses it. ` +
    `Restart the app before running the main pipeline so it fully switches over too.`;
  await refreshPackList(packId);
});

el.addReqFilesBtn.addEventListener("click", async () => {
  const packId = el.packIdInput.value.trim() || el.packSelect.value;
  if (!packId) return;
  const paths = await pywebview.api.pick_requirement_files();
  if (!paths || paths.length === 0) return;
  const result = await pywebview.api.upload_requirement_files(packId, paths);
  await refreshRequirementFiles(packId);
  el.packSaveNote.className = "pack-note ok";
  el.packSaveNote.textContent = result.copied.length
    ? `Added: ${result.copied.join(", ")}`
    : `Nothing added -- check the file(s) were actually PDFs.`;
});

el.deletePackBtn.addEventListener("click", async () => {
  const packId = el.packIdInput.value.trim() || el.packSelect.value;
  if (!packId) return;
  const confirmed = confirm(
    `Delete the topic "${packId}"? This removes its saved settings and its reference ` +
    `documents folder. Papers you've already processed under it are NOT affected.`
  );
  if (!confirmed) return;
  const result = await pywebview.api.delete_pack(packId);
  if (result.error) {
    el.packSaveNote.className = "pack-note warn";
    el.packSaveNote.textContent = result.error;
    return;
  }
  el.packSaveNote.className = "pack-note ok";
  el.packSaveNote.textContent = `Deleted "${packId}".`;
  await refreshPackList();
});

el.startBtn.addEventListener("click", async () => {
  await persistSettings();
  el.console.innerHTML = "";
  el.modelNote.textContent = "";
  setStatus("running", "Running");
  setRunningUI(true);
  const result = await pywebview.api.start_pipeline(el.inputDir.value, el.outputDir.value, el.modelSelect.value);
  if (result.error) {
    log(result.error, "err");
    setStatus("error", "Error");
    setRunningUI(false);
  } else {
    log("Pipeline started.", "hd");
  }
});

el.cancelBtn.addEventListener("click", async () => {
  el.cancelBtn.disabled = true;
  log("Cancelling after current paper finishes its step...", "accent");
  await pywebview.api.cancel_pipeline();
});

// ---------------------------------------------------------------------
// Advanced: model names
// ---------------------------------------------------------------------

const MODEL_FIELDS = {
  mMain1: (c) => c.main[0] || "",
  mMain2: (c) => c.main[1] || "",
  mMain3: (c) => c.main[2] || "",
  mCrosscheck: (c) => c.crosscheck,
  mEscalation: (c) => c.escalation,
  mSynthFlash: (c) => c.synthesis_flash,
  mSynthPro: (c) => c.synthesis_pro,
};
el.saveModelsBtn = document.getElementById("saveModelsBtn");
el.resetModelsBtn = document.getElementById("resetModelsBtn");
el.testModelsBtn = document.getElementById("testModelsBtn");
el.listModelsBtn = document.getElementById("listModelsBtn");
el.modelSettingsNote = document.getElementById("modelSettingsNote");
el.modelPicker = document.getElementById("modelPicker");
el.modelPickerField = document.getElementById("modelPickerField");

let lastModelField = "mMain1";
for (const id of Object.keys(MODEL_FIELDS)) {
  document.getElementById(id).addEventListener("focus", () => (lastModelField = id));
}

const shortName = (m) => (m || "").replace("models/", "");
const fieldValue = (id) => document.getElementById(id).value.trim();

function clearModelTests() {
  document.querySelectorAll(".model-test").forEach((d) => {
    d.textContent = "";
    d.className = "model-test";
  });
}

function fillModelFields(current) {
  for (const [id, pick] of Object.entries(MODEL_FIELDS)) {
    document.getElementById(id).value = shortName(pick(current));
  }
  clearModelTests();
}

async function refreshModelSelect(preferred) {
  const models = await pywebview.api.get_models();
  el.modelSelect.innerHTML = models
    .map((m) => `<option value="${m}">${shortName(m)}</option>`)
    .join("");
  el.modelSelect.value = models.includes(preferred) ? preferred : models[0];
}

async function loadModelSettings() {
  const { current, customised } = await pywebview.api.get_model_settings();
  fillModelFields(current);
  el.modelSettingsNote.className = "pack-note";
  el.modelSettingsNote.textContent = customised
    ? "This PC uses its own model names."
    : "This PC uses the default model names.";
}

function collectModelSettings() {
  return {
    main: ["mMain1", "mMain2", "mMain3"].map(fieldValue).filter(Boolean),
    crosscheck: fieldValue("mCrosscheck"),
    escalation: fieldValue("mEscalation"),
    synthesis_flash: fieldValue("mSynthFlash"),
    synthesis_pro: fieldValue("mSynthPro"),
  };
}

el.listModelsBtn.addEventListener("click", async () => {
  el.modelSettingsNote.className = "pack-note";
  el.modelSettingsNote.textContent = "Asking Google which models your key can use...";
  const result = await pywebview.api.list_available_models();
  if (result.error) {
    el.modelSettingsNote.className = "pack-note warn";
    el.modelSettingsNote.textContent = result.error;
    return;
  }
  el.modelPicker.innerHTML = result.models
    .map((m) => `<option value="${shortName(m)}">${shortName(m)}</option>`)
    .join("");
  el.modelPickerField.style.display = "";
  el.modelSettingsNote.className = "pack-note ok";
  el.modelSettingsNote.textContent =
    `${result.models.length} models found (list below).`;
  document.getElementById(lastModelField).focus();
});

el.modelPicker.addEventListener("change", () => {
  const box = document.getElementById(lastModelField);
  box.value = el.modelPicker.value;
  const d = document.querySelector(`.model-test[data-for="${lastModelField}"]`);
  d.textContent = "Changed. Click Test, then Save.";
  d.className = "model-test";
  box.focus();
});

el.testModelsBtn.addEventListener("click", async () => {
  clearModelTests();
  const ids = Object.keys(MODEL_FIELDS).filter((id) => fieldValue(id));
  el.modelSettingsNote.className = "pack-note";
  el.modelSettingsNote.textContent = "Testing... (one short request per model name)";
  el.testModelsBtn.disabled = true;
  const result = await pywebview.api.test_models(ids.map(fieldValue));
  el.testModelsBtn.disabled = false;
  if (result.error) {
    el.modelSettingsNote.className = "pack-note warn";
    el.modelSettingsNote.textContent = result.error;
    return;
  }
  let bad = 0;
  for (const id of ids) {
    const name = fieldValue(id);
    const r = result.results["models/" + shortName(name)];
    const d = document.querySelector(`.model-test[data-for="${id}"]`);
    if (!r) continue;
    d.textContent = (r.ok ? "✓ " : "✗ ") + r.message;
    d.className = "model-test " + (r.ok ? "ok" : "bad");
    if (!r.ok) bad++;
  }
  el.modelSettingsNote.className = "pack-note " + (bad ? "warn" : "ok");
  el.modelSettingsNote.textContent = bad
    ? `${bad} name(s) did not work. Fix them before you save.`
    : "All names work. Click Save to use them.";
});

el.saveModelsBtn.addEventListener("click", async () => {
  const result = await pywebview.api.save_model_settings(collectModelSettings());
  if (result.error) {
    el.modelSettingsNote.className = "pack-note warn";
    el.modelSettingsNote.textContent = result.error;
    return;
  }
  fillModelFields(result.settings);
  await refreshModelSelect(el.modelSelect.value);
  el.modelSettingsNote.className = "pack-note ok";
  el.modelSettingsNote.textContent = "Saved. Used from the next paper on, on this PC only.";
  log("Model names saved for this PC.", "ok");
});

el.resetModelsBtn.addEventListener("click", async () => {
  const result = await pywebview.api.reset_model_settings();
  if (result.error) {
    el.modelSettingsNote.className = "pack-note warn";
    el.modelSettingsNote.textContent = result.error;
    return;
  }
  fillModelFields(result.settings);
  await refreshModelSelect(el.modelSelect.value);
  el.modelSettingsNote.className = "pack-note ok";
  el.modelSettingsNote.textContent = "Back to the default model names.";
  log("Model names reset to the defaults.", "ok");
});

// ---------------------------------------------------------------------
// Init
// ---------------------------------------------------------------------

applyTheme(localStorage.getItem("theme") || "dark");

window.addEventListener("pywebviewready", async () => {
  buildSegments();
  const settings = await pywebview.api.load_settings();
  el.inputDir.value = settings.input_dir;
  el.outputDir.value = settings.output_dir;

  await refreshModelSelect(settings.model);
  await loadModelSettings();

  const synthModels = await pywebview.api.get_synthesis_models();
  el.synthModelSelect.innerHTML = synthModels
    .map((m) => `<option value="${m.key}">${m.label}</option>`)
    .join("");
  el.synthModelSelect.value = settings.synthesis_model || synthModels[0].key;
  el.envelopeInput.value = settings.envelope || "";

  await refreshPackList();

  setStatus("", "Idle");
  log("Ready. Scanning folders...", "hd");
  scan();
});
