# 数学之美屏保（Math Beauty）交付文档

xfce4-screensaver 自定义主题：经典曲线、分形几何、混沌系统与动态证明的动画轮播。
单文件 Python + cairo 实现，无需交互、无限自动运行，与本仓库其他四个屏保同一套工作协议。

- 程序：`math_screensaver.py`（约 1500 行，纯标准库 + PyGObject + pycairo）
- 主题注册：`math-screensaver.desktop`
- 场景数量：**30 个**，随机不重复轮播，切换带淡入淡出，每个场景带标题 + 公式字幕

## 一、场景清单

### 经典曲线（9）

| 场景名 | 内容 |
|---|---|
| `cardioid` | 心形线：等半径圆在定圆外滚动，圆上一点描出爱心（外摆线 k=1） |
| `rose` | 玫瑰线 r = a·cos(kθ)，k 从 2 递增，花瓣数随之变化 |
| `conics` | 圆锥曲线：离心率 e 从 0 增大，圆 → 椭圆 → 抛物线 → 双曲线，带焦点与准线 |
| `butterfly` | 蝴蝶曲线（Temple Fay）：r = e^{cos θ} − 2cos4θ + sin⁵(θ/12)，缓慢旋转 |
| `lissajous` | Lissajous 曲线：x = sin(aθ+δ)、y = sin(bθ)，频率比 3:2、5:4、5:6、7:5、9:8 轮换 |
| `spirograph` | 万花尺（内旋轮线）：小圆在大圆内滚动，4 组 (R, r, d) 参数轮换 |
| `multcircle` | 乘法表圆：圆周 240 点，i 连向 (k·i) mod N，k 缓增浮现心脏线/肾形线包络 |
| `phyllotaxis` | 黄金角叶序：按 137.508° 逐点撒种，浮现向日葵籽盘螺旋臂 |
| `goldenspiral` | 黄金螺线：斐波那契正方形剖分 + 内接四分之一圆弧 |

### 分形与递归（9）

| 场景名 | 内容 |
|---|---|
| `mandelbrot` | 曼德博集合：向海马谷 (−0.7436, 0.1318i) 逐级放大 ×1.7，7 级循环 |
| `julia` | 朱利亚集合：c = 0.7885·e^{iθ} 缓慢转动，形态连续变形 |
| `newton` | 牛顿分形：z³−1=0 三个根的收敛域，向流域边界逐级放大 |
| `koch` | 科赫雪花：迭代 0→5 次生长，周长→∞ 而面积有限 |
| `sierpinski` | 谢尔宾斯基三角形：混沌游戏实时撒点（随机选顶点、走向中点） |
| `pythtree` | 毕达哥拉斯树：递归深度逐层生长到 10，分支角随风轻微摆动 |
| `dragon` | 龙曲线：折线迭代 0→13 次（8192 段），复制-旋转-拼接 |
| `hilbert` | 希尔伯特曲线：空间填充曲线，阶数 1→6 逐级展开 |
| `fern` | 巴恩斯利蕨：仅 4 组仿射变换（IFS）随机迭代长出蕨叶 |

### 混沌与动力系统（3）

| 场景名 | 内容 |
|---|---|
| `lorenz` | 洛伦兹吸引子：σ=10、ρ=28、β=8/3，拖尾轨迹 + 绕 z 轴缓慢旋转 |
| `dejong` | De Jong 吸引子：4 组公认形态漂亮的参数轮换，旧形态淡出溶解、新形态生长 |
| `pendulum` | 双摆：两个初始角仅差 0.1° 的双摆迅速分道扬镳，直观演示混沌 |

### 动态证明与数论（9）

| 场景名 | 内容 |
|---|---|
| `pythproof` | 勾股定理：(a+b)² 中四个直角三角形两种摆法来回切换，a²+b² ↔ c² |
| `pi_polygon` | 割圆术：内接/外切正多边形周长夹逼 π，边数 6→1536，实时显示上下界 |
| `pi_monte` | 蒙特卡洛估算 π：随机投点，π ≈ 4×圆内点数/总点数，实时收敛 |
| `fourier_square` | 傅里叶级数：奇次谐波叠加逼近方波，K=1→25，可见 Gibbs 现象 |
| `euler` | 欧拉公式：单位圆上 e^{iθ} 旋转投影出正弦波，θ=π 时闪现 e^{iπ}+1=0 |
| `exterior` | 多边形外角和：小车沿边走一圈，外角逐个累积成 360° |
| `series` | 无限等比级数：正方形逐次取半填色，1/2+1/4+1/8+⋯=1 |
| `ulam` | Ulam 素数螺旋：自然数盘成方螺旋，素点浮现神秘对角线纹理 |
| `epicycles` | 傅里叶圆规：对心形轮廓做 DFT，45 个旋转圆规首尾相接画出心形 |

## 二、架构与工程要点

```
MathShow（场景管理器）
├── 随机挑一个与上一个不同的场景实例化，播满 duration 后切换（0.7s 淡入淡出）
├── TextRenderer：共享 Pango 文字绘制（标题 / 公式 / 场景内标注）
└── Scene 基类：draw(cr, w, h, t, text)，t 为场景内时间（秒，已乘 --speed）
```

- **窗口协议**：与仓库其他屏保一致——读取 `XSCREENSAVER_WINDOW`，用 cairo 绘制到该 X11 窗口；变量为 0 时开独立预览窗口（Esc 退出）
- **离屏双缓冲**：嵌入模式先把整帧画到 `ImageSurface` 再一次性贴到窗口，杜绝「先清屏后重绘」的闪烁（与 tetris / battle-city / fakeact 同款模式）
- **无 numpy 的逐像素分形**：曼德博 / 朱利亚 / 牛顿用 `FractalRenderer` 低分辨率**逐行渐进计算**（每帧只算若干行，写完整块像素缓冲再放大贴图），避免单帧卡顿
- **撒点型场景**（混沌游戏 / 蕨 / De Jong）：点累积在场景自己的离屏 surface 上，每帧只追加新点；De Jong 额外做轻微淡出形成流动拖尾
- **窗口尺寸变化**：所有缓存 surface 检测尺寸不符即重建

## 三、使用方式

```bash
# 本地预览（独立窗口，Esc 退出）
python3 math_screensaver.py
python3 math_screensaver.py --speed 2.0        # 加速
python3 math_screensaver.py --font-size 18     # 字幕字号

# 调试单个场景
python3 math_screensaver.py --list             # 列出 30 个场景名
python3 math_screensaver.py --scene mandelbrot # 只播放指定场景

# 安装（详见仓库根 README）
sudo install -m 0755 math_screensaver.py /usr/libexec/xfce4-screensaver/
cp math-screensaver.desktop ~/.local/share/applications/screensavers/
xfce4-screensaver --quit; xfce4-screensaver &

# 立即预览屏保效果
xfce4-screensaver-command -a
```

在 **设置 → 屏保** 中选择 **Math Beauty** 即可启用。

## 四、验证情况

- `py_compile` 通过；30 个场景在各自时间轴 5~6 个抽帧点离屏渲染全部无异常
- `MathShow` 集成测试：8 倍速连续 2000 帧、跨 20+ 次场景切换无异常
- 视觉抽查 20+ 张渲染图，修复了 4 个真实 bug：
  1. 傅里叶圆规的心形轮廓上下颠倒（采样时 y 轴多取反一次）
  2. De Jong 参数连续插值会经过轨道坍缩的退化区（改为参数组硬切 + 淡出溶解过渡）
  3. 心形线尖角朝右不像爱心（整体旋转 90°，尖角朝下）
  4. 科赫雪花突起朝内（初始三角形为屏幕顺时针，旋转方向取反）

## 五、已知取舍

- 逐像素分形为纯 Python 实现，分辨率刻意压低（240×135）再放大，换取无依赖与流畅度；画面略带像素感属预期
- Lissajous / 玫瑰线等描线型场景在快进（`--speed` 较大）时描线进度变快，属正常行为
- 场景时长 15~30 秒不等，完整一轮约 9 分钟
