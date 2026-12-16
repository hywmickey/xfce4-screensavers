#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自定义屏幕保护程序：数学之美（xfce4-screensaver 主题）。

经典曲线、分形几何、混沌系统与动态证明的动画轮播：
心形线、玫瑰线、圆锥曲线、蝴蝶曲线、Lissajous、万花尺、乘法表圆、
黄金角叶序、对数螺线；曼德博/朱利亚/牛顿分形、科赫雪花、谢尔宾斯基、
毕达哥拉斯树、龙曲线、希尔伯特曲线、巴恩斯利蕨；洛伦兹吸引子、
De Jong 吸引子、双摆；勾股定理、割圆术、蒙特卡洛估算 π、傅里叶方波、
欧拉公式、多边形外角和、无限等比级数、Ulam 素数螺旋、傅里叶圆规。

工作协议（与本项目其他屏保一致）：
  xfce4-screensaver 激活主题时，会设置环境变量
      XSCREENSAVER_WINDOW=<十六进制 X11 窗口 ID>
  本程序读取该变量，直接用 cairo 绘制到该 X11 窗口（离屏双缓冲）。
  若该变量不存在（或为 0），则以独立顶层窗口运行，便于本地预览。

运行：
  预览：      python3 math_screensaver.py
  指定场景：  python3 math_screensaver.py --scene mandelbrot
  场景清单：  python3 math_screensaver.py --list
  加速：      python3 math_screensaver.py --speed 2.0
  嵌入：      XSCREENSAVER_WINDOW=0x12345 python3 math_screensaver.py
"""
import os
import sys
import re
import math
import time
import cmath
import random
import argparse
import traceback

import cairo
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('GdkX11', '3.0')
gi.require_version('Pango', '1.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gtk, GLib, Gdk, GdkX11
from gi.repository import Pango, PangoCairo

FPS = 30
TAU = math.tau
PHI = (1 + math.sqrt(5)) / 2

# ---- 配色 ----
BG = (0.030, 0.038, 0.055)
WHITE = (0.88, 0.90, 0.94)
DIM = (0.45, 0.50, 0.58)
GOLD = (1.00, 0.84, 0.35)
CYAN = (0.35, 0.85, 0.95)
GREEN = (0.35, 0.90, 0.45)
MAGENTA = (0.95, 0.45, 0.85)
ORANGE = (1.00, 0.60, 0.25)
BLUE = (0.45, 0.62, 1.00)
RED = (0.95, 0.38, 0.38)
PURPLE = (0.70, 0.55, 1.00)


def lerp(a, b, p):
    return a + (b - a) * p


def lerp3(c1, c2, p):
    return (lerp(c1[0], c2[0], p), lerp(c1[1], c2[1], p), lerp(c1[2], c2[2], p))


def smooth(p):
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)


def polyline(cr, pts, close=False):
    if not pts:
        return
    cr.move_to(pts[0][0], pts[0][1])
    for x, y in pts[1:]:
        cr.line_to(x, y)
    if close:
        cr.close_path()


class TextRenderer:
    """共享 Pango 文字绘制（标题 / 公式 / 标注）。"""

    def __init__(self, font_size=15):
        self.base = max(9, font_size)
        self._layout = None

    def _ensure(self, cr):
        if self._layout is None:
            self._layout = PangoCairo.create_layout(cr)

    def draw(self, cr, x, y, s, color=WHITE, scale=1.0, center=False, bold=False):
        if not s:
            return
        self._ensure(cr)
        fd = Pango.FontDescription()
        fd.set_family('Monospace')
        fd.set_size(int(self.base * scale) * Pango.SCALE)
        if bold:
            fd.set_weight(Pango.Weight.BOLD)
        self._layout.set_font_description(fd)
        self._layout.set_text(s, -1)
        wpx = self._layout.get_pixel_extents()[1].width
        cr.move_to(x - wpx / 2 if center else x, y)
        cr.set_source_rgb(*color)
        PangoCairo.show_layout(cr, self._layout)

    def width(self, cr, s, scale=1.0, bold=False):
        self._ensure(cr)
        fd = Pango.FontDescription()
        fd.set_family('Monospace')
        fd.set_size(int(self.base * scale) * Pango.SCALE)
        if bold:
            fd.set_weight(Pango.Weight.BOLD)
        self._layout.set_font_description(fd)
        self._layout.set_text(s, -1)
        return self._layout.get_pixel_extents()[1].width

    # 中文（CJK 统一表意文字）分段正则
    _CJK_RE = None

    @classmethod
    def _split_cjk(cls, s):
        """把字符串按中/英文分段，返回 [(片段, 是否中文)]。"""
        if cls._CJK_RE is None:
            cls._CJK_RE = re.compile(r'[一-鿿]+')
        out = []
        pos = 0
        for m in cls._CJK_RE.finditer(s):
            if m.start() > pos:
                out.append((s[pos:m.start()], False))
            out.append((m.group(), True))
            pos = m.end()
        if pos < len(s):
            out.append((s[pos:], False))
        return [(p, cjk) for p, cjk in out if p]

    def draw_mixed(self, cr, x, y, s, color=WHITE, scale=1.0, cjk_scale=0.88,
                   bold=False):
        """中英文混排：中文用 cjk_scale（略小），其余用 scale，底边对齐。
        返回绘制总宽度。"""
        self._ensure(cr)
        items = []
        for part, is_cjk in self._split_cjk(s):
            sc = cjk_scale if is_cjk else scale
            fd = Pango.FontDescription()
            fd.set_family('Monospace')
            fd.set_size(int(self.base * sc) * Pango.SCALE)
            if bold:
                fd.set_weight(Pango.Weight.BOLD)
            self._layout.set_font_description(fd)
            self._layout.set_text(part, -1)
            ext = self._layout.get_pixel_extents()[1]
            items.append((part, sc, ext.width, ext.height))
        if not items:
            return 0
        maxh = max(h_ for _, _, _, h_ in items)
        cx = x
        for part, sc, w_, h_ in items:
            self.draw(cr, cx, y + maxh - h_, part, color, scale=sc, bold=bold)
            cx += w_
        return cx - x

    def mixed_width(self, cr, s, scale=1.0, cjk_scale=0.88, bold=False):
        """与 draw_mixed 等价的宽度测量（不绘制）。"""
        self._ensure(cr)
        total = 0
        for part, is_cjk in self._split_cjk(s):
            total += self.width(cr, part, cjk_scale if is_cjk else scale, bold)
        return total


# ============================================================================
# 场景基类
# ============================================================================

class Scene:
    """一个数学动画场景。draw() 每帧调用，t 为场景内时间（秒，已乘 speed）。"""

    name = 'scene'
    title = ''
    formula = ''
    duration = 16.0

    def draw(self, cr, w, h, t, text):
        raise NotImplementedError


# ============================================================================
# 经典曲线
# ============================================================================

class CardioidScene(Scene):
    """心形线：圆在等半径圆外滚动一周，圆上一点描出爱心。"""

    name = 'cardioid'
    title = '心形线 Cardioid'
    formula = 'r = a(1 − cos θ)   外摆线 k = 1 的特例'
    duration = 15.0

    def draw(self, cr, w, h, t, text):
        cx, cy = w * 0.5, h * 0.52
        R = min(w, h) * 0.16
        period = 9.0
        th_max = min(TAU, (t / period) * TAU)

        # 定圆
        cr.set_source_rgba(*DIM, 0.7)
        cr.set_line_width(1.2)
        cr.arc(cx, cy, R, 0, TAU)
        cr.stroke()

        # 已描出的轨迹（整体旋转 90°，尖角朝下更像爱心）
        pts = []
        n = max(2, int(420 * th_max / TAU))
        for i in range(n + 1):
            th = th_max * i / n
            pts.append((cx + R * (2 * math.sin(th) - math.sin(2 * th)),
                        cy + R * (2 * math.cos(th) - math.cos(2 * th))))
        cr.set_source_rgb(*RED)
        cr.set_line_width(2.2)
        polyline(cr, pts)
        cr.stroke()

        # 滚动圆 + 描点
        th = th_max
        rx, ry = cx + 2 * R * math.sin(th), cy + 2 * R * math.cos(th)
        px = cx + R * (2 * math.sin(th) - math.sin(2 * th))
        py = cy + R * (2 * math.cos(th) - math.cos(2 * th))
        cr.set_source_rgba(*CYAN, 0.8)
        cr.set_line_width(1.4)
        cr.arc(rx, ry, R, 0, TAU)
        cr.stroke()
        cr.move_to(rx, ry)
        cr.line_to(px, py)
        cr.stroke()
        cr.set_source_rgb(*GOLD)
        cr.arc(px, py, 4.5, 0, TAU)
        cr.fill()
        text.draw(cr, cx, cy + min(w, h) * 0.42,
                  'θ = %.0f°' % math.degrees(th_max), DIM, center=True)


class RoseScene(Scene):
    """玫瑰线：r = cos(kθ)，k 控制花瓣数。"""

    name = 'rose'
    title = '玫瑰线 Rose Curve'
    formula = 'r = a·cos(kθ)'
    duration = 18.0
    KS = [2, 3, 4, 5, 6, 7]
    COLORS = [MAGENTA, GOLD, CYAN, GREEN, ORANGE, PURPLE]

    def draw(self, cr, w, h, t, text):
        cx, cy = w * 0.5, h * 0.52
        a = min(w, h) * 0.36
        seg = self.duration / len(self.KS)
        idx = min(len(self.KS) - 1, int(t / seg))
        k = self.KS[idx]
        p = (t - idx * seg) / seg          # 本朵花的进度
        th_max = TAU * smooth(p / 0.7)     # 70% 时间描线，30% 停留

        cr.set_source_rgba(*DIM, 0.35)
        cr.set_line_width(1)
        cr.arc(cx, cy, a, 0, TAU)
        cr.stroke()

        pts = []
        n = max(2, int(720 * th_max / TAU))
        for i in range(n + 1):
            th = th_max * i / n
            r = a * math.cos(k * th)
            pts.append((cx + r * math.cos(th), cy - r * math.sin(th)))
        cr.set_source_rgb(*self.COLORS[idx])
        cr.set_line_width(2.0)
        polyline(cr, pts)
        cr.stroke()

        text.draw(cr, cx, h * 0.90, 'k = %d → %d 瓣' % (k, k if k % 2 else 2 * k),
                  WHITE, center=True)


class ConicsScene(Scene):
    """圆锥曲线：离心率 e 从 0 增大，圆→椭圆→抛物线→双曲线。"""

    name = 'conics'
    title = '圆锥曲线 Conic Sections'
    formula = 'r = l / (1 + e·cos θ)'
    duration = 18.0
    STAGES = [(0.0, '圆  e = 0', GOLD),
              (0.5, '椭圆  0 < e < 1', CYAN),
              (0.85, '椭圆  e → 1⁻', GREEN),
              (1.0, '抛物线  e = 1', ORANGE),
              (1.4, '双曲线  e > 1', MAGENTA),
              (1.9, '双曲线  e ≫ 1', RED)]

    def draw(self, cr, w, h, t, text):
        seg = self.duration / len(self.STAGES)
        idx = min(len(self.STAGES) - 1, int(t / seg))
        e, label, color = self.STAGES[idx]
        p = smooth((t - idx * seg) / seg / 0.3)
        e_anim = lerp(self.STAGES[max(0, idx - 1)][0], e, p)

        fx, fy = w * 0.46, h * 0.5
        l = min(w, h) * 0.24   # 半通径（像素）

        # 焦点与准线
        cr.set_source_rgb(*GOLD)
        cr.arc(fx, fy, 4, 0, TAU)
        cr.fill()
        text.draw(cr, fx + 10, fy - 18, '焦点 F', DIM, scale=0.8)
        dx = fx - l / max(e_anim, 1e-6)
        if -w * 0.45 < dx - fx < 0:
            cr.set_source_rgba(*DIM, 0.6)
            cr.set_line_width(1)
            cr.set_dash([4, 4])
            cr.move_to(dx, h * 0.08)
            cr.line_to(dx, h * 0.92)
            cr.stroke()
            cr.set_dash([])
            text.draw(cr, dx + 6, h * 0.09, '准线', DIM, scale=0.8)

        # 曲线
        cr.set_source_rgb(*color)
        cr.set_line_width(2.2)
        pts, branch = [], []
        for i in range(1401):
            th = -math.pi + TAU * i / 1400
            den = 1 + e_anim * math.cos(th)
            if abs(den) < 0.02:
                if pts:
                    branch.append(pts)
                    pts = []
                continue
            r = l / den
            if abs(r) > min(w, h) * 2.5:
                if pts:
                    branch.append(pts)
                    pts = []
                continue
            pts.append((fx + r * math.cos(th), fy - r * math.sin(th)))
        if pts:
            branch.append(pts)
        for b in branch:
            if len(b) > 1:
                polyline(cr, b)
                cr.stroke()

        text.draw(cr, w * 0.5, h * 0.90, label, color, scale=1.15, center=True, bold=True)


class ButterflyScene(Scene):
    """蝴蝶曲线（Temple Fay 提出）。"""

    name = 'butterfly'
    title = '蝴蝶曲线 Butterfly Curve'
    formula = 'r = e^{cos θ} − 2cos 4θ + sin⁵(θ/12)'
    duration = 18.0

    def draw(self, cr, w, h, t, text):
        cx, cy = w * 0.5, h * 0.52
        s = min(w, h) * 0.115
        rot = t * 0.12
        th_max = min(24 * math.pi, t * (24 * math.pi / 13.0))

        n = max(2, int(3600 * th_max / (24 * math.pi)))
        prev = None
        for i in range(n + 1):
            th = th_max * i / n
            r = math.exp(math.cos(th)) - 2 * math.cos(4 * th) + math.sin(th / 12) ** 5
            x, y = r * math.cos(th + rot), r * math.sin(th + rot)
            cr.set_source_rgb(*lerp3(MAGENTA, CYAN, i / n))
            cr.set_line_width(1.6)
            if prev is not None:
                cr.move_to(cx + prev[0] * s, cy - prev[1] * s)
                cr.line_to(cx + x * s, cy - y * s)
                cr.stroke()
            prev = (x, y)


class LissajousScene(Scene):
    """Lissajous 曲线：两个方向正弦振动的合成。"""

    name = 'lissajous'
    title = '利萨茹曲线 Lissajous Curve'
    formula = 'x = sin(aθ + δ)   y = sin(bθ)'
    duration = 18.0
    PAIRS = [(3, 2), (5, 4), (5, 6), (7, 5), (9, 8)]
    COLORS = [CYAN, GOLD, MAGENTA, GREEN, PURPLE]

    def draw(self, cr, w, h, t, text):
        seg = self.duration / len(self.PAIRS)
        idx = min(len(self.PAIRS) - 1, int(t / seg))
        a, b = self.PAIRS[idx]
        delta = t * 0.35
        p = smooth(((t - idx * seg) / seg) / 0.75)
        th_max = TAU * p

        cx, cy = w * 0.5, h * 0.52
        ax, ay = w * 0.34, h * 0.34
        cr.set_source_rgba(*DIM, 0.3)
        cr.set_line_width(1)
        cr.rectangle(cx - ax, cy - ay, 2 * ax, 2 * ay)
        cr.stroke()

        n = max(2, int(900 * th_max / TAU))
        pts = []
        for i in range(n + 1):
            th = th_max * i / n
            pts.append((cx + ax * math.sin(a * th + delta),
                        cy - ay * math.sin(b * th)))
        cr.set_source_rgb(*self.COLORS[idx])
        cr.set_line_width(2.0)
        polyline(cr, pts)
        cr.stroke()
        text.draw(cr, cx, h * 0.90, 'a : b = %d : %d' % (a, b), WHITE, center=True)


class SpirographScene(Scene):
    """万花尺：小圆在大圆内滚动（内旋轮线）。"""

    name = 'spirograph'
    title = '万花尺 Spirograph'
    formula = 'x = (R−r)cosθ + d·cos((R−r)/r·θ),  y = (R−r)sinθ − d·sin((R−r)/r·θ)'
    duration = 20.0
    PARAMS = [(180, 55, 120, CYAN), (180, 45, 105, GOLD),
              (180, 75, 130, MAGENTA), (180, 32, 100, GREEN)]

    def draw(self, cr, w, h, t, text):
        seg = self.duration / len(self.PARAMS)
        idx = min(len(self.PARAMS) - 1, int(t / seg))
        R0, r0, d0, color = self.PARAMS[idx]
        unit = min(w, h) * 0.42 / (R0 + 1)
        R, r, d = R0 * unit, r0 * unit, d0 * unit
        cx, cy = w * 0.5, h * 0.52

        g = math.gcd(R0, r0)
        th_close = TAU * (r0 // g)       # 图案闭合所需圈数
        p = smooth(((t - idx * seg) / seg) / 0.75)
        th_max = th_close * p

        cr.set_source_rgba(*DIM, 0.5)
        cr.set_line_width(1.2)
        cr.arc(cx, cy, R, 0, TAU)
        cr.stroke()

        ratio = (R0 - r0) / r0
        n = max(2, int(2400 * th_max / th_close))
        pts = []
        for i in range(n + 1):
            th = th_max * i / n
            pts.append((cx + (R - r) * math.cos(th) + d * math.cos(ratio * th),
                        cy - (R - r) * math.sin(th) + d * math.sin(ratio * th)))
        cr.set_source_rgb(*color)
        cr.set_line_width(1.6)
        polyline(cr, pts)
        cr.stroke()

        # 当前内圆与笔
        th = th_max
        icx, icy = cx + (R - r) * math.cos(th), cy - (R - r) * math.sin(th)
        px = icx + d * math.cos(ratio * th)
        py = icy + d * math.sin(ratio * th)
        cr.set_source_rgba(*WHITE, 0.55)
        cr.set_line_width(1.1)
        cr.arc(icx, icy, r, 0, TAU)
        cr.stroke()
        cr.move_to(icx, icy)
        cr.line_to(px, py)
        cr.stroke()
        cr.set_source_rgb(*GOLD)
        cr.arc(px, py, 4, 0, TAU)
        cr.fill()
        text.draw(cr, cx, h * 0.92, 'R = %d   r = %d   d = %d' % (R0, r0, d0),
                  DIM, center=True)


class MultCircleScene(Scene):
    """乘法表圆：圆周 N 点，i 连向 (k·i) mod N，k 缓增浮现心脏线。"""

    name = 'multcircle'
    title = '乘法表圆 Times Table Circle'
    formula = 'i → (k·i) mod N    N = 240'
    duration = 21.0
    N = 240

    def draw(self, cr, w, h, t, text):
        cx, cy = w * 0.5, h * 0.52
        R = min(w, h) * 0.40
        k = 1.0 + t * 0.36

        pts = [(cx + R * math.cos(TAU * i / self.N - math.pi / 2),
                cy + R * math.sin(TAU * i / self.N - math.pi / 2))
               for i in range(self.N)]

        cr.set_line_width(0.7)
        step = 1 if self.N <= 240 else 2
        for i in range(0, self.N, step):
            j = int(k * i + 0.5) % self.N
            if j == i:
                continue
            cr.set_source_rgba(*lerp3(CYAN, MAGENTA, i / self.N), 0.30)
            cr.move_to(*pts[i])
            cr.line_to(*pts[j])
            cr.stroke()

        cr.set_source_rgba(*WHITE, 0.85)
        for x, y in pts[::12]:
            cr.arc(x, y, 1.6, 0, TAU)
            cr.fill()
        text.draw(cr, cx, h * 0.93, 'k = %.2f' % k, GOLD, scale=1.1, center=True)


class PhyllotaxisScene(Scene):
    """黄金角叶序：按 137.508° 逐点撒种，浮现向日葵螺旋。"""

    name = 'phyllotaxis'
    title = '叶序 Phyllotaxis'
    formula = '第 n 点：θ = n·137.508°（黄金角）  r = c√n'
    duration = 16.0
    N = 1600

    def draw(self, cr, w, h, t, text):
        cx, cy = w * 0.5, h * 0.52
        c = min(w, h) * 0.46 / math.sqrt(self.N)
        cnt = min(self.N, int(t * self.N / 11.0))
        rot = t * 0.05

        for i in range(cnt):
            ang = i * math.radians(137.508) + rot
            r = c * math.sqrt(i)
            sz = 1.2 + 2.2 * (i / self.N)
            cr.set_source_rgb(*lerp3(GREEN, GOLD, i / self.N))
            cr.arc(cx + r * math.cos(ang), cy + r * math.sin(ang), sz, 0, TAU)
            cr.fill()
        text.draw(cr, cx, h * 0.93, 'n = %d' % cnt, DIM, center=True)


class GoldenSpiralScene(Scene):
    """黄金矩形剖分 + 对数螺线（黄金螺线）。"""

    name = 'goldenspiral'
    title = '黄金螺线 Golden Spiral'
    formula = 'r = a·e^{bθ}   b = ln φ / (π/2)   φ = 1.618…'
    duration = 16.0

    def _squares(self):
        """生成黄金矩形剖分的正方形序列 (x, y, side, arc_start_angle)。"""
        fib = [1, 1]
        for _ in range(12):
            fib.append(fib[-1] + fib[-2])
        sqs = []
        x = y = 0
        # 方向：右、上、左、下循环摆放
        px, py = 0.0, 0.0
        dirs = [(1, 0), (0, 1), (-1, 0), (0, -1)]
        for i, s in enumerate(fib[:12]):
            d = i % 4
            if d == 0:
                sqs.append((px, py - s, s, math.pi))
                px += s
            elif d == 1:
                sqs.append((px - s, py - s, s, math.pi * 1.5))
                py -= s
            elif d == 2:
                sqs.append((px - s, py, s, 0))
                px -= s
            else:
                sqs.append((px, py, s, math.pi / 2))
                py += s
        return sqs, fib[11]

    def draw(self, cr, w, h, t, text):
        sqs, total = self._squares()
        minx = min(x for x, y, s, a in sqs)
        maxx = max(x + s for x, y, s, a in sqs)
        miny = min(y for x, y, s, a in sqs)
        maxy = max(y + s for x, y, s, a in sqs)
        unit = min(w * 0.7 / (maxx - minx), h * 0.7 / (maxy - miny))
        ox = w * 0.5 - (minx + maxx) / 2 * unit
        oy = h * 0.55 - (miny + maxy) / 2 * unit

        show = min(len(sqs), int(t / 1.1) + 1)
        for i, (x, y, s, a0) in enumerate(sqs[:show]):
            cr.set_source_rgba(*lerp3(BLUE, PURPLE, i / len(sqs)), 0.85)
            cr.set_line_width(1.4)
            cr.rectangle(ox + x * unit, oy + y * unit, s * unit, s * unit)
            cr.stroke()
            # 正方形内的四分之一圆弧
            ax = ox + x * unit + (0 if a0 in (0, math.pi / 2) else s * unit)
            ay = oy + y * unit + (s * unit if a0 in (0, math.pi * 1.5) else 0)
            cr.set_source_rgb(*GOLD)
            cr.set_line_width(2.0)
            cr.arc(ax, ay, s * unit, a0, a0 + math.pi / 2)
            cr.stroke()

        labels = [(i, sqs[i]) for i in (0, 1, 2, 3, 4, 5) if i < show]
        fibv = [1, 1, 2, 3, 5, 8]
        for i, (x, y, s, a0) in labels:
            text.draw(cr, ox + (x + s / 2) * unit, oy + (y + s / 2) * unit - 8,
                      str(fibv[i]), WHITE, scale=0.9, center=True)
        text.draw(cr, w * 0.5, h * 0.93,
                  '斐波那契正方形 1, 1, 2, 3, 5, 8, 13 … 内接四分之一圆弧', DIM, center=True)


# ============================================================================
# 逃逸时间分形的渐进渲染器（无 numpy：每帧算几行，避免卡顿）
# ============================================================================

class FractalRenderer:
    """低分辨率逐行计算 → ImageSurface，绘制时放大贴图。"""

    def __init__(self, gw, gh, iter_func, palette):
        self.gw, self.gh = gw, gh
        self.iter_func = iter_func      # (px, py) -> (r, g, b) 0-255
        self.palette = palette
        self.surf = cairo.ImageSurface(cairo.FORMAT_RGB24, gw, gh)
        self.row = 0
        self.done = False
        self._version = 0               # 每算过若干行 +1，驱动放大缓存失效
        self._scaled = None             # 显示尺寸的放大缓存
        self._scaled_key = None

    def compute_rows(self, nrows):
        if self.done:
            return
        data = self.surf.get_data()
        stride = self.surf.get_stride()
        end = min(self.gh, self.row + nrows)
        for y in range(self.row, end):
            base = y * stride
            for x in range(self.gw):
                r, g, b = self.iter_func(x, y)
                o = base + x * 4
                data[o] = b
                data[o + 1] = g
                data[o + 2] = r
                data[o + 3] = 255
        self.row = end
        self.surf.mark_dirty()
        self._version += 1
        if self.row >= self.gh:
            self.done = True

    def blit(self, cr, w, h):
        # GOOD 滤波放大很慢（~13ms），只在有新像素时重建一次放大缓存；
        # 之后每帧 1:1 贴图仅需 ~1ms
        key = (w, h, self._version)
        if self._scaled_key != key:
            if (self._scaled is None or self._scaled.get_width() != w
                    or self._scaled.get_height() != h):
                self._scaled = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
            sctx = cairo.Context(self._scaled)
            sctx.scale(w / self.gw, h / self.gh)
            sctx.set_source_surface(self.surf, 0, 0)
            sctx.get_source().set_filter(cairo.FILTER_GOOD)
            sctx.paint()
            del sctx
            self._scaled_key = key
        cr.set_source_surface(self._scaled, 0, 0)
        cr.paint()


def cosine_palette(n=64, phase=(0.0, 2.1, 4.2), freq=0.45):
    return [tuple(int(255 * (0.5 + 0.5 * math.cos(i * freq + p)))
                  for p in phase) for i in range(n)]


class MandelbrotScene(Scene):
    """曼德博集合：向海马谷持续放大。"""

    name = 'mandelbrot'
    title = '曼德博集合 Mandelbrot Set'
    formula = 'z_{n+1} = z_n² + c   边界无限复杂：“上帝的指纹”'
    duration = 30.0
    TARGET = (-0.74364388703, 0.13182590421)   # 海马谷

    def __init__(self):
        self.level = 0
        self.front = None    # 已完成的图像（用于显示）
        self.back = None     # 正在计算的下一级放大
        self.hold = 0
        self.front_level = 0

    def _make(self):
        gw, gh = 240, 135
        pal = cosine_palette()
        max_iter = 70 + self.level * 25
        cx0, cy0 = (-0.5, 0.0) if self.level == 0 else self.TARGET
        span = 3.4 if self.level == 0 else 3.0 / (1.7 ** self.level)

        def itf(px, py):
            x0 = cx0 + (px - gw / 2) / gh * span
            y0 = cy0 + (py - gh / 2) / gh * span
            x = y = 0.0
            i = 0
            while x * x + y * y <= 4.0 and i < max_iter:
                x, y = x * x - y * y + x0, 2 * x * y + y0
                i += 1
            if i >= max_iter:
                return (8, 10, 16)
            return pal[i % len(pal)]

        r = FractalRenderer(gw, gh, itf, pal)
        r.level = self.level
        return r

    def draw(self, cr, w, h, t, text):
        # 后台构建下一级放大，算完才交换显示，避免逐行覆盖造成扫屏
        if self.back is None:
            if self.front is None:
                self.back = self._make()
            else:
                self.hold += 1
                if self.hold > 24:           # 每层停留 ~0.8s
                    self.hold = 0
                    self.level = (self.level + 1) % 7
                    self.back = self._make()
        if self.back is not None:
            self.back.compute_rows(3)   # 摊薄到更多帧，避免完成帧超时尖峰
            if self.back.done:
                self.front, self.back = self.back, None
                self.front_level = self.front.level
        if self.front is not None:
            self.front.blit(cr, w, h)
        elif self.back is not None:
            self.back.blit(cr, w, h)         # 仅开场第一次构建期间显示半成品
        text.draw(cr, w * 0.5, h * 0.945, '放大 ×%.1f' % (1.7 ** self.front_level),
                  DIM, center=True)


class JuliaScene(Scene):
    """朱利亚集合：参数 c 缓慢转动，形态连续变形。"""

    name = 'julia'
    title = '朱利亚集合 Julia Set'
    formula = 'z_{n+1} = z_n² + c   c = 0.7885·e^{iθ}，θ 缓变'
    duration = 26.0

    def __init__(self):
        self.front = None    # 已完成的图像（用于显示）
        self.back = None     # 正在计算的下一张
        self.ang = -1.0

    def _make(self, ang):
        gw, gh = 200, 112
        pal = cosine_palette(phase=(4.2, 2.1, 0.0))
        ca, cb = 0.7885 * math.cos(ang), 0.7885 * math.sin(ang)
        max_iter = 60

        def itf(px, py):
            x = (px - gw / 2) / gh * 3.0
            y = (py - gh / 2) / gh * 3.0
            i = 0
            while x * x + y * y <= 4.0 and i < max_iter:
                x, y = x * x - y * y + ca, 2 * x * y + cb
                i += 1
            return (8, 10, 16) if i >= max_iter else pal[i % len(pal)]

        r = FractalRenderer(gw, gh, itf, pal)
        r.ang = ang
        return r

    def draw(self, cr, w, h, t, text):
        self.ang = -1.0 + t * 0.25
        # 后台分两帧算完整张（~12ms/帧）再交换显示，15 次/秒更新：
        # 避免「边算边显示」导致新旧参数分界线扫屏的闪烁
        if self.back is None:
            self.back = self._make(self.ang)
        self.back.compute_rows(self.back.gh // 2 + 1)
        if self.back.done:
            self.front, self.back = self.back, self._make(self.ang)
        if self.front is not None:
            self.front.blit(cr, w, h)
        ang = self.front.ang if self.front is not None else self.ang
        text.draw(cr, w * 0.5, h * 0.945,
                  'c = %.3f %s %.3fi' % (0.7885 * math.cos(ang),
                                         '+' if math.sin(ang) >= 0 else '−',
                                         abs(0.7885 * math.sin(ang))),
                  DIM, center=True)


class NewtonScene(Scene):
    """牛顿分形：z³ − 1 = 0 三个根的收敛域。"""

    name = 'newton'
    title = '牛顿分形 Newton Fractal'
    formula = 'z ← z − (z³ − 1)/(3z²)   颜色 = 收敛到的根'
    duration = 24.0
    ROOTS = [(1.0, 0.0), (-0.5, 0.8660254), (-0.5, -0.8660254)]
    RC = [(235, 90, 90), (90, 220, 130), (90, 140, 240)]
    TARGET = (0.25, 0.4330127)           # 流域边界上一点（60° 射线）

    def __init__(self):
        self.level = 0
        self.front = None
        self.back = None
        self.hold = 0

    def _make(self):
        gw, gh = 240, 135
        roots, rc = self.ROOTS, self.RC
        cx0, cy0 = (0.0, 0.0) if self.level == 0 else self.TARGET
        span = 3.2 if self.level == 0 else 2.0 / (1.55 ** self.level)

        def itf(px, py):
            zx = cx0 + (px - gw / 2) / gh * span
            zy = cy0 + (py - gh / 2) / gh * span
            for i in range(40):
                z2 = zx * zx - zy * zy
                zy2 = 2 * zx * zy
                zx2 = z2
                # z³ = z²·z
                r3x = zx2 * zx - zy2 * zy
                r3y = zx2 * zy + zy2 * zx
                fx, fy = r3x - 1.0, r3y
                gx, gy = 3 * zx2, 3 * zy2     # 3z²
                den = gx * gx + gy * gy
                if den < 1e-14:
                    break
                qx = (fx * gx + fy * gy) / den
                qy = (fy * gx - fx * gy) / den
                zx, zy = zx - qx, zy - qy
                for ri, (rx, ry) in enumerate(roots):
                    if (zx - rx) ** 2 + (zy - ry) ** 2 < 1e-8:
                        s = 1.0 / (1.0 + i * 0.18)
                        c = rc[ri]
                        return (int(c[0] * s), int(c[1] * s), int(c[2] * s))
            return (10, 10, 14)

        return FractalRenderer(gw, gh, itf, None)

    def draw(self, cr, w, h, t, text):
        # 后台构建下一级放大，算完才交换显示（同曼德博，避免扫屏）
        if self.back is None:
            if self.front is None:
                self.back = self._make()
            else:
                self.hold += 1
                if self.hold > 24:
                    self.hold = 0
                    self.level = (self.level + 1) % 6
                    self.back = self._make()
        if self.back is not None:
            self.back.compute_rows(4)   # 摊薄到更多帧，避免完成帧超时尖峰
            if self.back.done:
                self.front, self.back = self.back, None
        if self.front is not None:
            self.front.blit(cr, w, h)
        elif self.back is not None:
            self.back.blit(cr, w, h)


class KochScene(Scene):
    """科赫雪花：等边三角形每边不断长出小突起，周长→∞，面积有限。"""

    name = 'koch'
    title = '科赫雪花 Koch Snowflake'
    formula = '周长 → ∞，面积 = 8/5·S₀    分形维数 log4/log3 ≈ 1.26'
    duration = 17.0

    @staticmethod
    def _iterate(pts):
        out = [pts[0]]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            dx, dy = (x2 - x1) / 3, (y2 - y1) / 3
            ax, ay = x1 + dx, y1 + dy
            bx, by = x1 + 2 * dx, y1 + 2 * dy
            # 中三段旋转 −60° 得到突起尖点（初始三角形屏幕坐标为顺时针，向外）
            mx = (ax + bx) / 2 + dy * math.sqrt(3) / 2
            my = (ay + by) / 2 - dx * math.sqrt(3) / 2
            out += [(ax, ay), (mx, my), (bx, by), (x2, y2)]
        return out

    def __init__(self):
        # 初始等边三角形（单位坐标）
        h3 = math.sqrt(3) / 2
        tri = [(-0.5, -h3 / 3), (0.5, -h3 / 3), (0.0, 2 * h3 / 3), (-0.5, -h3 / 3)]
        self.levels = [tri]
        for _ in range(5):
            self.levels.append(self._iterate(self.levels[-1]))

    def draw(self, cr, w, h, t, text):
        seg = 2.4
        lvl = min(5, int(t / seg))
        p = smooth(((t - lvl * seg) / seg) / 0.8)
        pts = self.levels[lvl]
        n = max(2, int(len(pts) * p))
        s = min(w, h) * 0.62
        cx, cy = w * 0.5, h * 0.50
        xy = [(cx + x * s, cy + y * s) for x, y in pts[:n]]

        cr.set_source_rgba(*CYAN, 0.18)
        polyline(cr, xy, close=(n >= len(pts)))
        cr.fill_preserve()
        cr.set_source_rgb(*CYAN)
        cr.set_line_width(1.5)
        cr.stroke()
        text.draw(cr, cx, h * 0.90,
                  '迭代 %d 次：%d 条边' % (lvl, (len(pts) - 1)), WHITE, center=True)


class SierpinskiScene(Scene):
    """谢尔宾斯基三角形：混沌游戏撒点生成。"""

    name = 'sierpinski'
    title = '谢尔宾斯基三角形 Sierpiński Triangle'
    formula = '混沌游戏：随机选顶点，走向中点，重复一万次'
    duration = 18.0

    def __init__(self):
        self.surf = None
        self.pt = (random.random(), random.random())
        self.count = 0

    def draw(self, cr, w, h, t, text):
        if self.surf is None or self.surf.get_width() != w:
            self.surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            self.count = 0
        m = min(w, h) * 0.42
        cx, cy = w * 0.5, h * 0.52
        vs = [(cx, cy - m), (cx - m * 0.9, cy + m * 0.75), (cx + m * 0.9, cy + m * 0.75)]

        sctx = cairo.Context(self.surf)
        hue = (t * 0.10) % 1.0
        col = lerp3(CYAN, MAGENTA, 0.5 + 0.5 * math.sin(TAU * hue))
        sctx.set_source_rgba(*col, 0.85)
        x, y = self.pt
        for _ in range(700):
            vx, vy = random.choice(vs)
            x, y = (x + vx) / 2, (y + vy) / 2
            sctx.rectangle(x, y, 1.1, 1.1)
            sctx.fill()
        self.pt = (x, y)
        self.count += 700
        del sctx

        cr.set_source_surface(self.surf, 0, 0)
        cr.paint()
        cr.set_source_rgb(*WHITE)
        for vx, vy in vs:
            cr.arc(vx, vy, 3.5, 0, TAU)
            cr.fill()
        text.draw(cr, cx, h * 0.93, '已投点 %s' % format(self.count, ','), DIM, center=True)


class PythTreeScene(Scene):
    """毕达哥拉斯树：正方形上递归长出直角三角形与正方形。"""

    name = 'pythtree'
    title = '毕达哥拉斯树 Pythagoras Tree'
    formula = 'a² + b² = c² 的递归之树'
    duration = 17.0

    def _draw(self, cr, x, y, s, ang, depth, maxd, sway):
        if depth > maxd or s < 1.2:
            return
        ca, sa = math.cos(ang), math.sin(ang)
        pts = [(x, y), (x + s * ca, y - s * sa),
               (x + s * ca + s * sa, y - s * sa - s * ca),
               (x + s * sa, y - s * ca)]
        cr.set_source_rgb(*lerp3((0.45, 0.28, 0.12), (0.25, 0.75, 0.35),
                                 depth / max(maxd, 1)))
        polyline(cr, pts, close=True)
        cr.fill()
        th = math.radians(45 + sway)       # 分支角（随风轻微摆动）
        s1, s2 = s * math.cos(th), s * math.sin(th)
        tx, ty = x + s * sa, y - s * ca    # 顶部左顶点（子正方形 1 的底角）
        # 三角形直角顶点 V = T + s1·dir(ang+th)（子正方形 2 的底角）
        vx = tx + s1 * math.cos(ang + th)
        vy = ty - s1 * math.sin(ang + th)
        self._draw(cr, tx, ty, s1, ang + th, depth + 1, maxd, sway)
        self._draw(cr, vx, vy, s2, ang + th - math.pi / 2, depth + 1, maxd, sway)

    def draw(self, cr, w, h, t, text):
        maxd = min(10, int(t / 1.3))
        sway = 10 * math.sin(t * 0.8)
        s = min(w, h) * 0.14
        self._draw(cr, w * 0.5 - s / 2, h * 0.92, s, 0.0, 0, max(1, maxd), sway)
        text.draw(cr, w * 0.5, h * 0.955, '递归深度 %d' % max(1, maxd), DIM, center=True)


class DragonScene(Scene):
    """龙曲线：一条折线迭代 90° 折叠。"""

    name = 'dragon'
    title = '龙曲线 Dragon Curve'
    formula = '每次迭代：把整条折线复制、旋转 90°、首尾相接'
    duration = 19.0

    def __init__(self):
        self.levels = [[(0.0, 0.0), (1.0, 0.0)]]
        for _ in range(13):
            prev = self.levels[-1]
            ex, ey = prev[-1]
            # 追加"反向 + 绕终点旋转 90°"的副本：(px,py) 相对终点旋转 90°
            nxt = prev + [(ex + (py - ey), ey - (px - ex))
                          for px, py in reversed(prev[:-1])]
            self.levels.append(nxt)

    def draw(self, cr, w, h, t, text):
        seg = 1.35
        lvl = min(13, int(t / seg))
        pts = self.levels[lvl]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        unit = min(w * 0.72 / max(maxx - minx, 1e-6), h * 0.72 / max(maxy - miny, 1e-6))
        ox = w * 0.5 - (minx + maxx) / 2 * unit
        oy = h * 0.5 - (miny + maxy) / 2 * unit

        p = smooth(((t - lvl * seg) / seg) / 0.7)
        n = max(2, int(len(pts) * p))
        cr.set_line_width(1.4)
        prev = None
        for i, (x, y) in enumerate(pts[:n]):
            qx, qy = ox + x * unit, oy + y * unit
            if prev is not None:
                cr.set_source_rgb(*lerp3(ORANGE, RED, i / len(pts)))
                cr.move_to(*prev)
                cr.line_to(qx, qy)
                cr.stroke()
            prev = (qx, qy)
        text.draw(cr, w * 0.5, h * 0.92,
                  '迭代 %d 次：%d 段' % (lvl, len(pts) - 1), WHITE, center=True)


class HilbertScene(Scene):
    """希尔伯特曲线：能填满整个正方形的一条线。"""

    name = 'hilbert'
    title = '希尔伯特曲线 Hilbert Curve'
    formula = '空间填充曲线：一维线段 → 二维平面'
    duration = 19.0

    @staticmethod
    def _points(order):
        def d2xy(n, d):
            x = y = 0
            s = 1
            while s < n:
                rx = 1 if (d & 2) else 0
                ry = 1 if (d & 1) else 0
                if ry == 0:
                    if rx == 1:
                        x, y = s - 1 - x, s - 1 - y
                    x, y = y, x
                x += s * rx
                y += s * ry
                d //= 4
                s *= 2
            return x, y
        n = 2 ** order
        return [(d2xy(n, d)[0] + 0.5, d2xy(n, d)[1] + 0.5) for d in range(n * n)]

    def __init__(self):
        self.levels = [self._points(o) for o in range(1, 7)]

    def draw(self, cr, w, h, t, text):
        seg = 2.6
        lvl = min(5, int(t / seg))
        pts = self.levels[lvl]
        n_side = 2 ** (lvl + 1)
        unit = min(w, h) * 0.76 / n_side
        ox = w * 0.5 - n_side * unit / 2
        oy = h * 0.5 - n_side * unit / 2

        p = smooth(((t - lvl * seg) / seg) / 0.7)
        cnt = max(2, int(len(pts) * p))
        cr.set_line_width(max(0.8, unit * 0.14))
        prev = None
        for i, (x, y) in enumerate(pts[:cnt]):
            qx, qy = ox + x * unit, oy + y * unit
            if prev is not None:
                cr.set_source_rgb(*lerp3(GREEN, CYAN, i / len(pts)))
                cr.move_to(*prev)
                cr.line_to(qx, qy)
                cr.stroke()
            prev = (qx, qy)
        text.draw(cr, w * 0.5, h * 0.92, '阶数 %d' % (lvl + 1), WHITE, center=True)


class FernScene(Scene):
    """巴恩斯利蕨：4 组仿射变换随机迭代长出蕨叶。"""

    name = 'fern'
    title = '巴恩斯利蕨 Barnsley Fern'
    formula = '迭代函数系统（IFS）：仅 4 条仿射变换'
    duration = 18.0

    TRANSFORMS = [
        (0.0, 0.0, 0.0, 0.16, 0.0, 0.0, 0.01),
        (0.85, 0.04, -0.04, 0.85, 0.0, 1.6, 0.85),
        (0.20, -0.26, 0.23, 0.22, 0.0, 1.6, 0.07),
        (-0.15, 0.28, 0.26, 0.24, 0.0, 0.44, 0.07),
    ]

    def __init__(self):
        self.surf = None
        self.pt = (0.0, 0.0)
        self.count = 0

    def draw(self, cr, w, h, t, text):
        if self.surf is None or self.surf.get_width() != w:
            self.surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            self.count = 0
        s = min(w, h) * 0.085
        ox, oy = w * 0.5, h * 0.94
        sctx = cairo.Context(self.surf)
        x, y = self.pt
        for _ in range(900):
            r = random.random()
            acc = 0.0
            for a, b, c, d, e, f, p in self.TRANSFORMS:
                acc += p
                if r <= acc:
                    x, y = a * x + b * y + e, c * x + d * y + f
                    break
            shade = 0.4 + 0.6 * (y / 11.0)
            sctx.set_source_rgba(0.15, 0.45 + 0.45 * shade, 0.25, 0.9)
            sctx.rectangle(ox + x * s, oy - y * s, 1.1, 1.1)
            sctx.fill()
        self.pt = (x, y)
        self.count += 900
        del sctx
        cr.set_source_surface(self.surf, 0, 0)
        cr.paint()
        text.draw(cr, w * 0.5, h * 0.955, '已迭代 %s 次' % format(self.count, ','),
                  DIM, center=True)


# ============================================================================
# 混沌与动力系统
# ============================================================================

class LorenzScene(Scene):
    """洛伦兹吸引子：蝴蝶效应的混沌轨迹。"""

    name = 'lorenz'
    title = '洛伦兹吸引子 Lorenz Attractor'
    formula = "ẋ = σ(y−x)   ẏ = x(ρ−z)−y   ż = xy−βz    σ=10 ρ=28 β=8/3"
    duration = 22.0

    def __init__(self):
        self.state = (0.1, 0.0, 20.0)
        self.trail = []

    def draw(self, cr, w, h, t, text):
        x, y, z = self.state
        dt = 0.0055
        for _ in range(14):
            dx = 10 * (y - x)
            dy = x * (28 - z) - y
            dz = x * y - 8 / 3 * z
            x, y, z = x + dx * dt, y + dy * dt, z + dz * dt
            self.trail.append((x, y, z))
        self.state = (x, y, z)
        if len(self.trail) > 3600:
            del self.trail[:len(self.trail) - 3600]

        rot = t * 0.15
        ca, sa = math.cos(rot), math.sin(rot)
        s = min(w, h) * 0.016
        cx, cy = w * 0.5, h * 0.54
        n = len(self.trail)
        cr.set_line_width(1.1)
        prev = None
        for i, (px, py, pz) in enumerate(self.trail):
            rx = px * ca - py * sa
            qx = cx + rx * s
            qy = cy - (pz - 25) * s
            if prev is not None:
                cr.set_source_rgba(*lerp3(BLUE, MAGENTA, i / n), 0.25 + 0.65 * i / n)
                cr.move_to(*prev)
                cr.line_to(qx, qy)
                cr.stroke()
            prev = (qx, qy)
        if prev:
            cr.set_source_rgb(*GOLD)
            cr.arc(prev[0], prev[1], 3.5, 0, TAU)
            cr.fill()


class DeJongScene(Scene):
    """De Jong 吸引子：二维迭代映射撒点成云雾，参数缓慢漂移。"""

    name = 'dejong'
    title = 'De Jong 吸引子'
    formula = "x' = sin(a·y) − cos(b·x)   y' = sin(c·x) − cos(d·y)"
    duration = 24.0
    # 几组公认形态漂亮的参数，循环平滑过渡
    PARAM_SETS = [(-2.24, 0.43, -0.65, -2.43), (1.40, -2.30, 2.40, -2.10),
                  (2.01, -2.53, 1.61, -0.33), (-2.70, -0.09, -0.86, -2.20)]

    def __init__(self):
        self.surf = None
        self.pt = (0.1, 0.1)

    def draw(self, cr, w, h, t, text):
        if self.surf is None or self.surf.get_width() != w:
            self.surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        # 参数硬切（插值会经过轨道坍缩的退化区），靠 surface 淡出让新旧形态
        # 自然溶解过渡
        sets = self.PARAM_SETS
        seg = self.duration / len(sets)
        idx = min(len(sets) - 1, int(t / seg))
        a, b, c, d = sets[idx]

        sctx = cairo.Context(self.surf)
        # 轻微淡出旧点，形成流动拖尾
        sctx.set_source_rgba(*BG, 0.02)
        sctx.paint()
        s = min(w, h) * 0.22
        cx, cy = w * 0.5, h * 0.52
        x, y = self.pt
        for _ in range(3200):
            x, y = math.sin(a * y) - math.cos(b * x), math.sin(c * x) - math.cos(d * y)
            sctx.set_source_rgba(*lerp3(CYAN, PURPLE, 0.5 + 0.5 * math.sin(t * 0.2)),
                                 0.75)
            sctx.rectangle(cx + x * s, cy + y * s, 1.4, 1.4)
            sctx.fill()
        self.pt = (x, y)
        del sctx
        cr.set_source_surface(self.surf, 0, 0)
        cr.paint()
        text.draw(cr, cx, h * 0.945, 'a=%.2f  b=%.2f  c=%.2f  d=%.2f' % (a, b, c, d),
                  DIM, center=True)


class DoublePendulumScene(Scene):
    """双摆：两个初始角仅差 0.1° 的双摆迅速分道扬镳。"""

    name = 'pendulum'
    title = '双摆 Double Pendulum'
    formula = '混沌：初始差 0.1°，轨迹很快完全不同'
    duration = 22.0

    def __init__(self):
        # 状态 [θ1, ω1, θ2, ω2]
        self.s1 = [2.2, 0.0, 2.6, 0.0]
        self.s2 = [2.2 + math.radians(0.1), 0.0, 2.6, 0.0]
        self.trail1 = []
        self.trail2 = []

    @staticmethod
    def _step(st, dt):
        th1, w1, th2, w2 = st
        m1 = m2 = 1.0
        L1 = L2 = 1.0
        g = 9.8
        d = th1 - th2
        den = 2 * m1 + m2 - m2 * math.cos(2 * d)
        a1 = (-g * (2 * m1 + m2) * math.sin(th1)
              - m2 * g * math.sin(th1 - 2 * th2)
              - 2 * math.sin(d) * m2 * (w2 * w2 * L2 + w1 * w1 * L1 * math.cos(d))
              ) / (L1 * den)
        a2 = (2 * math.sin(d) * (w1 * w1 * L1 * (m1 + m2)
              + g * (m1 + m2) * math.cos(th1)
              + w2 * w2 * L2 * m2 * math.cos(d))
              ) / (L2 * den)
        st[1] += a1 * dt
        st[3] += a2 * dt
        st[0] += st[1] * dt
        st[2] += st[3] * dt

    def draw(self, cr, w, h, t, text):
        for _ in range(10):
            self._step(self.s1, 0.004)
            self._step(self.s2, 0.004)

        cx, cy = w * 0.5, h * 0.42
        L = min(w, h) * 0.20

        def positions(st):
            x1 = cx + L * math.sin(st[0])
            y1 = cy + L * math.cos(st[0])
            x2 = x1 + L * math.sin(st[2])
            y2 = y1 + L * math.cos(st[2])
            return (x1, y1), (x2, y2)

        for st, trail, col in ((self.s1, self.trail1, CYAN), (self.s2, self.trail2, ORANGE)):
            _, tip = positions(st)
            trail.append(tip)
            if len(trail) > 420:
                del trail[:len(trail) - 420]
            n = len(trail)
            cr.set_line_width(1.3)
            prev = None
            for i, p_ in enumerate(trail):
                if prev is not None:
                    cr.set_source_rgba(*col, 0.08 + 0.6 * i / n)
                    cr.move_to(*prev)
                    cr.line_to(*p_)
                    cr.stroke()
                prev = p_

        for st, col in ((self.s1, CYAN), (self.s2, ORANGE)):
            (x1, y1), (x2, y2) = positions(st)
            cr.set_source_rgba(*col, 0.9)
            cr.set_line_width(2.5)
            cr.move_to(cx, cy)
            cr.line_to(x1, y1)
            cr.line_to(x2, y2)
            cr.stroke()
            cr.set_source_rgb(*WHITE)
            cr.arc(x2, y2, 5, 0, TAU)
            cr.fill()
        cr.set_source_rgb(*GOLD)
        cr.arc(cx, cy, 4, 0, TAU)
        cr.fill()


# ============================================================================
# 动态证明与数论
# ============================================================================

class PythProofScene(Scene):
    """勾股定理：(a+b)² 中四个直角三角形的两种摆法 ↔ a²+b² = c²。"""

    name = 'pythproof'
    title = '勾股定理 Pythagorean Theorem'
    formula = 'a² + b² = c²'
    duration = 16.0
    A, B = 3.0, 4.0     # L = 7

    def _configs(self):
        a, b = self.A, self.B
        L = a + b
        # 摆法一：中间斜放 c² 正方形
        conf_a = [
            [(0, 0), (a, 0), (0, b)],
            [(a, 0), (L, 0), (L, a)],
            [(L, a), (L, L), (b, L)],
            [(b, L), (0, L), (0, b)],
        ]
        # 摆法二：留下 a² 与 b² 两个正方形
        conf_b = [
            [(0, a), (a, a), (0, L)],
            [(a, 0), (L, 0), (L, a)],
            [(a, a), (a, L), (0, L)],
            [(a, 0), (L, a), (a, a)],
        ]
        inner_a = [(a, 0), (L, a), (b, L), (0, b)]          # c²
        inner_b = [[(0, 0), (a, 0), (a, a), (0, a)],
                   [(a, a), (L, a), (L, L), (a, L)]]        # a²、b²
        return L, conf_a, conf_b, inner_a, inner_b

    def draw(self, cr, w, h, t, text):
        L, conf_a, conf_b, inner_a, inner_b = self._configs()
        # 8s 一个来回：0-3s 摆法一，3-5s 过渡，5-8s 摆法二，8s 后折返
        cycle = 12.0
        ph = (t % cycle) / cycle
        p = smooth((0.5 - abs(ph - 0.5)) * 2 / 0.4)   # 0→1→0 的平滑三角波
        unit = min(w, h) * 0.66 / L
        ox = w * 0.5 - L * unit / 2
        oy = h * 0.52 - L * unit / 2

        def P(pt):
            return (ox + pt[0] * unit, oy + pt[1] * unit)

        cr.set_source_rgba(*WHITE, 0.5)
        cr.set_line_width(1.5)
        cr.rectangle(ox, oy, L * unit, L * unit)
        cr.stroke()

        for ta, tb in zip(conf_a, conf_b):
            tri = [P((lerp(ta[i][0], tb[i][0], p), lerp(ta[i][1], tb[i][1], p)))
                   for i in range(3)]
            cr.set_source_rgba(*ORANGE, 0.75)
            polyline(cr, tri, close=True)
            cr.fill_preserve()
            cr.set_source_rgb(*ORANGE)
            cr.set_line_width(1.2)
            cr.stroke()

        # 内部正方形区域描边（随 p 交叉淡化）
        cr.set_line_width(2.2)
        cr.set_source_rgba(*CYAN, 1 - p)
        polyline(cr, [P(pt) for pt in inner_a], close=True)
        cr.stroke()
        if p < 0.6:
            text.draw(cr, *P((L / 2, L / 2)), 'c²', lerp3(CYAN, WHITE, 0.3),
                      scale=1.6, center=True, bold=True)
        cr.set_source_rgba(*GREEN, p)
        for sq in inner_b:
            polyline(cr, [P(pt) for pt in sq], close=True)
            cr.stroke()
        if p > 0.4:
            text.draw(cr, *P((self.A / 2, self.A / 2)), 'a²', GREEN,
                      scale=1.4, center=True, bold=True)
            text.draw(cr, *P(((self.A + L) / 2, (self.A + L) / 2)), 'b²', GREEN,
                      scale=1.4, center=True, bold=True)


class PiPolygonScene(Scene):
    """割圆术：圆内接/外切正多边形周长夹逼 π（刘徽、阿基米德）。"""

    name = 'pi_polygon'
    title = '割圆术 逼近 π'
    formula = 'n·sin(π/n) < π < n·tan(π/n)'
    duration = 18.0

    def draw(self, cr, w, h, t, text):
        cx, cy = w * 0.42, h * 0.5
        R = min(w, h) * 0.36
        k = min(8, int(t / 1.9))
        n = 6 * (2 ** k)

        cr.set_source_rgba(*DIM, 0.8)
        cr.set_line_width(1.2)
        cr.arc(cx, cy, R, 0, TAU)
        cr.stroke()

        for poly, col, rr in (('in', CYAN, R * math.cos(math.pi / n)),
                              ('out', ORANGE, R / math.cos(math.pi / n))):
            pts = [(cx + rr * math.cos(TAU * i / n), cy + rr * math.sin(TAU * i / n))
                   for i in range(n)]
            cr.set_source_rgba(*col, 0.9)
            cr.set_line_width(1.3)
            polyline(cr, pts, close=True)
            cr.stroke()

        lo = n * math.sin(math.pi / n)
        hi = n * math.tan(math.pi / n)
        tx = w * 0.78
        text.draw(cr, tx, h * 0.30, '边数 n = %d' % n, WHITE, scale=1.1, center=True)
        text.draw(cr, tx, h * 0.38, '下界  %.8f' % lo, CYAN, center=True)
        text.draw(cr, tx, h * 0.44, 'π  = 3.14159265…', GOLD, center=True)
        text.draw(cr, tx, h * 0.50, '上界  %.8f' % hi, ORANGE, center=True)


class PiMonteCarloScene(Scene):
    """蒙特卡洛投点估算 π：圆内点数 / 总点数 ≈ π/4。"""

    name = 'pi_monte'
    title = '蒙特卡洛估算 π'
    formula = 'π ≈ 4 ×（圆内点数 / 总点数）'
    duration = 18.0

    def __init__(self):
        self.surf = None
        self.inside = 0
        self.total = 0

    def draw(self, cr, w, h, t, text):
        if self.surf is None or self.surf.get_width() != w:
            self.surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            self.inside = self.total = 0

        s = min(w, h) * 0.70
        ox, oy = w * 0.26 - s / 2, h * 0.5 - s / 2
        sctx = cairo.Context(self.surf)
        for _ in range(500):
            x, y = random.random(), random.random()
            inside = x * x + y * y <= 1.0
            self.total += 1
            self.inside += inside
            sctx.set_source_rgba(*(GOLD if inside else DIM), 0.9)
            sctx.rectangle(ox + x * s, oy + (1 - y) * s, 1.3, 1.3)
            sctx.fill()
        del sctx
        cr.set_source_surface(self.surf, 0, 0)
        cr.paint()

        cr.set_source_rgba(*WHITE, 0.6)
        cr.set_line_width(1.4)
        cr.rectangle(ox, oy, s, s)
        cr.stroke()
        cr.arc(ox, oy + s, s, -math.pi / 2, 0)
        cr.stroke()

        est = 4.0 * self.inside / max(1, self.total)
        tx = w * 0.72
        text.draw(cr, tx, h * 0.32, '投点 %s' % format(self.total, ','), WHITE,
                  center=True)
        text.draw(cr, tx, h * 0.40, 'π ≈ %.6f' % est, GOLD, scale=1.4,
                  center=True, bold=True)
        text.draw(cr, tx, h * 0.48, '真值 3.141593', DIM, center=True)


class FourierSquareScene(Scene):
    """傅里叶级数：奇次谐波正弦波叠加，逼近方波。"""

    name = 'fourier_square'
    title = '傅里叶级数：正弦波拼出方波'
    formula = 'f(x) = (4/π)·Σ sin((2k+1)x)/(2k+1)'
    duration = 20.0

    def draw(self, cr, w, h, t, text):
        K = min(25, 1 + int(t / 0.75))
        x0, x1 = w * 0.08, w * 0.92
        cy = h * 0.5
        amp = h * 0.22

        # 目标方波（虚线）
        cr.set_source_rgba(*DIM, 0.5)
        cr.set_line_width(1)
        cr.set_dash([5, 5])
        sq = []
        for i in range(700):
            xx = -math.pi + 3 * math.pi * i / 699
            fx = x0 + (xx + math.pi) / (3 * math.pi) * (x1 - x0)
            v = 1.0 if math.sin(xx) >= 0 else -1.0
            sq.append((fx, cy - v * amp))
        polyline(cr, sq)
        cr.stroke()
        cr.set_dash([])

        # 前 3 个谐波分量
        for k in range(min(3, K)):
            cr.set_source_rgba(*lerp3(GREEN, CYAN, k / 2), 0.35)
            cr.set_line_width(1)
            pts = []
            for i in range(700):
                xx = -math.pi + 3 * math.pi * i / 699
                fx = x0 + (xx + math.pi) / (3 * math.pi) * (x1 - x0)
                pts.append((fx, cy - amp * (4 / math.pi) *
                            math.sin((2 * k + 1) * xx) / (2 * k + 1)))
            polyline(cr, pts)
            cr.stroke()

        # 叠加结果
        cr.set_source_rgb(*GOLD)
        cr.set_line_width(2.2)
        pts = []
        for i in range(900):
            xx = -math.pi + 3 * math.pi * i / 899
            fx = x0 + (xx + math.pi) / (3 * math.pi) * (x1 - x0)
            v = sum(math.sin((2 * k + 1) * xx) / (2 * k + 1) for k in range(K))
            pts.append((fx, cy - amp * (4 / math.pi) * v))
        polyline(cr, pts)
        cr.stroke()
        text.draw(cr, w * 0.5, h * 0.90, '叠加项数 K = %d' % K, WHITE,
                  scale=1.1, center=True)


class EulerScene(Scene):
    """欧拉公式：单位圆上 e^{iθ} 旋转，投影描出正弦波；θ=π 时 e^{iπ}+1=0。"""

    name = 'euler'
    title = '欧拉公式 Euler’s Formula'
    formula = 'e^{iθ} = cos θ + i·sin θ'
    duration = 21.0

    def draw(self, cr, w, h, t, text):
        R = min(w, h) * 0.21
        ccx, ccy = w * 0.24, h * 0.5
        th = t * 0.75
        period = TAU / 0.75

        # 单位圆与旋转半径
        cr.set_source_rgba(*DIM, 0.7)
        cr.set_line_width(1.2)
        cr.arc(ccx, ccy, R, 0, TAU)
        cr.stroke()
        px, py = ccx + R * math.cos(th), ccy - R * math.sin(th)
        cr.set_source_rgb(*CYAN)
        cr.set_line_width(2)
        cr.move_to(ccx, ccy)
        cr.line_to(px, py)
        cr.stroke()
        cr.set_source_rgb(*GOLD)
        cr.arc(px, py, 4.5, 0, TAU)
        cr.fill()
        # 转角 θ 的小扇形（逆时针）
        thm = th % TAU
        if thm > 0.02:
            cr.set_source_rgba(*DIM, 0.35)
            cr.move_to(ccx, ccy)
            for i in range(33):
                aa = thm * i / 32
                cr.line_to(ccx + R * 0.3 * math.cos(aa), ccy - R * 0.3 * math.sin(aa))
            cr.close_path()
            cr.fill()

        # 右侧正弦波：横轴为 θ
        wx0 = w * 0.42
        wx1 = w * 0.95
        pts = []
        span = min(th, TAU)
        n = 400
        for i in range(n + 1):
            x2 = span * i / n
            fx = wx0 + (x2 / TAU) * (wx1 - wx0)
            pts.append((fx, ccy - R * math.sin(th - span + x2)))
        cr.set_source_rgb(*MAGENTA)
        cr.set_line_width(2)
        polyline(cr, pts)
        cr.stroke()
        # 投影虚线
        cr.set_source_rgba(*WHITE, 0.4)
        cr.set_line_width(1)
        cr.set_dash([3, 4])
        cr.move_to(px, py)
        cr.line_to(pts[-1][0], pts[-1][1])
        cr.stroke()
        cr.set_dash([])
        text.draw(cr, (wx0 + wx1) / 2, ccy + R + 22, 'sin θ 的展开', DIM, center=True)

        # θ = π 附近闪现最美等式
        phase = (th % TAU) / TAU
        near = abs(phase - 0.5)
        alpha = max(0.0, 1.0 - near / 0.09)
        if alpha > 0.02:
            cr.set_source_rgba(*GOLD, alpha)
            text.draw(cr, w * 0.68, h * 0.22, 'e^{iπ} + 1 = 0', GOLD,
                      scale=2.0, center=True, bold=True)
            text.draw(cr, w * 0.68, h * 0.22 + 40,
                      '0、1、π、e、i —— 五个常数，一个等式', WHITE, scale=0.9,
                      center=True)
        text.draw(cr, ccx, ccy - R - 22, 'θ = %.2f rad' % (th % TAU), DIM,
                  center=True)


class ExteriorAnglesScene(Scene):
    """多边形外角和：小车沿边走一圈，方向共转过 360°。"""

    name = 'exterior'
    title = '多边形外角和 Exterior Angles'
    formula = '任意凸多边形：外角和恒等于 360°'
    duration = 20.0
    NS = [3, 4, 5, 6, 8]
    COLORS = [GOLD, CYAN, GREEN, MAGENTA, ORANGE]

    def draw(self, cr, w, h, t, text):
        seg = self.duration / len(self.NS)
        idx = min(len(self.NS) - 1, int(t / seg))
        n = self.NS[idx]
        local = t - idx * seg
        col = self.COLORS[idx]

        cx, cy = w * 0.36, h * 0.5
        R = min(w, h) * 0.30
        vs = [(cx + R * math.cos(TAU * i / n - math.pi / 2),
               cy + R * math.sin(TAU * i / n - math.pi / 2)) for i in range(n)]

        cr.set_source_rgb(*WHITE)
        cr.set_line_width(2)
        polyline(cr, vs, close=True)
        cr.stroke()

        # 小车位置：沿边匀速，每边 1/seg 的时间
        edge_t = seg / n
        e = min(n - 1, int(local / edge_t))
        q = smooth((local - e * edge_t) / edge_t)
        car = (lerp(vs[e][0], vs[(e + 1) % n][0], q),
               lerp(vs[e][1], vs[(e + 1) % n][1], q))

        # 已经过的顶点画外角弧 + 右侧累积圆扇形
        accx, accy = w * 0.76, h * 0.5
        accR = min(w, h) * 0.20
        acc = 0.0
        for i in range(min(e + 1, n)):
            ext = TAU / n
            a0 = -math.pi / 2 + i * ext
            cr.set_source_rgba(*lerp3(col, WHITE, i / max(n - 1, 1)), 0.75)
            cr.arc(vs[i][0], vs[i][1], R * 0.22,
                   math.atan2(vs[i][1] - cy, vs[i][0] - cx),
                   math.atan2(vs[i][1] - cy, vs[i][0] - cx) + ext)
            cr.stroke()
            cr.move_to(accx, accy)
            cr.arc(accx, accy, accR, a0, a0 + ext)
            cr.close_path()
            cr.fill()
            acc += ext

        cr.set_source_rgb(*GOLD)
        cr.arc(car[0], car[1], 5, 0, TAU)
        cr.fill()
        text.draw(cr, accx, accy + accR + 26,
                  '已累积 %.0f° / 360°' % math.degrees(acc), WHITE, center=True)
        text.draw(cr, cx, h * 0.90, '正%d边形：每个外角 %.0f°' % (n, 360 / n),
                  col, center=True)


class SeriesScene(Scene):
    """无限等比级数：1/2 + 1/4 + 1/8 + ⋯ = 1，面积逐次取半。"""

    name = 'series'
    title = '无限等比级数 Geometric Series'
    formula = '1/2 + 1/4 + 1/8 + 1/16 + ⋯ = 1'
    duration = 15.0
    COLORS = [CYAN, GOLD, MAGENTA, GREEN, ORANGE, PURPLE, BLUE, RED]

    def draw(self, cr, w, h, t, text):
        s = min(w, h) * 0.62
        ox, oy = w * 0.5 - s / 2, h * 0.46 - s / 2
        cr.set_source_rgba(*WHITE, 0.5)
        cr.set_line_width(1.5)
        cr.rectangle(ox, oy, s, s)
        cr.stroke()

        k = min(9, int(t / 1.2))
        # 每次把剩余区域减半：交替竖切/横切
        x, y, ww, hh = ox, oy, s, s
        for i in range(k):
            if i % 2 == 0:
                rx, ry, rw, rh = x, y, ww / 2, hh
                x, ww = x + ww / 2, ww / 2
            else:
                rx, ry, rw, rh = x, y, ww, hh / 2
                y, hh = y + hh / 2, hh / 2
            cr.set_source_rgba(*self.COLORS[i % len(self.COLORS)], 0.55)
            cr.rectangle(rx, ry, rw, rh)
            cr.fill_preserve()
            cr.set_source_rgb(*self.COLORS[i % len(self.COLORS)])
            cr.stroke()
            if i < 6:
                text.draw(cr, rx + rw / 2, ry + rh / 2 - 7,
                          '1/%d' % (2 ** (i + 1)), WHITE, scale=0.95,
                          center=True, bold=True)

        total = 1 - 0.5 ** k if k else 0
        text.draw(cr, w * 0.5, h * 0.84,
                  '已填充 %d 块：和 = %.6f → 1' % (k, total), GOLD, scale=1.1,
                  center=True)


class UlamScene(Scene):
    """Ulam 素数螺旋：自然数盘成方螺旋，素点浮现神秘对角线。"""

    name = 'ulam'
    title = 'Ulam 素数螺旋'
    formula = '素数不是随机的——对角线里藏着规律（如 4n²+bn+c）'
    duration = 17.0
    N = 201

    def __init__(self):
        n = self.N
        limit = n * n + 1
        sieve = bytearray([1]) * limit
        sieve[0] = sieve[1] = 0
        for i in range(2, int(limit ** 0.5) + 1):
            if sieve[i]:
                sieve[i * i::i] = bytearray(len(sieve[i * i::i]))
        self.primes = sieve
        # 螺旋顺序坐标
        self.cells = []
        x = y = 0
        dx, dy = 1, 0
        steps = 1
        cx = cy = 0
        x, y = 0, 0
        count = 0
        while count < n * n:
            for _ in range(2):
                for _ in range(steps):
                    if count >= n * n:
                        break
                    self.cells.append((x, y))
                    x += dx
                    y += dy
                    count += 1
                dx, dy = -dy, dx
            steps += 1

    def draw(self, cr, w, h, t, text):
        n = self.N
        unit = min(w, h) * 0.86 / n
        ox, oy = w * 0.5 - n * unit / 2, h * 0.5 - n * unit / 2
        cnt = min(len(self.cells), int(t * len(self.cells) / 12.0))
        dot = max(0.9, unit * 0.42)
        for i in range(cnt):
            if self.primes[i + 1]:
                x, y = self.cells[i]
                cr.set_source_rgb(*lerp3(GOLD, ORANGE, (i % 97) / 97))
                cr.rectangle(ox + x * unit - dot / 2, oy + y * unit - dot / 2,
                             dot, dot)
                cr.fill()
        # 中心 1 的位置
        cr.set_source_rgb(*WHITE)
        cr.arc(w * 0.5, h * 0.5, 2.5, 0, TAU)
        cr.fill()
        text.draw(cr, w * 0.5, h * 0.955, '已排布 %s 个自然数' % format(cnt, ','),
                  DIM, center=True)


class EpicycleScene(Scene):
    """傅里叶圆规：一串首尾相接的旋转圆规画出心形（任意图形的傅里叶合成）。"""

    name = 'epicycles'
    title = '傅里叶圆规 Fourier Epicycles'
    formula = '任意闭合曲线 = 一组旋转圆的叠加   z(t) = Σ cₖ·e^{ikθ}'
    duration = 20.0
    M = 22          # 使用的圆规数（每侧）
    N = 96          # 路径采样点数

    def __init__(self):
        # 心形轮廓采样
        zs = []
        for i in range(self.N):
            u = TAU * i / self.N
            x = 16 * math.sin(u) ** 3
            y = 13 * math.cos(u) - 5 * math.cos(2 * u) - 2 * math.cos(3 * u) - math.cos(4 * u)
            zs.append(complex(x, y) / 16)   # 屏幕 y 轴翻转后尖角朝下
        # DFT
        coeffs = {}
        for k in range(-self.M, self.M + 1):
            c = sum(zs[n_] * cmath.exp(-1j * TAU * k * n_ / self.N)
                    for n_ in range(self.N)) / self.N
            coeffs[k] = c
        # 按幅值排序（大圆在外，视觉稳定）
        self.chain = sorted(((k, c) for k, c in coeffs.items() if k != 0),
                            key=lambda kc: -abs(kc[1]))
        self.c0 = coeffs[0]
        self.trail = []
        self.th = 0.0

    def draw(self, cr, w, h, t, text):
        s = min(w, h) * 0.30
        cx, cy = w * 0.5, h * 0.5
        dth = 0.030
        self.th += dth
        th = self.th

        x, y = self.c0.real, self.c0.imag
        cr.set_line_width(1.0)
        for k, c in self.chain:
            r = abs(c)
            nx = x + r * math.cos(TAU * k * th + cmath.phase(c))
            ny = y + r * math.sin(TAU * k * th + cmath.phase(c))
            # 圆规圆心在上一节末端（注意屏幕 y 轴翻转）
            cr.set_source_rgba(*CYAN, 0.30)
            cr.arc(cx + x * s, cy - y * s, r * s, 0, TAU)
            cr.stroke()
            cr.set_source_rgba(*WHITE, 0.55)
            cr.move_to(cx + x * s, cy - y * s)
            cr.line_to(cx + nx * s, cy - ny * s)
            cr.stroke()
            x, y = nx, ny

        tip = (cx + x * s, cy - y * s)
        self.trail.append(tip)
        if len(self.trail) > int(TAU / dth) + 10:
            del self.trail[:len(self.trail) - int(TAU / dth) - 10]

        ntr = len(self.trail)
        cr.set_line_width(2.2)
        prev = None
        for i, p_ in enumerate(self.trail):
            if prev is not None:
                cr.set_source_rgba(*MAGENTA, 0.15 + 0.8 * i / ntr)
                cr.move_to(*prev)
                cr.line_to(*p_)
                cr.stroke()
            prev = p_
        cr.set_source_rgb(*GOLD)
        cr.arc(tip[0], tip[1], 4, 0, TAU)
        cr.fill()


# ============================================================================
# 场景管理器
# ============================================================================

SCENES = [
    CardioidScene, RoseScene, ConicsScene, ButterflyScene, LissajousScene,
    SpirographScene, MultCircleScene, PhyllotaxisScene, GoldenSpiralScene,
    MandelbrotScene, JuliaScene, NewtonScene, KochScene, SierpinskiScene,
    PythTreeScene, PythProofScene, PiPolygonScene, PiMonteCarloScene,
    FourierSquareScene, EulerScene, ExteriorAnglesScene, SeriesScene,
    DragonScene, HilbertScene, FernScene, LorenzScene, DeJongScene,
    DoublePendulumScene, UlamScene, EpicycleScene,
]

FADE = 0.7        # 场景切换淡入淡出秒数


class MathShow:
    """场景轮播：随机挑一个与上一个不同的场景，播完自动切换。"""

    def __init__(self, font_size=15, speed=1.0, only=None):
        self.speed = max(0.1, speed)
        self.text = TextRenderer(font_size)
        self.classes = [c for c in SCENES if only is None or c.name == only] or SCENES
        self._scene = None
        self._t = 0.0
        self._last_cls = None
        self._surface = None

    def _ensure_surface(self, w, h):
        """返回一个尺寸为 (w,h) 的离屏 ARGB surface，尺寸变化时重建。"""
        if (self._surface is None or
                self._surface.get_width() != w or
                self._surface.get_height() != h):
            self._surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        return self._surface

    def _next(self):
        choices = [c for c in self.classes if c is not self._last_cls]
        if not choices:
            choices = self.classes
        self._last_cls = random.choice(choices)
        self._scene = self._last_cls()
        self._t = 0.0

    def step(self, elapsed_ms):
        self._t += elapsed_ms / 1000.0 * self.speed
        if self._scene is None or self._t >= self._scene.duration + FADE:
            self._next()

    def draw(self, cr, w, h):
        cr.set_source_rgb(*BG)
        cr.paint()
        if self._scene is None:
            return
        scene = self._scene

        cr.save()
        cr.rectangle(0, 0, w, h)
        cr.clip()
        scene.draw(cr, w, h, self._t, self.text)
        cr.restore()

        # 标题字幕（左上角半透明块）：中文小字、英文大字混排
        pad = 8
        tw = max(self.text.mixed_width(cr, scene.title, 1.15, 0.88, bold=True),
                 self.text.width(cr, scene.formula, 0.85)) + 2 * pad
        cr.set_source_rgba(0, 0, 0, 0.45)
        cr.rectangle(14, 14, tw, 58)
        cr.fill()
        self.text.draw_mixed(cr, 14 + pad, 20, scene.title, GOLD,
                             scale=1.15, cjk_scale=0.88, bold=True)
        self.text.draw(cr, 14 + pad, 46, scene.formula, DIM, scale=0.85)

        # 切换淡入淡出
        a = 0.0
        if self._t < FADE:
            a = 1 - self._t / FADE
        elif self._t > scene.duration:
            a = (self._t - scene.duration) / FADE
        if a > 0:
            cr.set_source_rgba(*BG, min(1.0, a))
            cr.paint()


def run_preview(args):
    """独立窗口预览模式（wid == 0 时使用）。"""
    win = Gtk.Window(title='数学之美屏保预览 (Esc 或关闭窗口退出)')
    win.set_default_size(1000, 700)
    win.set_app_paintable(True)

    show = MathShow(font_size=args.font_size, speed=args.speed, only=args.scene)
    da = Gtk.DrawingArea()

    def on_draw(da, cr):
        show.draw(cr, da.get_allocated_width(), da.get_allocated_height())
        return False

    da.connect('draw', on_draw)
    win.add(da)

    def tick():
        show.step(1000 / FPS)
        da.queue_draw()
        return True

    GLib.timeout_add(int(1000 / FPS), tick)

    def on_key(widget, event):
        if event.keyval == 0xff1b:  # Escape
            Gtk.main_quit()
        return False

    win.connect('destroy', Gtk.main_quit)
    win.connect('delete-event', Gtk.main_quit)
    win.connect('key-press-event', on_key)
    win.show_all()
    Gtk.main()
    return 0


def run_embedded(args, wid):
    """嵌入模式：直接 cairo 绘制到 xfce4-screensaver 提供的 X11 窗口。"""
    display = Gdk.Display.get_default()
    if display is None:
        sys.stderr.write('math: no Gdk display (DISPLAY=%r)\n' % os.environ.get('DISPLAY'))
        return 1

    try:
        fw = GdkX11.X11Window.foreign_new_for_display(display, wid)
    except Exception:
        sys.stderr.write('math: foreign_new_for_display failed for %#x\n' % wid)
        traceback.print_exc()
        return 1
    if fw is None:
        sys.stderr.write('math: foreign window is None for %#x\n' % wid)
        return 1

    show = MathShow(font_size=args.font_size, speed=args.speed, only=args.scene)

    def tick():
        try:
            w, h = fw.get_width(), fw.get_height()
            if w <= 0 or h <= 0:
                return True  # 窗口尚未配置好，下一帧再试
            # 离屏双缓冲：先把整帧完整绘制到 ImageSurface，再一次性贴到窗口，
            # 避免直接在 X11 窗口上「先清屏后重绘」造成的黑帧闪烁。
            surf = show._ensure_surface(w, h)
            ocr = cairo.Context(surf)
            try:
                show.draw(ocr, w, h)
            finally:
                del ocr
            surf.flush()
            cr = Gdk.cairo_create(fw)
            try:
                cr.set_source_surface(surf, 0, 0)
                cr.paint()
            finally:
                del cr  # 释放 cairo context
            show.step(1000 / FPS)
        except Exception:
            sys.stderr.write('math tick error:\n')
            traceback.print_exc()
        return True

    GLib.timeout_add(int(1000 / FPS), tick)
    # xfce4-screensaver 负责子进程生命周期（停止时发信号）；这里仅跑主循环
    Gtk.main()
    return 0


def main():
    parser = argparse.ArgumentParser(
        description='数学之美屏保 (xfce4-screensaver 主题)：经典曲线 / 分形 / 混沌 / 动态证明轮播')
    parser.add_argument('--font-size', type=int, default=15,
                        help='字幕字体大小（像素），默认 15')
    parser.add_argument('--speed', type=float, default=1.0,
                        help='动画速度倍率，默认 1.0')
    parser.add_argument('--scene', default=None,
                        help='只播放指定场景（调试用），名称见 --list')
    parser.add_argument('--list', action='store_true',
                        help='列出全部场景名称后退出')
    parser.add_argument('--window-id', default=None,
                        help='覆盖 XSCREENSAVER_WINDOW（十六进制），一般不用手动传')
    args = parser.parse_args()

    if args.list:
        for c in SCENES:
            print('%-16s %s' % (c.name, c.title))
        return 0

    # 读取要绘制的窗口 ID（xfce4-screensaver 通过环境变量传入）
    wid_str = args.window_id or os.environ.get('XSCREENSAVER_WINDOW', '0')
    try:
        wid = int(wid_str, 0)   # 0x 前缀自动识别十六进制
    except ValueError:
        wid = 0

    if wid == 0:
        return run_preview(args)
    return run_embedded(args, wid)


if __name__ == '__main__':
    sys.exit(main())
