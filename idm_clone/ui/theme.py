"""Design tokens and stylesheet for the Qt UI.

The old Tk UI asked for "Segoe UI" on every font (ui/theme.py, pre-rewrite), which
does not exist on Linux -- fontconfig silently substituted Noto Sans, so the app
never rendered the type it was designed with. Everything here goes through
`resolve_font_family()` instead, which picks the first family actually present in
QFontDatabase.
"""

from PySide6.QtGui import QFont, QFontDatabase

# --------------------------------------------------------------------------
# Font
# --------------------------------------------------------------------------

# Ordered by preference. First family present on the machine wins.
FONT_PREFERENCE = (
    "Inter",
    "Inter Variable",
    "SF Pro Text",
    "Segoe UI Variable Text",
    "Segoe UI",
    "Ubuntu",
    "Cantarell",
    "Noto Sans",
    "DejaVu Sans",
    "Helvetica Neue",
    "Arial",
)

MONO_PREFERENCE = (
    "JetBrains Mono",
    "Cascadia Mono",
    "SF Mono",
    "Consolas",
    "Ubuntu Mono",
    "DejaVu Sans Mono",
    "Menlo",
    "Courier New",
)


def _first_available(preference, fallback):
    available = set(QFontDatabase.families())
    for family in preference:
        if family in available:
            return family
    return fallback


def resolve_font_family():
    return _first_available(FONT_PREFERENCE, QFont().defaultFamily())


def resolve_mono_family():
    return _first_available(MONO_PREFERENCE, resolve_font_family())


# --------------------------------------------------------------------------
# Spacing / radius scale
# --------------------------------------------------------------------------

SPACE = {
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "xl": 24,
    "xxl": 32,
}

RADIUS = {
    "sm": 6,
    "md": 8,
    "lg": 12,
    "pill": 999,
}

# --------------------------------------------------------------------------
# Palettes
# --------------------------------------------------------------------------

DARK = {
    "name": "dark",
    "bg": "#0f1115",
    "surface": "#161920",
    "surface_2": "#1c2029",
    "hover": "#232936",
    "border": "#252a35",
    "border_strong": "#333b4b",
    "text": "#e8ecf4",
    "text_muted": "#98a2b6",
    "text_dim": "#8b95ab",
    "accent": "#4d8dff",
    "accent_hover": "#6ba0ff",
    "accent_press": "#3a7aeb",
    "accent_soft": "#1b2a45",
    "success": "#2fbf5f",
    "warning": "#e3a008",
    "error": "#f85b60",
    "info": "#4d8dff",
    "track": "#242a36",
    "overlay": "#000000",
}

LIGHT = {
    "name": "light",
    "bg": "#f6f7f9",
    "surface": "#ffffff",
    "surface_2": "#f0f2f6",
    "hover": "#e6eaf0",
    "border": "#e3e7ee",
    "border_strong": "#ccd3dd",
    "text": "#11141a",
    "text_muted": "#4d566a",
    "text_dim": "#5e687a",
    "accent": "#2559c9",
    "accent_hover": "#1a4cb0",
    "accent_press": "#153f95",
    "accent_soft": "#e6efff",
    "success": "#107838",
    "warning": "#8f5c00",
    "error": "#c0272c",
    "info": "#2559c9",
    "track": "#e2e6ed",
    "overlay": "#000000",
}

PALETTES = {"dark": DARK, "light": LIGHT}

_ACTIVE = DARK


def palette():
    return _ACTIVE


def set_mode(mode):
    global _ACTIVE
    _ACTIVE = PALETTES.get(mode, DARK)
    return _ACTIVE


def c(key):
    return _ACTIVE[key]


# --------------------------------------------------------------------------
# Type scale
# --------------------------------------------------------------------------


class Fonts:
    def __init__(self):
        self.family = resolve_font_family()
        self.mono = resolve_mono_family()

    def _f(self, size, weight=QFont.Weight.Normal, mono=False):
        f = QFont(self.mono if mono else self.family)
        f.setPixelSize(size)
        f.setWeight(weight)
        f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        return f

    def title(self):
        return self._f(19, QFont.Weight.DemiBold)

    def heading(self):
        return self._f(15, QFont.Weight.DemiBold)

    def body(self):
        return self._f(13)

    def body_bold(self):
        return self._f(13, QFont.Weight.DemiBold)

    def small(self):
        return self._f(12)

    def small_bold(self):
        return self._f(12, QFont.Weight.DemiBold)

    def tiny(self):
        return self._f(11)

    def tiny_bold(self):
        return self._f(11, QFont.Weight.DemiBold)

    def num(self):
        return self._f(12, mono=True)

    def icon(self):
        return self._f(15)


# --------------------------------------------------------------------------
# Stylesheet
# --------------------------------------------------------------------------


def stylesheet(mode=None):
    p = set_mode(mode) if mode else _ACTIVE
    s = p["surface"]
    s2 = p["surface_2"]
    hov = p["hover"]
    bdr = p["border"]
    bdrs = p["border_strong"]
    txt = p["text"]
    mut = p["text_muted"]
    dim = p["text_dim"]
    acc = p["accent"]
    accs = p["accent_soft"]

    r_sm = RADIUS["sm"]
    r_md = RADIUS["md"]
    r_lg = RADIUS["lg"]

    return f"""
/* ---------- base ---------- */
QWidget {{
    background: {p["bg"]};
    color: {txt};
}}
QMainWindow, QDialog {{ background: {p["bg"]}; }}
QToolTip {{
    background: {s2};
    color: {txt};
    border: 1px solid {bdrs};
    border-radius: {r_sm}px;
    padding: 5px 8px;
}}

/* ---------- surfaces ---------- */
#Card, #Sidebar, #StatusBar, #Toolbar, #BatchBar {{
    background: {s};
    border: 1px solid {bdr};
    border-radius: {r_lg}px;
}}
#Sidebar, #StatusBar, #Toolbar, #BatchBar {{
    border-top: none;
    border-left: none;
    border-right: none;
    border-radius: 0px;
}}
#Sidebar {{ background: {p["bg"]}; border-right: 1px solid {bdr}; }}
#Toolbar {{ background: {p["bg"]}; border-bottom: 1px solid {bdr}; }}
#StatusBar {{ background: {p["bg"]}; border-top: 1px solid {bdr}; }}
#BatchBar {{ background: {accs}; border-top: 1px solid {bdr}; }}
#DialogBody {{ background: {p["bg"]}; }}

/* ---------- text ---------- */
QLabel {{ background: transparent; color: {txt}; }}
#H1 {{ font-size: 19px; font-weight: 600; }}
#H2 {{ font-size: 15px; font-weight: 600; }}
#Muted {{ color: {mut}; }}
#Dim {{ color: {dim}; }}
#SectionLabel {{
    color: {dim};
    font-size: 11px;
    font-weight: 600;
}}
#ErrorText {{ color: {p["error"]}; }}
#SuccessText {{ color: {p["success"]}; }}

/* ---------- buttons ---------- */
QPushButton {{
    background: {s2};
    color: {txt};
    border: 1px solid {bdr};
    border-radius: {r_md}px;
    padding: 7px 14px;
    font-size: 13px;
}}
QPushButton:hover {{ background: {hov}; border-color: {bdrs}; }}
QPushButton:pressed {{ background: {p["surface_2"]}; }}
QPushButton:disabled {{ color: {dim}; background: {s2}; border-color: {bdr}; }}
QPushButton:focus {{ outline: none; }}

QPushButton#Primary {{
    background: {acc};
    color: #ffffff;
    border: 1px solid {acc};
    font-weight: 600;
}}
QPushButton#Primary:hover {{ background: {p["accent_hover"]}; border-color: {p["accent_hover"]}; }}
QPushButton#Primary:pressed {{ background: {p["accent_press"]}; }}
QPushButton#Primary:disabled {{ background: {bdr}; border-color: {bdr}; color: {dim}; }}

QPushButton#Ghost {{
    background: transparent;
    border: 1px solid transparent;
    color: {mut};
    padding: 6px 10px;
}}
QPushButton#Ghost:hover {{ background: {hov}; color: {txt}; }}
QPushButton#Ghost:checked {{
    background: {accs};
    color: {acc};
}}

QPushButton#Danger:hover {{ background: {p["error"]}; color: #ffffff; border-color: {p["error"]}; }}

QPushButton#IconButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {r_sm}px;
    padding: 3px;
}}
QPushButton#IconButton:hover {{ background: {hov}; }}

/* ---------- inputs ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {s2};
    color: {txt};
    border: 1px solid {bdr};
    border-radius: {r_md}px;
    padding: 7px 10px;
    selection-background-color: {acc};
    selection-color: #ffffff;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border-color: {acc};
    background: {s};
}}
QLineEdit:disabled {{ color: {dim}; }}
QLineEdit#Search {{ padding-left: 30px; }}

QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{
    image: none;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {mut};
    margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    background: {s};
    border: 1px solid {bdrs};
    border-radius: {r_md}px;
    padding: 6px;
    selection-background-color: {accs};
    selection-color: {acc};
    outline: none;
}}
QComboBox QAbstractItemView::item {{
    color: {txt};
}}
QComboBox QAbstractItemView::item:hover {{
    background: {s2};
    color: {txt};
}}
QComboBox QAbstractItemView::item:selected {{
    background: {accs};
    color: {acc};
}}

QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {{ width: 0px; border: none; }}

/* ---------- checkboxes / radios ---------- */
QCheckBox, QRadioButton {{ spacing: 8px; color: {txt}; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px; height: 16px;
    border: 1px solid {bdrs};
    background: {s2};
}}
QCheckBox::indicator {{ border-radius: 5px; }}
QRadioButton::indicator {{ border-radius: 9px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {acc}; }}
QCheckBox::indicator:checked {{
    background: {acc};
    border-color: {acc};
    image: none;
}}
QRadioButton::indicator:checked {{
    background: {acc};
    border: 4px solid {s2};
    outline: 1px solid {acc};
}}
QCheckBox:disabled, QRadioButton:disabled {{ color: {dim}; }}

/* ---------- switches ---------- */
QCheckBox#Switch::indicator {{
    width: 34px; height: 19px; border-radius: 10px;
    background: {bdr}; border: none;
}}
QCheckBox#Switch::indicator:checked {{ background: {acc}; }}
QCheckBox#Switch::indicator:disabled {{ background: {bdr}; }}

/* ---------- lists / views ---------- */
QListView {{
    background: transparent;
    border: none;
    outline: none;
}}
QListView::item {{ border: none; }}
QTreeView, QTableView {{
    background: {s};
    alternate-background-color: {s2};
    border: 1px solid {bdr};
    border-radius: {r_md}px;
    gridline-color: {bdr};
    selection-background-color: {accs};
    selection-color: {txt};
    outline: none;
}}
QTreeView::item, QTableView::item {{ padding: 6px; border: none; }}
QTreeView::item:hover, QTableView::item:hover {{ background: {hov}; }}
QTreeView::item:selected, QTableView::item:selected {{ background: {accs}; color: {txt}; }}
QHeaderView::section {{
    background: {s};
    color: {dim};
    border: none;
    border-bottom: 1px solid {bdr};
    padding: 8px 10px;
    font-size: 11px;
    font-weight: 600;
}}

/* ---------- scrollbars ---------- */
QScrollBar:vertical {{
    background: transparent; width: 10px; margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {bdr}; border-radius: 4px; min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{ background: {bdrs}; }}
QScrollBar:horizontal {{
    background: transparent; height: 10px; margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {bdr}; border-radius: 4px; min-width: 32px;
}}
QScrollBar::handle:horizontal:hover {{ background: {bdrs}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0px; width: 0px; border: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

/* ---------- tabs ---------- */
QTabWidget::pane {{
    background: {p["bg"]};
    border: 1px solid {bdr};
    border-radius: {r_md}px;
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {mut};
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 16px;
    margin-right: 2px;
    font-size: 13px;
}}
QTabBar::tab:hover {{ color: {txt}; }}
QTabBar::tab:selected {{
    color: {acc};
    border-bottom: 2px solid {acc};
    font-weight: 600;
}}

/* ---------- progress ---------- */
QProgressBar {{
    background: {p["track"]};
    border: none;
    border-radius: 3px;
    height: 6px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{ background: {acc}; border-radius: 3px; }}

/* ---------- misc ---------- */
QMenu {{
    background: {s};
    border: 1px solid {bdrs};
    border-radius: {r_md}px;
    padding: 5px;
}}
QMenu::item {{
    padding: 7px 26px 7px 12px;
    border-radius: {r_sm}px;
    color: {txt};
    font-size: 13px;
}}
QMenu::item:selected {{ background: {accs}; color: {acc}; }}
QMenu::item:disabled {{ color: {dim}; }}
QMenu::separator {{ height: 1px; background: {bdr}; margin: 5px 8px; }}

QFrame#Divider {{ background: {bdr}; max-height: 1px; border: none; }}

QSplitter::handle {{ background: {bdr}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
"""
