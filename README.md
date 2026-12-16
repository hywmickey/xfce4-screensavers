# xfce4-screensavers

五个自定义的 xfce4-screensaver 屏保主题，全部用 Python + cairo 绘制，无需交互、无限自动运行：

| 目录 | 主题 | 说明 |
|---|---|---|
| `tetris-screensaver/` | 俄罗斯方块 | 启发式 AI 自动对弈，带 1 步前瞻，永不结束 |
| `matrix-screensaver/` | Matrix 数字雨 | 经典绿色字符雨，支持 `--color/--speed/--font-size` |
| `battle-city-screensaver/` | 坦克大战 | 黄色玩家坦克 AI 守基地，敌方无限刷新，基地被毁原地重建 |
| `fakeact-screensaver/` | 假装忙碌终端 | 参考 [fakeact](https://github.com/CH563/fakeact) 移植：25 种伪造忙碌日志（编译 / 安装 / 下载 / 构建 / 扫描 / 挖矿等）无限轮播 |
| `math-screensaver/` | 数学之美 | 30 个数学动画场景轮播：经典曲线（心形线/玫瑰线/万花尺/乘法表圆）、分形（曼德博/朱利亚/牛顿/科赫/龙曲线/巴恩斯利蕨）、混沌（洛伦兹/De Jong 吸引子/双摆）、动态证明（勾股定理/割圆术/傅里叶级数/欧拉公式/外角和/Ulam 螺旋等） |

工作协议：xfce4-screensaver 激活主题时通过环境变量 `XSCREENSAVER_WINDOW` 传入一个 X11 窗口 ID，程序直接用 cairo 绘制到该窗口；变量为 0 时以独立窗口运行，便于本地预览。

## 目录结构

```
xfce4-screensavers/
├── tetris-screensaver/
│   ├── tetris_screensaver.py        # 屏保程序
│   └── tetris-screensaver.desktop   # 主题注册文件
├── matrix-screensaver/
│   ├── matrix_screensaver.py
│   └── matrix-screensaver.desktop
├── battle-city-screensaver/
│   ├── battle_city_screensaver.py
│   └── battle-city-screensaver.desktop
├── fakeact-screensaver/
│   ├── fakeact_screensaver.py
│   └── fakeact-screensaver.desktop
├── math-screensaver/
│   ├── math_screensaver.py
│   └── math-screensaver.desktop
└── README.md
```

## 环境要求

- 桌面环境：**XFCE**（`.desktop` 里 `OnlyShowIn=XFCE`）
- 显示协议：**X11**（程序使用 `GdkX11`，不支持 Wayland）
- 屏保守护进程：**xfce4-screensaver**

## 一、安装依赖

Debian / Ubuntu 系：

```bash
sudo apt update
sudo apt install -y \
    xfce4-screensaver \
    python3 python3-gi python3-gi-cairo python3-cairo \
    gir1.2-gtk-3.0 gir1.2-pango-1.0 gir1.2-gdkx11-3.0
```

> 其他发行版请安装等价包：PyGObject、pycairo、GTK3/Pango 的 GObject introspection 数据。

确认依赖齐全（任选其一能正常 import 即可）：

```bash
python3 -c "import cairo, gi; gi.require_version('Gtk','3.0'); gi.require_version('GdkX11','3.0'); from gi.repository import Gtk, GdkX11; print('deps OK')"
```

## 二、确认屏保白名单目录

xfce4-screensaver 出于安全只允许执行**白名单目录**下的程序，`.py` 必须放到那里，否则选了主题也不会运行。

Debian/Ubuntu 默认是 `/usr/libexec/xfce4-screensaver/`。先确认你的系统：

```bash
dpkg -L xfce4-screensaver | grep -E 'libexec/.+screensaver' | head
# 或
ls -d /usr/libexec/xfce4-screensaver /usr/lib/xfce4-screensaver 2>/dev/null
```

下文以 `/usr/libexec/xfce4-screensaver` 为例；若你的系统是 `/usr/lib/xfce4-screensaver`，把命令里的路径整体替换即可。

## 三、安装（每个屏保两步）

以下命令假设你在本仓库根目录 `xfce4-screensavers/` 下执行。

### 1) 复制程序到白名单目录（需 sudo）

```bash
SAVER_DIR=/usr/libexec/xfce4-screensaver

sudo install -m 0755 tetris-screensaver/tetris_screensaver.py        "$SAVER_DIR/"
sudo install -m 0755 matrix-screensaver/matrix_screensaver.py        "$SAVER_DIR/"
sudo install -m 0755 battle-city-screensaver/battle_city_screensaver.py "$SAVER_DIR/"
sudo install -m 0755 fakeact-screensaver/fakeact_screensaver.py      "$SAVER_DIR/"
sudo install -m 0755 math-screensaver/math_screensaver.py            "$SAVER_DIR/"
```

> 用 `install` 一步完成复制 + 赋可执行权限。也可以 `sudo cp ... && sudo chmod +x ...`。

### 2) 复制主题注册文件到用户应用目录

```bash
mkdir -p ~/.local/share/applications/screensavers

cp tetris-screensaver/tetris-screensaver.desktop       ~/.local/share/applications/screensavers/
cp matrix-screensaver/matrix-screensaver.desktop       ~/.local/share/applications/screensavers/
cp battle-city-screensaver/battle-city-screensaver.desktop ~/.local/share/applications/screensavers/
cp fakeact-screensaver/fakeact-screensaver.desktop     ~/.local/share/applications/screensavers/
cp math-screensaver/math-screensaver.desktop           ~/.local/share/applications/screensavers/
```

> 想让所有用户都能用，改放到系统目录 `/usr/share/applications/screensavers/`（需 sudo）。

### 3) 让 xfce4-screensaver 重新扫描主题

```bash
xfce4-screensaver --quit 2>/dev/null; xfce4-screensaver &
```

## 四、选择主题

**图形界面**：打开 **设置 → 屏保（Screensaver）**，在主题列表里选 `Tetris` / `Matrix Code Rain` / `Battle City` / `Fakeact Busy Terminal` / `Math Beauty`，调「空闲激活延迟」即可预览。

**命令行**（以 Battle City 为例）：

```bash
xfconf-query -c xfce4-screensaver -p /saver/mode -s 2                                   # 单主题模式
xfconf-query -c xfce4-screensaver -p /saver/themes/list -t string -s "screensavers-battle-city-screensaver" --create
xfconf-query -c xfce4-screensaver -p /saver/idle-activation/delay -s 5                   # 空闲 5 分钟激活
```

立即可视化预览（不影响设置）：

```bash
xfce4-screensaver-command -a   # 立即激活当前选中的屏保
xfce4-screensaver-command -d   # 关闭
```

## 五、本地预览（不经过屏保守护进程）

直接运行程序，`XSCREENSAVER_WINDOW` 缺省时会开一个独立窗口：

```bash
python3 tetris-screensaver/tetris_screensaver.py
python3 matrix-screensaver/matrix_screensaver.py --color blue --speed 1.5
python3 battle-city-screensaver/battle_city_screensaver.py --speed 1.0
python3 fakeact-screensaver/fakeact_screensaver.py --speed 1.0
python3 math-screensaver/math_screensaver.py --speed 1.0
python3 math-screensaver/math_screensaver.py --list            # 列出 30 个场景名
python3 math-screensaver/math_screensaver.py --scene mandelbrot  # 只播放指定场景
```

按 `Esc` 或关窗退出。这是在新机器上验证依赖是否齐全的最快方法——能出画面就说明安装没问题。

## 六、卸载

```bash
SAVER_DIR=/usr/libexec/xfce4-screensaver
sudo rm -f "$SAVER_DIR"/{tetris,matrix,battle_city,fakeact,math}_screensaver.py
rm -f ~/.local/share/applications/screensavers/{tetris,matrix,battle-city,fakeact,math}-screensaver.desktop
xfce4-screensaver --quit 2>/dev/null; xfce4-screensaver &
```

## 常见问题

**Q：选了主题但屏幕黑的/不运行？**
A：90% 是 `.py` 没放进白名单目录，或没加可执行权限。检查：
```bash
ls -l /usr/libexec/xfce4-screensaver/ | grep screensaver
```
确保文件存在且有 `x` 位。`.desktop` 里有 `TryExec=`，文件不可执行时主题会被静默忽略。

**Q：主题列表里看不到？**
A：确认 `.desktop` 放在 `~/.local/share/applications/screensavers/`，且 `Categories=Screensaver;`、`OnlyShowIn=XFCE;`。放好后重启 `xfce4-screensaver` 让它重新扫描（见第三步）。

**Q：Wayland 下能用吗？**
A：不能。程序依赖 `GdkX11` 嵌入窗口，需 X11 会话。XFCE 默认就是 X11，一般无需处理。

**Q：`Hidden=true` 是什么意思？**
A：让主题不出现在普通应用菜单里，只在屏保选择器中显示，属正常配置，不要改。

**Q：想改参数（速度/颜色）？**
A：编辑对应的 `.desktop`，在 `Exec=` 行后追加参数（如 `--speed 1.5`、`--color blue`），保存后重启 `xfce4-screensaver` 生效。各参数见程序 `--help`。
