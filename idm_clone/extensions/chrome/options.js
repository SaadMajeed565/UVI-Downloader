const DEFAULTS = [
  ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".zst", ".iso",
  ".exe", ".msi", ".dmg", ".apk", ".deb", ".rpm", ".appimage",
  ".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a", ".opus",
  ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
  ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
  ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp",
  ".torrent",
  ".dll", ".so", ".dylib",
];

const ta = document.getElementById("extensions");
const tokenInput = document.getElementById("apiToken");
const saved = document.getElementById("saved");

function flashSaved() {
  saved.style.display = "inline";
  setTimeout(() => { saved.style.display = "none"; }, 2000);
}

chrome.storage.sync.get({ capturedExtensions: DEFAULTS, apiToken: "" }, (r) => {
  ta.value = r.capturedExtensions.join("\n");
  tokenInput.value = r.apiToken;
});

document.getElementById("save").addEventListener("click", () => {
  const exts = ta.value
    .split("\n")
    .map((s) => s.trim().toLowerCase())
    .filter((s) => s.startsWith("."));
  chrome.storage.sync.set(
    { capturedExtensions: exts, apiToken: tokenInput.value.trim() },
    flashSaved
  );
});

document.getElementById("reset").addEventListener("click", () => {
  ta.value = DEFAULTS.join("\n");
  chrome.storage.sync.set({ capturedExtensions: DEFAULTS }, flashSaved);
});

document.getElementById("copyPath").addEventListener("click", () => {
  const hint = document.querySelector("p.hint");
  const path = "~/.uvi/browser_token";
  hint.textContent = `Open this file and copy its contents into the field above: ${path}`;
  hint.style.color = "#2ea043";
});
