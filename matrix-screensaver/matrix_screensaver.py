#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自定义屏幕保护程序：Matrix 数字雨（xfce4-screensaver 主题）。

工作协议（已通过诊断验证）：
  xfce4-screensaver 激活主题时，会设置环境变量
      XSCREENSAVER_WINDOW=<十六进制 X11 窗口 ID>
  本程序读取该变量，直接用 cairo 绘制到该 X11 窗口（不依赖 Gtk.Plug，
  因为在 xfce4-screensaver 的全屏窗口时序下，PyGObject 的 Gtk.Plug
  不会被正确 map / 分配尺寸，导致黑屏）。
  若该变量不存在（或为 0），则以独立顶层窗口运行，便于本地预览。

运行：
  预览：  python3 matrix_screensaver.py
  彩色：  python3 matrix_screensaver.py --color blue --speed 1.5
  嵌入：  XSCREENSAVER_WINDOW=0x12345 python3 matrix_screensaver.py
"""
import os
import sys
import random
import argparse
import traceback

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('GdkX11', '3.0')
gi.require_version('Pango', '1.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gtk, GLib, Gdk, GdkX11
from gi.repository import Pango, PangoCairo

# 字符集：片假名 + 数字 + 拉丁字母 + 符号（经典 Matrix 风格）
KATAKANA = ''.join(chr(c) for c in range(0xFF66, 0xFF9D))
DIGITS = '0123456789'
LATIN = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
SYMBOLS = ':・."=*+-<>¦｜'
CHARS = KATAKANA + DIGITS + LATIN + SYMBOLS

COLORS = {
    'green': (0.25, 1.0, 0.25),
    'blue':  (0.35, 0.65, 1.0),
    'red':   (1.0, 0.35, 0.35),
    'amber': (1.0, 0.75, 0.25),
    'white': (0.85, 0.95, 1.0),
    'pink':  (1.0, 0.45, 0.75),
}

FPS = 30


class MatrixRain:
    """与具体绘制目标无关的数字雨逻辑：给定 cairo context 画一帧。"""

    def __init__(self, font_size=16, speed=1.0, color=(0.25, 1.0, 0.25)):
        self.font_size = max(8, font_size)
        self.speed = max(0.1, speed)
        self.color = color

        self.cols = 0
        self.rows = 0
        self.drops = []        # 每列头部所在行（浮点）
        self.speeds = []       # 每列速度（行/帧）
        self.glyphs = []       # 每列当前字符缓存
        self.first_frame = True
        self._layout = None
        self._last_size = (0, 0)

    # ---- 尺寸变化时重建网格（幂等）----
    def resize(self, w, h):
        if (w, h) == self._last_size:
            return
        self._last_size = (w, h)
        self.cols = max(1, w // self.font_size)
        self.rows = max(1, h // self.font_size)
        self.drops = [float(random.randint(-self.rows, 0)) for _ in range(self.cols)]
        self.speeds = [random.uniform(0.2, 0.7) * self.speed for _ in range(self.cols)]
        self.glyphs = [[random.choice(CHARS) for _ in range(self.rows)]
                       for _ in range(self.cols)]
        self.first_frame = True

    # ---- 懒加载 Pango 布局（绑定到首个 cr，可跨帧复用）----
    def _ensure_layout(self, cr):
        if self._layout is None:
            self._layout = PangoCairo.create_layout(cr)
            fd = Pango.FontDescription()
            fd.set_family('Noto Sans Mono CJK SC, WenQuanYi Micro Hei Mono, Monospace')
            fd.set_size(self.font_size * Pango.SCALE)
            self._layout.set_font_description(fd)

    # ---- 每帧推进动画状态 ----
    def step(self):
        for i in range(self.cols):
            self.drops[i] += self.speeds[i]
            # 头部超出底部一段距离后，概率性重置到顶部
            if self.drops[i] - 12 > self.rows and random.random() < 0.12:
                self.drops[i] = float(random.randint(-25, -1))
                self.speeds[i] = random.uniform(0.2, 0.7) * self.speed
            # 字符随机闪烁变化
            if self.rows > 0 and random.random() < 0.06:
                r = random.randint(0, self.rows - 1)
                self.glyphs[i][r] = random.choice(CHARS)

    # ---- 画一帧到任意 cairo context ----
    def draw(self, cr, w, h):
        self._ensure_layout(cr)
        if self.cols == 0:
            self.resize(w, h)
            if self.cols == 0:
                return

        cell = self.font_size

        # 第一帧涂黑底；之后叠加半透明黑形成自然拖尾
        if self.first_frame:
            cr.set_source_rgb(0, 0, 0)
            cr.paint()
            self.first_frame = False
        else:
            cr.set_source_rgba(0, 0, 0, 0.18)
            cr.paint()

        r, g, b = self.color
        for c in range(self.cols):
            head = self.drops[c]
            # 画头部及上方数行，颜色从亮到暗渐变
            for k in range(0, 5):
                row = int(head) - k
                if row < 0 or row >= self.rows:
                    continue
                ch = self.glyphs[c][row]
                if k == 0:
                    # 头部最亮，偏白
                    cr.set_source_rgb(min(1.0, r + 0.55),
                                      min(1.0, g + 0.30),
                                      min(1.0, b + 0.55))
                else:
                    fade = max(0.0, 1.0 - k / 5.0)
                    cr.set_source_rgb(r * fade, g * fade, b * fade)
                self._layout.set_text(ch, -1)
                cr.move_to(c * cell, row * cell)
                PangoCairo.show_layout(cr, self._layout)


def run_preview(args, color):
    """独立窗口预览模式（wid == 0 时使用）。"""
    win = Gtk.Window(title='Matrix 屏保预览 (Esc 或关闭窗口退出)')
    win.set_default_size(900, 600)
    win.set_app_paintable(True)

    rain = MatrixRain(font_size=args.font_size, speed=args.speed, color=color)
    da = Gtk.DrawingArea()

    def on_configure(da, event):
        rain.resize(da.get_allocated_width(), da.get_allocated_height())
        return False

    def on_draw(da, cr):
        rain.draw(cr, da.get_allocated_width(), da.get_allocated_height())
        return False

    da.connect('configure-event', on_configure)
    da.connect('draw', on_draw)
    win.add(da)

    def tick():
        rain.step()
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


def run_embedded(args, color, wid):
    """嵌入模式：直接 cairo 绘制到 xfce4-screensaver 提供的 X11 窗口。"""
    display = Gdk.Display.get_default()
    if display is None:
        sys.stderr.write('matrix: no Gdk display (DISPLAY=%r)\n' % os.environ.get('DISPLAY'))
        return 1

    try:
        fw = GdkX11.X11Window.foreign_new_for_display(display, wid)
    except Exception:
        sys.stderr.write('matrix: foreign_new_for_display failed for %#x\n' % wid)
        traceback.print_exc()
        return 1
    if fw is None:
        sys.stderr.write('matrix: foreign window is None for %#x\n' % wid)
        return 1

    rain = MatrixRain(font_size=args.font_size, speed=args.speed, color=color)

    def tick():
        try:
            w, h = fw.get_width(), fw.get_height()
            if w <= 0 or h <= 0:
                return True  # 窗口尚未配置好，下一帧再试
            rain.resize(w, h)
            cr = Gdk.cairo_create(fw)
            try:
                rain.draw(cr, w, h)
            finally:
                del cr  # 释放 cairo context
            rain.step()
        except Exception:
            sys.stderr.write('matrix tick error:\n')
            traceback.print_exc()
        return True

    GLib.timeout_add(int(1000 / FPS), tick)
    # xfce4-screensaver 负责子进程生命周期（停止时发信号）；这里仅跑主循环
    Gtk.main()
    return 0


def main():
    parser = argparse.ArgumentParser(description='Matrix 数字雨屏保 (xfce4-screensaver 主题)')
    parser.add_argument('--font-size', type=int, default=16,
                        help='字体大小（像素），默认 16')
    parser.add_argument('--speed', type=float, default=1.0,
                        help='下落速度倍率，默认 1.0')
    parser.add_argument('--color', default='green',
                        choices=sorted(COLORS.keys()),
                        help='字符颜色，默认 green')
    parser.add_argument('--window-id', default=None,
                        help='覆盖 XSCREENSAVER_WINDOW（十六进制），一般不用手动传')
    args = parser.parse_args()

    color = COLORS[args.color]

    # 读取要绘制的窗口 ID（xfce4-screensaver 通过环境变量传入）
    wid_str = args.window_id or os.environ.get('XSCREENSAVER_WINDOW', '0')
    try:
        wid = int(wid_str, 0)   # 0x 前缀自动识别十六进制
    except ValueError:
        wid = 0

    if wid == 0:
        return run_preview(args, color)
    return run_embedded(args, color, wid)


if __name__ == '__main__':
    sys.exit(main())
