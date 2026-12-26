const API = "http://127.0.0.1:27121/api";
const NATIVE_HOST = "com.uvi.bridge";

const DEFAULT_EXTENSIONS = [
  ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".zst", ".iso",
  ".exe", ".msi", ".dmg", ".apk", ".deb", ".rpm", ".appimage",
  ".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a", ".opus",
  ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
  ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
  ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp",
  ".torrent",
  ".dll", ".so", ".dylib",
];

// Shared secret for the loopback HTTP fallback, so only this extension (and
// other local processes holding the token) can queue downloads. The app writes
// it to ~/.uvi/browser_token on first run; set it once in the options page.
async function apiToken() {
  const result = await chrome.storage.sync.get({ apiToken: "" });
  return result.apiToken || "";
}

// Native messaging is the primary transport: it needs no token, survives the
// app binding the port late, and works when the app was started by the host
// manifest rather than by hand. Returns null when the host is unavailable so
// the caller can fall back to loopback HTTP.
function nativeAdd(payload) {
  return new Promise((resolve) => {
    let port;
    try {
      port = chrome.runtime.connectNative(NATIVE_HOST);
    } catch {
      resolve(null);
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

    // A missing host fails asynchronously, so guard with a timeout too.
    const timer = setTimeout(() => finish(null), 1500);

    port.onMessage.addListener((msg) => {
      clearTimeout(timer);
      finish(msg || { ok: false, error: "empty reply" });
    });
    port.onDisconnect.addListener(() => {
      // Read lastError to avoid "Unchecked runtime.lastError" noise when the host is missing.
      void chrome.runtime.lastError;
      clearTimeout(timer);
      finish(null);
    });

    try {
      port.postMessage(payload);
    } catch {
      clearTimeout(timer);
      finish(null);
    }
  });
}

async function postAdd(url, filename, extra = {}) {
  const native = await nativeAdd({ action: "add", url, filename, ...extra });
  if (native) return native;

  const token = await apiToken();
  try {
    const resp = await fetch(API + "/add", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { "X-IDM-Token": token } : {}),
      },
      body: JSON.stringify({ url, filename, ...extra }),
    });
    if (resp.status === 401) {
      return { ok: false, needsToken: true, error: "bad or missing token" };
    }
    const data = await resp.json();
    return { ok: resp.ok, ...data };
  } catch {
    return { ok: false, offline: true, error: "UVI is not running" };
  }
}

let capturedExtensions = [];
let extensionEnabled = true;

async function loadSettings() {
  const result = await chrome.storage.sync.get({
    capturedExtensions: DEFAULT_EXTENSIONS,
    extensionEnabled: true,
  });
  capturedExtensions = result.capturedExtensions;
  extensionEnabled = result.extensionEnabled;
}

function shouldCapture(filename) {
  if (!extensionEnabled) return false;
  const lower = filename.toLowerCase();
  return capturedExtensions.some((ext) => lower.endsWith(ext));
}

function notify(title, message) {
  chrome.notifications.create({
    type: "basic",
    iconUrl: chrome.runtime.getURL("icon.svg"),
    title,
    message,
  });
}

const bypassDownloadIds = new Set();
const bypassUrls = new Map(); // url -> expiry ms

function shouldBypassUrl(url) {
  const until = bypassUrls.get(url);
  if (!until) return false;
  if (until < Date.now()) {
    bypassUrls.delete(url);
    return false;
  }
  return true;
}

function markBypassUrl(url, ms = 15000) {
  bypassUrls.set(url, Date.now() + ms);
}

async function sendToIDM(url, filename) {
  const reply = await postAdd(url, filename);
  if (reply.needsToken) {
    notify("UVI - token required", "Set the API token in the extension options, then try again.");
    return { ok: false, needsToken: true };
  }
  if (reply.ok) {
    notify("UVI", `Captured: ${filename || url}`);
    return { ok: true };
  }
  // Queuing failed, so let the browser download it normally.
  notify("UVI", reply.offline ? "UVI is not running. Download was saved by browser instead." : "UVI rejected the download.");
  return { ok: false, offline: Boolean(reply.offline) };
}

chrome.downloads.onCreated.addListener(async (downloadItem) => {
  if (!downloadItem || !downloadItem.url) return;
  if (downloadItem.id === undefined) return;
  if (bypassDownloadIds.has(downloadItem.id)) return;

  const url = downloadItem.url;
  if (shouldBypassUrl(url)) return;
  // Avoid loops for blob/data/internal URLs.
  if (url.startsWith("blob:") || url.startsWith("data:") || url.startsWith("chrome:") || url.startsWith("about:")) {
    return;
  }

  const filename = (downloadItem.filename || url)
    .split("/").pop()
    .split("?")[0]
    .split("#")[0];

  if (!shouldCapture(filename)) return;

  try {
    await chrome.downloads.cancel(downloadItem.id);
  } catch {
    return;
  }
  try {
    await chrome.downloads.erase({ id: downloadItem.id });
  } catch {}

  const result = await sendToIDM(url, filename);
  if (!result.ok) {
    // Prevent re-capturing the fallback browser download.
    markBypassUrl(url);
    try {
      const newId = await chrome.downloads.download({ url });
      if (typeof newId === "number") {
        bypassDownloadIds.add(newId);
        setTimeout(() => bypassDownloadIds.delete(newId), 15000);
      }
    } catch {}
  }
});

chrome.runtime.onInstalled.addListener(() => {
  loadSettings();
  chrome.contextMenus.create({
    id: "download-link",
    title: "Download with UVI",
    contexts: ["link"],
  });
  chrome.contextMenus.create({
    id: "download-media",
    title: "Download media with UVI",
    contexts: ["video", "audio"],
  });
  chrome.contextMenus.create({
    id: "open-options",
    title: "UVI Settings",
    contexts: ["action"],
  });
});

chrome.contextMenus.onClicked.addListener((info) => {
  if (info.menuItemId === "download-link") {
    sendToIDM(info.linkUrl, info.linkUrl.split("/").pop().split("?")[0]);
  } else if (info.menuItemId === "download-media") {
    sendToIDM(info.srcUrl, info.srcUrl.split("/").pop().split("?")[0]);
  } else if (info.menuItemId === "open-options") {
    chrome.runtime.openOptionsPage();
  }
});

async function sendMediaToIDM(url, filename, referrer) {
  const reply = await postAdd(url, filename, { is_media: true, referrer });
  if (reply.ok) {
    notify("UVI", `Added media: ${filename || url}`);
    return true;
  }
  notify("UVI", reply.offline ? "UVI is not running." : "UVI rejected the media.");
  return false;
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.action === "add" && msg.url) {
    sendToIDM(msg.url, msg.filename || "");
  } else if (msg.action === "add-media" && msg.url) {
    sendMediaToIDM(msg.url, msg.filename, msg.referrer);
  }
});

chrome.storage.onChanged.addListener((changes) => {
  if (changes.capturedExtensions) {
    capturedExtensions = changes.capturedExtensions.newValue || DEFAULT_EXTENSIONS;
  }
  if (changes.extensionEnabled !== undefined) {
    extensionEnabled = changes.extensionEnabled.newValue;
  }
});

loadSettings();
