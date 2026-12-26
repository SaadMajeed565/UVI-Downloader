function setStatus(label, cls, color) {
  const el = document.getElementById("serverStatus");
  el.innerHTML = `<span class="dot ${cls}"></span>${label}`;
  el.style.color = color;
}

// Native messaging needs no token, so prefer it as a liveness check too.
function nativePing() {
  return new Promise((resolve) => {
    let port;
    try {
      port = chrome.runtime.connectNative("com.uvi.bridge");
    } catch {
      resolve(false);
      return;
    }
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      try {
        port.disconnect();
      } catch {}
      resolve(value);
    };
    const timer = setTimeout(() => finish(false), 1500);
    port.onMessage.addListener((msg) => {
      clearTimeout(timer);
      finish(Boolean(msg && msg.ok));
    });
    port.onDisconnect.addListener(() => {
      // Read lastError to avoid "Unchecked runtime.lastError" noise when the host is missing.
      void chrome.runtime.lastError;
      clearTimeout(timer);
      finish(false);
    });
    try {
      port.postMessage({ action: "ping" });
    } catch {
      clearTimeout(timer);
      finish(false);
    }
  });
}

async function checkServer() {
  if (await nativePing()) {
    setStatus("Connected (native)", "green", "#2ea043");
    return;
  }

  // Fall back to loopback HTTP, which needs the shared token.
  let token = "";
  try {
    token = (await chrome.storage.sync.get({ apiToken: "" })).apiToken || "";
  } catch {}

  try {
    const resp = await fetch("http://127.0.0.1:27121/api/ping", {
      headers: token ? { "X-IDM-Token": token } : {},
    });
    if (resp.ok) {
      const data = await resp.json().catch(() => ({}));
      if (data.authenticated === false) {
        setStatus("Token needed", "red", "#f85149");
        return;
      }
      setStatus("Connected", "green", "#2ea043");
    } else {
      setStatus("Not running", "red", "#f85149");
    }
  } catch {
    setStatus("Not running", "red", "#f85149");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  checkServer();

  const toggle = document.getElementById("enabledToggle");
  chrome.storage.sync.get({ extensionEnabled: true }, (r) => {
    toggle.checked = r.extensionEnabled;
  });
  toggle.addEventListener("change", () => {
    chrome.storage.sync.set({ extensionEnabled: toggle.checked });
  });

  document.getElementById("openOptions").addEventListener("click", () => {
    chrome.runtime.openOptionsPage();
  });
});
