# -*- coding: utf-8 -*-
"""礼物贴图生成器（可拖拽排序版）
左：信息设置（可拖动排序）
右上：透明画布（图可拖动定位）
右下：导出透明底 PNG
"""

import json
import os
import time

from PySide6.QtCore import Qt, QSize, QTimer, QPoint, QRect, QRectF, Signal, QEventLoop
from PySide6.QtGui import (QIcon, QPixmap, QImage, QColor, QPainter, QPen, QFont,
                             QFontDatabase, QPainterPath, QFontMetricsF)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QLineEdit, QPushButton, QListWidget, QListWidgetItem, QFileDialog,
    QGroupBox, QSpinBox, QComboBox, QColorDialog, QMessageBox, QSplitter,
    QScrollArea, QFrame, QAbstractItemView, QToolButton, QMenu, QDialog,
    QDialogButtonBox, QFormLayout, QDoubleSpinBox, QSizePolicy, QInputDialog, QSlider,
    QCheckBox,
)


import sys as _sys

APP_VERSION = "1.0.0"
APP_NAME = "幸子贴贴礼物单"

if getattr(_sys, "frozen", False):
    # 打包成 exe：资源跟 exe 同目录（方便用户换字体、看图标）
    APP_DIR = os.path.dirname(os.path.abspath(_sys.executable))
    _BUNDLE_DIR = getattr(_sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    _BUNDLE_DIR = APP_DIR


def _res(name):
    """找资源：先找 exe 同目录（用户可替换），再找打包内部"""
    p = os.path.join(APP_DIR, name)
    if os.path.isfile(p):
        return p
    return os.path.join(_BUNDLE_DIR, name)

# ---------------- 站酷快乐体 ----------------
FONT_FILE = _res("站酷快乐体.ttf")
FONT_NAME = "站酷快乐体2016修订版"

_font_ready = False
_font_families = []


def ensure_font_installed():
    """把项目里的字体注册给 Qt（当前进程生效，不动系统字体目录）"""
    global _font_ready
    if _font_ready:
        return
    _font_ready = True
    if not os.path.isfile(FONT_FILE):
        return
    from PySide6.QtGui import QFontDatabase
    if FONT_NAME in QFontDatabase.families():
        return
    fid = QFontDatabase.addApplicationFont(FONT_FILE)
    fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    for f in fams:
        if f:
            _font_families.append(f)

SCENES_FILE = os.path.join(APP_DIR, "scenes.json")
DEFAULT_SCENE = "默认场景"
TEXT_STYLE = {
    "size": 34,          # 字号（相对行高会再缩放）
    "fill": "#FFFFFF",
    "outline": "#2D2328",
    "outline_w": 4,      # 0 = 不描边
    "align": "image",    # image=贴在图片右侧  center=整张居中  left=画布左边
    "padding": 10,       # 贴图时离图片多少像素
    "auto_crop": True,   # 自动裁掉右侧/下方空白
    "row_gap": 1.05,      # 行间距倍数（1 = 贴合，>1 更松）默认最小间距
    "use_all": True,     # 整个菜单统一用这套
}

MIME = "application/x-gift-entry"
PAD_X = 10.0   # 图片离框左边的固定留白（逻辑像素），与画布宽无关
FONT_PX = 30.0  # 字号基准：TEXT_STYLE["size"]=34 时对应 30 像素字（与图片大小完全无关）


def font_px(scale=1.0):
    """字号（像素）= 独立字号设置 × 导出/屏幕缩放，不跟图片高挂钩"""
    return max(8.0, FONT_PX * (float(TEXT_STYLE.get("size", 34)) / 34.0) * scale)


# ---------------- 图片工具 ----------------

def trim_transparent(path):
    from PIL import Image
    img = Image.open(path).convert("RGBA")
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
        img.save(path)
    return path


def load_gift_db():
    for name in ("gifts_all.json", "gifts.json"):
        p = _res(name)
        try:
            if os.path.isfile(p):
                data = json.load(open(p, encoding="utf-8"))
                if isinstance(data, list) and data:
                    # 图标路径统一成相对路径，换电脑/换目录都能用
                    for e in data:
                        ic = e.get("icon") or ""
                        if ic and not os.path.isabs(ic):
                            e["icon"] = os.path.join(APP_DIR, ic.replace("/", os.sep))
                        elif ic and not os.path.isfile(ic):
                            # 绝对路径失效时，回退到同目录 icons/
                            cand = os.path.join(APP_DIR, "icons", os.path.basename(ic))
                            if os.path.isfile(cand):
                                e["icon"] = cand
                    return data
        except Exception:
            continue
    return []


GIFTS = load_gift_db()


def gift_icon(g):
    for k in ("icon", "image", "png", "webp"):
        v = (g.get(k) or "").strip()
        if v and os.path.isfile(v):
            return v
    return ""


# ---------------- 可拖拽排序的列表 ----------------
ROW_BASE = ("EntryRow{background:#FFFFFF;border:2px solid #FAE6EF;border-radius:12px;}")
ROW_HOVER = ("EntryRow{background:#FFF6FA;border:2px solid #F5B8D0;border-radius:12px;}")


class SortList(QListWidget):
    reordered = Signal()

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setIconSize(QSize(34, 34))
        self.setStyleSheet("""
            QListWidget{background:transparent;border:none;outline:none;}
            QListWidget::item{padding:6px 4px;border-radius:8px;}
            QListWidget::item:selected{background:#FDE9F1;color:#8E3D5D;}
            QListWidget::item:hover{background:#FFF6FA;}
        """)

    def dropEvent(self, ev):
        super().dropEvent(ev)
        self.reordered.emit()


class EntryRow(QWidget):
    """素材列表里的一行：图 + 文字 + 修/删/排"""

    def enterEvent(self, e):
        self.setStyleSheet(ROW_HOVER)

    def leaveEvent(self, e):
        self.setStyleSheet(ROW_BASE)

    def mousePressEvent(self, ev):
        self.win.select_index(self.idx)
        super().mousePressEvent(ev)

    def __init__(self, win, idx, entry):
        super().__init__()
        self.setObjectName("EntryRow")
        self.setStyleSheet(ROW_BASE)
        self.win = win
        self.idx = idx
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(8)

        thumb = QLabel()
        thumb.setFixedSize(34, 34)
        thumb.setAlignment(Qt.AlignCenter)
        thumb.setStyleSheet("background:#FFF;border:1px solid #F3E3EA;border-radius:8px;")
        p = entry.get("image") or ""
        if p and os.path.isfile(p):
            pm = QPixmap(p)
            if not pm.isNull():
                thumb.setPixmap(pm.scaled(30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(thumb)

        col = QVBoxLayout()
        col.setSpacing(0)
        l1 = QLabel(entry.get("line1") or "text")
        l1.setStyleSheet("font-weight:bold;font-size:14px;color:#2B2227;")
        l2 = QLabel(entry.get("line2") or "")
        l2.setStyleSheet("font-size:12px;color:#A28F9A;")
        col.addWidget(l1)
        if entry.get("line2"):
            col.addWidget(l2)
        lay.addLayout(col, 1)

        for txt, fn in (("修改", lambda: win.edit_entry(self.idx)),
                        ("删除", lambda: win.delete_entry(self.idx)),
                        ("排序", lambda: win.sort_menu(self.idx, self))):
            b = QToolButton()
            b.setText(txt)
            b.setStyleSheet("QToolButton{border:none;color:#C08FA6;font-size:12px;"
                            "background:transparent;padding:2px 4px;}"
                            "QToolButton:hover{color:#B05A7E;text-decoration:underline;}")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            lay.addWidget(b)
        grip = QLabel("⣿")
        grip.setStyleSheet("color:#D8C8D2;font-size:14px;")
        grip.setToolTip("按住这里拖动排序")
        lay.addWidget(grip)


class EntryItem(QListWidgetItem):
    def __init__(self, entry):
        super().__init__()
        self.entry = entry
        self.setText(entry.get("line1") or "text")
        p = entry.get("image") or ""
        if p and os.path.isfile(p):
            self.setIcon(QIcon(p))
        self.setSizeHint(QSize(0, 48))
        self.setFlags(self.flags() | Qt.ItemFlag.ItemIsDragEnabled)


# ---------------- 文字设置 ----------------
def _is_light(hex_color):
    """颜色够亮返回 True，用来决定按钮文字用深色还是白色"""
    try:
        c = QColor(hex_color)
        return (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) > 150
    except Exception:
        return True


class TextStyleDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("文字设置（整张菜单统一）")
        self.resize(460, 340)
        st = TEXT_STYLE
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.size = QSpinBox()
        self.size.setRange(8, 200)
        self.size.setValue(int(st["size"]))
        form.addRow("字号", self.size)

        def color_row(key, label, with_picker=True):
            box = QHBoxLayout()
            btn = QPushButton("点击选颜色")
            btn.setFixedHeight(30)
            btn.setCursor(Qt.PointingHandCursor)
            h = st[key]
            btn.setProperty("hex", h)
            btn.setStyleSheet(
                f"background:{h};border:1px solid #D6C2CC;border-radius:8px;"
                f"color:{'#4A3A42' if _is_light(h) else '#FFFFFF'};font-weight:bold;")
            btn.clicked.connect(lambda: self.pick_color(key, btn))
            box.addWidget(btn, 1)
            w = QWidget()
            w.setLayout(box)
            form.addRow(label, w)
            return btn

        self.fill_btn = color_row("fill", "文字颜色")
        self.out_btn = color_row("outline", "轮廓颜色")

        self.width = QSpinBox()
        self.width.setRange(0, 40)
        self.width.setValue(int(st["outline_w"]))
        self.width.setSuffix(" px")
        self.width.setToolTip("0 = 不描边")
        form.addRow("轮廓大小", self.width)

        self.preview = QLabel("12312321  预览")
        self.preview.setFixedHeight(70)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#F1F1F1;border-radius:8px;")
        form.addRow("预览", self.preview)
        lay.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("应用")
        bb.button(QDialogButtonBox.Cancel).setText("取消")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        for w in (self.size, self.width):
            w.valueChanged.connect(self.refresh_preview)

        self.refresh_preview()

    def _cur(self, key, btn):
        return btn.property("hex") or TEXT_STYLE[key]

    def pick_color(self, key, btn):
        c = QColorDialog(QColor(self._cur(key, btn)), self)
        c.setWindowTitle("选颜色")
        c.setOption(QColorDialog.DontUseNativeDialog, True)
        c.setOption(QColorDialog.ShowAlphaChannel, False)
        ok = c.exec()
        col = c.selectedColor() if ok == QDialog.Accepted else None
        c.deleteLater()
        if col is not None and col.isValid():
            h = col.name()
            btn.setProperty("hex", h)
            btn.setStyleSheet(
                f"background:{h};border:1px solid #D6C2CC;border-radius:8px;"
                f"color:{'#4A3A42' if _is_light(h) else '#FFFFFF'};font-weight:bold;")
            self.refresh_preview()

    def refresh_preview(self):
        fill = self._cur("fill", self.fill_btn)
        out = self._cur("outline", self.out_btn)
        w = self.width.value()
        self.preview.setText("12312321  站酷快乐体")
        css = (f"color:{fill};font-weight:bold;"
               f"font-family:'{FONT_NAME}';font-size:{max(12, self.size.value())}px;")
        if w > 0:
            # 用多层文字阴影模拟描边
            s1 = "".join(f"{dx}px {dy}px 0 {out}," for dx in (-w, 0, w) for dy in (-w, 0, w)
                         if not (dx == 0 and dy == 0))
            css += f"text-shadow:{s1[:-1]};"
        self.preview.setStyleSheet("background:#F1F1F1;border-radius:8px;" + css)

    def accept(self):
        TEXT_STYLE["size"] = self.size.value()
        TEXT_STYLE["fill"] = self._cur("fill", self.fill_btn)
        TEXT_STYLE["outline"] = self._cur("outline", self.out_btn)
        TEXT_STYLE["outline_w"] = self.width.value()
        super().accept()


# ---------------- 屏幕取色 ----------------
class PickColorDialog(QDialog):
    """全屏取色：点哪取哪，Esc 取消（2026-12-04 重写：修鼠标收不到 + 高分屏坐标偏移）"""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.picked = None
        self.setCursor(Qt.CrossCursor)
        scr = QApplication.primaryScreen()
        self.setGeometry(scr.geometry())
        # 按屏幕实际物理像素存，点选时做比例换算
        self.pix = scr.grabWindow(0).toImage()
        self._dpr = float(self.pix.devicePixelRatio()) or 1.0

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(ev)

    def mousePressEvent(self, ev):
        p = ev.position().toPoint()
        # 高 DPI 下窗口坐标 × dpr = 截图坐标
        x = int(p.x() * self._dpr)
        y = int(p.y() * self._dpr)
        x = max(0, min(x, self.pix.width() - 1))
        y = max(0, min(y, self.pix.height() - 1))
        color = self.pix.pixelColor(x, y)
        self.picked = color.name()
        self.accept()

    def mouseReleaseEvent(self, ev):
        # 有些环境按下不给，抬起才给
        if self.picked is None:
            self.mousePressEvent(ev)

    def closeEvent(self, ev):
        # 确保关干净：释放截图内存
        try:
            self.pix = QImage()
        except Exception:
            pass
        super().closeEvent(ev)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.drawImage(0, 0, self.pix)
        p.setPen(QColor(0, 0, 0))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        # 提示语，让人知道现在在取色模式
        p.setRenderHint(QPainter.Antialiasing, True)
        msg = "点哪里取哪里 · 右键 / Esc 取消"
        f = QFont()
        f.setPixelSize(22)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(msg)
        box = QRect((self.width() - tw) // 2 - 24, self.height() - 110, tw + 48, 56)
        p.setBrush(QColor(0, 0, 0, 190))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(box, 12, 12)
        p.setPen(QColor(255, 255, 255))
        p.drawText(box, Qt.AlignCenter, msg)
        p.end()

    def contextMenuEvent(self, ev):
        self.reject()


# ---------------- 画布 ----------------
class Canvas(QWidget):
    """透明画布：条目各自有选框，拖角等比缩放，拖图移动"""

    HANDLE = 8  # 控制点半径（像素）

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setMinimumSize(320, 240)
        self.dragging = None     # 拖动整张菜单
        self.drag_off = QPoint()
        self.content_zoom = 1.0  # 整张菜单缩放
        self.content_pan = QPoint(0, 0)  # 整张菜单平移（旧，保留兼容）
        self.win.content_x = 0.0         # 内容在画布内的位置（逻辑像素，导出同口径）
        self.win.content_y = 0.0
        self.scaling = None      # 拖角：叠加缩放
        self.scale_start = None
        self.scale_h0 = 1.0
        self._drag_pos0 = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(240, 200)

    # ---- 视图映射 ----
    def _fit_zoom(self):
        cw = max(60, self.win.s_w.value())
        ch = max(60, self.win.s_h.value())
        z = min((self.width() - 24) / cw, (self.height() - 24) / ch)
        return max(0.05, z)

    def sizeHint(self):
        cw = max(60, self.win.s_w.value())
        ch = max(60, self.win.s_h.value())
        return QSize(int(cw) + 24, int(ch) + 24)

    def heightForWidth(self, w):
        cw = max(60, self.win.s_w.value())
        ch = max(60, self.win.s_h.value())
        return int((w - 24) * ch / cw) + 24

    def hasHeightForWidth(self):
        return True

    def _scale(self):
        return self._fit_zoom()

    def _origin(self):
        """画布矩形在组件里的位置（居中），内容位置不在这里，在 content_x/y"""
        k = self._scale()
        cw = self.win.s_w.value() * k
        ch = self.win.s_h.value() * k
        return ((self.width() - cw) / 2, (self.height() - ch) / 2, cw, ch)

    def _row_h(self):
        """屏幕像素下的图高"""
        return self.win.img_h_logical() * self._scale()

    def _text_width(self, idx, th):
        e = self.win.entries[idx]
        line = str(e.get("line1") or "").strip()
        if not line:
            return 0
        st = self.win.text_style()
        # 屏幕像素字号 = 基准字号 × 清晰度倍率
        fs = max(4, int(round(font_px() * self._scale())))
        f = QFont(FONT_NAME)
        f.setPixelSize(fs)
        f.setBold(True)
        fm = QFontMetricsF(f)
        return fm.horizontalAdvance(line) + st["outline_w"] * 2 + 6


    def _rect_for(self, idx):
        """返回 (x, y, w, h, pixmap)，w/h 含该条目的缩放系数"""
        e = self.win.entries[idx]
        p = e.get("image") or ""
        if not p or not os.path.isfile(p):
            return None
        pm = QPixmap(p)
        if pm.isNull():
            return None
        ox, oy, cw, ch = self._origin()
        base_h = self._row_h()
        zoom = float(e.get("zoom", 1.0))
        th = base_h * zoom
        tw = pm.width() * (th / pm.height()) if pm.height() else th
        x = ox + PAD_X * self._scale()
        y = oy + e.get("y", 0.04) * ch
        tw_total = tw + self._text_width(idx, th) + 10
        return (x, y, tw_total, th, pm, tw)

    def _handles(self, rect):
        x, y, w, h = rect
        return {
            "tl": QPoint(int(x), int(y)),
            "tr": QPoint(int(x + w), int(y)),
            "bl": QPoint(int(x), int(y + h)),
            "br": QPoint(int(x + w), int(y + h)),
        }

    # ---- 绘制：1:1 离屏渲染后整体缩放，比例绝不走样 ----
    PREVIEW_SUPERSAMPLE = 4  # 预览按 4 倍渲染，缩小后更清晰

    def _render_menu(self):
        """按内容真实逻辑尺寸渲染（不限于画布），屏幕缩放交给 drawPixmap（超采样保证清晰）"""
        cbw, cbh = self.win.content_bounds()
        lw = max(1, int(round(cbw)))
        lh = max(1, int(round(cbh)))
        ox, oy, cw, ch = self._canvas_rect()
        # 屏幕放大倍率（>=1 时多渲染一点避免糊）
        k = max(1.0, min(4.0, max(cw / max(1.0, cbw), ch / max(1.0, cbh))))
        w = max(1, int(round(lw * k)))
        h = max(1, int(round(lh * k)))
        pm = QPixmap(w, h)
        pm.fill(Qt.transparent)
        pt = QPainter(pm)
        pt.setRenderHint(QPainter.Antialiasing, True)
        pt.setRenderHint(QPainter.SmoothPixmapTransform, True)
        pt.setRenderHint(QPainter.TextAntialiasing, True)
        self._paint_menu(pt, w, h, k)
        pt.end()
        return pm

    def _paint_menu(self, pt, W, H, k=1.0):
        """在 W×H 坐标系里画内容（图标+文字）。
        内容大小只看「图片缩放」滑杆，与框/画布无关。
        位置：以画布左上为原点，内容整体上下居中于画布。
        k = 屏幕/导出清晰度倍率"""
        n = max(1, len(self.win.entries))
        content, gap_v, ys = self.win.row_layout()
        row_h = content
        s = self.win.layout_scale()   # 与 row_layout 同口径，不重复乘
        pad = PAD_X * s
        # 每行按自己的图标高排（与 row_layout 同口径）
        ih = self.win.img_h_logical()
        off_y = 0.0
        for i in range(n):
            e = self.win.entries[i]
            path = e.get("image") or ""
            if not path or not os.path.isfile(path):
                continue
            pic = QPixmap(path)
            if pic.isNull():
                continue
            th = ih * float(e.get("zoom", 1.0))
            tw = pic.width() * (th / pic.height()) if pic.height() else th
            x = pad + float(e.get("x", 0.0)) * s
            y = off_y + ys[i]
            pt.drawPixmap(int(x * k), int(y * k), int(tw * k), int(th * k), pic)
            self._paint_entry_text(pt, i, (x + tw + 10 * s) * k, y * k, th * k, th * k, k, s)

    def _paint_entry_text(self, pt, i, x, y, th, row_h, k=1.0, s=1.0):
        e = self.win.entries[i]
        line = str(e.get("line1") or "").strip()
        if not line:
            return
        st = self.win.text_style()
        ks = k * s
        fs = max(4, int(round(font_px() * ks)))   # 字号 = 基准字号 × 画缩放 × 清晰度
        f = QFont(FONT_NAME)
        f.setPixelSize(fs)
        f.setBold(True)
        pt.setFont(f)
        ty = y + th / 2 + fs * 0.36
        path = QPainterPath()
        path.addText(x, ty, f, line)
        if st["outline_w"] > 0:
            pen = QPen(QColor(st["outline"]))
            pen.setWidthF(max(0.5, float(st["outline_w"]) * ks))
            pen.setJoinStyle(Qt.RoundJoin)
            pt.strokePath(path, pen)
        pt.fillPath(path, QColor(st["fill"]))

    def paintEvent(self, ev):
        pt = QPainter(self)
        pt.setRenderHint(QPainter.SmoothPixmapTransform, True)
        # 棋盘格背景
        sgrid = 20
        for yy in range(0, self.height(), sgrid):
            for xx in range(0, self.width(), sgrid):
                c = QColor(233, 233, 233) if ((xx // sgrid) + (yy // sgrid)) % 2 == 0 else QColor(251, 251, 251)
                pt.fillRect(xx, yy, sgrid, sgrid, c)

        if not self.win.entries:
            pt.setPen(QColor(178, 166, 174))
            f = QFont()
            f.setPixelSize(14)
            pt.setFont(f)
            pt.drawText(self.rect(), Qt.AlignCenter, "点左边「＋ 添加素材」开始")
            pt.end()
            return

        # ---------- 三层：画布 / 内容 / 框 ----------
        cbx, cby, cbw, cbh = self._canvas_rect()
        ox, oy, cw, ch = self._menu_rect()
        menu = self._render_menu()
        pt.setRenderHint(QPainter.SmoothPixmapTransform, True)

        # 1) 内容：按内容位置 content_x/y 贴到画布上（导出同口径）
        pt.save()
        cbw_c, cbh_c = self.win.content_bounds()
        kk = self._scale()
        cx = cbx + float(getattr(self.win, "content_x", 0.0)) * kk
        cy = cby + float(getattr(self.win, "content_y", 0.0)) * kk
        pt.drawPixmap(QRectF(cx, cy, float(cbw_c) * kk, float(cbh_c) * kk), menu,
                      QRectF(0, 0, float(menu.width()), float(menu.height())))
        pt.restore()

        # 2) 框：直接按真实坐标画，不受画布边缘裁剪，可以超出去
        rect = QRectF(float(ox), float(oy), float(cw), float(ch))
        pt.setPen(QPen(QColor(120, 160, 210), 1.4, Qt.DashLine))
        pt.setBrush(Qt.NoBrush)
        pt.drawRect(rect)
        pt.setPen(QPen(QColor(120, 160, 210), 1.4))
        pt.setBrush(QColor(255, 255, 255))
        l, t, r, b = ox, oy, ox + cw, oy + ch
        mx, my = ox + cw / 2.0, oy + ch / 2.0
        for px, py in ((l, t), (mx, t), (r, t), (l, my), (r, my), (l, b), (mx, b), (r, b)):
            pt.drawRect(QRect(int(px) - self.HANDLE // 2, int(py) - self.HANDLE // 2,
                              self.HANDLE, self.HANDLE))
        pt.setPen(QColor(150, 140, 148))
        f = QFont()
        f.setPixelSize(11)
        pt.setFont(f)
        pt.drawText(int(ox), max(12, int(oy) - 6),
                    "拖控制点缩放 · 拖内容平移")
        pt.end()


    def _canvas_rect(self):
        """画布矩形 = s_w x s_h x 预览缩放 = 导出图的范围"""
        ox, oy, cw, ch = self._origin()
        k = self._scale()
        return ox, oy, max(1.0, float(self.win.s_w.value()) * k), max(1.0, float(self.win.s_h.value()) * k)

    def _menu_rect(self):
        """框 = 内容的实时外边界（自适应），位置永远钉在内容左上角。
        内容涨框就涨、内容缩框就缩，永远吸附在内容上（2026-12-04 定音）"""
        ox, oy, cw, ch = self._canvas_rect()
        k = self._scale()
        cbw, cbh = self.win.content_bounds()   # 每次都从内容重新算
        bw = max(20.0, float(cbw) * k)
        bh = max(20.0, float(cbh) * k)
        # 位置随内容在画布内的摆放走
        bx = ox + float(getattr(self.win, "content_x", 0.0)) * k
        by = oy + float(getattr(self.win, "content_y", 0.0)) * k
        # 顺手把左侧显示框刷成真实框尺寸（只读）
        try:
            self.win.s_box_w.blockSignals(True)
            self.win.s_box_h.blockSignals(True)
            self.win.s_box_w.setValue(int(round(cbw)))
            self.win.s_box_h.setValue(int(round(cbh)))
            self.win.s_box_w.blockSignals(False)
            self.win.s_box_h.blockSignals(False)
        except Exception:
            pass
        return bx, by, bw, bh

    def _hit_handle(self, pos):
        """八个控制点：四角 + 四边中点"""
        ox, oy, cw, ch = self._menu_rect()
        mx, my = ox + cw / 2.0, oy + ch / 2.0
        pts = {
            "tl": QPoint(int(ox), int(oy)),
            "tc": QPoint(int(mx), int(oy)),
            "tr": QPoint(int(ox + cw), int(oy)),
            "ml": QPoint(int(ox), int(my)),
            "mr": QPoint(int(ox + cw), int(my)),
            "bl": QPoint(int(ox), int(oy + ch)),
            "bc": QPoint(int(mx), int(oy + ch)),
            "br": QPoint(int(ox + cw), int(oy + ch)),
        }
        for name, p in pts.items():
            if (pos - p).manhattanLength() <= self.HANDLE * 2:
                return name, p
        return None, None

    def wheelEvent(self, ev):
        # 滚轮 = 改框宽（内容按框等比），不反推
        delta = ev.angleDelta().y()
        cur = self.win.s_w.value()
        step = max(4, int(round(cur * 0.03)))
        nw = max(60, min(4000, cur + (step if delta > 0 else -step)))
        if nw != cur:
            self.win.s_w.setValue(nw)
        self.update()
        ev.accept()

    def mousePressEvent(self, ev):
        pos = ev.position()
        name, _ = self._hit_handle(pos)
        if name:
            self.scaling = name
            from PySide6.QtGui import QCursor
            p0 = QCursor.pos()
            # 一次性锁死拖拽起点：鼠标位置 + 框宽高 + 框位置 + 当时的屏幕倍率
            self._drag_pos0 = (p0.x(), p0.y(),
                               float(self.win.s_box_w.value()),
                               float(self.win.s_box_h.value()),
                               float(self.win.box_x), float(self.win.box_y),
                               max(0.01, self._scale()),
                               max(0.02, float(getattr(self.win, "user_scale", 1.0))))
            if name in ("tc", "bc"):
                self.setCursor(Qt.SizeVerCursor)
            elif name in ("ml", "mr"):
                self.setCursor(Qt.SizeHorCursor)
            elif name in ("tl", "br"):
                self.setCursor(Qt.SizeFDiagCursor)
            else:
                self.setCursor(Qt.SizeBDiagCursor)
            return
        ox, oy, cw, ch = self._menu_rect()
        if ox <= pos.x() <= ox + cw and oy <= pos.y() <= oy + ch:
            self.dragging = "menu"
            # 记录按下时的鼠标位 + 当时的内容位置，拖动时只用差值累加，不自我叠加
            from PySide6.QtGui import QCursor
            g0 = QCursor.pos()
            self._drag_pos0 = (g0.x(), g0.y(),
                               float(getattr(self.win, "content_x", 0.0)),
                               float(getattr(self.win, "content_y", 0.0)),
                               max(0.01, self._scale()))
            self.setCursor(Qt.ClosedHandCursor)
        else:
            self.dragging = "menu"
            from PySide6.QtGui import QCursor
            g0 = QCursor.pos()
            self._drag_pos0 = (g0.x(), g0.y(),
                               float(getattr(self.win, "content_x", 0.0)),
                               float(getattr(self.win, "content_y", 0.0)),
                               max(0.01, self._scale()))
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self.scaling:
            from PySide6.QtGui import QCursor
            p1 = QCursor.pos()
            if self._drag_pos0 is None:
                return
            dx = p1.x() - self._drag_pos0[0]
            dy = p1.y() - self._drag_pos0[1]
            w0, h0 = self._drag_pos0[2], self._drag_pos0[3]
            bx0, by0 = self._drag_pos0[4], self._drag_pos0[5]
            s0 = self._drag_pos0[7]      # 拖开始时的缩放倍数
            k = self._drag_pos0[6]       # 拖开始时的屏幕倍率（不漂）
            dxl, dyl = dx / k, dy / k    # 转回逻辑像素
            nm = self.scaling
            # 锁定比例：只看主方向，宽高按同一倍数变
            if nm in ("ml", "mr", "tl", "bl", "tr", "br"):
                base = max(1.0, w0)
                delta = dxl if "r" in nm else -dxl
            else:
                base = max(1.0, h0)
                delta = dyl if "b" in nm else -dyl
            ns = max(0.05, s0 * (base + delta) / base)
            # 改的是唯一缩放源；框位置永远钉在内容左上，不存偏移
            self.win.user_scale = ns
            self.update()
            return
            if changed:
                self.update()
            return
        if self.dragging:
            # 拖动 = 改内容位置。倍率用按下时锁定的 k，拖中不重算，不会抽抽
            if self._drag_pos0 is None:
                return
            from PySide6.QtGui import QCursor
            g = QCursor.pos()
            x0, y0, cx0, cy0, k = self._drag_pos0
            kk = max(0.01, k)
            self.win.content_x = cx0 + (g.x() - x0) / kk
            self.win.content_y = cy0 + (g.y() - y0) / kk
            self.update()

    def mouseReleaseEvent(self, ev):
        self.dragging = None
        self.scaling = None
        self._drag_pos0 = None
        self.setCursor(Qt.ArrowCursor)

    def mouseDoubleClickEvent(self, ev):
        # 双击不复位（功能已删除，2026-12-04）
        ev.ignore()

# ---------------- 编辑弹窗 ----------------
class EditDialog(QDialog):
    """条目设置：上面搜索礼物库或手打，下面填字"""

    def __init__(self, parent, entry):
        super().__init__(parent)
        self.setWindowTitle("条目设置")
        self.resize(520, 470)
        self.entry = entry
        self.orig = dict(entry)
        self.new_image = entry.get("image") or ""

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        # 当前图片预览
        top = QHBoxLayout()
        self.thumb = QLabel()
        self.thumb.setFixedSize(96, 96)
        self.thumb.setAlignment(Qt.AlignCenter)
        self.thumb.setStyleSheet("border:1px solid #EEDDE5;border-radius:10px;background:#FCF7FA;")
        top.addWidget(self.thumb)
        info = QVBoxLayout()
        self.path_label = QLabel("")
        self.path_label.setStyleSheet("color:#A8929D;font-size:11px;")
        self.path_label.setWordWrap(True)
        info.addWidget(self.path_label)
        info.addStretch(1)
        top.addLayout(info, 1)
        lay.addLayout(top)

        # 搜索礼物库
        lay.addWidget(QLabel("搜礼物库（点一下直接用）"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("输入礼物名，例：嘉年华")
        lay.addWidget(self.search)
        self.results = QListWidget()
        self.results.setIconSize(QSize(32, 32))
        self.results.setStyleSheet("QListWidget::item{padding:4px;}")
        self.results.setMaximumHeight(150)
        lay.addWidget(self.results)
        self.search.textChanged.connect(self.fill_results)
        self.results.itemClicked.connect(self.use_result)

        # 自定义
        lay.addWidget(QLabel("自定义图片"))
        custom = QHBoxLayout()
        self.custom_path = QLineEdit()
        self.custom_path.setPlaceholderText("本地图片路径，或点右边选")
        b_file = QPushButton("选文件")
        b_file.clicked.connect(self.pick_file)
        b_clear = QPushButton("清除")
        b_clear.clicked.connect(self.clear_image)
        custom.addWidget(self.custom_path, 1)
        custom.addWidget(b_file)
        custom.addWidget(b_clear)
        lay.addLayout(custom)
        self.custom_path.editingFinished.connect(self.use_custom_path)

        # 文字
        form = QFormLayout()
        self.e1 = QLineEdit(entry.get("line1", ""))
        self.e1.setPlaceholderText("例：12312321")
        form.addRow("文字", self.e1)
        lay.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("保存")
        bb.button(QDialogButtonBox.Cancel).setText("取消")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.fill_results()
        self.refresh_thumb()
        self.e1.setFocus()

    # ---- 礼物库 ----
    def fill_results(self):
        kw = self.search.text().strip().lower()
        self.results.clear()
        n = 0
        for g in GIFTS:
            if kw and kw not in (g.get("name") or "").lower():
                continue
            ip = gift_icon(g)
            it = QListWidgetItem(f"{g.get('name','')}   {g.get('price') or g.get('priceText') or ''}")
            if ip:
                it.setIcon(QIcon(ip))
            it.setSizeHint(QSize(0, 40))
            it.setData(Qt.UserRole, ip)
            self.results.addItem(it)
            n += 1
            if n >= 60:
                break

    def use_result(self, item):
        p = item.data(Qt.UserRole)
        if p and os.path.isfile(p):
            self.new_image = p
            self.custom_path.setText(p)
            self.refresh_thumb()

    # ---- 自定义 ----
    def pick_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "选图片", "",
                                           "图片 (*.png *.webp *.jpg *.jpeg *.gif)")
        if p:
            self.new_image = p
            self.custom_path.setText(p)
            self.refresh_thumb()

    def use_custom_path(self):
        p = self.custom_path.text().strip().strip('"')
        if p and os.path.isfile(p):
            self.new_image = p
            self.refresh_thumb()

    def clear_image(self):
        self.new_image = ""
        self.custom_path.clear()
        self.refresh_thumb()

    def refresh_thumb(self):
        p = self.new_image or ""
        if p and os.path.isfile(p):
            pm = QPixmap(p)
            if not pm.isNull():
                self.thumb.setPixmap(pm.scaled(90, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.path_label.setText(os.path.basename(p))
                return
        self.thumb.setText("还没有图片")
        self.path_label.setText("")

    def accept(self):
        self.entry["image"] = self.new_image
        self.entry["line1"] = self.e1.text()
        self.entry["line2"] = ""
        super().accept()

    def reject(self):
        self.entry.clear()
        self.entry.update(self.orig)
        super().reject()


class LibraryDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("选礼物图")
        self.resize(440, 500)
        self.result_path = ""
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("输入礼物名，例：嘉年华")
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setIconSize(QSize(40, 40))
        self.list.setStyleSheet("QListWidget::item{padding:4px;}")
        lay.addWidget(self.list, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("用这个")
        bb.button(QDialogButtonBox.Cancel).setText("取消")
        bb.accepted.connect(self.ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.search.textChanged.connect(self.fill)
        self.list.itemDoubleClicked.connect(lambda *_: self.ok())
        self.fill()

    def fill(self):
        kw = self.search.text().strip().lower()
        self.list.clear()
        n = 0
        for g in GIFTS:
            if kw and kw not in (g.get("name") or "").lower():
                continue
            ip = gift_icon(g)
            it = QListWidgetItem(f"{g.get('name','')}   {g.get('price') or g.get('priceText') or ''}")
            if ip:
                it.setIcon(QIcon(ip))
            it.setSizeHint(QSize(0, 46))
            it.setData(Qt.UserRole, ip)
            self.list.addItem(it)
            n += 1
            if n >= 400:
                break

    def ok(self):
        it = self.list.currentItem()
        if not it:
            return
        p = it.data(Qt.UserRole)
        if p and os.path.isfile(p):
            self.result_path = p
            self.accept()


# ---------------- 主窗口 ----------------
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        _ico = _res("app.ico")
        if os.path.isfile(_ico):
            self.setWindowIcon(QIcon(_ico))
        self.resize(1320, 880)
        self.entries = []
        self.sel = -1
        self.auto_flow = True
        self.last_dir = os.path.expanduser("~/Desktop")
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.refresh_info)

        root = QWidget()
        root.setObjectName("rootBody")
        root.setStyleSheet("""
            QWidget{
                font-family:'Microsoft YaHei UI','Microsoft YaHei';
                font-size:13px;color:#4A3A42;
            }
            QMainWindow, QWidget#rootBody{background:#FDF6F9;}

            /* 卡片：粗粉边 + 大圆角 + 柔和投影感 */
            QGroupBox{
                border:2px solid #F3C3D8;
                border-radius:18px;
                margin-top:0px;
                background:#FFFFFF;
                padding:12px 12px 10px 12px;
            }
            QGroupBox::title{
                subcontrol-origin:margin; left:16px; top:8px; padding:0 6px;
                color:#D1497E; font-weight:bold; font-size:13px;
            }

            /* 按钮：圆润、有底色、边框粗一点 */
            QPushButton{
                background:#FFFFFF;
                border:2px solid #F0B7CC;
                border-radius:12px;
                padding:7px 16px;
                color:#8E4A66;
                font-weight:bold;
            }
            QPushButton:hover{background:#FFF3F8;border-color:#F08FB4;}
            QPushButton:pressed{background:#FDE3EF;}

            QPushButton#primary{
                background:#F58BB2;
                color:#FFFFFF;
                border:2px solid #F58BB2;
                border-radius:14px;
                font-weight:bold;
                padding:8px 22px;
            }
            QPushButton#primary:hover{background:#EE75A2;border-color:#EE75A2;}

            QToolButton{border:none;background:transparent;color:#C9779A;
                font-size:13px;font-weight:bold;padding:2px 6px;}
            QToolButton:hover{color:#D1497E;}

            /* 输入框 */
            QLineEdit{
                border:2px solid #F2D7E3;border-radius:12px;
                padding:7px 12px;background:#FFFCFD;
            }
            QLineEdit:focus{border-color:#F5A7C6;background:#FFFFFF;}

            QSpinBox,QDoubleSpinBox,QComboBox{
                border:2px solid #F2D7E3;border-radius:12px;
                padding:6px 10px;background:#FFFCFD;min-height:22px;
            }
            QSpinBox:focus,QDoubleSpinBox:focus,QComboBox:focus{border-color:#F5A7C6;}
            QComboBox::drop-down{border:none;width:20px;}
            QComboBox QAbstractItemView{
                border:2px solid #F2D7E3;border-radius:10px;background:#FFFFFF;
                selection-background-color:#FDE3EF;selection-color:#B04A75;
                outline:none;padding:4px;
            }
            QSpinBox::up-button,QDoubleSpinBox::up-button,
            QSpinBox::down-button,QDoubleSpinBox::down-button{
                background:#FFF3F8;border:1px solid #F5C9DA;width:18px;
            }
            QSpinBox::up-button{border-top-right-radius:8px;}
            QSpinBox::down-button{border-bottom-right-radius:8px;}

            /* 列表 */
            QListWidget{
                background:#FFFBFD;
                border:2px solid #F7E2EC;
                border-radius:14px;
                outline:none;
                padding:4px;
            }
            QListWidget::item{
                padding:8px 10px;
                border-radius:10px;
                margin:2px 1px;
            }
            QListWidget::item:selected{
                background:#F58BB2;color:#FFFFFF;font-weight:bold;
            }
            QListWidget::item:hover{background:#FFF0F6;}

            QLabel#sectionTitle{color:#B05A7E;font-weight:bold;font-size:12px;}
            QLabel#muted{color:#BFA6B2;font-size:11px;}
            QSplitter::handle{background:#F7E4EC;}
            QScrollBar:vertical{background:transparent;width:10px;margin:4px;}
            QScrollBar::handle:vertical{background:#F3CADD;border-radius:5px;min-height:30px;}
            QScrollBar::handle:vertical:hover{background:#EFB4CF;}
            QScrollBar::add-line,QScrollBar::sub-line{height:0;}
        """)
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 10, 14, 14)

        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 4, 0)
        t = QLabel("🎁 幸子贴贴礼物单")
        t.setStyleSheet("font-size:19px;font-weight:bold;color:#B05A7E;letter-spacing:1px;")
        head.addWidget(t)
        head.addStretch(1)
        self.hint = QLabel(f"礼物库 {len(GIFTS)} 个")
        self.hint.setObjectName("muted")
        head.addWidget(self.hint)
        outer.addLayout(head)
        outer.addSpacing(4)

        split = QSplitter(Qt.Horizontal)
        outer.addWidget(split, 1)

        # ===== 左：场景 / 素材 / 画布 =====
        left = QWidget()
        llay = QVBoxLayout(left)
        llay.setContentsMargins(0, 0, 10, 0)
        llay.setSpacing(10)

        # --- 场景卡片 ---
        scene_box = QGroupBox("场景")
        slay = QVBoxLayout(scene_box)
        slay.setContentsMargins(10, 16, 10, 10)
        slay.setSpacing(6)
        self.scene_list = QListWidget()
        self.scene_list.setStyleSheet("""
            QListWidget{background:#FFFDFE;border:none;border-radius:8px;outline:none;}
            QListWidget::item{padding:8px 10px;border-radius:8px;margin:1px 0;}
            QListWidget::item:selected{background:#F08FB4;color:#FFFFFF;}
            QListWidget::item:hover{background:#FFF2F7;}
        """)
        self.scene_list.setFixedHeight(112)
        self.scene_list.itemClicked.connect(self.on_scene_clicked)
        self.scene_list.itemDoubleClicked.connect(self.rename_scene_dialog)
        slay.addWidget(self.scene_list)
        sbar = QHBoxLayout()
        sbar.setSpacing(4)
        for label, tip, fn in (("＋ 新建", "新建场景", self.new_scene),
                               ("－ 删除", "删除当前场景", self.delete_scene)):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QPushButton{border:none;background:transparent;color:#C08FA6;"
                            "font-size:12px;padding:2px 6px;text-align:left;}"
                            "QPushButton:hover{color:#B05A7E;}")
            b.clicked.connect(fn)
            sbar.addWidget(b)
        sbar.addStretch(1)
        b_save = QPushButton("保存场景")
        b_save.setToolTip("改动不会自动存，点这里才写入磁盘")
        b_save.setCursor(Qt.PointingHandCursor)
        b_save.setStyleSheet("QPushButton{border:none;background:#FFF0F6;color:#C4648A;"
                             "font-size:12px;font-weight:bold;padding:3px 10px;border-radius:8px;}"
                             "QPushButton:hover{background:#FDE3EF;}")
        b_save.clicked.connect(self.save_scene_now)
        sbar.addWidget(b_save)
        slay.addLayout(sbar)
        llay.addWidget(scene_box)

        # --- 素材卡片 ---
        mat_box = QGroupBox("素材")
        mlay = QVBoxLayout(mat_box)
        mlay.setContentsMargins(10, 16, 10, 10)
        mlay.setSpacing(6)

        self.list = SortList()
        self.list.reordered.connect(self.on_reorder)
        mlay.addWidget(self.list, 1)

        mbar = QHBoxLayout()
        add_btn = QPushButton("＋ 添加素材")
        add_btn.setCursor(Qt.PointingHandCursor)
        add_btn.setStyleSheet("QPushButton{border:1px dashed #EFBBD0;border-radius:9px;"
                              "background:#FFF8FB;color:#C4648A;padding:6px 12px;}"
                              "QPushButton:hover{background:#FFEFF6;border-color:#F08FB4;}")
        add_btn.clicked.connect(self.add_blank)
        mbar.addWidget(add_btn, 1)
        mlay.addLayout(mbar)
        tip = QLabel("拖动行改顺序 · 整张菜单可拖拽缩放")
        tip.setObjectName("muted")
        mlay.addWidget(tip)
        llay.addWidget(mat_box, 1)

        # --- 画布卡片 ---
        gs = QGroupBox("画布")
        gsl = QGridLayout(gs)
        gsl.setContentsMargins(10, 16, 10, 10)
        gsl.setHorizontalSpacing(8)
        gsl.setVerticalSpacing(6)
        self.s_w = QSpinBox(); self.s_w.setRange(60, 6000); self.s_w.setValue(1080)
        self.s_h = QSpinBox(); self.s_h.setRange(60, 6000); self.s_h.setValue(1080)
        # 框：边界框，拖它 = 整体缩放内容。框尺寸不自存，实时从内容算（自适应）
        self.s_box_w = QSpinBox(); self.s_box_w.setRange(20, 3000); self.s_box_w.setValue(420)
        self.s_box_h = QSpinBox(); self.s_box_h.setRange(20, 3000); self.s_box_h.setValue(300)
        self.s_box_w.setEnabled(False)   # 只读显示：框尺寸由内容自适应决定
        self.s_box_h.setEnabled(False)
        self.user_scale = 1.0            # 整体缩放倍数（拖框改它）        self.box_x = 0.0
        self.box_y = 0.0
        self.s_scale = QComboBox()
        # 直接按目标尺寸算倍率：她只用 1080p 以内的图
        for lab, v in (("按画布原尺寸", 0), ("720 高", 720), ("1080 高", 1080),
                       ("2K（1440 高）", 1440), ("自定义 2x", 2)):
            self.s_scale.addItem(lab, v)
        self.s_scale.setCurrentIndex(0)
        self.s_compress = QDoubleSpinBox()
        self.s_compress.setRange(0.4, 1.0)
        self.s_compress.setSingleStep(0.05)
        self.s_compress.setValue(1.0)
        self.s_compress.setToolTip("小于 1 时每行压扁，图与图叠得更紧")
        self.s_compress.setVisible(False)   # 已由「图片缩放」取代，隐藏但保留兼容
        self.s_scale.currentIndexChanged.connect(self.schedule)
        self.s_compress.valueChanged.connect(self.schedule)
        cells = (("宽", self.s_w), ("高", self.s_h), ("导出倍率", self.s_scale))
        for i, (lab, w) in enumerate(cells):
            r, c = divmod(i, 2)
            lb = QLabel(lab)
            lb.setObjectName("muted")
            gsl.addWidget(lb, r * 2, c)
            gsl.addWidget(w, r * 2 + 1, c)
        self.s_w.setToolTip("框宽：内容收边时自动算，也可以直接填")
        self.s_h.setToolTip("框高：行距/图片缩放变化时自动跟")

        # 行间距 + 图片缩放：两行滑条，各占整行
        def slider_row(label, tip):
            row = QHBoxLayout()
            row.setSpacing(8)
            lb = QLabel(label)
            lb.setObjectName("muted")
            lb.setFixedWidth(52)
            row.addWidget(lb)
            sl = QSlider(Qt.Horizontal)
            sl.setToolTip(tip)
            val = QLabel("")
            val.setObjectName("muted")
            val.setMinimumWidth(46)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(sl, 1)
            row.addWidget(val)
            return row, sl, val

        gap_row, self.s_gap, self.gap_label = slider_row(
            "行间距", "素材之间的上下空白；100% = 紧贴（图高作为一份）")
        self.s_gap.setRange(50, 400)
        self.s_gap.setValue(105)          # 最小间距（2026-12-04 定音）
        self.gap_label.setText("105%")
        self.s_gap.valueChanged.connect(self.on_gap_changed)
        self._hide_row(gap_row)          # 平时不用，不显示
        gsl.addLayout(gap_row, 4, 0, 1, 2)

        img_row, self.s_img, self.img_label = slider_row(
            "图片缩放", "图片显示高度；只改图大小，行距不变，框跟着内容变")
        self.s_img.setRange(16, 400)
        self.s_img.setValue(72)
        self.img_label.setText("72px")
        self.s_img.valueChanged.connect(self.on_img_size_changed)
        self._hide_row(img_row)          # 平时不用，不显示
        gsl.addLayout(img_row, 5, 0, 1, 2)

        gs.setMinimumHeight(330)
        llay.addWidget(gs)

        split.addWidget(left)

        # ===== 右：画布 + 导出 =====
        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(8, 0, 0, 0)
        self.canvas = Canvas(self)
        rlay.addWidget(self.canvas, 1)
        self.info = QLabel("点左边「＋ 添加素材」开始；画布里拖图定位、拖角缩放")
        self.info.setObjectName("muted")
        rlay.addWidget(self.info)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        b_text = QPushButton("文字设置")
        b_text.clicked.connect(self.open_text_settings)
        bar.addWidget(b_text)
        bar.addStretch(1)
        b_copy = QPushButton("复制 PNG")
        b_copy.clicked.connect(self.copy_png)
        b_exp = QPushButton("导出透明底 PNG")
        b_exp.setObjectName("primary")
        b_exp.clicked.connect(self.export_png)
        bar.addWidget(b_copy)
        bar.addWidget(b_exp)
        rlay.addLayout(bar)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)

        self.manual_canvas = False   # 用户手动拖过框后，不再自动收边
        # ---- 场景 ----
        self.scenes = self._load_scenes()
        self.current_scene = ""
        self.refresh_scene_box()
        first = next(iter(self.scenes.keys()))
        self.load_scene(first)

    # ---------- 文字样式 ----------
    def text_style(self):
        return TEXT_STYLE

    def font_scale(self):
        """字号不乘整体缩放（整体缩放由 layout_scale 统一乘到所有像素上）"""
        return 1.0

    def reference_row_h(self):
        return (self.s_h.value() / max(1, len(self.entries))
                / max(0.2, self.compress())) * self.export_scale()

    def _hide_row(self, lay):
        """把一行布局里的所有控件隐藏（保留数值逻辑，只不显示）"""
        try:
            for i in range(lay.count()):
                it = lay.itemAt(i)
                if it is None:
                    continue
                w = it.widget()
                if w is not None:
                    w.setVisible(False)
                else:
                    sub = it.layout()
                    if sub is not None:
                        self._hide_row(sub)
        except Exception:
            pass

    def open_text_settings(self):
        d = TextStyleDialog(self)
        if d.exec():
            self.canvas.update()
            self.refresh_info()

    def on_gap_changed(self, v):
        TEXT_STYLE["row_gap"] = v / 100.0
        self.gap_label.setText(f"{v}%")
        self.canvas.update()

    def on_img_size_changed(self, v):
        """图片缩放：只改基准图高，框大小不动"""
        self.img_label.setText(f"{int(v)}px")
        self.canvas.update()

    def fit_height_to_content(self):
        """框高跟内容走：内容高多少，框高就是多少，不留白"""
        if not self.entries:
            return
        h = max(40, int(round(self.content_bounds()[1])))
        if self.s_h.value() != h:
            self.s_h.blockSignals(True)
            self.s_h.setValue(h)
            self.s_h.blockSignals(False)
        self.canvas.update()

    # ---------- 数据 <-> 列表 ----------
    def on_reorder(self):
        new = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it is not None:
                new.append(it.entry)
        if len(new) == len(self.entries):
            self.entries = new
        self.rebuild_now()

    def rebuild_now(self):
        self.list.blockSignals(True)
        self.list.clear()
        for i, e in enumerate(self.entries):
            it = EntryItem(e)
            self.list.addItem(it)
            self.list.setItemWidget(it, EntryRow(self, i, e))
            it.setSelected(i == self.sel)
        self.list.blockSignals(False)
        self.canvas.update()
        self.schedule()
        if getattr(self, "scenes", None) and getattr(self, "current_scene", ""):
            self._snapshot_current()
            self._save_scenes()
    def add_entry(self, entry):
        entry.setdefault("x", 0.0)
        entry.setdefault("y", 0.04 + len(self.entries) * 0.16)
        self.entries.append(entry)
        self.rebuild_now()

    def select_index(self, i):
        self.sel = i
        self.canvas.update()

    def edit_entry(self, i):
        if not (0 <= i < len(self.entries)):
            return
        d = EditDialog(self, self.entries[i])
        if d.exec():
            self.rebuild_now()

    def delete_entry(self, i):
        if not (0 <= i < len(self.entries)):
            return
        del self.entries[i]
        self.rebuild_now()

    def move_entry(self, i, j):
        if not (0 <= j < len(self.entries)) or i == j:
            return
        e = self.entries.pop(i)
        self.entries.insert(j, e)
        self.rebuild_now()

    def sort_menu(self, i, widget):
        m = QMenu(self)
        if i > 0:
            m.addAction("上移", lambda: self.move_entry(i, i - 1))
        if i < len(self.entries) - 1:
            m.addAction("下移", lambda: self.move_entry(i, i + 1))
        if i > 0:
            m.addAction("置顶", lambda: self.move_entry(i, 0))
        if i < len(self.entries) - 1:
            m.addAction("置底", lambda: self.move_entry(i, len(self.entries) - 1))
        m.exec(widget.mapToGlobal(widget.rect().center()))

    # ---------- 添加 ----------
    def add_blank(self):
        e = {"image": "", "line1": "", "line2": "", "x": 0.04,
             "y": 0.04 + min(len(self.entries), 8) * 0.16}
        self.add_entry(e)
        self.sel = len(self.entries) - 1
        self.rebuild_now()

    def compress(self):
        return self.s_compress.value()

    def schedule(self, *_):
        self._timer.start()

    def refresh_info(self):
        try:
            self.canvas.update()
            sc = self.export_scale()
            self.info.setText(f"画布 {self.s_w.value()}×{self.s_h.value()} · 导出 "
                              f"{self.s_w.value() * sc}×{self.s_h.value() * sc} · "
                              f"{len(self.entries)} 个条目")
        except Exception:
            pass

    def _text_layout(self, W, H):
        """计算每条文字的大小/位置（导出与预览共用）"""
        n = max(1, len(self.entries))
        row_h = H / n / max(0.2, self.compress())
        return row_h

    def _draw_texts(self, out):
        from PIL import ImageDraw, ImageFont
        W, H = out.size
        row_h = H / max(1, len(self.entries)) / max(0.2, self.compress())
        # 字号：以"1倍行高"为基准，乘倍率后再按行高比例缩放
        ref = self.s_h.value() / 300.0 * self.export_scale()
        fsize = max(10, int(TEXT_STYLE["size"] * ref * (row_h / max(1.0, (H / max(1, len(self.entries)))))))
        try:
            font = ImageFont.truetype(FONT_FILE, fsize)
        except Exception:
            font = ImageFont.load_default()
        d = ImageDraw.Draw(out)
        gap = max(2, int(fsize * 0.14))
        ow = int(TEXT_STYLE["outline_w"] * self.export_scale())
        fill = TEXT_STYLE["fill"]
        outline = TEXT_STYLE["outline"]
        for e in self.entries:
            lines = [str(e.get("line1") or "").strip(), str(e.get("line2") or "").strip()]
            lines = [l for l in lines if l]
            if not lines:
                continue
            img_path = e.get("image") or ""
            pic_w = 0
            if img_path and os.path.isfile(img_path):
                try:
                    from PIL import Image
                    with Image.open(img_path) as ic:
                        th = row_h * 0.92
                        pic_w = ic.width * (th / ic.height)
                except Exception:
                    pic_w = 0
            align = TEXT_STYLE.get("align", "image")
            pad = TEXT_STYLE.get("padding", 10) * self.export_scale()
            if align == "center":
                widths = [d.textlength(l, font=font) for l in lines]
                x = int((W - max(widths)) / 2)
            elif align == "left":
                x = int(pad)
            else:
                x = int(PAD_X * self.export_scale() + pic_w + pad)
            total_h = len(lines) * fsize + (len(lines) - 1) * gap
            y = int((e.get("y", 0.04) * H) + (row_h * 0.92 - total_h) / 2)
            for i, line in enumerate(lines):
                yy = y + i * (fsize + gap)
                if ow > 0:
                    d.text((x, yy), line, font=font, fill=outline,
                           stroke_width=ow, stroke_fill=outline)
                d.text((x, yy), line, font=font, fill=fill)


    def snapshot(self):
        """导出 = 整个画布（不按框裁切）"""
        from PIL import Image
        k = self.export_scale()
        s = self.layout_scale()   # 与 row_layout 同口径
        ks = k * s
        # 画布尺寸 = 导出尺寸
        W = int(round(self.s_w.value() * k))
        H = int(round(self.s_h.value() * k))
        # 整张内容先画在大画布上
        out = Image.new("RGBA", (max(1, W), max(1, H)), (0, 0, 0, 0))
        content, gap, ys = self.row_layout()
        content_px = content * k
        ih_k = self.img_h_logical() * k   # 每行按自己的 zoom 算
        pad = PAD_X * s * k
        off_y = 0.0   # 不居中，内容按自身位置
        # 内容在画布内的摆放位置（与预览同口径）
        ox_c = float(getattr(self, "content_x", 0.0)) * k
        oy_c = float(getattr(self, "content_y", 0.0)) * k
        for i, e in enumerate(self.entries):
            p = e.get("image") or ""
            if not p or not os.path.isfile(p):
                continue
            ic = Image.open(p).convert("RGBA")
            th = max(1, int(round(ih_k * float(e.get("zoom", 1.0)) )))
            ratio = th / ic.height
            ic = ic.resize((max(1, int(ic.width * ratio)), th), Image.LANCZOS)
            x = int(ox_c + pad + float(e.get("x", 0.0)) * s * k)
            y = int(oy_c + (off_y + ys[i]) * k)
            out.alpha_composite(ic, (max(0, x), max(0, y)))
        self._draw_texts_v2(out, ih_k, [(oy_c + (off_y + v) * k) for v in ys], k, s, ox_c)
        # 导出整张画布，不按框裁切
        return out

    def _draw_texts_v2(self, out, content_px, ys, k, s=1.0, ox=0.0):
        """k = 导出倍率；s = 内容缩放系数；ox = 内容在画布内的水平偏移"""
        from PIL import ImageDraw, ImageFont
        W, H = out.size
        d = ImageDraw.Draw(out)
        st = TEXT_STYLE
        ks = k * s
        ow = int(round(st["outline_w"] * s * k))
        for i, e in enumerate(self.entries):
            line = str(e.get("line1") or "").strip()
            if not line:
                continue
            fs = max(4, int(round(font_px() * s * k)))
            try:
                font = ImageFont.truetype(FONT_FILE, fs)
            except Exception:
                font = ImageFont.load_default()
            p = e.get("image") or ""
            pic_w = 0
            if p and os.path.isfile(p):
                try:
                    from PIL import Image as I2
                    with I2.open(p) as im:
                        iw, ih = im.size
                    th = content_px * float(e.get("zoom", 1.0))
                    pic_w = iw * (th / ih)
                except Exception:
                    pic_w = 0
            x = int(ox + PAD_X * s * k + pic_w + 10 * s * k)
            y = int(ys[i] + (content_px - fs) / 2)
            if ow > 0:
                d.text((x, y), line, font=font, fill=st["outline"],
                       stroke_width=ow, stroke_fill=st["outline"])
            d.text((x, y), line, font=font, fill=st["fill"])

    def export_scale(self):
        """按目标高度算倍率；最长边封顶 1920"""
        v = self.s_scale.currentData()
        w = max(1, self.s_w.value())
        h = max(1, self.s_h.value())
        if not v:
            return 1.0
        if v in (720, 1080, 1440):
            k = v / h
            if w * k > 1920:
                k = 1920.0 / w
            return round(k, 3)
        k = float(v)
        if max(w, h) * k > 1920:
            k = 1920.0 / max(w, h)
        return round(k, 3)

    # ================= 尺寸模型 v4（2026-12-04 定音：框说了算·单向） =================
    # 框（宽/高）是唯一输入。图标 + 文字按同一个系数等比缩放，整体居中。
    # 内容永远不改框，杜绝互相反推的环路。

    def base_img_h(self):
        """「图片缩放」滑杆 = 基准图高（尚未乘框缩放）"""
        return max(8.0, float(self.s_img.value()))

    def base_font_px(self):
        """基准字号（尚未乘框缩放）"""
        return max(6.0, float(font_px()))

    def _measure_base(self):
        """基准内容宽高：k=1 时整张画占多大（PIL 精确测量，含 PAD_X）"""
        from PIL import Image, ImageFont
        ih0 = self.base_img_h()
        fs0 = max(6, int(round(self.base_font_px())))
        try:
            font0 = ImageFont.truetype(FONT_FILE, fs0)
            ascent, descent = font0.getmetrics()
            text_h = float(ascent + descent)
        except Exception:
            font0 = None
            text_h = fs0 * 1.35
        gm = max(0.0, float(TEXT_STYLE.get("row_gap", 1.0)) - 1.0)
        gap0 = ih0 * gm
        n = max(1, len(self.entries))
        wid = 0.0
        rowh = 0.0
        for e in self.entries:
            tw = 0.0
            th0 = 0.0
            p = e.get("image") or ""
            if p and os.path.isfile(p):
                try:
                    with Image.open(p) as im:
                        iw, ih2 = im.size
                    th0 = ih0 * float(e.get("zoom", 1.0))
                    tw = iw * (th0 / ih2) if ih2 else th0
                except Exception:
                    th0 = tw = 0.0
            line = str(e.get("line1") or "").strip()
            if line:
                lw2 = font0.getlength(line) if font0 else len(line) * fs0
                tw += 10 + lw2
                th0 = max(th0, text_h)
            wid = max(wid, tw)
            rowh = max(rowh, th0)
        h = rowh * n + gap0 * max(0, n - 1)
        return max(1.0, wid + PAD_X * 2), max(1.0, h + PAD_X * 2)

    def layout_scale(self):
        """整张内容的缩放倍数。唯一来源：user_scale（拖框时改）。
        框自己不自存尺寸，每次都从内容实时算 = 内容涨框就涨（自适应）。
        不设上限：想拖多大就多大"""
        return max(0.02, float(getattr(self, "user_scale", 1.0)))

    def content_size_scale(self):
        """细节滑杆不参与整体缩放 = 1.0"""
        return 1.0

    def img_h_logical(self):
        """图标显示高 = 基准图高 × k"""
        return max(2.0, self.base_img_h() * self.layout_scale())

    def row_gap_logical(self, img_h=None):
        """行间距 = 图高 × (行距% - 100)/100，图高已含 k，所以行距也跟着缩放"""
        ih = self.img_h_logical() if img_h is None else img_h
        gm = max(0.0, float(TEXT_STYLE.get("row_gap", 1.0)) - 1.0)
        return ih * gm

    def row_layout(self, H=None):
        """返回 (行内容高, 行间空白, 行起点ys)，逻辑像素。全部已含 k。
        每行按自己的图标高（zoom）排布；ys 是每行的起点，与 _measure_base 同口径。"""
        n = max(1, len(self.entries))
        ih = self.img_h_logical()
        gm = max(0.0, float(TEXT_STYLE.get("row_gap", 1.0)) - 1.0)
        gap = ih * gm
        heights = []
        for e in self.entries:
            heights.append(max(2.0, ih * float(e.get("zoom", 1.0))))
        if not heights:
            heights = [ih]
        ys = []
        acc = 0.0
        for hh in heights:
            ys.append(acc)
            acc += hh + gap
        # 行高取平均水平（给需要单一值的调用方用）
        avg = sum(heights) / max(1, len(heights))
        return avg, gap, ys

    def total_height(self):
        n = max(1, len(self.entries))
        c, g, _ = self.row_layout()
        return int(round(c * n + g * max(0, n - 1)))

    def content_bounds(self):
        """当前（已缩放）整张画真实宽高，逻辑像素。与 _measure_base 同口径 × k"""
        bw, bh = self._measure_base()
        k = self.layout_scale()
        return max(1.0, bw * k), max(1.0, bh * k)

    def canvas_size_for_content(self):
        cw, ch = self.content_bounds()
        return max(60, int(cw)), max(40, int(ch))

    def fit_to_content(self, quiet=True):
        """仅供「添加素材」「改图/字」后重置框用；不参与拖拽缩放回路。"""
        if not self.entries:
            return
        w, h = self.canvas_size_for_content()
        for sb, v in ((self.s_w, w), (self.s_h, h)):
            if sb.value() != v:
                sb.blockSignals(True)
                sb.setValue(v)
                sb.blockSignals(False)
        self.canvas.update()
        self.schedule()

    def refresh_scene_box(self):
        """同步左侧场景列表"""
        self.scene_list.blockSignals(True)
        self.scene_list.clear()
        for name in self.scenes.keys():
            if name == "_last":
                continue
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, name)
            self.scene_list.addItem(it)
            if name == self.current_scene:
                self.scene_list.setCurrentItem(it)
        self.scene_list.blockSignals(False)

    def on_scene_clicked(self, item):
        name = item.data(Qt.UserRole)
        if not name or name == self.current_scene:
            return
        self._snapshot_current()
        self._save_scenes()
        self.load_scene(name)
        self.refresh_scene_box()

    def rename_scene_dialog(self, item):
        name = item.data(Qt.UserRole)
        new, ok = QInputDialog.getText(self, "重命名场景", "场景名字：", text=name)
        if not ok or not new.strip() or new.strip() == name:
            return
        new = new.strip()
        if new in self.scenes:
            QMessageBox.information(self, "提示", "这个名字已经有了")
            return
        data = self.scenes.pop(name, None)
        self.scenes[new] = data or {"entries": [], "canvas": {}}
        if self.current_scene == name:
            self.current_scene = new
        self.refresh_scene_box()

    def _load_scenes(self):
        try:
            if os.path.isfile(SCENES_FILE):
                data = json.load(open(SCENES_FILE, encoding="utf-8"))
                if isinstance(data, dict) and data:
                    return data
        except Exception:
            pass
        # 首次运行：如果旧 layout.json 有内容，先把它搬成默认场景
        legacy = os.path.join(APP_DIR, "layout.json")
        base = {DEFAULT_SCENE: {"entries": [], "canvas": {}}}
        try:
            if os.path.isfile(legacy):
                d = json.load(open(legacy, encoding="utf-8"))
                if d.get("entries"):
                    base[DEFAULT_SCENE] = d
        except Exception:
            pass
        return base

    def _save_scenes(self):
        """原子写 + 保留一份上一次的备份，避免写坏丢数据"""
        try:
            data = dict(self.scenes)
            data["_last"] = self.current_scene
            tmp = SCENES_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            if os.path.isfile(SCENES_FILE):
                try:
                    import shutil
                    shutil.copy2(SCENES_FILE, SCENES_FILE + ".bak")
                except Exception:
                    pass
            os.replace(tmp, SCENES_FILE)
        except Exception as e:
            print("save scenes failed:", e)

    def _snapshot_current(self):
        """把当前画布状态写回 scenes"""
        if not self.current_scene:
            return
        self.scenes[self.current_scene] = {
            "entries": self.entries,
            "canvas": {"w": self.s_w.value(), "h": self.s_h.value(),
                       "scale": self.export_scale(),
                       "compress": self.s_compress.value(),
                       "img": float(self.s_img.value()),
                       "gap": TEXT_STYLE.get("row_gap", 1.0),
                       "box_w": self.s_box_w.value(),
                       "box_h": self.s_box_h.value(),
                       "box_x": self.box_x,
                       "box_y": self.box_y,
                       "user_scale": float(getattr(self, "user_scale", 1.0)),
                       "content_x": float(getattr(self, "content_x", 0.0)),
                       "content_y": float(getattr(self, "content_y", 0.0))},
        }


    def load_scene(self, name):
        d = self.scenes.get(name) or {"entries": [], "canvas": {}}
        self.current_scene = name
        self.entries = [dict(e) for e in d.get("entries", [])]
        c = d.get("canvas", {})
        self.s_w.setValue(int(c.get("w", 1080)))
        self.s_h.setValue(int(c.get("h", 1080)))
        i = self.s_scale.findData(int(c.get("scale", 2)))
        if i >= 0:
            self.s_scale.setCurrentIndex(i)
        self.s_compress.setValue(float(c.get("compress", 1.0)))
        try:
            self.s_img.setValue(float(c.get("img", 72.0)))
        except Exception:
            pass
        # 行间距固定为最小间距（功能已去掉，2026-12-04）
        TEXT_STYLE["row_gap"] = 1.05
        self.s_gap.blockSignals(True)
        self.s_gap.setValue(105)
        self.s_gap.blockSignals(False)
        self.gap_label.setText(f"{self.s_gap.value()}%")
        self.img_label.setText(f"{int(self.s_img.value())}px")
        self.sel = -1
        # 内容在画布内的位置
        self.content_x = float(c.get("content_x", 0.0))
        self.content_y = float(c.get("content_y", 0.0))
        # 整体缩放：场景里存了就用存的，没存就按画布高自动给一个刚好的
        if "user_scale" in c:
            self.user_scale = max(0.02, float(c["user_scale"]))
        else:
            mw, mh = self._measure_base()
            fit = (self.s_h.value() * 0.86) / max(1.0, mh)
            self.user_scale = max(0.02, fit)
        # 框：从场景里恢复，没有就用内容基准尺寸
        bw0 = c.get("box_w")
        bh0 = c.get("box_h")
        self.box_x = float(c.get("box_x", 0.0))
        self.box_y = float(c.get("box_y", 0.0))
        if bw0 is None or bh0 is None:
            mw, mh = self._measure_base()
            bw0, bh0 = int(round(mw)), int(round(mh))
        self.s_box_w.blockSignals(True)
        self.s_box_h.blockSignals(True)
        self.s_box_w.setValue(int(bw0))
        self.s_box_h.setValue(int(bh0))
        self.s_box_w.blockSignals(False)
        self.s_box_h.blockSignals(False)
        self.rebuild_now()
        self.refresh_scene_box()


    def new_scene(self):
        name, ok = QInputDialog.getText(self, "新建场景", "场景名字：")
        if not ok or not name.strip():
            return
        name = name.strip()
        if name in self.scenes:
            QMessageBox.information(self, "提示", "这个名字已经有了")
            return
        self.scenes[name] = {"entries": [], "canvas": {"w": self.s_w.value(),
                                                       "h": self.s_h.value(),
                                                       "scale": self.export_scale(),
                                                       "compress": self.s_compress.value(),
                                                       "img": float(self.s_img.value())}}
        self.current_scene = name
        self.refresh_scene_box()
        self.load_scene(name)


    def delete_scene(self):
        if not self.current_scene or len(self.scenes) <= 1:
            QMessageBox.information(self, "提示", "至少留一个场景")
            return
        if QMessageBox.question(self, "确认", f"删除场景「{self.current_scene}」？") != QMessageBox.Yes:
            return
        self.scenes.pop(self.current_scene, None)
        self.current_scene = next(iter(self.scenes.keys()))
        self.refresh_scene_box()
        self.load_scene(self.current_scene)

    def save_scene_now(self):
        """手动保存当前场景到磁盘"""
        self._snapshot_current()
        self.scenes["_last"] = self.current_scene
        self._save_scenes()
        QMessageBox.information(self, "好了", f"场景「{self.current_scene}」已保存")

    def switch_to_last_scene(self):
        """启动时：载入上次用的场景"""
        try:
            if os.path.isfile(SCENES_FILE):
                data = json.load(open(SCENES_FILE, encoding="utf-8"))
                last = data.get("_last")
                if last in self.scenes:
                    return last
        except Exception:
            pass
        return next(iter(self.scenes.keys()))

    def export_png(self):
        if not self.entries:
            QMessageBox.information(self, "提示", "还没有条目")
            return
        default = os.path.join(self.last_dir, f"礼物菜单_{time.strftime('%m%d_%H%M')}.png")
        p, _ = QFileDialog.getSaveFileName(self, "导出 PNG", default, "PNG (*.png)")
        if not p:
            return
        self.snapshot().save(p, "PNG")
        self.last_dir = os.path.dirname(p)
        QMessageBox.information(self, "好了", f"已导出：\n{p}")

    def copy_png(self):
        if not self.entries:
            return
        img = self.snapshot().convert("RGBA")
        qi = QImage(img.tobytes("raw", "RGBA"), img.width, img.height, QImage.Format_RGBA8888)
        QApplication.clipboard().setPixmap(QPixmap.fromImage(qi.copy()))
        self.info.setText("已复制到剪贴板")




def main():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    ensure_font_installed()
    _ico = _res("app.ico")
    if os.path.isfile(_ico):
        app.setWindowIcon(QIcon(_ico))
    w = MainWindow()
    w.show()
    app.exec()


if __name__ == "__main__":
    main()
