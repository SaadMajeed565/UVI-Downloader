(function () {
  let enabled = true;

  chrome.storage.sync.get({ extensionEnabled: true }, (r) => {
    enabled = r.extensionEnabled;
  });
  chrome.storage.onChanged.addListener((changes) => {
    if (changes.extensionEnabled !== undefined) enabled = changes.extensionEnabled.newValue;
  });

  function isMediaSite(url) {
    const hosts = [
      "youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be",
      "vimeo.com", "dailymotion.com", "twitch.tv", "facebook.com",
      "instagram.com", "tiktok.com",
    ];
    try {
      const host = new URL(url).hostname.replace("www.", "");
      return hosts.some((h) => host === h || host.endsWith("." + h));
    } catch { return false; }
  }

  function getPageUrl() {
    return window.location.href;
  }

  // Creates a download button positioned at top-right of a container element
  function addButtonToContainer(container, label) {
    if (!container || container.dataset.idmcBtn) return;
    container.dataset.idmcBtn = "1";

    const btn = document.createElement("div");
    btn.className = "idmc-dl-btn";
    btn.innerHTML = `
      <button style="
        background:#2ea043; color:#fff; border:none; border-radius:4px;
        padding:6px 14px; font:600 12px system-ui,sans-serif; cursor:pointer;
        box-shadow:0 2px 8px rgba(0,0,0,0.4);
        white-space:nowrap; pointer-events:auto; transition:opacity 0.15s;
        display:flex; align-items:center; gap:5px;
      ">
        <span style="font-size:14px;">⬇</span> ${label}
      </button>
    `;
    const el = btn.firstElementChild;

    el.addEventListener("click", (e) => {
      e.stopPropagation();
      chrome.runtime.sendMessage({
        action: "add-media",
        url: getPageUrl(),
        filename: document.title || "",
        referrer: getPageUrl(),
      }).catch(() => {});
    });

    // Position at top-right of container
    btn.style.cssText = `
      position:absolute; top:8px; right:8px; z-index:2147483647;
      pointer-events:none;
    `;

    // Ensure container is positioned
    const pos = window.getComputedStyle(container).position;
    if (pos === "static") container.style.position = "relative";
    container.appendChild(btn);
  }

  // Find video player container for known media sites
  function findPlayerContainer() {
    const pageUrl = getPageUrl();
    if (!isMediaSite(pageUrl)) return null;

    // YouTube
    const youtubeSelectors = [
      "#movie_player",
      ".html5-video-player",
      "ytd-player",
      "#player-container",
      "#ytd-player",
    ];
    for (const sel of youtubeSelectors) {
      const el = document.querySelector(sel);
      if (el) return el;
    }

    // Vimeo
    const vimeoSelectors = [
      ".player",
      "[data-player]",
      ".vp-player-ui-overlays",
      ".vp-video-wrapper",
    ];
    for (const sel of vimeoSelectors) {
      const el = document.querySelector(sel);
      if (el) return el;
    }

    // Generic: find largest visible video
    const videos = document.querySelectorAll("video");
    let best = null;
    let bestArea = 0;
    for (const v of videos) {
      const r = v.getBoundingClientRect();
      const a = r.width * r.height;
      if (a > bestArea) { bestArea = a; best = v; }
    }
    const player = best ? best.parentElement || best : null;
    if (player && bestArea > 100000) return player;

    return null;
  }

  let btnAdded = false;
  function tryAddMediaButton() {
    if (btnAdded || !enabled) return;
    if (!isMediaSite(getPageUrl())) return;

    const container = findPlayerContainer();
    if (container) {
      addButtonToContainer(container, "Download");
      btnAdded = true;
    }
  }

  // For direct video files (non-media sites): add small top-right button on hover
  const BTN_HTML = `
    <button style="
      background:#2ea043; color:#fff; border:none; border-radius:4px;
      padding:4px 10px; font:600 11px system-ui,sans-serif; cursor:pointer;
      box-shadow:0 2px 6px rgba(0,0,0,0.4);
      white-space:nowrap; pointer-events:auto;
    ">⬇ Download</button>
  `;

  function addButtonToVideo(video) {
    if (video.dataset.idmcProcessed) return;
    video.dataset.idmcProcessed = "1";

    // For blob URLs, skip (handled by media site button)
    if (video.src && video.src.startsWith("blob:")) return;
    if (isMediaSite(getPageUrl())) return;

    const pos = window.getComputedStyle(video).position;
    if (pos === "static") video.style.position = "relative";

    const wrapper = document.createElement("div");
    wrapper.className = "idmc-video-btn";
    wrapper.innerHTML = BTN_HTML;
    const el = wrapper.firstElementChild;

    el.addEventListener("click", (e) => {
      e.stopPropagation();

      const info = getVideoSource(video);
      if (info) {
        const filename = info.url.split("/").pop().split("?")[0] || "video.mp4";
        chrome.runtime.sendMessage({ action: "add", url: info.url, filename }).catch(() => {});
      }
    });

    wrapper.style.cssText = `
      display:none; position:absolute; top:6px; right:6px; z-index:2147483647;
      pointer-events:none;
    `;
    video.parentElement.appendChild(wrapper);

    let showTimer = null, hideTimer = null;
    function show() {
      if (!enabled) return;
      clearTimeout(hideTimer);
      showTimer = setTimeout(() => { wrapper.style.display = "block"; }, 200);
    }
    function hide() {
      clearTimeout(showTimer);
      hideTimer = setTimeout(() => {
        if (!wrapper.matches(":hover")) wrapper.style.display = "none";
      }, 400);
    }
    video.addEventListener("mouseenter", show);
    video.addEventListener("mouseleave", hide);
    wrapper.addEventListener("mouseenter", () => clearTimeout(hideTimer));
    wrapper.addEventListener("mouseleave", hide);
  }

  function getVideoSource(video) {
    if (video.src && video.src.startsWith("http")) return { url: video.src };
    const sources = video.querySelectorAll("source[src]");
    let best = null, bestH = 0;
    for (const s of sources) {
      if (!s.src || !s.src.startsWith("http")) continue;
      const h = parseInt(s.getAttribute("height")) || 0;
      if (h > bestH) { bestH = h; best = s.src; }
    }
    if (best) return { url: best };
    for (const s of sources) {
      if (s.src && s.src.startsWith("http")) return { url: s.src };
    }
    return null;
  }

  function scanForVideoButtons() {
    if (!enabled) return;
    document.querySelectorAll("video").forEach(addButtonToVideo);
  }

  function scanShadowForVideos(root, depth) {
    if (depth > 10) return;
    if (root.shadowRoot) {
      root.shadowRoot.querySelectorAll("video").forEach(addButtonToVideo);
      scanShadowForVideos(root.shadowRoot, depth + 1);
    }
    if (root.children) {
      for (const c of root.children) scanShadowForVideos(c, depth + 1);
    }
    if (root instanceof ShadowRoot && root.children) {
      for (const c of root.children) scanShadowForVideos(c, depth + 1);
    }
  }

  function fullScan() {
    if (!enabled) return;

    // Media site → add button to player container
    if (isMediaSite(getPageUrl())) {
      tryAddMediaButton();
      // Retry finding player (SPA loading)
      setTimeout(tryAddMediaButton, 1000);
      setTimeout(tryAddMediaButton, 3000);
      setTimeout(tryAddMediaButton, 5000);
    }

    // Direct videos → add hover button
    scanForVideoButtons();
    document.querySelectorAll("*").forEach((el) => {
      if (el.shadowRoot) {
        el.shadowRoot.querySelectorAll("video").forEach(addButtonToVideo);
        scanShadowForVideos(el.shadowRoot, 0);
      }
    });
  }

  // Observers
  const observer = new MutationObserver(() => fullScan());
  observer.observe(document.body, { childList: true, subtree: true });

  new MutationObserver(() => {
    document.querySelectorAll("*").forEach((el) => {
      if (el.shadowRoot && !el.dataset.idmcSrObs) {
        el.dataset.idmcSrObs = "1";
        el.shadowRoot.querySelectorAll("video").forEach(addButtonToVideo);
        scanShadowForVideos(el.shadowRoot, 0);
        new MutationObserver(() => {
          el.shadowRoot.querySelectorAll("video").forEach(addButtonToVideo);
        }).observe(el.shadowRoot, { childList: true, subtree: true });
      }
    });
  }).observe(document.body, { childList: true, subtree: true });

  // SPA navigation
  let lastUrl = getPageUrl();
  new MutationObserver(() => {
    if (getPageUrl() !== lastUrl) {
      lastUrl = getPageUrl();
      btnAdded = false;
      setTimeout(() => fullScan(), 500);
    }
  }).observe(document, { subtree: true, childList: true });

  fullScan();
})();
