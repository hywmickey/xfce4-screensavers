#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自定义屏幕保护程序：自动对战的 Battle City（坦克大战，xfce4-screensaver 主题）。

工作协议与 tetris_screensaver 一致：
  xfce4-screensaver 激活主题时设置环境变量 XSCREENSAVER_WINDOW=<hex X11 窗口 ID>，
  本程序直接用 cairo 绘制到该 X11 窗口（不依赖 Gtk.Plug）。
  若变量不存在/为 0，则以独立顶层窗口预览。

特性：黄色玩家坦克由 AI 操控守卫基地，敌方坦克无限刷新进攻；
砖墙可被击穿、基地被毁后原地重建，双方阵亡均自动重生，永不结束。
"""
import os
import sys
import math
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

# ---- 地图基准规模（运行时按屏幕比例动态调整）----
COLS = 26
ROWS = 15
FPS = 30

# 格子类型
EMPTY, BRICK, STEEL, TREE, WATER, BASE = range(6)
# 方向
UP, RIGHT, DOWN, LEFT = range(4)
DIRS = {UP: (0, -1), RIGHT: (1, 0), DOWN: (0, 1), LEFT: (-1, 0)}

TANK_R = 0.40           # 坦克碰撞半径（格）
BULLET_SPEED = 11.0     # 格/秒
MAX_ENEMIES = 4

# 敌方车型：(颜色, 速度 格/秒, 开火间隔 秒)
ENEMY_KINDS = [
    ((0.62, 0.66, 0.60), 2.1, 1.55),   # 普通 灰绿
    ((0.45, 0.80, 0.45), 3.1, 1.70),   # 快速 浅绿
    ((0.85, 0.42, 0.38), 1.9, 0.95),   # 火力 红
]
PLAYER_COLOR = (0.95, 0.80, 0.20)

# 基地 U 形护墙偏移
BASE_WALL = [(-1, 0), (1, 0), (-1, -1), (0, -1), (1, -1)]
BASE_HP = 4                 # 基地耐久（中弹次数），被击穿后原地重建

# 基地鹰形像素图（# = 鹰身）
EAGLE = [
    '.##..##.',
    '.######.',
    '..####..',
    '.######.',
    '########',
    '..####..',
    '..####..',
    '.##..##.',
]


class Tank:
    def __init__(self, x, y, direction, side, color, speed, fire_interval):
        self.x = x                  # 中心格坐标（浮点）
        self.y = y
        self.dir = direction
        self.side = side            # 'player' / 'enemy'
        self.color = color
        self.speed = speed
        self.fire_interval = fire_interval
        self.fire_cd = random.uniform(0.2, 0.8)
        self.think_cd = 0.0
        self.alive = True
        self.blocked = False
        self.track = 0.0            # 履带滚动累计（格）
        self.commit_t = 0.0         # 方向承诺剩余时间（防抖，避免频繁空转）
        self.hold_t = 0.0           # 站定对炮剩余时间（短暂，非僵直）
        self.mood = 'rusher'        # 敌人性格：rusher 冲基地 / hunter 找玩家 / wander 游走


class Bullet:
    def __init__(self, x, y, direction, side):
        self.x = x
        self.y = y
        self.dir = direction
        self.side = side


class Particle:
    def __init__(self, x, y, color, ttl, maxr):
        ang = random.uniform(0, math.tau)
        sp = random.uniform(0.5, 3.0)
        self.x = x
        self.y = y
        self.vx = math.cos(ang) * sp
        self.vy = math.sin(ang) * sp
        self.color = color
        self.t = 0.0
        self.ttl = ttl
        self.maxr = maxr


class BattleCityGame:
    """Battle City 逻辑 + 绘制（与具体窗口无关）。"""

    def __init__(self, speed=1.0):
        self.speed = max(0.3, min(3.0, speed))
        self.cols = COLS
        self.rows = ROWS
        self._last_wh = (0, 0)
        self._layout = None
        self._small_layout = None
        self._surface = None        # 离屏双缓冲表面，避免直接画 X11 窗口时闪烁
        self.reset()

    def _ensure_dimensions(self, w, h):
        """格子正方形、铺满全屏、总面积接近基准；行列变化则重建地图。"""
        if w <= 0 or h <= 0:
            return
        if self._last_wh == (w, h) and self.cols > 0:
            return
        self._last_wh = (w, h)
        area = COLS * ROWS
        ratio = w / h
        cols = max(10, int(round((area * ratio) ** 0.5)))
        rows = max(8, int(round((area / ratio) ** 0.5)))
        if (cols, rows) != (self.cols, self.rows):
            self.cols, self.rows = cols, rows
            self.reset()

    # ---- 生命周期 ----
    def reset(self):
        self.grid = [[EMPTY] * self.cols for _ in range(self.rows)]
        self.time = 0.0
        self.destroyed = 0          # 击毁敌方坦克总数
        self.deaths = 0             # 玩家阵亡次数
        self.wave = 1
        self.bullets = []
        self.particles = []
        self.enemies = []
        self.spawn_cd = 0.8
        self._gen_map()
        self.player = Tank(self.base_x - 2.5, self.base_y - 0.0,
                           UP, 'player', PLAYER_COLOR, 3.6, 0.26)
        if not self._can_be_at(self.player.x, self.player.y, self.player):
            self.player.x, self.player.y = self.base_x + 0.0, self.base_y - 2.0
        self.player.respawn_t = 0.0
        self._patrol = None
        self.repair_cd = 3.0
        self.stage_time = 0.0
        self.check_cd = 2.0
        for _ in range(2):
            self._spawn_enemy()

    def _gen_map(self):
        cols, rows = self.cols, self.rows
        g = self.grid
        self.base_x = cols // 2
        self.base_y = rows - 1
        # 中部随机地形团块（顶部两行留空供敌人出生）
        n_blobs = int(cols * rows * 0.08)
        for _ in range(n_blobs):
            kind = random.choices([BRICK, STEEL, TREE, WATER], [0.62, 0.10, 0.16, 0.12])[0]
            bw = random.choice([1, 2, 2, 3])
            bh = random.choice([1, 2, 2])
            bx = random.randrange(1, cols - bw - 1)
            by = random.randrange(2, rows - 3 - bh)
            for yy in range(by, by + bh):
                for xx in range(bx, bx + bw):
                    g[yy][xx] = kind
        self._fortify_base()

    def _fortify_base(self):
        """基地 U 形砖墙包围 + 耐久回满（重建时同样调用）。"""
        bx, by = self.base_x, self.base_y
        self.grid[by][bx] = BASE
        for dx, dy in BASE_WALL:
            x, y = bx + dx, by + dy
            if 0 <= x < self.cols and 0 <= y < self.rows:
                self.grid[y][x] = BRICK
        self.base_alive = True
        self.base_hp = BASE_HP

    def _repair_base_wall(self):
        """基地护墙缓慢自修复：每次补回一格缺失的砖，避免防御随时间崩坏。"""
        bx, by = self.base_x, self.base_y
        missing = [(bx + dx, by + dy) for dx, dy in BASE_WALL
                   if 0 <= bx + dx < self.cols and 0 <= by + dy < self.rows
                   and self.grid[by + dy][bx + dx] == EMPTY]
        if missing:
            x, y = random.choice(missing)
            self.grid[y][x] = BRICK
            self._burst(x + 0.5, y + 0.5, (0.6, 0.9, 0.6), 3, 0.3, 0.3)

    # ---- 碰撞 ----
    def _can_be_at(self, x, y, tank):
        r = TANK_R
        if x - r < 0 or y - r < 0 or x + r > self.cols or y + r > self.rows:
            return False
        x0 = int(math.floor(x - r))
        x1 = min(self.cols - 1, int(math.floor(x + r)))
        y0 = int(math.floor(y - r))
        y1 = min(self.rows - 1, int(math.floor(y + r)))
        for gy in range(y0, y1 + 1):
            for gx in range(x0, x1 + 1):
                if self.grid[gy][gx] in (BRICK, STEEL, WATER, BASE):
                    return False
        for o in self._all_tanks():
            if o is tank or not o.alive:
                continue
            if abs(x - o.x) < 2 * r * 0.95 and abs(y - o.y) < 2 * r * 0.95:
                return False
        return True

    def _all_tanks(self):
        return [self.player] + self.enemies

    def _set_dir(self, t, d):
        if t.dir == d:
            return
        t.dir = d
        # 转向时对齐车道中心，避免卡在半格
        nx, ny = t.x, t.y
        if d in (UP, DOWN):
            nx = math.floor(t.x) + 0.5
        else:
            ny = math.floor(t.y) + 0.5
        if self._can_be_at(nx, ny, t):
            t.x, t.y = nx, ny

    def _try_move(self, t, dt):
        dx, dy = DIRS[t.dir]
        step = t.speed * dt
        nx, ny = t.x + dx * step, t.y + dy * step
        if self._can_be_at(nx, ny, t):
            t.x, t.y = nx, ny
            t.blocked = False
            t.track += step
        else:
            t.blocked = True

    def _fire(self, t):
        if t.fire_cd > 0:
            return
        dx, dy = DIRS[t.dir]
        mx = t.x + dx * (TANK_R + 0.18)
        my = t.y + dy * (TANK_R + 0.18)
        self.bullets.append(Bullet(mx, my, t.dir, t.side))
        t.fire_cd = t.fire_interval

    def _los(self, a, b):
        """a→b 同轴视线是否无砖/钢阻挡（树、水不挡子弹）。"""
        if abs(a.x - b.x) < 0.6:
            gx = int(math.floor(a.x))
            y0, y1 = sorted([a.y, b.y])
            for gy in range(int(math.floor(y0)) + 1, int(math.floor(y1)) + 1):
                if 0 <= gy < self.rows and self.grid[gy][gx] in (BRICK, STEEL):
                    return False
            return True
        if abs(a.y - b.y) < 0.6:
            gy = int(math.floor(a.y))
            x0, x1 = sorted([a.x, b.x])
            for gx in range(int(math.floor(x0)) + 1, int(math.floor(x1)) + 1):
                if 0 <= gx < self.cols and self.grid[gy][gx] in (BRICK, STEEL):
                    return False
            return True
        return False

    # ---- 出生 / 死亡 ----
    def _spawn_enemy(self):
        spots = [self.cols * 0.12, self.cols * 0.5, self.cols * 0.88]
        random.shuffle(spots)
        for sx in spots:
            x = min(self.cols - 1.5, max(1.5, sx))
            y = 0.6
            probe = Tank(x, y, DOWN, 'enemy', (0, 0, 0), 0, 1)
            if self._can_be_at(x, y, probe):
                color, speed, fi = random.choice(ENEMY_KINDS)
                t = Tank(x, y, DOWN, 'enemy', color, speed, fi)
                t.mood = random.choice(['rusher', 'hunter', 'wander'])
                self.enemies.append(t)
                self._burst(x, y, (0.9, 0.9, 0.9), 6, 0.4, 0.35)
                return

    def _respawn_player(self):
        p = self.player
        for dx in (-2.5, 2.5, -4.5, 4.5):
            x = min(self.cols - 1.0, max(1.0, self.base_x + dx))
            y = self.base_y - 0.0
            if self._can_be_at(x, y, p):
                p.x, p.y = x, y
                p.dir = UP
                p.alive = True
                p.fire_cd = 0.3
                p.commit_t = 0.0
                p.hold_t = 0.0
                self._burst(x, y, PLAYER_COLOR, 8, 0.4, 0.35)
                return
        p.respawn_t = 0.4   # 暂时没空位，稍后再试

    def _kill_enemy(self, t):
        t.alive = False
        self.destroyed += 1
        self._burst(t.x, t.y, (1.0, 0.65, 0.2), 12, 0.5, 0.55)

    def _kill_player(self):
        p = self.player
        p.alive = False
        p.respawn_t = 1.5
        self.deaths += 1
        self._burst(p.x, p.y, (1.0, 0.7, 0.25), 14, 0.55, 0.6)

    def _destroy_base(self):
        self.base_alive = False
        self.base_timer = 2.2
        self.grid[self.base_y][self.base_x] = EMPTY
        self._burst(self.base_x + 0.5, self.base_y + 0.5, (1.0, 0.6, 0.2), 30, 0.9, 0.9)

    def _burst(self, x, y, color, n, maxr, ttl):
        for _ in range(n):
            self.particles.append(Particle(x, y, color,
                                           ttl * random.uniform(0.6, 1.2), maxr))

    # ---- AI ----
    def _enemy_choose_dir(self, t):
        p = self.player
        # 性格决定基本倾向：rusher 直冲基地、hunter 找玩家决斗、wander 游走
        if t.mood == 'rusher':
            w = {UP: 0.3, DOWN: 3.2, LEFT: 0.9, RIGHT: 0.9}
        elif t.mood == 'hunter':
            w = {UP: 1.0, DOWN: 1.2, LEFT: 1.0, RIGHT: 1.0}
        else:
            w = {UP: 1.0, DOWN: 1.5, LEFT: 1.3, RIGHT: 1.3}
        if p.alive:
            chase = 2.2 if t.mood == 'hunter' else 1.0
            if p.x < t.x:
                w[LEFT] += chase
            else:
                w[RIGHT] += chase
            if p.y > t.y:
                w[DOWN] += 0.6 * chase
            else:
                w[UP] += 0.4 * chase
        if t.blocked:
            w[t.dir] = 0.05
        dirs = [UP, RIGHT, DOWN, LEFT]
        return random.choices(dirs, [w[d] for d in dirs])[0]

    def _enemy_ai(self, t, dt):
        t.fire_cd -= dt
        t.think_cd -= dt
        p = self.player
        # 开火决策
        if t.fire_cd <= 0:
            fire = False
            if p.alive and abs(p.x - t.x) < 0.6:
                d = DOWN if p.y > t.y else UP
                if t.dir == d and self._los(t, p):
                    fire = random.random() < 0.45
                elif random.random() < 0.10:
                    self._set_dir(t, d)
            elif p.alive and abs(p.y - t.y) < 0.6:
                d = RIGHT if p.x > t.x else LEFT
                if t.dir == d and self._los(t, p):
                    fire = random.random() < 0.45
                elif random.random() < 0.10:
                    self._set_dir(t, d)
            if (not fire and t.dir == DOWN and self.base_alive
                    and abs(t.x - (self.base_x + 0.5)) < 0.6 and t.y < self.base_y):
                fire = random.random() < 0.18    # 朝基地方向压制（低频，基地偶尔告急）
            if not fire and random.random() < 0.05:
                fire = True                       # 随意开火打砖开路
            if fire:
                self._fire(t)
        if t.blocked or t.think_cd <= 0:
            t.think_cd = random.uniform(0.5, 1.4)
            self._set_dir(t, self._enemy_choose_dir(t))
        self._try_move(t, dt)

    def _dir_ok(self, t, d, dist=0.6):
        dx, dy = DIRS[d]
        return self._can_be_at(t.x + dx * dist, t.y + dy * dist, t)

    def _dir_toward(self, t, tx, ty):
        """朝目标的可行方向。优先沿用当前方向（防抖），再长轴，再换轴，最后随机可行。"""
        dx, dy = tx - t.x, ty - t.y
        opts = []
        if abs(dx) > 0.4:
            opts.append(RIGHT if dx > 0 else LEFT)
        if abs(dy) > 0.4:
            opts.append(DOWN if dy > 0 else UP)
        if len(opts) == 2 and abs(dy) > abs(dx):
            opts.reverse()
        if t.dir in opts and self._dir_ok(t, t.dir):
            return t.dir
        for d in opts:
            if self._dir_ok(t, d):
                return d
        feasible = [d for d in (UP, RIGHT, DOWN, LEFT) if self._dir_ok(t, d)]
        return random.choice(feasible) if feasible else t.dir

    def _detour_dir(self, t):
        """受阻时沿墙滑：优先可行的垂直方向，其次反向，最后随机可行。"""
        perp = [RIGHT, LEFT] if t.dir in (UP, DOWN) else [UP, DOWN]
        random.shuffle(perp)
        for d in perp:
            if self._dir_ok(t, d):
                return d
        back = (t.dir + 2) % 4
        if self._dir_ok(t, back):
            return back
        feasible = [d for d in (UP, RIGHT, DOWN, LEFT) if self._dir_ok(t, d)]
        return random.choice(feasible) if feasible else t.dir

    def _player_ai(self, dt):
        p = self.player
        p.fire_cd -= dt
        p.think_cd -= dt
        p.commit_t = max(0.0, p.commit_t - dt)
        p.hold_t = max(0.0, p.hold_t - dt)
        # 目标：综合「离玩家近 + 离基地近」威胁最大的敌人
        target = None
        best = None
        for e in self.enemies:
            if not e.alive:
                continue
            score = (math.hypot(e.x - p.x, e.y - p.y)
                     + 1.2 * math.hypot(e.x - self.base_x, e.y - self.base_y))
            if best is None or score < best:
                best = score
                target = e
        # 敌人尚在上半区 → 不深入追敌，基地附近游走守卫
        defend = target is None or target.y < self.rows * 0.40
        # 同轴目标 → 交战：及时瞄准 + 点射 + 「站定射击 / 小步移动」节奏
        if target is not None:
            aligned = False
            aim_d = p.dir
            if abs(p.x - target.x) < 0.6:
                aligned = True
                aim_d = DOWN if target.y > p.y else UP
            elif abs(p.y - target.y) < 0.6:
                aligned = True
                aim_d = RIGHT if target.x > p.x else LEFT
            if aligned:
                if p.dir != aim_d:
                    self._set_dir(p, aim_d)         # 及时瞄准（有效转向，非空转）
                toward_base = (aim_d == DOWN and self.base_alive
                               and abs(p.x - (self.base_x + 0.5)) < 0.6
                               and p.y < self.base_y)
                if not toward_base:
                    clear = self._los(p, target)
                    # 有视线积极点射；无视线偶尔打砖开路；不朝自家基地开火
                    if random.random() < (0.85 if clear else 0.30):
                        self._fire(p)
                if p.hold_t > 0:
                    return                          # 站定射击中
                if random.random() < 0.5:
                    p.hold_t = random.uniform(0.25, 0.5)
                    return                          # 进入短暂停射
                self._try_move(p, dt)               # 小步移动换节奏
                return
        # 非同轴：方向承诺期继续走（防抖核心）
        if p.commit_t > 0 and not p.blocked:
            self._try_move(p, dt)
            return
        # 受阻：沿墙绕障，而非原地乱转
        if p.blocked:
            self._set_dir(p, self._detour_dir(p))
            p.commit_t = random.uniform(0.2, 0.45)
            self._try_move(p, dt)
            return
        # 巡逻（基地周围区域游走，非一条线往返）或追击
        if defend:
            reached = (self._patrol is not None and
                       math.hypot(self._patrol[0] - p.x, self._patrol[1] - p.y) < 0.7)
            if self._patrol is None or reached or p.think_cd <= 0:
                self._patrol = (self.base_x + random.uniform(-4.0, 4.0),
                                self.base_y - random.uniform(1.0, 3.5))
                p.think_cd = random.uniform(0.8, 1.5)
            d = self._dir_toward(p, self._patrol[0], self._patrol[1])
        else:
            d = self._dir_toward(p, target.x, target.y)
        self._set_dir(p, d)
        p.commit_t = random.uniform(0.35, 0.75)
        self._try_move(p, dt)

    # ---- 主循环 ----
    def step(self):
        dt = self.speed / FPS
        self.time += dt
        self.stage_time += dt
        # 玩家
        p = self.player
        if p.alive:
            self._player_ai(dt)
        else:
            p.respawn_t -= dt
            if p.respawn_t <= 0:
                self._respawn_player()
        # 敌人
        for t in self.enemies:
            if t.alive:
                self._enemy_ai(t, dt)
        self.enemies = [t for t in self.enemies if t.alive]
        # 敌人刷新
        self.spawn_cd -= dt
        if self.spawn_cd <= 0:
            self.spawn_cd = 1.6
            if len(self.enemies) < MAX_ENEMIES:
                self._spawn_enemy()
        # 子弹
        self._update_bullets(dt)
        # 粒子
        for pt in self.particles:
            pt.t += dt
            pt.x += pt.vx * dt
            pt.y += pt.vy * dt
        self.particles = [pt for pt in self.particles if pt.t < pt.ttl]
        # 基地重建 / 护墙自修复
        if not self.base_alive:
            self.base_timer -= dt
            if self.base_timer <= 0:
                self._fortify_base()
                self.wave += 1
                self._burst(self.base_x + 0.5, self.base_y + 0.5,
                            (0.5, 1.0, 0.5), 12, 0.6, 0.5)
        else:
            self.repair_cd -= dt
            if self.repair_cd <= 0:
                self.repair_cd = 3.0
                self._repair_base_wall()
        # 过关：砖墙被打光或一局超时 → 换新地图（保留击毁计分，波次+1）
        self.check_cd -= dt
        if self.check_cd <= 0:
            self.check_cd = 2.0
            bricks = sum(row.count(BRICK) for row in self.grid)
            if self.base_alive and (bricks <= 8 or self.stage_time > 150):
                self._next_stage()

    def _next_stage(self):
        """进入下一波：重新生成地形，玩家/敌人归位，击毁与阵亡计分保留。"""
        self.wave += 1
        self.stage_time = 0.0
        self.bullets = []
        self.particles = []
        self.enemies = []
        self._gen_map()
        p = self.player
        p.alive = True
        p.dir = UP
        p.fire_cd = 0.3
        p.commit_t = 0.0
        p.hold_t = 0.0
        p.x = min(self.cols - 1.0, max(1.0, self.base_x - 2.5))
        p.y = self.base_y - 0.0
        if not self._can_be_at(p.x, p.y, p):
            p.x, p.y = self.base_x + 0.0, self.base_y - 2.0
        self._patrol = None
        self.spawn_cd = 1.0
        for _ in range(2):
            self._spawn_enemy()
        self._burst(self.base_x + 0.5, self.base_y - 1.5, (0.6, 1.0, 0.6), 14, 0.7, 0.6)

    def _update_bullets(self, dt):
        for b in list(self.bullets):
            dx, dy = DIRS[b.dir]
            b.x += dx * BULLET_SPEED * dt
            b.y += dy * BULLET_SPEED * dt
            if b.x < 0 or b.y < 0 or b.x >= self.cols or b.y >= self.rows:
                self.bullets.remove(b)
                continue
            gx = int(math.floor(b.x))
            gy = int(math.floor(b.y))
            tile = self.grid[gy][gx]
            if tile == BRICK:
                self.grid[gy][gx] = EMPTY
                self._burst(b.x, b.y, (0.7, 0.4, 0.2), 4, 0.3, 0.3)
                self.bullets.remove(b)
                continue
            if tile == STEEL:
                self._burst(b.x, b.y, (0.9, 0.9, 0.95), 3, 0.22, 0.2)
                self.bullets.remove(b)
                continue
            if tile == BASE:
                self.base_hp -= 1
                if self.base_hp <= 0:
                    self._destroy_base()
                else:
                    self._burst(b.x, b.y, (0.9, 0.8, 0.5), 5, 0.35, 0.35)
                self.bullets.remove(b)
                continue
            targets = [self.player] if b.side == 'enemy' else self.enemies
            hit = None
            for t in targets:
                if t.alive and abs(b.x - t.x) < TANK_R + 0.08 and abs(b.y - t.y) < TANK_R + 0.08:
                    hit = t
                    break
            if hit is not None:
                if hit.side == 'player':
                    self._kill_player()
                else:
                    self._kill_enemy(hit)
                self.bullets.remove(b)
        # 异向子弹对撞
        for a in list(self.bullets):
            if a.side != 'player' or a not in self.bullets:
                continue
            for b in list(self.bullets):
                if b.side == 'enemy' and abs(a.x - b.x) < 0.25 and abs(a.y - b.y) < 0.25:
                    if a in self.bullets:
                        self.bullets.remove(a)
                    if b in self.bullets:
                        self.bullets.remove(b)
                    break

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
            fd.set_weight(Pango.Weight.BOLD)
            fd.set_size(20 * Pango.SCALE)
            self._layout.set_font_description(fd)
            self._small_layout = PangoCairo.create_layout(cr)
            fd2 = Pango.FontDescription()
            fd2.set_family('Monospace')
            fd2.set_size(14 * Pango.SCALE)
            self._small_layout.set_font_description(fd2)

    def draw(self, cr, w, h):
        self._ensure_dimensions(w, h)
        self._ensure_layouts(cr)
        cr.set_source_rgb(0.02, 0.02, 0.03)
        cr.rectangle(0, 0, w, h)
        cr.fill()

        cell = max(8.0, max(w / self.cols, h / self.rows))
        board_w = cell * self.cols
        board_h = cell * self.rows
        bx = (w - board_w) / 2
        by = (h - board_h) / 2

        cr.set_source_rgb(0.05, 0.05, 0.07)
        cr.rectangle(bx, by, board_w, board_h)
        cr.fill()

        # 地形（树最后画，遮住坦克）
        for gy in range(self.rows):
            for gx in range(self.cols):
                tile = self.grid[gy][gx]
                if tile in (BRICK, STEEL, WATER):
                    self._draw_tile(cr, bx + gx * cell, by + gy * cell, cell, tile, gx, gy)
        # 基地
        self._draw_base(cr, bx + self.base_x * cell, by + self.base_y * cell, cell)
        # 坦克
        for t in self._all_tanks():
            if t.alive:
                self._draw_tank(cr, bx, by, cell, t)
        # 子弹
        for b in self.bullets:
            px, py = bx + b.x * cell, by + b.y * cell
            cr.set_source_rgba(1.0, 0.9, 0.5, 0.35)
            cr.arc(px, py, cell * 0.16, 0, math.tau)
            cr.fill()
            cr.set_source_rgb(1.0, 0.98, 0.85)
            cr.rectangle(px - cell * 0.06, py - cell * 0.06, cell * 0.12, cell * 0.12)
            cr.fill()
        # 树（遮挡层）
        for gy in range(self.rows):
            for gx in range(self.cols):
                if self.grid[gy][gx] == TREE:
                    self._draw_tile(cr, bx + gx * cell, by + gy * cell, cell, TREE, gx, gy)
        # 爆炸粒子
        for pt in self.particles:
            k = pt.t / pt.ttl
            cr.set_source_rgba(pt.color[0], pt.color[1], pt.color[2], max(0.0, 1.0 - k))
            cr.arc(bx + pt.x * cell, by + pt.y * cell,
                   cell * pt.maxr * (0.3 + 0.7 * k), 0, math.tau)
            cr.fill()

        # HUD
        self._draw_text(cr, self._layout, 18, 14, 'BATTLE CITY', (0.95, 0.80, 0.25))
        info = 'DESTROYED %d   WAVE %d' % (self.destroyed, self.wave)
        self._draw_text(cr, self._small_layout, 18, 44, info, (0.75, 0.75, 0.78))
        if not self.base_alive:
            self._draw_text(cr, self._small_layout, 18, 66,
                            'BASE REBUILDING...', (0.95, 0.55, 0.35))

    def _draw_tile(self, cr, x, y, s, tile, gx, gy):
        if tile == BRICK:
            cr.set_source_rgb(0.52, 0.22, 0.10)
            cr.rectangle(x, y, s, s)
            cr.fill()
            cr.set_source_rgb(0.30, 0.11, 0.05)
            cr.set_line_width(max(1.0, s * 0.05))
            cr.move_to(x, y + s * 0.5)
            cr.line_to(x + s, y + s * 0.5)
            cr.move_to(x + s * 0.5, y)
            cr.line_to(x + s * 0.5, y + s * 0.5)
            cr.move_to(x + s * 0.25, y + s * 0.5)
            cr.line_to(x + s * 0.25, y + s)
            cr.move_to(x + s * 0.75, y + s * 0.5)
            cr.line_to(x + s * 0.75, y + s)
            cr.stroke()
        elif tile == STEEL:
            cr.set_source_rgb(0.58, 0.60, 0.64)
            cr.rectangle(x + 1, y + 1, s - 2, s - 2)
            cr.fill()
            cr.set_source_rgb(0.82, 0.84, 0.88)
            cr.rectangle(x + s * 0.15, y + s * 0.15, s * 0.7, s * 0.7)
            cr.fill()
            cr.set_source_rgb(0.45, 0.47, 0.52)
            cr.rectangle(x + s * 0.35, y + s * 0.35, s * 0.3, s * 0.3)
            cr.fill()
        elif tile == WATER:
            cr.set_source_rgb(0.07, 0.16, 0.45)
            cr.rectangle(x, y, s, s)
            cr.fill()
            cr.set_source_rgba(0.45, 0.65, 0.95, 0.7)
            cr.set_line_width(max(1.0, s * 0.06))
            ph = self.time * 2.2 + gx * 1.3 + gy * 0.7
            for i, yy in enumerate((0.32, 0.66)):
                off = math.sin(ph + i * 1.7) * s * 0.06
                cr.move_to(x + s * 0.12, y + s * yy + off)
                cr.line_to(x + s * 0.45, y + s * yy + off)
                cr.move_to(x + s * 0.58, y + s * yy - off)
                cr.line_to(x + s * 0.88, y + s * yy - off)
            cr.stroke()
        elif tile == TREE:
            cr.set_source_rgb(0.08, 0.32, 0.10)
            for dx, dy, rr in [(0.32, 0.36, 0.30), (0.68, 0.34, 0.28), (0.5, 0.66, 0.32)]:
                cr.arc(x + dx * s, y + dy * s, rr * s, 0, math.tau)
                cr.fill()
            cr.set_source_rgb(0.16, 0.48, 0.16)
            cr.arc(x + s * 0.4, y + s * 0.4, s * 0.13, 0, math.tau)
            cr.fill()
            cr.arc(x + s * 0.66, y + s * 0.58, s * 0.11, 0, math.tau)
            cr.fill()

    def _draw_base(self, cr, x, y, s):
        cr.set_source_rgb(0.10, 0.10, 0.12)
        cr.rectangle(x, y, s, s)
        cr.fill()
        n = len(EAGLE)
        px = s / n
        if self.base_alive:
            k = 0.45 + 0.55 * (self.base_hp / BASE_HP)   # 受伤变暗
            cr.set_source_rgb(0.80 * k, 0.80 * k, 0.74 * k)
        else:
            cr.set_source_rgb(0.25, 0.22, 0.20)
        for r, row in enumerate(EAGLE):
            for c, ch in enumerate(row):
                if ch == '#':
                    cr.rectangle(x + c * px, y + r * px, px + 0.5, px + 0.5)
                    cr.fill()

    def _draw_tank(self, cr, bx, by, cell, t):
        cx = bx + t.x * cell
        cy = by + t.y * cell
        s = cell
        length = s * 0.86
        track_w = s * 0.17
        body = s * 0.56
        cr.save()
        cr.translate(cx, cy)
        cr.rotate(t.dir * math.pi / 2)     # UP=0，朝上绘制
        # 履带
        cr.set_source_rgb(0.22, 0.22, 0.24)
        cr.rectangle(-length / 2, -length / 2, track_w, length)
        cr.fill()
        cr.rectangle(length / 2 - track_w, -length / 2, track_w, length)
        cr.fill()
        # 履带节（随移动滚动）
        cr.set_source_rgb(0.45, 0.45, 0.48)
        cr.set_line_width(max(1.0, s * 0.03))
        seg = length / 5.0
        off = (t.track * cell) % seg
        for i in range(6):
            yy = -length / 2 + ((i * seg + off) % length)
            cr.move_to(-length / 2, yy)
            cr.line_to(-length / 2 + track_w, yy)
            cr.move_to(length / 2 - track_w, yy)
            cr.line_to(length / 2, yy)
        cr.stroke()
        # 车身
        r, g, b = t.color
        cr.set_source_rgb(r * 0.75, g * 0.75, b * 0.75)
        cr.rectangle(-body / 2, -body / 2, body, body)
        cr.fill()
        cr.set_source_rgb(r, g, b)
        cr.rectangle(-body / 2, -body / 2 + body * 0.12, body, body * 0.5)
        cr.fill()
        # 炮管（朝前）
        cr.set_source_rgb(r * 0.9, g * 0.9, b * 0.9)
        bw = s * 0.09
        cr.rectangle(-bw / 2, -length / 2 - s * 0.06, bw, length * 0.55)
        cr.fill()
        # 炮塔
        cr.set_source_rgb(min(1.0, r * 1.1), min(1.0, g * 1.1), min(1.0, b * 1.1))
        cr.arc(0, 0, body * 0.30, 0, math.tau)
        cr.fill()
        cr.restore()

    def _draw_text(self, cr, layout, x, y, text, color):
        cr.set_source_rgb(*color)
        cr.move_to(x, y)
        layout.set_text(text, -1)
        PangoCairo.show_layout(cr, layout)


def run_preview(args):
    win = Gtk.Window(title='Battle City 屏保预览 (Esc 或关闭窗口退出)')
    win.set_default_size(960, 600)
    win.set_app_paintable(True)
    game = BattleCityGame(speed=args.speed)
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
        sys.stderr.write('battlecity: no Gdk display (DISPLAY=%r)\n' % os.environ.get('DISPLAY'))
        return 1
    try:
        fw = GdkX11.X11Window.foreign_new_for_display(display, wid)
    except Exception:
        sys.stderr.write('battlecity: foreign_new_for_display failed for %#x\n' % wid)
        traceback.print_exc()
        return 1
    if fw is None:
        sys.stderr.write('battlecity: foreign window is None for %#x\n' % wid)
        return 1

    game = BattleCityGame(speed=args.speed)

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
            sys.stderr.write('battlecity tick error:\n')
            traceback.print_exc()
        return True

    GLib.timeout_add(int(1000 / FPS), tick)
    Gtk.main()
    return 0


def main():
    parser = argparse.ArgumentParser(description='自动对战 Battle City 屏保 (xfce4-screensaver 主题)')
    parser.add_argument('--speed', type=float, default=1.0,
                        help='游戏节奏倍率，默认 1.0（0.3~3.0）')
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
