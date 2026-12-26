import os

CATEGORIES = {
    "Documents": [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
                  ".txt", ".rtf", ".odt", ".ods", ".odp", ".csv", ".md"],
    "Archives": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".zst",
                 ".iso", ".dmg", ".cab", ".tgz", ".tbz2"],
    "Images": [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg",
               ".ico", ".tiff", ".psd", ".ai", ".raw"],
    "Video": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm",
              ".m4v", ".mpg", ".mpeg", ".3gp"],
    "Audio": [".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a",
              ".opus"],
    "Programs": [".exe", ".msi", ".deb", ".rpm", ".appimage", ".dmg",
                 ".apk", ".jar", ".bat", ".sh"],
    "Torrents": [".torrent"],
    "Code": [".py", ".js", ".ts", ".html", ".css", ".cpp", ".c", ".h",
             ".java", ".rs", ".go", ".rb", ".php", ".swift", ".kt",
             ".sql", ".json", ".xml", ".yaml", ".yml", ".toml"],
    "Other": [],
}


def categorize(filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()
    for category, extensions in CATEGORIES.items():
        if ext in extensions:
            return category
    return "Other"


def icon_for_category(category: str) -> str:
    icons = {
        "Documents": "📄",
        "Archives": "📦",
        "Images": "🖼",
        "Video": "🎬",
        "Audio": "🎵",
        "Programs": "⚙",
        "Torrents": "🧲",
        "Code": "💻",
        "Other": "📁",
    }
    return icons.get(category, "📁")


def icon_for_filename(filename: str) -> str:
    return icon_for_category(categorize(filename))
