/* VidDrop PWA Client */
(() => {
  const STORAGE_KEY_ACCESS = "viddrop_access_key";
  const STORAGE_KEY_HISTORY = "viddrop_history_v1";
  const STORAGE_KEY_IOS_COMPAT = "viddrop_ios_compat";

  const state = {
    accessKey: localStorage.getItem(STORAGE_KEY_ACCESS) || "",
    authRequired: false,
    iosCompat: localStorage.getItem(STORAGE_KEY_IOS_COMPAT) !== "false",
    inspected: null,
    selectedMode: "video",
    selectedQuality: "best",
    selectedItemIndex: null,
    activeJob: null,
    pollTimer: null,
    toastTimer: null,
  };

  const $ = (id) => document.getElementById(id);

  // Elements
  const authOverlay = $("auth-overlay");
  const authInput = $("auth-key-input");
  const authError = $("auth-error");
  const authSubmitBtn = $("auth-submit-btn");

  const urlInput = $("url-input");
  const clearUrlBtn = $("clear-url-btn");
  const pasteBtn = $("paste-btn");
  const inspectBtn = $("inspect-btn");
  const downloadError = $("download-error");
  const downloadErrorText = $("download-error-text");
  const errorOpenCookies = $("error-open-cookies");
  const inspectLoading = $("inspect-loading");

  const previewCard = $("preview-card");
  const previewThumb = $("preview-thumb");
  const previewPlatform = $("preview-platform");
  const previewDuration = $("preview-duration");
  const previewTitle = $("preview-title");
  const previewUploader = $("preview-uploader");
  const carouselSection = $("carousel-section");
  const carouselChips = $("carousel-chips");
  const qualityGrid = $("quality-grid");
  const startDownloadBtn = $("start-download-btn");

  const progressCard = $("progress-card");
  const progressStatus = $("progress-status");
  const progressPct = $("progress-pct");
  const progressBar = $("progress-bar");
  const progressStats = $("progress-stats");
  const readyActions = $("ready-actions");
  const readyFilename = $("ready-filename");
  const readyFilesize = $("ready-filesize");
  const shareSaveBtn = $("share-save-btn");
  const directDownloadLink = $("direct-download-link");
  const inlinePreviewBtn = $("inline-preview-btn");
  const inlinePlayerWrap = $("inline-player-wrap");

  const historySection = $("history-section");
  const historyList = $("history-list");

  const enginePill = $("engine-pill");
  const engineVersion = $("engine-version");

  // Helpers
  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => el.classList.add("hidden"), 2800);
  }

  function authHeaders(extra = {}) {
    const h = { ...extra };
    if (state.accessKey) {
      h["X-Access-Key"] = state.accessKey;
    }
    return h;
  }

  function withKeyQuery(path) {
    if (!state.accessKey) return path;
    const sep = path.includes("?") ? "&" : "?";
    return `${path}${sep}key=${encodeURIComponent(state.accessKey)}`;
  }

  async function apiFetch(url, options = {}) {
    const opts = {
      ...options,
      headers: authHeaders(options.headers || {}),
    };
    const resp = await fetch(url, opts);
    if (resp.status === 401) {
      openAuthModal();
      throw new Error("Erişim anahtarı gerekli.");
    }
    const isJson = (resp.headers.get("content-type") || "").includes("application/json");
    const payload = isJson ? await resp.json() : null;
    if (!resp.ok) {
      const msg = (payload && (payload.detail || payload.message)) || `Sunucu hatası (${resp.status})`;
      throw new Error(msg);
    }
    return payload;
  }

  function switchTab(tabName) {
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${tabName}`);
    });
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tabName);
    });
    if (tabName === "settings") {
      loadSystemInfo();
    }
    if (tabName === "shortcut") {
      updateShortcutGuide();
    }
  }

  // Auth Modal
  function openAuthModal() {
    authError.classList.add("hidden");
    authOverlay.classList.remove("hidden");
    setTimeout(() => authInput.focus(), 80);
  }

  async function handleAuthSubmit() {
    const key = authInput.value.trim();
    if (!key) {
      authError.textContent = "Lütfen erişim anahtarını gir.";
      authError.classList.remove("hidden");
      return;
    }
    authSubmitBtn.disabled = true;
    try {
      const resp = await fetch("/api/auth/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key }),
      });
      if (!resp.ok) {
        authError.textContent = "Erişim anahtarı hatalı.";
        authError.classList.remove("hidden");
        return;
      }
      state.accessKey = key;
      localStorage.setItem(STORAGE_KEY_ACCESS, key);
      authOverlay.classList.add("hidden");
      authInput.value = "";
      showToast("Giriş başarılı!");
      await loadSystemInfo();
      updateShortcutGuide();
    } catch {
      authError.textContent = "Sunucuya ulaşılamadı.";
      authError.classList.remove("hidden");
    } finally {
      authSubmitBtn.disabled = false;
    }
  }

  // System Info
  async function loadSystemInfo() {
    try {
      const info = await apiFetch("/api/system");
      enginePill.classList.add("online");
      engineVersion.textContent = `yt-dlp ${info.ytdlp_version}`;

      $("sys-ytdlp").textContent = info.ytdlp_version || "—";
      $("sys-ffmpeg").textContent = info.ffmpeg_available ? "Aktif ✓" : "Eksik ✗";
      $("sys-js").textContent = info.js_runtime !== "none" ? `${info.js_runtime} ✓` : "Yok";
      $("sys-autoupdate").textContent =
        info.auto_update_hours > 0 ? `${info.auto_update_hours} saatte bir` : "Kapalı";

      renderCookieStatus(info.cookies);

      const secText = $("security-status-text");
      const resetBtn = $("reset-key-btn");
      if (info.auth_required) {
        secText.textContent = "Sunucu ACCESS_KEY şifresiyle korunuyor ✓";
        resetBtn.classList.remove("hidden");
      } else {
        secText.textContent =
          "Erişim şifresi ayarlı değil (açık mod). Buluta koyduğunda ACCESS_KEY ortam değişkeni tanımlaman önerilir.";
        resetBtn.classList.add("hidden");
      }
    } catch {
      enginePill.classList.remove("online");
      engineVersion.textContent = "Çevrimdışı";
    }
  }

  function renderCookieStatus(cookies) {
    const badge = $("cookie-badge");
    const domainsEl = $("cookie-domains");
    const delBtn = $("delete-cookies-btn");

    if (cookies && cookies.configured) {
      const srcLabel = cookies.source === "env" ? "Bulut Secret" : "Yüklü";
      badge.textContent = `${srcLabel} • ${cookies.cookie_count} cookie`;
      badge.classList.add("ok");
      if (cookies.domains && cookies.domains.length) {
        domainsEl.innerHTML = cookies.domains
          .slice(0, 12)
          .map((d) => `<span>${escapeHtml(d)}</span>`)
          .join("");
        domainsEl.classList.remove("hidden");
      } else {
        domainsEl.classList.add("hidden");
      }
      delBtn.classList.toggle("hidden", cookies.source !== "uploaded");
    } else {
      badge.textContent = "Ayarlı Değil";
      badge.classList.remove("ok");
      domainsEl.classList.add("hidden");
      delBtn.classList.add("hidden");
    }
  }

  // Error helper
  function showDownloadError(message) {
    downloadErrorText.textContent = message;
    downloadError.classList.remove("hidden");
    const needsCookie = /cookie|bot|giriş/i.test(message);
    errorOpenCookies.classList.toggle("hidden", !needsCookie);
  }

  function hideDownloadError() {
    downloadError.classList.add("hidden");
  }

  // Inspect Flow
  async function handleInspect(forcedUrl) {
    const raw = (forcedUrl ?? urlInput.value).trim();
    if (!raw) {
      showToast("Önce bir video bağlantısı yapıştır.");
      urlInput.focus();
      return;
    }

    hideDownloadError();
    stopPolling();
    progressCard.classList.add("hidden");
    previewCard.classList.add("hidden");
    inspectLoading.classList.remove("hidden");
    inspectBtn.disabled = true;

    try {
      const data = await apiFetch("/api/inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: raw }),
      });
      state.inspected = data;
      state.selectedMode = "video";
      state.selectedQuality = "best";
      state.selectedItemIndex = data.is_carousel ? 1 : null;
      urlInput.value = data.url;
      clearUrlBtn.classList.remove("hidden");
      renderPreview(data);
    } catch (err) {
      showDownloadError(err.message || "Bağlantı incelenemedi.");
    } finally {
      inspectLoading.classList.add("hidden");
      inspectBtn.disabled = false;
    }
  }

  function renderPreview(data) {
    if (data.thumbnail) {
      previewThumb.src = withKeyQuery(
        `/api/proxy-thumb?url=${encodeURIComponent(data.thumbnail)}`
      );
      previewThumb.onerror = () => {
        previewThumb.src = data.thumbnail;
        previewThumb.onerror = null;
      };
    } else {
      previewThumb.removeAttribute("src");
    }

    previewPlatform.textContent = data.platform || "Video";
    if (data.duration_human) {
      previewDuration.textContent = data.duration_human;
      previewDuration.classList.remove("hidden");
    } else {
      previewDuration.classList.add("hidden");
    }

    previewTitle.textContent = data.title || "Video";
    previewUploader.textContent = data.uploader || "";

    // Multi-video carousel
    if (data.is_carousel && data.items && data.items.length > 1) {
      carouselSection.classList.remove("hidden");
      carouselChips.innerHTML = data.items
        .map(
          (item) =>
            `<button type="button" class="item-chip ${
              item.index === state.selectedItemIndex ? "active" : ""
            }" data-idx="${item.index}">Video ${item.index}${
              item.duration_human ? ` (${item.duration_human})` : ""
            }</button>`
        )
        .join("");
      carouselChips.querySelectorAll(".item-chip").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.selectedItemIndex = Number(btn.dataset.idx);
          carouselChips.querySelectorAll(".item-chip").forEach((b) => {
            b.classList.toggle("active", Number(b.dataset.idx) === state.selectedItemIndex);
          });
        });
      });
    } else {
      carouselSection.classList.add("hidden");
    }

    // Reset segmented buttons
    document.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.mode === state.selectedMode);
    });

    renderQualityOptions();
    previewCard.classList.remove("hidden");
    previewCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function renderQualityOptions() {
    if (!state.inspected) return;
    const list =
      state.selectedMode === "audio"
        ? state.inspected.audio_options
        : state.inspected.qualities;

    if (!list.some((q) => q.id === state.selectedQuality)) {
      state.selectedQuality = list[0]?.id || (state.selectedMode === "audio" ? "m4a" : "best");
    }

    qualityGrid.innerHTML = list
      .map(
        (q) => `
      <button type="button" class="quality-chip ${
        q.id === state.selectedQuality ? "active" : ""
      }" data-q="${escapeHtml(q.id)}">
        <div class="q-top">
          <span class="q-label">${escapeHtml(q.label)}</span>
          ${q.badge ? `<span class="q-badge">${escapeHtml(q.badge)}</span>` : ""}
        </div>
        <span class="q-size">${escapeHtml(q.size_human || (state.selectedMode === "audio" ? "Yüksek ses kalitesi" : "Otomatik boyut"))}</span>
      </button>
    `
      )
      .join("");

    qualityGrid.querySelectorAll(".quality-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.selectedQuality = chip.dataset.q;
        qualityGrid.querySelectorAll(".quality-chip").forEach((c) => {
          c.classList.toggle("active", c.dataset.q === state.selectedQuality);
        });
      });
    });
  }

  // Download Flow
  function stopPolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  async function startDownload() {
    if (!state.inspected) return;
    hideDownloadError();
    stopPolling();

    startDownloadBtn.disabled = true;
    readyActions.classList.add("hidden");
    inlinePlayerWrap.classList.add("hidden");
    inlinePlayerWrap.innerHTML = "";
    progressCard.classList.remove("hidden");
    updateProgressUI({
      status: "queued",
      status_text: "İndirme başlatılıyor...",
      progress: 4,
      speed: "",
      eta: "",
    });
    progressCard.scrollIntoView({ behavior: "smooth", block: "nearest" });

    try {
      const job = await apiFetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: state.inspected.url,
          mode: state.selectedMode,
          quality: state.selectedQuality,
          ios_compat: state.iosCompat,
          item_index: state.selectedItemIndex,
          title: state.inspected.title || "",
        }),
      });
      state.activeJob = job;
      pollJob(job.job_id);
    } catch (err) {
      progressCard.classList.add("hidden");
      showDownloadError(err.message || "İndirme başlatılamadı.");
      startDownloadBtn.disabled = false;
    }
  }

  function pollJob(jobId) {
    stopPolling();
    const tick = async () => {
      try {
        const job = await apiFetch(`/api/jobs/${jobId}`);
        state.activeJob = job;
        updateProgressUI(job);

        if (job.status === "ready") {
          stopPolling();
          startDownloadBtn.disabled = false;
          showReadyState(job);
          saveToHistory({
            url: state.inspected?.url || "",
            title: job.title || state.inspected?.title || "Video",
            platform: job.platform || state.inspected?.platform || "",
            quality: state.selectedMode === "audio" ? state.selectedQuality.toUpperCase() : state.selectedQuality,
            size: job.filesize_human || "",
            ts: Date.now(),
          });
        } else if (job.status === "error") {
          stopPolling();
          startDownloadBtn.disabled = false;
          progressCard.classList.add("hidden");
          showDownloadError(job.error || "Video indirilirken bir hata oluştu.");
        }
      } catch (err) {
        stopPolling();
        startDownloadBtn.disabled = false;
        showDownloadError(err.message || "İndirme durumu alınamadı.");
      }
    };
    tick();
    state.pollTimer = setInterval(tick, 900);
  }

  function updateProgressUI(job) {
    const pct = Math.max(0, Math.min(100, Math.round(job.progress || 0)));
    progressStatus.textContent = job.status_text || "İşleniyor...";
    progressPct.textContent = `${pct}%`;
    progressBar.style.width = `${pct}%`;

    const meta = [];
    if (job.speed) meta.push(`Hız: ${job.speed}`);
    if (job.eta) meta.push(`Kalan: ${job.eta}`);
    progressStats.textContent = meta.join("  •  ");
  }

  function showReadyState(job) {
    const fileUrl = withKeyQuery(job.download_url);
    readyFilename.textContent = job.filename || "video.mp4";
    readyFilesize.textContent = job.filesize_human || "";
    directDownloadLink.href = fileUrl;
    directDownloadLink.setAttribute("download", job.filename || "video.mp4");
    readyActions.classList.remove("hidden");
    showToast("Hazır! Şimdi Galeri'ye kaydedebilirsin.");
  }

  async function handleShareSave() {
    const job = state.activeJob;
    if (!job || !job.download_url) return;

    const fileUrl = withKeyQuery(job.download_url);
    // Avoid pulling huge >120MB blobs into iOS Safari JS memory
    if (job.filesize && job.filesize > 120 * 1024 * 1024) {
      showToast("Büyük dosya — doğrudan indiriliyor...");
      window.location.href = fileUrl;
      return;
    }

    if (!navigator.share) {
      window.location.href = fileUrl;
      return;
    }

    shareSaveBtn.disabled = true;
    const origText = shareSaveBtn.textContent;
    shareSaveBtn.textContent = "Dosya hazırlanıyor...";

    try {
      const resp = await fetch(fileUrl);
      if (!resp.ok) throw new Error("Dosya alınamadı");
      const blob = await resp.blob();
      const file = new File([blob], job.filename || "viddrop.mp4", {
        type: job.content_type || blob.type || "video/mp4",
      });

      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        await navigator.share({
          files: [file],
          title: job.title || "VidDrop",
        });
      } else {
        window.location.href = fileUrl;
      }
    } catch (err) {
      if (err && err.name === "AbortError") {
        // User dismissed iOS share sheet
      } else {
        showToast("Paylaşım açılamadı, doğrudan indiriliyor...");
        window.location.href = fileUrl;
      }
    } finally {
      shareSaveBtn.disabled = false;
      shareSaveBtn.textContent = origText;
    }
  }

  function toggleInlinePreview() {
    const job = state.activeJob;
    if (!job || !job.download_url) return;

    if (!inlinePlayerWrap.classList.contains("hidden")) {
      inlinePlayerWrap.classList.add("hidden");
      inlinePlayerWrap.innerHTML = "";
      return;
    }

    const src = withKeyQuery(`${job.download_url}?inline=1`);
    const isAudio = (job.content_type || "").startsWith("audio/");
    inlinePlayerWrap.innerHTML = isAudio
      ? `<audio controls playsinline src="${src}"></audio>`
      : `<video controls playsinline webkit-playsinline src="${src}"></video>`;
    inlinePlayerWrap.classList.remove("hidden");
  }

  // Local History
  function getHistory() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY_HISTORY) || "[]");
    } catch {
      return [];
    }
  }

  function saveToHistory(entry) {
    if (!entry.url) return;
    const list = getHistory().filter((item) => item.url !== entry.url);
    list.unshift(entry);
    localStorage.setItem(STORAGE_KEY_HISTORY, JSON.stringify(list.slice(0, 15)));
    renderHistory();
  }

  function renderHistory() {
    const list = getHistory();
    if (!list.length) {
      historySection.classList.add("hidden");
      return;
    }
    historySection.classList.remove("hidden");
    historyList.innerHTML = list
      .map(
        (item, idx) => `
      <div class="history-item">
        <div class="history-info">
          <div class="history-title">${escapeHtml(item.title)}</div>
          <div class="history-sub">${escapeHtml(item.platform)} • ${escapeHtml(
          item.quality
        )}${item.size ? ` • ${escapeHtml(item.size)}` : ""}</div>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" data-hist-idx="${idx}">Aç</button>
      </div>
    `
      )
      .join("");

    historyList.querySelectorAll("[data-hist-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const entry = list[Number(btn.dataset.histIdx)];
        if (entry && entry.url) {
          urlInput.value = entry.url;
          clearUrlBtn.classList.remove("hidden");
          handleInspect(entry.url);
        }
      });
    });
  }

  // Shortcut Guide Tab
  function updateShortcutGuide() {
    const origin = window.location.origin;
    const choice = $("shortcut-quality").value;
    const isAudio = choice === "m4a";
    const quality = isAudio ? "m4a" : choice;
    const mode = isAudio ? "audio" : "video";

    $("shortcut-endpoint").textContent = `${origin}/api/shortcut/download`;
    $("shortcut-json").textContent = JSON.stringify(
      {
        url: "<Kestirme Girişi>",
        quality,
        mode,
      },
      null,
      2
    );
    $("step-quality-val").textContent = quality;
    $("step-mode-val").textContent = mode;

    const authNote = $("shortcut-auth-note");
    if (state.authRequired || state.accessKey) {
      authNote.classList.remove("hidden");
      $("shortcut-header-val").textContent = state.accessKey || "<ACCESS_KEY>";
    } else {
      authNote.classList.add("hidden");
    }
  }

  // Settings Actions
  async function handleUpdateYtdlp() {
    const btn = $("update-ytdlp-btn");
    const out = $("update-result");
    const nightly = $("nightly-toggle").checked;

    btn.disabled = true;
    btn.textContent = "⏳ yt-dlp güncelleniyor...";
    out.classList.add("hidden");

    try {
      const res = await apiFetch("/api/update-ytdlp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nightly }),
      });
      out.textContent = res.message || "Tamamlandı.";
      out.classList.remove("hidden");
      showToast(res.ok ? "Güncelleme tamamlandı!" : "Güncelleme başarısız");
      await loadSystemInfo();
    } catch (err) {
      out.textContent = err.message || "Güncelleme hatası.";
      out.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "🔄 yt-dlp'yi Şimdi Güncelle";
    }
  }

  async function handleSaveCookies() {
    const content = $("cookie-textarea").value.trim();
    if (!content) {
      showToast("Önce cookies.txt içeriğini yapıştır veya dosya seç.");
      return;
    }
    const btn = $("save-cookies-btn");
    btn.disabled = true;
    try {
      const res = await apiFetch("/api/cookies", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      });
      renderCookieStatus(res);
      $("cookie-textarea").value = "";
      showToast(`${res.cookie_count} cookie kaydedildi!`);
    } catch (err) {
      showToast(err.message || "Cookie kaydedilemedi.");
    } finally {
      btn.disabled = false;
    }
  }

  async function handleEncodeB64Cookies() {
    const content = $("cookie-textarea").value.trim();
    if (!content) {
      showToast("Base64 için önce cookies.txt içeriğini yapıştır veya seç.");
      return;
    }
    try {
      const res = await apiFetch("/api/cookies/encode-b64", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      });
      $("b64-output").textContent = res.b64;
      $("b64-output-wrap").classList.remove("hidden");
      showToast("Base64 oluşturuldu — kopyalayıp bulut Secret'a ekle!");
    } catch (err) {
      showToast(err.message || "Geçersiz cookie formatı.");
    }
  }

  async function handleDeleteCookies() {
    try {
      const res = await apiFetch("/api/cookies", { method: "DELETE" });
      renderCookieStatus(res);
      showToast("Yüklenen cookie silindi.");
    } catch (err) {
      showToast(err.message || "Silinemedi.");
    }
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Wire up Events
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  enginePill.addEventListener("click", () => switchTab("settings"));
  errorOpenCookies.addEventListener("click", () => switchTab("settings"));

  authSubmitBtn.addEventListener("click", handleAuthSubmit);
  authInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") handleAuthSubmit();
  });

  urlInput.addEventListener("input", () => {
    clearUrlBtn.classList.toggle("hidden", !urlInput.value.trim());
  });

  urlInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") handleInspect();
  });

  clearUrlBtn.addEventListener("click", () => {
    urlInput.value = "";
    clearUrlBtn.classList.add("hidden");
    hideDownloadError();
    urlInput.focus();
  });

  pasteBtn.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (text && text.trim()) {
        urlInput.value = text.trim();
        clearUrlBtn.classList.remove("hidden");
        handleInspect(text.trim());
      } else {
        showToast("Panoda bağlantı bulunamadı.");
      }
    } catch {
      urlInput.focus();
      showToast("Kutuya basılı tutup Yapıştır'a dokun.");
    }
  });

  inspectBtn.addEventListener("click", () => handleInspect());

  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedMode = btn.dataset.mode;
      document.querySelectorAll(".seg-btn").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      renderQualityOptions();
    });
  });

  startDownloadBtn.addEventListener("click", startDownload);
  shareSaveBtn.addEventListener("click", handleShareSave);
  inlinePreviewBtn.addEventListener("click", toggleInlinePreview);

  $("clear-history-btn").addEventListener("click", () => {
    localStorage.removeItem(STORAGE_KEY_HISTORY);
    renderHistory();
    showToast("Geçmiş temizlendi.");
  });

  $("shortcut-quality").addEventListener("change", updateShortcutGuide);

  document.querySelectorAll(".btn-copy").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const target = $(btn.dataset.copyTarget);
      if (!target) return;
      try {
        await navigator.clipboard.writeText(target.textContent);
        showToast("Kopyalandı!");
      } catch {
        showToast("Metni seçip kopyalayabilirsin.");
      }
    });
  });

  $("refresh-system-btn").addEventListener("click", loadSystemInfo);
  $("update-ytdlp-btn").addEventListener("click", handleUpdateYtdlp);

  const iosToggle = $("ios-compat-toggle");
  iosToggle.checked = state.iosCompat;
  iosToggle.addEventListener("change", () => {
    state.iosCompat = iosToggle.checked;
    localStorage.setItem(STORAGE_KEY_IOS_COMPAT, String(state.iosCompat));
    showToast(
      state.iosCompat
        ? "iPhone Galeri uyumu açık (H.264/AAC)"
        : "Ham format modu açık"
    );
  });

  $("cookie-file-input").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    $("cookie-textarea").value = text;
    showToast("Dosya yüklendi, 'Cookie Kaydet'e dokun.");
  });

  $("save-cookies-btn").addEventListener("click", handleSaveCookies);
  $("b64-cookies-btn").addEventListener("click", handleEncodeB64Cookies);
  $("delete-cookies-btn").addEventListener("click", handleDeleteCookies);

  $("reset-key-btn").addEventListener("click", () => {
    state.accessKey = "";
    localStorage.removeItem(STORAGE_KEY_ACCESS);
    openAuthModal();
  });

  // Init
  async function init() {
    renderHistory();
    updateShortcutGuide();

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }

    try {
      const health = await fetch("/api/health").then((r) => r.json());
      state.authRequired = Boolean(health.auth_required);
      if (state.authRequired && !state.accessKey) {
        openAuthModal();
      } else {
        await loadSystemInfo();
      }
      updateShortcutGuide();
    } catch {
      engineVersion.textContent = "Sunucu bekleniyor";
    }

    // Handle Web Share Target or ?url=... query param
    const params = new URLSearchParams(window.location.search);
    const shared = params.get("url") || params.get("text") || "";
    if (shared && /https?:\/\//i.test(shared)) {
      urlInput.value = shared;
      clearUrlBtn.classList.remove("hidden");
      if (!state.authRequired || state.accessKey) {
        handleInspect(shared);
      }
      window.history.replaceState({}, "", "/");
    }
  }

  init();
})();
