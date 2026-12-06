"""Shared desktop styling, after the LearnAble lecturer web app (default contrast theme).

Tokens come from learnable.site `:root,[data-contrast=default]`, converted from oklch to sRGB.
"""
PRIMARY = "#dc551f"          # --primary (brand-500)
PRIMARY_HOVER = "#c0491a"    # --primary-hover / --ring (brand-600)
FOREGROUND = "#020618"       # slate-950
MUTED_FOREGROUND = "#45556c" # slate-600
MUTED = "#f1f5f9"            # slate-100 panel background
BORDER = "#cad5e2"           # slate-300
INPUT = "#e2e8f0"            # slate-200
CARD_RING = "#e5e6e8"        # foreground at 10% on white
WARNING = ("#fef9c2", "#733e0a")      # --warning / --warning-foreground (yellow-100/900)
DESTRUCTIVE = ("#ffe2e2", "#c10007")  # red-100 / red-700
SUCCESS = ("#dcfce7", "#0d542b")      # --success / --success-foreground (green-100/900)
INFO = ("#dbeafe", "#1c398e")         # --info / --info-foreground (blue-100/900)

STYLE = f"""
QDialog {{ background: white; }}
QWidget {{ font-family: 'Inter', 'Segoe UI', sans-serif; font-size: 10pt; color: {FOREGROUND}; }}
QLabel {{ background: transparent; }}
QLabel#brand {{ color: {PRIMARY}; font-size: 10pt; font-weight: 800; letter-spacing: 0.5px; }}
QLabel#title {{ color: {PRIMARY}; font-size: 17pt; font-weight: 700; }}
QLabel#description, QLabel#hint {{ color: {MUTED_FOREGROUND}; }}
QLabel#cardTitle {{ color: {PRIMARY}; font-size: 14pt; font-weight: 800; }}
QLabel#fieldLabel {{ font-weight: 600; }}
QLabel#panelTitle {{ font-weight: 700; }}
QFrame#card {{ background: white; border: 1px solid {CARD_RING}; border-radius: 12px; }}
QFrame#panel {{ background: {MUTED}; border: none; border-radius: 12px; }}
QFrame#divider {{ background: {INPUT}; border: none; max-height: 1px; }}
QLineEdit, QComboBox {{ background: white; border: 1px solid {INPUT}; border-radius: 6px;
    padding: 7px 10px; min-height: 20px; selection-background-color: {PRIMARY}; }}
QLineEdit:hover, QComboBox:hover {{ border-color: {BORDER}; }}
QLineEdit:focus, QComboBox:focus {{ border: 2px solid {PRIMARY_HOVER}; padding: 6px 9px; }}
QComboBox QAbstractItemView {{ background: white; border: 1px solid {BORDER};
    selection-background-color: {MUTED}; selection-color: {FOREGROUND}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {BORDER}; border-radius: 4px; background: white; }}
QCheckBox::indicator:checked {{ background: {PRIMARY}; border-color: {PRIMARY}; }}
QPushButton {{ background: white; border: 1px solid {BORDER}; border-radius: 4px;
    padding: 8px 14px; font-weight: 500; }}
QPushButton:hover {{ background: {MUTED}; }}
QPushButton:pressed {{ background: {INPUT}; }}
QPushButton:focus {{ border: 2px solid {PRIMARY_HOVER}; padding: 7px 13px; }}
QPushButton#primary {{ background: {PRIMARY}; color: white; border-color: {PRIMARY}; font-weight: 600; }}
QPushButton#primary:hover {{ background: {PRIMARY_HOVER}; border-color: {PRIMARY_HOVER}; }}
QPushButton#primary:pressed {{ background: #a63e15; }}
QPushButton#primary:focus {{ border: 2px solid {FOREGROUND}; }}
QPushButton#advancedToggle {{ background: transparent; border: none; color: {PRIMARY};
    font-weight: 600; text-align: left; padding: 4px 0; }}
QPushButton#advancedToggle:hover {{ color: {PRIMARY_HOVER}; text-decoration: underline; }}
QPushButton#advancedToggle:focus {{ border: none; text-decoration: underline; }}
QTableWidget {{ background: white; border: 1px solid {CARD_RING}; border-radius: 12px;
    gridline-color: transparent; selection-background-color: {MUTED}; selection-color: {FOREGROUND};
    alternate-background-color: #f8fafc; }}
QHeaderView::section {{ background: white; color: {MUTED_FOREGROUND}; font-weight: 600; border: none;
    border-bottom: 1px solid {INPUT}; padding: 8px; }}
"""
