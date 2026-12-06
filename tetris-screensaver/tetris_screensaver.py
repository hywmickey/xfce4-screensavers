#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自定义屏幕保护程序：自动对弈的俄罗斯方块（xfce4-screensaver 主题）。

工作协议与 matrix_screensaver 一致：
  xfce4-screensaver 激活主题时设置环境变量 XSCREENSAVER_WINDOW=<hex X11 窗口 ID>，
  本程序直接用 cairo 绘制到该 X11 窗口（不依赖 Gtk.Plug）。
  若变量不存在/为 0，则以独立顶层窗口预览。

特性：内置启发式 AI 自动落子，无需任何输入；游戏结束后自动重开，无限运行。
"""
import os
import sys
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

# ---- 棋盘 ----
COLS = 10
ROWS = 20          # 可见行数；生成在顶部上方

# 七种方块（SRS 风格的包围盒，便于旋转）
SHAPES = {
    'I': {'grid': ['....',
                   '####',
                   '....',
                   '....'],
          'color': (0.20, 0.85, 0.95)},
    'O': {'grid': ['##',
                   '##'],
          'color': (0.95, 0.82, 0.10)},
    'T': {'grid': ['.#.',
                   '###',
                   '...'],
          'color': (0.70, 0.30, 0.90)},
    'S': {'grid': ['.##',
                   '##.',
                   '...'],
          'color': (0.30, 0.85, 0.35)},
    'Z': {'grid': ['##.',
                   '.##',
                   '...'],
          'color': (0.92, 0.25, 0.25)},
    'J': {'grid': ['#..',
                   '###',
                   '...'],
          'color': (0.30, 0.45, 0.98)},
    'L': {'grid': ['..#',
                   '###',
                   '...'],
          'color': (0.98, 0.58, 0.12)},
}
TYPES = list(SHAPES.keys())

FPS = 30


def rotate_grid(g, times=1):
    """顺时针旋转 90°，times 次。"""
    for _ in range(times % 4):
        g = [''.join(row) for row in zip(*g[::-1])]
    return g


def cells_of(grid):
    """返回 grid 中填充格的相对 (r, c) 列表。"""
    out = []
    for r, row in enumerate(grid):
        for c, ch in enumerate(row):
            if ch == '#':
                out.append((r, c))
    return out


class TetrisGame:
    """俄罗斯方块逻辑 + 绘制（与具体窗口无关）。"""

    def __init__(self, speed=1.0):
        self.speed = max(0.3, min(3.0, speed))
        self.board = None
        self.cur = None        # {'type','grid','x','y'}
        self.next_type = None
        self.score = 0
        self.lines = 0
        self.level = 1
        self.plan = None       # (target_rot, target_x)
        self.game_over = False
        self._over_timer = 0
        self._frame = 0
        self._drop_interval = 20
        self._layout = None
        self._small_layout = None
        self._last_size = (0, 0)
        self._surface = None      # 离屏双缓冲表面，避免直接画 X11 窗口时闪烁
        self.cols = COLS          # 运行时按屏幕比例动态调整（格子正方形 + 铺满全屏）
        self.rows = ROWS
        self._last_wh = (0, 0)
        self.reset()

    def _ensure_dimensions(self, w, h):
        """根据屏幕尺寸动态计算行列数：格子正方形、铺满全屏、总面积接近基准。

        格子正方形 ⇒ 列数:行数 ≈ 屏宽:屏高；保持总格子数 ≈ COLS*ROWS(200) 以维持
        游戏密度。cell 取 max(w/cols, h/rows) 使棋盘略大于屏幕，居中后均匀裁剪
        （裁剪量 < 1 格，视觉上全屏无黑边）。
        """
        if w <= 0 or h <= 0:
            return
        if self._last_wh == (w, h) and self.cols > 0:
            return
        self._last_wh = (w, h)
        area = COLS * ROWS              # 基准格数，保持游戏密度
        ratio = w / h
        cols = max(4, int(round((area * ratio) ** 0.5)))
        rows = max(4, int(round((area / ratio) ** 0.5)))
        if (cols, rows) != (self.cols, self.rows):
            self.cols, self.rows = cols, rows
            self.reset()                # 行列变化则重建棋盘

    # ---- 生命周期 ----
    def reset(self):
        self.board = [[None] * self.cols for _ in range(self.rows)]
        self.score = 0
        self.lines = 0
        self.level = 1
        self._drop_interval = max(5, int(12 / self.speed))
        self.game_over = False
        self._over_timer = 0
        self._frame = 0
        self.next_type = random.choice(TYPES)
        self._spawn()

    def _spawn(self):
        t = self.next_type
        self.next_type = self._choose_next_type()  # 危机时智能选块，安全时随机
        # 常规兜底：最高列距顶不足时削掉底部一行，棋盘整体下沉，避免堆高
        if self.rows - max(self._column_heights()) <= self.TRIM_HEADROOM:
            self._trim_bottom()
        grid = SHAPES[t]['grid']
        gw = len(grid[0])
        x = (self.cols - gw) // 2
        y = 0
        # 出生仍碰撞时继续削底（如 I 方块需额外顶部空间），保证永不清盘、无缝运行
        while self._collides(grid, x, y):
            self._trim_bottom()
        self.cur = {'type': t, 'grid': grid, 'x': x, 'y': y}
        self.plan = self._decide_plan()

    def _trim_bottom(self):
        """削掉最底部一行（无论是否填满），棋盘整体下沉一格，腾出顶部空间。"""
        self.board.pop()
        self.board.insert(0, [None] * self.cols)

    # ---- 碰撞 ----
    def _collides(self, grid, x, y, board=None):
        b = board if board is not None else self.board
        for r, c in cells_of(grid):
            bx, by = x + c, y + r
            if bx < 0 or bx >= self.cols or by >= self.rows:
                return True
            if by >= 0 and b[by][bx] is not None:
                return True
        return False

    # ---- 操作 ----
    def _move(self, dx):
        if self.cur is None:
            return False
        nx = self.cur['x'] + dx
        if not self._collides(self.cur['grid'], nx, self.cur['y']):
            self.cur['x'] = nx
            return True
        return False

    def _rotate(self):
        if self.cur is None:
            return False
        g = rotate_grid(self.cur['grid'], 1)
        # 简易墙踢：依次尝试偏移
        for dx in (0, -1, 1, -2, 2):
            if not self._collides(g, self.cur['x'] + dx, self.cur['y']):
                self.cur['grid'] = g
                self.cur['x'] += dx
                return True
        return False

    def _drop(self):
        if self.cur is None:
            return
        if not self._collides(self.cur['grid'], self.cur['x'], self.cur['y'] + 1):
            self.cur['y'] += 1
        else:
            self._lock()

    def _hard_drop_y(self, grid, x, board=None):
        y = 0
        while not self._collides(grid, x, y + 1, board):
            y += 1
        return y

    def _lock(self):
        grid = self.cur['grid']
        color = SHAPES[self.cur['type']]['color']
        for r, c in cells_of(grid):
            by = self.cur['y'] + r
            bx = self.cur['x'] + c
            if 0 <= by < self.rows and 0 <= bx < self.cols:
                self.board[by][bx] = color
        cleared = self._clear_lines()
        if cleared:
            self.lines += cleared
            self.score += [0, 100, 300, 500, 800][cleared] * self.level
            new_level = self.lines // 10 + 1
            if new_level != self.level:
                self.level = new_level
                self._drop_interval = max(5, int(12 / self.speed) - (self.level - 1))
        self._spawn()

    def _clear_lines(self):
        new_board = [row for row in self.board if any(cell is None for cell in row)]
        cleared = self.rows - len(new_board)
        for _ in range(cleared):
            new_board.insert(0, [None] * self.cols)
        self.board = new_board
        return cleared

    # ---- AI：启发式评估（El-Tetris 权重，调整后更自然）----
    def _evaluate(self, board, cleared):
        heights = [0] * self.cols
        holes = 0
        for x in range(self.cols):
            seen = False
            h = 0
            for y in range(self.rows):
                if board[y][x] is not None:
                    if not seen:
                        h = self.rows - y   # 最高填充格决定列高（只记录一次）
                        seen = True
                elif seen:
                    holes += 1
            heights[x] = h
        agg = sum(heights)
        bump = sum(abs(heights[i] - heights[i + 1]) for i in range(self.cols - 1))
        # 权重：适度加强 agg（怕堆高）和 cleared（爱消行）以适应矮棋盘；
        # bumpiness 降到 -0.17，不追求绝对完美平整，允许表面有自然起伏。
        return (-0.62 * agg
                + 0.95 * cleared
                - 0.35663 * holes
                - 0.17 * bump)

    def _column_heights(self, board=None):
        """返回每列的填充高度（自底向上，0=空）。"""
        b = board if board is not None else self.board
        heights = [0] * self.cols
        for x in range(self.cols):
            for y in range(self.rows):
                if b[y][x] is not None:
                    heights[x] = self.rows - y
                    break
        return heights

    def _best_placement(self, grid, next_type=None, only_score=False):
        """枚举 grid 的所有旋转×列，模拟放置+消行。
        返回 (candidates, best_score)：candidates 为 [(score, grid, x, sim, cleared), ...]
        按分数降序排列；only_score=True 时不构建候选列表（仅返回最高分，用于前瞻快速求值）。
        next_type 提供时惩罚下一块无法出生的局面，并对单块前 K 名做 1 步前瞻精排。"""
        top_k = 5   # 前瞻只精排前 K 名，控制耗时（15×15 → 15+5×15 次评估）
        prelim = []   # (单块分数, g, x, sim, cleared)
        best_score = -1e18
        seen = set()
        for rot in range(4):
            g = rotate_grid(grid, rot)
            key = tuple(g)
            if key in seen:
                continue  # 跳过旋转对称产生的重复朝向
            seen.add(key)
            gw = len(g[0])
            for x in range(0, self.cols - gw + 1):
                if self._collides(g, x, 0):
                    continue
                land_y = self._hard_drop_y(g, x)
                sim = [row[:] for row in self.board]
                for r, c in cells_of(g):
                    by, bx = land_y + r, x + c
                    if 0 <= by < self.rows:
                        sim[by][bx] = True  # 占位即可，评估只看是否为空
                cleared = sum(1 for row in sim if all(cell is not None for cell in row))
                if cleared:
                    sim = [row for row in sim if any(cell is None for cell in row)]
                    for _ in range(cleared):
                        sim.insert(0, [None] * self.cols)
                score = self._evaluate(sim, cleared)
                if next_type is not None:
                    ng = SHAPES[next_type]['grid']
                    if self._collides(ng, (self.cols - len(ng[0])) // 2, 0, sim):
                        score -= 1000
                prelim.append((score, g, x, sim, cleared))
                if score > best_score:
                    best_score = score
        # 无 next_type（或仅需最高分）：直接返回单块评估结果
        if next_type is None or only_score:
            if only_score:
                return None, best_score
            prelim.sort(key=lambda c: c[0], reverse=True)
            return prelim, best_score
        # 有 next_type：对单块前 K 名做 1 步前瞻精排（模拟下一块最优落点，折扣累加价值）
        prelim.sort(key=lambda c: c[0], reverse=True)
        candidates = []
        best_score = -1e18
        for pscore, g, x, sim, cleared in prelim[:top_k]:
            ng = SHAPES[next_type]['grid']
            if self._collides(ng, (self.cols - len(ng[0])) // 2, 0, sim):
                final = pscore   # 下一块无法出生，已在单块阶段惩罚
            else:
                saved = self.board
                self.board = sim
                try:
                    _, sub_best = self._best_placement(ng, only_score=True)
                finally:
                    self.board = saved
                final = pscore + 0.5 * sub_best
            candidates.append((final, g, x, sim, cleared))
            if final > best_score:
                best_score = final
        candidates.sort(key=lambda c: c[0], reverse=True)
        return candidates, best_score

    def _decide_plan(self):
        if self.cur is None:
            return None
        heights = self._column_heights()
        max_h = max(heights) if heights else 0
        headroom = self.rows - max_h
        base = SHAPES[self.cur['type']]['grid']
        # headroom<=4（最高列距顶≤4）时启用 1 步前瞻：平衡精度与流畅度；
        # 更低局面单块评估足够且快，防止决策卡顿掉帧。
        use_lookahead = headroom <= 4
        candidates, best_score = self._best_placement(
            base, self.next_type if use_lookahead else None)
        if not candidates:
            return None
        # 动态随机性：局面越低越放松（落点自然随意），局面越高越保守（选接近最优，避免堆顶）
        noise = max(0.1, min(0.5, (headroom - 3) * 0.12))
        good = [c for c in candidates if c[0] >= best_score - noise]
        if len(good) < 2:            # 保证至少有 2 个可选，增加变化
            good = candidates[:2]
        chosen = random.choice(good)
        return (chosen[1], chosen[2])

    # 危机时智能选块：挑选放置后能化解局面（消行/降高/填洞）的方块
    CRISIS_HEADROOM = 7   # 顶部剩余行数 <= 此值时进入危机模式（提前自救）
    TRIM_HEADROOM = 4     # 顶部剩余行数 <= 此值时削底兜底（max_h>=7 即削，留足出生空间免清盘）

    def _choose_next_type(self):
        heights = self._column_heights()
        max_h = max(heights) if heights else 0
        if self.rows - max_h > self.CRISIS_HEADROOM:
            return random.choice(TYPES)   # 局面安全，随机出块保持自然
        scored = []
        for t in TYPES:
            candidates, _ = self._best_placement(SHAPES[t]['grid'])
            if not candidates:
                continue
            score, _, _, sim, cleared = candidates[0]   # 该方块的最优落点
            if sim is not None:
                max_h_after = max(self._column_heights(sim))
                # 危机定制评分：偏好消行、压低最高列（系数适度，不极端）
                score = score + 4.0 * cleared - 2.0 * max_h_after
            scored.append((score, t))
        scored.sort(key=lambda c: c[0], reverse=True)
        # 危机时选最优方块自救（精准消行/降压）；安全局面已随机出块，整体仍自然
        return scored[0][1]

    # ---- 每帧推进 ----
    def step(self):
        self._frame += 1
        if self.game_over:
            self._over_timer += 1
            if self._over_timer > FPS * 2:  # 2 秒后重开
                self.reset()
            return
        if self.cur is not None and self.plan is not None:
            target_grid, tx = self.plan
            # 先转到目标朝向，再平移到目标列（每帧至多一个动作，动画自然）
            if self.cur['grid'] != target_grid:
                self._rotate()
            elif self.cur['x'] != tx:
                self._move(1 if self.cur['x'] < tx else -1)
        # 重力
        if self._frame % self._drop_interval == 0:
            self._drop()

    # ---- 绘制 ----
    def _ensure_surface(self, w, h):
        """返回一个尺寸为 (w,h) 的离屏 ARGB surface，尺寸变化时重建。"""
        if (self._surface is None or
                self._surface.get_width() != w or
                self._surface.get_height() != h):
            self._surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        return self._surface

    def _ensure_layouts(self, cr):
        if self._layout is None:
            self._layout = PangoCairo.create_layout(cr)
            fd = Pango.FontDescription()
            fd.set_family('Monospace')
            fd.set_size(22 * Pango.SCALE)
            self._layout.set_font_description(fd)
            self._small_layout = PangoCairo.create_layout(cr)
            fd2 = Pango.FontDescription()
            fd2.set_family('Monospace')
            fd2.set_size(16 * Pango.SCALE)
            self._small_layout.set_font_description(fd2)

    def draw(self, cr, w, h):
        self._ensure_dimensions(w, h)   # 按屏幕比例动态设定行列数（正方形格子 + 铺满全屏）
        self._ensure_layouts(cr)
        # 背景
        cr.set_source_rgb(0.04, 0.04, 0.07)
        cr.rectangle(0, 0, w, h)
        cr.fill()

        # 布局：格子正方形，棋盘铺满全屏。cell 取较大值使棋盘略大于屏幕，
        # 居中后均匀裁剪（裁剪量 < 1 格），视觉上无黑边、方块不变形。
        cell = max(8.0, max(w / self.cols, h / self.rows))
        board_w = cell * self.cols
        board_h = cell * self.rows
        bx = (w - board_w) / 2
        by = (h - board_h) / 2

        # 棋盘底板
        cr.set_source_rgb(0.08, 0.08, 0.12)
        cr.rectangle(bx - 4, by - 4, board_w + 8, board_h + 8)
        cr.fill()
        cr.set_source_rgb(0.12, 0.12, 0.18)
        cr.rectangle(bx, by, board_w, board_h)
        cr.fill()

        # 网格线
        cr.set_source_rgba(0.25, 0.25, 0.35, 0.25)
        cr.set_line_width(1)
        for i in range(1, self.cols):
            cr.move_to(bx + i * cell, by)
            cr.line_to(bx + i * cell, by + board_h)
        for i in range(1, self.rows):
            cr.move_to(bx, by + i * cell)
            cr.line_to(bx + board_w, by + i * cell)
        cr.stroke()

        # 已锁定方块
        for y in range(self.rows):
            for x in range(self.cols):
                color = self.board[y][x]
                if color is not None:
                    self._draw_cell(cr, bx + x * cell, by + y * cell, cell, color)

        # 幽灵方块 + 当前方块
        if self.cur is not None and not self.game_over:
            land_y = self._hard_drop_y(self.cur['grid'], self.cur['x'])
            for r, c in cells_of(self.cur['grid']):
                self._draw_cell(cr, bx + (self.cur['x'] + c) * cell,
                                by + (land_y + r) * cell, cell,
                                SHAPES[self.cur['type']]['color'], ghost=True)
            for r, c in cells_of(self.cur['grid']):
                py = self.cur['y'] + r
                if py >= 0:
                    self._draw_cell(cr, bx + (self.cur['x'] + c) * cell,
                                    by + py * cell, cell,
                                    SHAPES[self.cur['type']]['color'])

        if self.game_over:
            cr.set_source_rgba(0, 0, 0, 0.6)
            cr.rectangle(bx, by, board_w, board_h)
            cr.fill()
            self._draw_text(cr, self._layout, bx + board_w // 2 - 60, by + board_h // 2 - 20,
                            'GAME OVER', (1.0, 0.4, 0.4))
            self._draw_text(cr, self._small_layout, bx + board_w // 2 - 70, by + board_h // 2 + 16,
                            'restarting...', (0.8, 0.8, 0.8))

    def _draw_cell(self, cr, x, y, size, color, ghost=False):
        r, g, b = color
        if ghost:
            cr.set_source_rgba(r, g, b, 0.22)
            cr.set_line_width(2)
            cr.rectangle(x + 2, y + 2, size - 4, size - 4)
            cr.stroke()
            return
        cr.set_source_rgb(r, g, b)
        cr.rectangle(x + 1, y + 1, size - 2, size - 2)
        cr.fill()
        # 高光
        cr.set_source_rgba(1, 1, 1, 0.25)
        cr.rectangle(x + 1, y + 1, size - 2, max(2, size // 6))
        cr.fill()
        # 边框
        cr.set_source_rgba(0, 0, 0, 0.45)
        cr.set_line_width(1)
        cr.rectangle(x + 1, y + 1, size - 2, size - 2)
        cr.stroke()

    def _draw_text(self, cr, layout, x, y, text, color):
        cr.set_source_rgb(*color)
        cr.move_to(x, y)
        layout.set_text(text, -1)
        PangoCairo.show_layout(cr, layout)


def run_preview(args):
    win = Gtk.Window(title='Tetris 屏保预览 (Esc 或关闭窗口退出)')
    win.set_default_size(720, 760)
    win.set_app_paintable(True)
    game = TetrisGame(speed=args.speed)
    da = Gtk.DrawingArea()

    def on_draw(da, cr):
        game.draw(cr, da.get_allocated_width(), da.get_allocated_height())
        return False

    da.connect('draw', on_draw)
    win.add(da)

    def tick():
        game.step()
        da.queue_draw()
        return True

    GLib.timeout_add(int(1000 / FPS), tick)

    def on_key(widget, event):
        if event.keyval == 0xff1b:
            Gtk.main_quit()
        return False

    win.connect('destroy', Gtk.main_quit)
    win.connect('delete-event', Gtk.main_quit)
    win.connect('key-press-event', on_key)
    win.show_all()
    Gtk.main()
    return 0


def run_embedded(args, wid):
    display = Gdk.Display.get_default()
    if display is None:
        sys.stderr.write('tetris: no Gdk display (DISPLAY=%r)\n' % os.environ.get('DISPLAY'))
        return 1
    try:
        fw = GdkX11.X11Window.foreign_new_for_display(display, wid)
    except Exception:
        sys.stderr.write('tetris: foreign_new_for_display failed for %#x\n' % wid)
        traceback.print_exc()
        return 1
    if fw is None:
        sys.stderr.write('tetris: foreign window is None for %#x\n' % wid)
        return 1

    game = TetrisGame(speed=args.speed)

    def tick():
        try:
            w, h = fw.get_width(), fw.get_height()
            if w <= 0 or h <= 0:
                return True
            game.step()
            # 离屏双缓冲：先把整帧完整绘制到 ImageSurface，再一次性贴到窗口，
            # 避免直接在 X11 窗口上「先清屏后重绘」造成的黑帧闪烁。
            surf = game._ensure_surface(w, h)
            ocr = cairo.Context(surf)
            try:
                game.draw(ocr, w, h)
            finally:
                del ocr
            surf.flush()
            cr = Gdk.cairo_create(fw)
            try:
                cr.set_source_surface(surf, 0, 0)
                cr.paint()
            finally:
                del cr
        except Exception:
            sys.stderr.write('tetris tick error:\n')
            traceback.print_exc()
        return True

    GLib.timeout_add(int(1000 / FPS), tick)
    Gtk.main()
    return 0


def main():
    parser = argparse.ArgumentParser(description='自动对弈俄罗斯方块屏保 (xfce4-screensaver 主题)')
    parser.add_argument('--speed', type=float, default=1.0,
                        help='下落速度倍率，默认 1.0（0.3~3.0）')
    parser.add_argument('--window-id', default=None,
                        help='覆盖 XSCREENSAVER_WINDOW（十六进制），一般不用手动传')
    args = parser.parse_args()

    wid_str = args.window_id or os.environ.get('XSCREENSAVER_WINDOW', '0')
    try:
        wid = int(wid_str, 0)
    except ValueError:
        wid = 0

    if wid == 0:
        return run_preview(args)
    return run_embedded(args, wid)


if __name__ == '__main__':
    sys.exit(main())
