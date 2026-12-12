(() => {
  const state = {
    selectedFile: null,
    currentResult: null,
    editing: false,
    samples: [],
    benchmarkMap: {},
  };

  const WIREFRAME_EXAMPLE = [
    "ACME Supplies",
    "Invoice INV-2041",
    "Date 2026-11-18",
    "",
    "Widgets x 4          40.00",
    "Cables x 2           15.00",
    "Tax                   5.50",
    "",
    "Total                62.00",
  ].join("\n");

  // Elements
  const appTitle = document.getElementById("app-title");
  const providerBadge = document.getElementById("provider-badge");
  const navTabs = document.querySelectorAll(".nav-tab");
  const tabPanels = document.querySelectorAll(".tab-panel");

  const inputView = document.getElementById("input-view");
  const reviewView = document.getElementById("review-view");
  const dropZone = document.getElementById("drop-zone");
  const fileInput = document.getElementById("file-input");
  const chooseFileBtn = document.getElementById("choose-file-btn");
  const selectedFilePill = document.getElementById("selected-file-pill");
  const selectedFileName = document.getElementById("selected-file-name");
  const clearFileBtn = document.getElementById("clear-file-btn");
  const invoiceTextarea = document.getElementById("invoice-textarea");
  const loadExampleBtn = document.getElementById("load-wireframe-example");
  const extractBtn = document.getElementById("extract-btn");
  const quickSampleSelect = document.getElementById("quick-sample-select");
  const inputError = document.getElementById("input-error");

  const backToInputBtn = document.getElementById("back-to-input-btn");
  const reviewSourceBadge = document.getElementById("review-source-badge");
  const reviewMethodBadge = document.getElementById("review-method-badge");
  const reviewConfidenceBadge = document.getElementById("review-confidence-badge");

  const originalViewToggle = document.getElementById("original-view-toggle");
  const originalRawText = document.getElementById("original-raw-text");
  const originalImage = document.getElementById("original-image");
  const originalPdf = document.getElementById("original-pdf");

  const fieldsReadonly = document.getElementById("fields-readonly");
  const fieldsEditable = document.getElementById("fields-editable");
  const editModeIndicator = document.getElementById("edit-mode-indicator");
  const editToggleBtn = document.getElementById("edit-toggle-btn");
  const exportCsvBtn = document.getElementById("export-csv-btn");
  const exportJsonBtn = document.getElementById("export-json-btn");
  const addItemBtn = document.getElementById("add-item-btn");
  const edItemsContainer = document.getElementById("ed-items-container");

  const validationBox = document.getElementById("validation-box");
  const validationTitle = document.getElementById("validation-title");
  const validationSub = document.getElementById("validation-sub");
  const validationIssuesList = document.getElementById("validation-issues-list");

  const runBenchmarkBtn = document.getElementById("run-benchmark-btn");
  const benchmarkSummary = document.getElementById("benchmark-summary");
  const samplesTbody = document.getElementById("samples-tbody");
  const promptPreviewCode = document.getElementById("prompt-preview-code");

  function fmtMoney(val, currency = "USD") {
    if (val === null || val === undefined || val === "") return "—";
    const num = Number(val);
    if (Number.isNaN(num)) return String(val);
    const symMap = { USD: "$", EUR: "€", GBP: "£", INR: "₹" };
    const sym = symMap[currency] || "";
    return `${sym}${num.toFixed(2)}`;
  }

  function showError(msg) {
    inputError.textContent = msg;
    inputError.classList.remove("hidden");
  }

  function clearError() {
    inputError.classList.add("hidden");
    inputError.textContent = "";
  }

  function switchTab(tabName) {
    navTabs.forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tabName));
    tabPanels.forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
    if (tabName === "extractor" && !reviewView.classList.contains("hidden")) {
      appTitle.textContent = "Invoice Data Extractor - Review";
    } else {
      appTitle.textContent = "Invoice Data Extractor";
    }
  }

  navTabs.forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  function setSelectedFile(file) {
    state.selectedFile = file;
    if (file) {
      selectedFileName.textContent = file.name;
      selectedFilePill.classList.remove("hidden");
    } else {
      fileInput.value = "";
      selectedFilePill.classList.add("hidden");
      selectedFileName.textContent = "";
    }
  }

  chooseFileBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    fileInput.click();
  });

  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });

  fileInput.addEventListener("change", () => {
    if (fileInput.files && fileInput.files[0]) {
      setSelectedFile(fileInput.files[0]);
      clearError();
    }
  });

  clearFileBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    setSelectedFile(null);
  });

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });

  dropZone.addEventListener("dragleave", () => {
    dropZone.classList.remove("dragover");
  });

  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setSelectedFile(e.dataTransfer.files[0]);
      clearError();
    }
  });

  loadExampleBtn.addEventListener("click", () => {
    setSelectedFile(null);
    invoiceTextarea.value = WIREFRAME_EXAMPLE;
    clearError();
  });

  async function extractCurrentInput() {
    clearError();
    extractBtn.disabled = true;
    extractBtn.textContent = "Extracting...";

    try {
      let resp;
      if (state.selectedFile) {
        const fd = new FormData();
        fd.append("file", state.selectedFile);
        fd.append("mode", "auto");
        resp = await fetch("/api/extract/file", { method: "POST", body: fd });
      } else {
        const text = invoiceTextarea.value.trim();
        if (!text) {
          showError("Please upload an invoice file (PDF, PNG, JPG) or paste invoice text.");
          return;
        }
        resp = await fetch("/api/extract/text", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, mode: "auto" }),
        });
      }

      const data = await resp.json();
      if (!resp.ok) {
        showError(data.detail || "Extraction failed.");
        return;
      }
      openReview(data);
    } catch (err) {
      showError(`Request failed: ${err.message}`);
    } finally {
      extractBtn.disabled = false;
      extractBtn.textContent = "Extract data";
    }
  }

  extractBtn.addEventListener("click", extractCurrentInput);

  quickSampleSelect.addEventListener("change", async () => {
    const sampleId = quickSampleSelect.value;
    if (!sampleId) return;
    await loadAndExtractSample(sampleId);
    quickSampleSelect.value = "";
  });

  async function loadAndExtractSample(sampleId) {
    clearError();
    try {
      const resp = await fetch(`/api/samples/${encodeURIComponent(sampleId)}/extract`, {
        method: "POST",
      });
      const data = await resp.json();
      if (!resp.ok) {
        showError(data.detail || "Failed to load sample.");
        return;
      }
      switchTab("extractor");
      openReview(data);
    } catch (err) {
      showError(`Failed to load sample: ${err.message}`);
    }
  }

  function renderOriginalPane(result, preferredView = "preview") {
    originalRawText.textContent = result.raw_text || "";
    originalRawText.classList.add("hidden");
    originalImage.classList.add("hidden");
    originalPdf.classList.add("hidden");

    const hasPreview = Boolean(result.preview_data_url);
    originalViewToggle.classList.toggle("hidden", !hasPreview);

    const segButtons = originalViewToggle.querySelectorAll(".seg-btn");
    segButtons.forEach((b) => b.classList.toggle("active", b.dataset.view === preferredView));

    if (!hasPreview || preferredView === "text") {
      originalRawText.classList.remove("hidden");
    } else if (result.source_type === "image") {
      originalImage.src = result.preview_data_url;
      originalImage.classList.remove("hidden");
    } else if (result.source_type === "pdf") {
      originalPdf.src = result.preview_data_url;
      originalPdf.classList.remove("hidden");
    } else {
      originalRawText.classList.remove("hidden");
    }
  }

  originalViewToggle.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.currentResult) {
        renderOriginalPane(state.currentResult, btn.dataset.view);
      }
    });
  });

  function renderReadonlyFields(result) {
    const inv = result.extracted;
    const val = result.validation;
    const cur = inv.currency || "USD";

    document.getElementById("ro-vendor").textContent = inv.vendor || "Missing";
    document.getElementById("ro-invoice-number").textContent = inv.invoice_number || "Missing";
    document.getElementById("ro-date").textContent = val.normalized_date || inv.date || "Missing";
    const items = inv.line_items || [];
    document.getElementById("ro-items-summary").textContent = `${items.length} item${items.length === 1 ? "" : "s"}`;

    const itemsList = document.getElementById("ro-items-list");
    itemsList.innerHTML = "";
    items.forEach((item) => {
      const row = document.createElement("div");
      row.className = "line-item-chip";
      const qtyPart =
        item.quantity !== null && item.quantity !== undefined
          ? ` (${item.quantity}${item.unit_price !== null && item.unit_price !== undefined ? ` x ${item.unit_price.toFixed(2)}` : ""})`
          : "";
      const left = document.createElement("span");
      left.textContent = `${item.description}${qtyPart}`;
      const right = document.createElement("strong");
      right.textContent = fmtMoney(item.amount, cur);
      row.append(left, right);
      itemsList.appendChild(row);
    });

    document.getElementById("ro-subtotal").textContent =
      inv.subtotal !== null && inv.subtotal !== undefined
        ? fmtMoney(inv.subtotal, cur)
        : val.computed_items_sum !== null && val.computed_items_sum !== undefined
          ? `${fmtMoney(val.computed_items_sum, cur)} (computed)`
          : "—";
    document.getElementById("ro-tax").textContent = fmtMoney(inv.tax, cur);
    document.getElementById("ro-total").textContent = fmtMoney(inv.total, cur);
  }

  function renderValidation(validation) {
    const pct = Math.round((validation.confidence_score || 0) * 100);
    const levelLabel = validation.confidence_level.charAt(0).toUpperCase() + validation.confidence_level.slice(1);
    reviewConfidenceBadge.textContent = `Confidence: ${pct}% (${levelLabel})`;
    reviewConfidenceBadge.className = "pill";
    if (!validation.is_valid) {
      reviewConfidenceBadge.classList.add("pill-error");
    } else if (validation.needs_human_review) {
      reviewConfidenceBadge.classList.add("pill-warn");
    } else {
      reviewConfidenceBadge.classList.add("pill-success");
    }

    validationBox.className = "validation-box";
    if (!validation.is_valid) {
      validationBox.classList.add("status-error");
      validationTitle.textContent = validation.summary_banner || "Validation error detected";
      validationSub.textContent = "Flagged for human review before export";
    } else if (validation.needs_human_review) {
      validationBox.classList.add("status-warn");
      validationTitle.textContent = validation.summary_banner || "Needs review";
      validationSub.textContent = "Flagged for human review before export";
    } else {
      validationBox.classList.add("status-ok");
      const expected =
        validation.computed_expected_total !== null && validation.computed_expected_total !== undefined
          ? validation.computed_expected_total.toFixed(2)
          : "verified";
      validationTitle.textContent = `Verified: items plus tax = ${expected} matches total`;
      validationSub.textContent = "All validation checks passed — ready for CSV export";
    }

    validationIssuesList.innerHTML = "";
    (validation.issues || []).forEach((iss) => {
      if (iss.code === "DATE_NORMALIZED") return;
      const li = document.createElement("li");
      li.textContent = `[${iss.severity.toUpperCase()}] ${iss.message}`;
      validationIssuesList.appendChild(li);
    });
  }

  function populateEditForm(inv) {
    document.getElementById("ed-vendor").value = inv.vendor || "";
    document.getElementById("ed-invoice-number").value = inv.invoice_number || "";
    document.getElementById("ed-date").value = inv.date || "";
    document.getElementById("ed-currency").value = inv.currency || "USD";
    document.getElementById("ed-subtotal").value = inv.subtotal ?? "";
    document.getElementById("ed-tax").value = inv.tax ?? "";
    document.getElementById("ed-total").value = inv.total ?? "";

    edItemsContainer.innerHTML = "";
    (inv.line_items || []).forEach((item) => addEditableItemRow(item));
  }

  function addEditableItemRow(item = { description: "", quantity: null, unit_price: null, amount: null }) {
    const row = document.createElement("div");
    row.className = "ed-item-row";
    row.innerHTML = `
      <input type="text" class="ed-item-desc" placeholder="Description" value="${escapeHtml(item.description || "")}" />
      <input type="number" step="any" class="ed-item-qty" placeholder="Qty" value="${item.quantity ?? ""}" />
      <input type="number" step="0.01" class="ed-item-price" placeholder="Price" value="${item.unit_price ?? ""}" />
      <input type="number" step="0.01" class="ed-item-amt" placeholder="Amount" value="${item.amount ?? ""}" />
      <button type="button" class="remove-item-btn" title="Remove item">&times;</button>
    `;
    row.querySelector(".remove-item-btn").addEventListener("click", () => {
      row.remove();
      liveRevalidate();
    });
    row.querySelectorAll("input").forEach((inp) => {
      inp.addEventListener("change", liveRevalidate);
    });
    edItemsContainer.appendChild(row);
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/"/g, "&quot;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function readEditedInvoice() {
    const numOrNull = (v) => {
      if (v === "" || v === null || v === undefined) return null;
      const n = Number(v);
      return Number.isNaN(n) ? null : n;
    };
    const strOrNull = (v) => {
      const t = (v || "").trim();
      return t ? t : null;
    };

    const items = [];
    edItemsContainer.querySelectorAll(".ed-item-row").forEach((row) => {
      const desc = row.querySelector(".ed-item-desc").value.trim();
      const qty = numOrNull(row.querySelector(".ed-item-qty").value);
      const price = numOrNull(row.querySelector(".ed-item-price").value);
      const amt = numOrNull(row.querySelector(".ed-item-amt").value);
      if (desc || amt !== null) {
        items.push({
          description: desc || "Unnamed item",
          quantity: qty,
          unit_price: price,
          amount: amt,
        });
      }
    });

    return {
      vendor: strOrNull(document.getElementById("ed-vendor").value),
      invoice_number: strOrNull(document.getElementById("ed-invoice-number").value),
      date: strOrNull(document.getElementById("ed-date").value),
      currency: (document.getElementById("ed-currency").value.trim() || "USD").toUpperCase(),
      line_items: items,
      subtotal: numOrNull(document.getElementById("ed-subtotal").value),
      tax: numOrNull(document.getElementById("ed-tax").value),
      total: numOrNull(document.getElementById("ed-total").value),
    };
  }

  async function liveRevalidate() {
    if (!state.currentResult) return;
    const edited = readEditedInvoice();
    state.currentResult.extracted = edited;
    try {
      const resp = await fetch("/api/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          extracted: edited,
          raw_text: state.currentResult.raw_text,
        }),
      });
      if (resp.ok) {
        state.currentResult.validation = await resp.json();
        renderValidation(state.currentResult.validation);
        renderReadonlyFields(state.currentResult);
      }
    } catch (_) {
      // ignore transient edit validation error
    }
  }

  ["ed-vendor", "ed-invoice-number", "ed-date", "ed-currency", "ed-subtotal", "ed-tax", "ed-total"].forEach((id) => {
    document.getElementById(id).addEventListener("change", liveRevalidate);
  });

  addItemBtn.addEventListener("click", () => addEditableItemRow());

  function setEditingMode(enabled) {
    state.editing = enabled;
    fieldsReadonly.classList.toggle("hidden", enabled);
    fieldsEditable.classList.toggle("hidden", !enabled);
    editModeIndicator.classList.toggle("hidden", !enabled);
    editToggleBtn.textContent = enabled ? "Done editing" : "Edit fields";
  }

  editToggleBtn.addEventListener("click", async () => {
    if (state.editing) {
      await liveRevalidate();
      setEditingMode(false);
    } else if (state.currentResult) {
      populateEditForm(state.currentResult.extracted);
      setEditingMode(true);
    }
  });

  function openReview(result) {
    state.currentResult = result;
    setEditingMode(false);
    inputView.classList.add("hidden");
    reviewView.classList.remove("hidden");
    appTitle.textContent = "Invoice Data Extractor - Review";

    reviewSourceBadge.textContent = result.filename ? `${result.source_type}: ${result.filename}` : result.source_type;
    reviewMethodBadge.textContent = result.extraction_method;

    renderOriginalPane(result, "preview");
    renderReadonlyFields(result);
    renderValidation(result.validation);
  }

  backToInputBtn.addEventListener("click", () => {
    reviewView.classList.add("hidden");
    inputView.classList.remove("hidden");
    appTitle.textContent = "Invoice Data Extractor";
  });

  async function downloadExport(kind) {
    if (!state.currentResult) return;
    if (state.editing) {
      await liveRevalidate();
    }
    const endpoint = kind === "csv" ? "/api/export/csv" : "/api/export/json";
    const resp = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        extracted: state.currentResult.extracted,
        raw_text: state.currentResult.raw_text,
      }),
    });
    if (!resp.ok) return;
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const invNo = (state.currentResult.extracted.invoice_number || "invoice").replace(/[^\w\-]+/g, "_");
    a.href = url;
    a.download = `${invNo}_extracted.${kind}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  exportCsvBtn.addEventListener("click", () => downloadExport("csv"));
  exportJsonBtn.addEventListener("click", () => downloadExport("json"));

  function renderSamplesTable() {
    samplesTbody.innerHTML = "";
    state.samples.forEach((s) => {
      const bm = state.benchmarkMap[s.id];
      const tr = document.createElement("tr");
      const expectedBadge = s.expected_valid
        ? (s.expected_needs_review ? '<span class="pill pill-warn">Missing/Date Flag</span>' : '<span class="pill pill-success">Valid</span>')
        : '<span class="pill pill-error">Math Mismatch</span>';

      const accCell = bm
        ? `<span class="pill ${bm.field_accuracy_pct === 100 ? "pill-success" : "pill-warn"}">${bm.field_accuracy_pct}%</span>`
        : '<span class="muted-text">—</span>';

      tr.innerHTML = `
        <td><strong>${escapeHtml(s.filename)}</strong></td>
        <td><span class="pill pill-muted">${escapeHtml(s.format)}</span></td>
        <td>${escapeHtml(s.layout)}</td>
        <td>${expectedBadge}</td>
        <td>${accCell}</td>
        <td><button type="button" class="btn btn-secondary btn-sm load-sample-btn" data-id="${escapeHtml(s.id)}">Load &amp; Extract</button></td>
      `;
      tr.querySelector(".load-sample-btn").addEventListener("click", () => loadAndExtractSample(s.id));
      samplesTbody.appendChild(tr);
    });
  }

  runBenchmarkBtn.addEventListener("click", async () => {
    runBenchmarkBtn.disabled = true;
    runBenchmarkBtn.textContent = "Running benchmark...";
    try {
      const resp = await fetch("/api/evaluate");
      const data = await resp.json();
      if (!resp.ok) return;
      benchmarkSummary.classList.remove("hidden");
      document.getElementById("bm-overall").textContent = `${data.overall_field_accuracy_pct}%`;
      document.getElementById("bm-validation").textContent = `${data.validation_accuracy_pct}%`;
      document.getElementById("bm-count").textContent = `${data.total_invoices} / ${data.total_layouts}`;

      const perField = document.getElementById("bm-per-field");
      perField.innerHTML = "";
      Object.entries(data.per_field_accuracy_pct || {}).forEach(([k, v]) => {
        const chip = document.createElement("span");
        chip.className = `pill ${v === 100 ? "pill-success" : "pill-warn"}`;
        chip.textContent = `${k}: ${v}%`;
        perField.appendChild(chip);
      });

      state.benchmarkMap = {};
      (data.samples || []).forEach((s) => {
        state.benchmarkMap[s.id] = s;
      });
      renderSamplesTable();
    } finally {
      runBenchmarkBtn.disabled = false;
      runBenchmarkBtn.textContent = "Run Accuracy Benchmark";
    }
  });

  async function init() {
    try {
      const healthResp = await fetch("/api/health");
      if (healthResp.ok) {
        const h = await healthResp.json();
        providerBadge.textContent = h.llm_configured
          ? `Engine: ${h.active_provider} + Local Fallback`
          : "Engine: Local Parser (LLM key optional)";
      }
    } catch (_) {
      providerBadge.textContent = "Engine: Offline";
    }

    try {
      const samplesResp = await fetch("/api/samples");
      if (samplesResp.ok) {
        state.samples = await samplesResp.json();
        state.samples.forEach((s) => {
          const opt = document.createElement("option");
          opt.value = s.id;
          opt.textContent = `[${s.format.toUpperCase()}] ${s.filename} — ${s.layout}`;
          quickSampleSelect.appendChild(opt);
        });
        renderSamplesTable();
      }
    } catch (_) {}

    try {
      const pResp = await fetch("/api/prompt-preview");
      if (pResp.ok) {
        const pData = await pResp.json();
        promptPreviewCode.textContent = pData.prompt;
      }
    } catch (_) {}
  }

  init();
})();
