#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自定义屏幕保护程序：Fakeact 假装忙碌终端（xfce4-screensaver 主题）。

参考 fakeact (https://github.com/CH563/fakeact, MIT) 的逻辑移植：
循环播放"看起来很忙"的模拟终端日志——内核编译、Composer 安装、
文件下载（进度条原地刷新）、Docker 构建、系统启动日志，无限轮播。
所有日志均为伪造输出，不实际执行任何操作。

工作协议（与本项目其他屏保一致）：
  xfce4-screensaver 激活主题时，会设置环境变量
      XSCREENSAVER_WINDOW=<十六进制 X11 窗口 ID>
  本程序读取该变量，直接用 cairo 绘制到该 X11 窗口。
  若该变量不存在（或为 0），则以独立顶层窗口运行，便于本地预览。

运行：
  预览：  python3 fakeact_screensaver.py
  加速：  python3 fakeact_screensaver.py --speed 2.0
  嵌入：  XSCREENSAVER_WINDOW=0x12345 python3 fakeact_screensaver.py
"""
import os
import sys
import re
import math
import time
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

# ---- 终端配色（对应 fakeact 的 chalk 颜色）----
WHITE = (0.82, 0.85, 0.88)
BRIGHT = (1.0, 1.0, 1.0)      # chalk.bold
GREEN = (0.30, 0.90, 0.40)    # chalk.green
YELLOW = (0.95, 0.80, 0.25)   # chalk.yellow
CYAN = (0.30, 0.85, 0.90)     # chalk.cyan
GRAY = (0.52, 0.55, 0.58)     # chalk.gray
RED = (1.00, 0.35, 0.35)      # chalk.red
BLUE = (0.40, 0.60, 1.00)     # chalk.blue
MAGENTA = (0.90, 0.45, 0.90)  # chalk.magenta
DIM = (0.45, 0.47, 0.50)      # chalk.dim
HEXGRAY = (0.63, 0.63, 0.63)  # chalk.hex('#A0A0A0')

# =====================================================================
# 词表数据（从 fakeact/data/*.txt 抽取的子集，保持日志风格一致）
# =====================================================================

ARCHES = [
    'alpha', 'arc', 'arm', 'arm64', 'blackfin', 'c6x', 'cris', 'frv',
    'h8300', 'hexagon', 'ia64', 'm32r', 'm68k', 'metag', 'microblaze',
    'mips', 'mn10300', 'nios2', 'openrisc', 'parisc', 'powerpc', 's390',
    'score', 'sh', 'sparc', 'tile', 'um', 'unicore32', 'x86', 'xtensa'
]

CFILES = [
    'arch/arm/crypto/sha512-neon-glue.c', 'arch/arm/kernel/irq.c',
    'arch/arm/mach-dove/dove-db-setup.c', 'arch/arm/mach-gemini/board-dt.c',
    'arch/arm/mach-hisi/hotplug.c', 'arch/arm/mach-omap1/board-perseus2.c',
    'arch/arm/mach-pxa/cm-x2xx.c', 'arch/blackfin/kernel/sys_bfin.c',
    'arch/c6x/kernel/process.c', 'arch/frv/mb93090-mb00/pci-dma.c',
    'arch/metag/mm/mmu-meta1.c',
    'arch/mips/boot/compressed/calc_vmlinuz_load_addr.c',
    'arch/powerpc/kernel/rtas-rtc.c', 'arch/sh/boards/mach-se/7206/setup.c',
    'arch/sh/drivers/pci/ops-sh4.c', 'arch/sh/kernel/cpu/sh4a/clock-sh7734.c',
    'arch/sh/kernel/cpu/sh4a/pinmux-sh7786.c',
    'arch/sh/kernel/cpu/sh4a/setup-sh7757.c', 'arch/sh/kernel/machine_kexec.c',
    'arch/x86/entry/vdso/vdso32/vdso-fakesections.c',
    'arch/x86/um/user-offsets.c', 'drivers/acpi/acpica/dsinit.c',
    'drivers/acpi/acpi_lpit.c', 'drivers/block/xen-blkback/xenbus.c',
    'drivers/bus/uniphier-system-bus.c', 'drivers/char/agp/intel-gtt.c',
    'drivers/char/xillybus/xillybus_of.c',
    'drivers/clk/renesas/r8a7790-cpg-mssr.c', 'drivers/dma/hsu/hsu.c',
    'drivers/gpu/drm/bridge/sii9234.c',
    'drivers/gpu/drm/msm/dsi/phy/dsi_phy_14nm.c',
    'drivers/gpu/drm/nouveau/nvkm/engine/gr/gk110b.c',
    'drivers/hid/hid-zpff.c', 'drivers/hwmon/ads7871.c',
    'drivers/iio/adc/nau7802.c', 'drivers/iio/dac/ad5761.c',
    'drivers/iio/dac/ltc2632.c',
    'drivers/iio/imu/inv_mpu6050/inv_mpu_acpi.c',
    'drivers/iio/imu/st_lsm6dsx/st_lsm6dsx_spi.c',
    'drivers/iio/proximity/srf04.c', 'drivers/infiniband/sw/rxe/rxe_qp.c',
    'drivers/infiniband/sw/rxe/rxe_req.c',
    'drivers/input/keyboard/max7359_keypad.c',
    'drivers/isdn/hardware/avm/b1.c', 'drivers/isdn/hisax/teles3.c',
    'drivers/leds/leds-cobalt-qube.c', 'drivers/leds/uleds.c',
    'drivers/media/i2c/vp27smpx.c', 'drivers/media/pci/zoran/zr36016.c',
    'drivers/media/rc/keymaps/rc-encore-enltv-fm53.c',
    'drivers/media/tuners/tda18212.c',
    'drivers/media/v4l2-core/v4l2-trace.c', 'drivers/misc/cxl/native.c',
    'drivers/mmc/core/sdio_ops.c', 'drivers/net/dsa/mv88e6060.c',
    'drivers/net/ethernet/dec/tulip/eeprom.c',
    'drivers/net/ethernet/dec/tulip/tulip_core.c',
    'drivers/net/ethernet/freescale/fman/fman_memac.c',
    'drivers/net/wimax/i2400m/usb-fw.c',
    'drivers/net/wireless/intel/iwlwifi/cfg/6000.c',
    'drivers/pinctrl/mvebu/pinctrl-orion.c', 'drivers/pinctrl/pinctrl-palmas.c',
    'drivers/pinctrl/sh-pfc/pfc-sh7785.c',
    'drivers/platform/chrome/cros_ec_sysfs.c',
    'drivers/reset/reset-uniphier.c', 'drivers/reset/sti/reset-stih407.c',
    'drivers/scsi/cxgbi/cxgb4i/cxgb4i.c', 'drivers/soc/samsung/exynos3250-pmu.c',
    'drivers/soc/ux500/ux500-soc-id.c', 'drivers/spi/spi-st-ssc4.c',
    'drivers/thermal/int340x_thermal/processor_thermal_device.c',
    'drivers/thermal/rockchip_thermal.c', 'drivers/tty/serial/8250/8250_lpss.c',
    'drivers/usb/typec/typec_wcove.c', 'drivers/video/fbdev/fm2fb.c',
    'fs/9p/acl.c', 'fs/adfs/dir.c', 'fs/ceph/addr.c', 'fs/nls/nls_cp1250.c',
    'fs/xfs/libxfs/xfs_refcount.c', 'kernel/locking/qrwlock.c',
    'kernel/power/process.c', 'kernel/time/posix-clock.c', 'kernel/time/time.c',
    'net/caif/cfpkt_skbuff.c', 'net/dsa/legacy.c', 'net/ipv6/ah6.c',
    'net/llc/llc_s_ev.c', 'net/mac802154/main.c', 'net/rds/rdma.c',
    'net/rose/rose_subr.c', 'samples/bpf/xdp_redirect_cpu_user.c',
    'security/integrity/evm/evm_posix_acl.c', 'sound/isa/sb/sb16.c',
    'sound/pci/ice1712/ice1712.c', 'sound/soc/codecs/wm8903.c',
    'sound/soc/intel/skylake/bxt-sst.c', 'tools/perf/util/header.c',
    'tools/perf/util/quote.c',
    'tools/power/x86/x86_energy_perf_policy/x86_energy_perf_policy.c',
]

COMPOSER_PACKAGES = [
    'bower-asset/bootstrap', 'bower-asset/bootstrap3-dialog',
    'bower-asset/bootstrap-datepicker', 'bower-asset/bower-jquery-sparkline',
    'bower-asset/jquery', 'bower-asset/jquery-ui', 'bower-asset/yii2-pjax',
    'cmpayments/iban', 'codeception/codeception', 'codeception/stub',
    'composer/semver', 'doctrine/lexer', 'donatj/phpuseragentparser',
    'facebook/webdriver', 'frostealth/yii2-aws-s3', 'fzaninotto/faker',
    'guzzlehttp/guzzle', 'guzzlehttp/psr7',
    'istvan-ujjmeszaros/bootstrap-duallistbox',
    'jakub-onderka/php-parallel-lint', 'kartik-v/yii2-dialog',
    'kartik-v/yii2-krajee-base', 'kartik-v/yii2-sortable-input',
    'kartik-v/yii2-widget-datepicker', 'kartik-v/yii2-widget-select2',
    'kartik-v/yii2-widget-typeahead', 'lajax/yii2-translate-manager',
    'mpdf/mpdf', 'paulthebaud/phpunit-generator', 'phar-io/manifest',
    'php-curl-class/php-curl-class', 'phpseclib/phpseclib',
    'phpspec/php-diff', 'phpunit/php-code-coverage',
    'phpunit/php-text-template', 'phpunit/php-timer', 'phpunit/phpunit',
    'sebastian/code-unit-reverse-lookup', 'sebastian/diff',
    'sebastian/object-reflector', 'sebastian/resource-operations',
    'sebastian/version', 'smsapi.com/php-client', 'softark/yii2-dual-listbox',
    'symfony/browser-kit', 'symfony/console', 'symfony/css-selector',
    'symfony/dom-crawler', 'symfony/polyfill-mbstring',
    'symfony/polyfill-php72', 'symfony/stopwatch', 'symfony/yaml',
    'twig/twig', 'yiier/yii2-slack', 'yiisoft/yii2-composer',
    'yiisoft/yii2-faker', 'yiisoft/yii2-gii', 'yiisoft/yii2-httpclient',
    'yiisoft/yii2-jui', 'yiisoft/yii2-swiftmailer',
]

DOCKER_PKGS = [
    'amazonlinux', 'busybox', 'centurylink/watchtower',
    'civisanalytics/datascience-r', 'composer', 'couchbase',
    'envoyproxy/envoy-alpine', 'gitea/gitea', 'gliderlabs/logspout',
    'gliderlabs/registrator', 'gogs/gogs', 'golang', 'grafana/grafana',
    'haproxy', 'httpd', 'influxdb', 'linuxserver/muximux',
    'linuxserver/plex', 'logdna/logdna-agent', 'lsiocommunity/organizr',
    'matomo', 'memcached', 'mongo', 'newrelic/infrastructure', 'nextcloud',
    'pdffiller/registrator', 'pebbletech/cloudwatch-stats', 'php',
    'pihole/pihole', 'portainer/agent', 'prom/prometheus', 'rancher/agent',
    'rust', 'selenium/node-chrome', 'sguha/scripthost', 'traefik', 'ubuntu',
    'v2tec/watchtower', 'weaveworksdemos/orders', 'wordpress',
]

DOCKER_TAGS = [
    '0.1.4.4148', '0.2.26.Final', '10.2.24-bionic', '11', '1.15', '132',
    '1.34.2-1-slim', '1.4.2', '1.5.6', '16.04', '18.04', '1.8.5', '2.0',
    '2.8.0', '3.4-xenial', '4.0.44', '4.2.0.6', '4-passenger', '5.6', '6',
    '7664-5812d7f', 'amd64-debian-jessie', 'arm32v7-v2.9.2', 'armhf-0',
    'fpm-alpine', 'latest-openj9-experimental', 'slim-12.2.0', 'stable',
    'v2.1.29-ls17', 'v3.10.0',
]

BOOTLOG = [
    'Yama: becoming mindful.',
    'Preemptible hierarchical RCU implementation.',
    'ACPI: SSDT 0x00000000ACDF6000 000033 (v01 SuperCRA TP-SSDT1 00000100 INTL 20120711)',
    'IOAPIC: Version 0x20 Vectors 64:87',
    'Enabling non-boot CPUs ...',
    'MacAuthEvent en1   Auth result for: 00:60:64:1e:e9:e4 Unsolicited  Auth',
    'BIOS-e820: [mem 0x00000000fed1c000-0x00000000fed1ffff] reserved',
    'ACPI: FPDT 0x00000000ACDD4000 000064 (v01 SuperCRA TP-N11   00001140 PTEC 00000002)',
    'PCI configuration changed (bridge=16 device=4 cardbus=0)',
    'random: fast init done',
    'DMAR-IR: HPET id 0 under DRHD base 0xfed91000',
    'ACPI: RSDP 0x00000000ACDFE014 000024 (v02 SuperCRA)',
    'ACPI: TCPA 0x00000000ACDD8000 000032 (v02 PTL    SuperCRA   06040000 LNVO 00000001)',
    'Base memory trampoline at [ffff979680063000] 63000 size 24576',
    'ACPI: INT_SRC_OVR (bus 0 bus_irq 9 global_irq 9 high level)',
    'reserve setup_data: [mem 0x00000000fed1c000-0x00000000fed1ffff] reserved',
    "DMAR-IR: Use 'intremap=no_x2apic_optout' to override the BIOS setting.",
    "x86/fpu: Supporting XSAVE feature 0x002: 'SSE registers'",
    'ACPI: EC: EC started',
    'PM: Saving platform NVS memory',
    '        Tasks RCU enabled.',
    'x86: Booting SMP configuration:',
    'pid_max: default: 32768 minimum: 301',
    'extended physical RAM map:',
    '..TIMER: vector=0x30 apic1=0 pin1=2 apic2=-1 pin2=-1',
    'Calgary: Unable to locate Rio Grande table in EBDA - bailing!',
    '  A0000-BFFFF uncachable',
    '[ PCI configuration end, bridges 12 devices 16 ]',
    '        RCU restricting CPUs from NR_CPUS=128 to nr_cpu_ids=8.',
    'PFM64 0xf10000000, 0xf0000000',
    '  3 base 00AD000000 mask 7FFF000000 uncachable',
    'PMAP: PCID enabled',
    'reserve setup_data: [mem 0x00000000f80f8000-0x00000000f80f8fff] reserved',
    'percpu: Embedded 36 pages/cpu @ffff979acdc00000 s107032 r8192 d32232 u262144',
    'Movable zone start for each node',
    'Got boot device = IOService:/HackNetACPIPlatformExpert/PCI0@0/HackNetACPIPCI/SATA@1F,2/',
    'reserve setup_data: [mem 0x0000000000000000-0x0000000000057fff] usable',
    'DMAR: DRHD base: 0x000000fed90000 flags: 0x0',
    'BSD root: disk0s2, major 14, minor 2',
    'Freeing SMP alternatives memory: 24K',
    'hpet clockevent registered',
    'IOThunderboltSwitch::i2cWriteDWord - status = 0xe00002ed',
    '  DMA zone: 64 pages used for memmap',
    'Security policy loaded: Safety net for Time Machine (TMSafetyNet)',
    'FireWire (OHCI) Lucent ID 5901 built-in now active, GUID c82a14fffee4a086; max speed s800.',
    'reserve setup_data: [mem 0x00000000a2034018-0x00000000a2044057] usable',
    'ACPI: INT_SRC_OVR (bus 0 bus_irq 0 global_irq 2 dfl dfl)',
    'ACPI: System State [S0 S3 S4 S5] (S3)',
    'ACPI: Waking up from system sleep state S3',
    'CPU3 is up',
]

EXTENSIONS = [
    'zip', 'tar.gz', '7z', 'rar', 'deb', 'rpm', 'iso', 'img', 'xz',
    'apk', 'dmg', 'pkg', 'bin', 'run',
]

# dockerBuild.ts 里的备用指令
OTHER_COMMANDS = [
    'apt-get update && apt-get install -y',
    'npm install --production',
    'pip install -r requirements.txt',
    'mkdir -p /app/data',
    'COPY . /app/',
    'chmod +x /entrypoint.sh',
    'RUN adduser --system --group app',
    'WORKDIR /app',
    'ENV NODE_ENV=production',
]

# cargo / cc / weblog 用的包名（fakeact data/packages.txt 子集）
CARGO_PACKAGES = [
    'alert-after', 'bind_before_connect', 'binson', 'brain', 'breakpoint',
    'buffoon', 'cargo-test-junit', 'clipboard', 'codgenhelp', 'cog',
    'cookies', 'cool_faces', 'cvar', 'dataframe', 'dotty', 'erguotou',
    'futures-fs', 'gdk-sys', 'google-gan1_beta1',
    'google-sqladmin1_beta4-cli', 'gpc', 'img_hash', 'iron-params', 'irs',
    'iterator_to_hash_map', 'ledcat', 'libflo_dynamic_event', 'linkify',
    'llvmint', 'local-encoding', 'lua-kit', 'memreader', 'misc_utils',
    'mlcr', 'must', 'nanny', 'netapi32-sys', 'novaxml', 'oreutils',
    'pid_control', 'piston-timer_controller', 'queryst', 'rgen3-string',
    'salsa20', 'security-framework-sys', 'serde_macros', 'stm32f41x',
    'strophe', 'tmux_min_attacher', 'tokio-dns', 'tokio-smtp',
    'tokio-thrift', 'tokio-tungstenite', 'tpl', 'transit', 'uhttp_version',
    'unchecked-index', 'vikos', 'xmc4200', 'zeppelindex',
]

# pip 用的 PyPI 包名（fakeact data/pypi.txt 子集）
PYPI_PACKAGES = [
    'ansible', 'apache-airflow', 'astroid', 'bcrypt', 'celery', 'certifi',
    'chardet', 'click', 'coverage', 'cryptography', 'cython', 'dash',
    'djangorestframework', 'fastapi', 'flask', 'flask-cors', 'gunicorn',
    'h5py', 'huggingface-hub', 'isort', 'jedi', 'kubernetes', 'matplotlib',
    'mock', 'mypy', 'numpy', 'oauth2', 'opencv-python', 'pandas', 'poetry',
    'protobuf', 'psycopg2-binary', 'pybind11', 'pycodestyle', 'pycrypto',
    'pyopenssl', 'pyparsing', 'pytest', 'seaborn', 'streamlit',
    'tensorflow-gpu', 'typing-extensions', 'tzdata', 'uvicorn', 'wheel',
    'wrapt', 'wxpython', 'xlwt', 'yarl', 'zope.interface',
]

ANSIBLE_ROLES = [
    'alertmanager', 'aurweb', 'borg_server', 'certbot', 'companyusers',
    'companyweb', 'companywiki', 'dovecot', 'fail2ban', 'fetchmail',
    'flyspray', 'gitlab_runner', 'grafana', 'hardening', 'maintenance',
    'mariadb', 'nginx', 'php7_fpm', 'postgres', 'prometheus_exporters',
    'quassel', 'rebuilderd_worker', 'redirects', 'redis', 'root_ssh',
    'rsync_net', 'security_tracker', 'sudo', 'syncdebug', 'syncrepo',
]

ANSIBLE_TASKS = [
    'install postfwd.cf', 'clone aurweb repo',
    'install populate_signoffs service and timer', 'install redis',
    'touch LOCK file on mountpoint', 'deploy patchwork', 'install synapse',
    'partition and format the disks (btrfs RAID)', 'reload postfix',
    'install_company', 'reload debuginfod', 'set up nginx',
    'enable and start gitlab runner service', 'irc-bridge',
    'create the root backup directory at {{ backup_dir }}',
    'setup redirect.example.com', 'restart mailman', 'setup wiki.example.com',
    'install hcloud-init', 'configure robots.txt',
    'start and enable mailman{.service,-*.timer}',
    'start and enable packagelist.timer', 'open firewall holes',
    'synapse.appservice', 'start and enable fetchmail',
    'install patchwork notification service', 'configure uwsgi',
    'sequence privileges for patchwork users', 'install prometheus server',
    'install quassel units', 'install debuginfod', 'set up nginx',
    'start and enable postfix', 'install syncrepo script',
    'install public_html scripts', 'create borg user', 'install borg',
    'open firewall hole', 'mount /sys to new chroot',
    'adding users to phrik group',
]

RKHUNTER_CHECKS = [
    'Checking for a running system logging daemon',
    "Checking for directory '/lib/lblip.tk'",
    "Checking for directory '/lib/ldd.so/bktools'",
    "Checking for directory '/usr/share/man/man1/.1c'",
    "Checking for file '/dev/ptyxx/.log'",
    "Checking for file '/etc/ksapd'",
    "Checking for file '/etc/lolzz.p2/.sniff'",
    "Checking for file '/etc/rc.d/init.d/DbSecuritySpt'",
    "Checking for file '/etc/rc.d/rc0.d/S55IptabLex'",
    "Checking for file '/etc/smarvtd'",
    "Checking for file '/etc/xfsdxd'",
    "Checking for file '/lib/libns5.so'",
    "Checking for file '/lib/libsbr.so'",
    "Checking for file '/lib/libslr.so'",
    "Checking for file '/root/2016ttfacai'",
    "Checking for file '/tmp/gates.lod'",
    "Checking for file '/tmp/notify.file'",
    "Checking for file '/usr/bin/.sshd'",
    "Checking for file '/usr/doc/kern/string.o'",
    "Checking for file '/usr/doc/kern/var'",
    "Checking for file '/usr/lib/.ark?'",
    "Checking for file '/usr/lib/elm/arobia/elm/hk.pub'",
    "Checking for file '/usr/lib/elm/arobia/elm/sc'",
    "Checking for file '/usr/sbin/kfd'",
    "Checking for kernel symbol 'h4x_delete_module'",
    'Checking for passwd file',
    'Checking for passwordless accounts',
    "Checking for string 'backdoor_active'",
    "Checking for string '/dev/ida/.inet'",
    "Checking for string 'L4m3r0x'",
    "Checking for string 'sendmail'",
    "Checking for string 't0rnkit'",
    "Checking for string '/usr/lib/ldlibdu.so'",
    "Checking for string '/usr/sbin/login'",
    'Checking for TCP port 2128',
    'Checking for TCP port 47018',
    'Scanning for string /usr/include/.../bkit-sleep',
    'Scanning for string /usr/lib/.../bkit-ssh/bkit-mots',
    'Scanning for string /usr/lib/.../find',
    'Scanning for string /usr/lib/.../lsof',
]

RKHUNTER_ROOTKITS = [
    'AjaKit Rootkit', 'Ambient (ark) Rootkit', 'Apache Worm',
    'beX2 Rootkit', 'cb Rootkit', 'Diamorphine LKM', 'Dreams Rootkit',
    'Flea Linux Rootkit', 'KBeast Rootkit', 'Lockit / LJK2 Rootkit',
    'Phalanx Rootkit', "RH-Sharpe's Rootkit", 'Scalper Worm', 'Sebek LKM',
    'T0rn Rootkit', 'Tuxtendo Rootkit', 'URK', 'VcKit Rootkit',
    'Volc Rootkit', 'ZK Rootkit',
]

RKHUNTER_TASKS = [
    'Performing check of known rootkit files and directories',
    'Performing system boot checks',
    'Performing file properties checks',
    'Performing filesystem checks',
    'Performing additional rootkit checks',
    "Performing 'shared libraries' checks",
    'Performing checks on the network interfaces',
    'Performing check of possible rootkit files and directories',
    'Performing system configuration file checks',
    'Performing trojan specific checks',
    "Performing 'strings' command checks",
    'Performing checks on the network ports',
    'Performing check for backdoor ports',
    'Performing group and account checks',
    'Performing malware checks',
]

SIMCITY = [
    'Decomposing Singular Values', 'Flushing Pipe Network',
    'Flood-Filling Ground Water', 'Gesticulating Mimes',
    'Cohorting Exemplars', 'Removing Vehicle Avoidance Behavior',
    'Concatenating Sub-Contractors', 'Mopping Occupant Leaks',
    'Synthesizing Gravity', 'Weathering Buildings',
    'Setting Advisor Moods', 'Extracting Resources', 'Generating Jobs',
    'Retrieving from Back Store',
    'Overconstraining Dirty Industry Calculations',
    'Scattering Rhino Food Sources', 'Retracting Phong Shader',
    'Depositing Slush Funds', 'Downloading Satellite Terrain Data',
    'Graphing Whale Migration', 'Mixing Genetic Pool',
    'Prioritizing Landmarks', 'Populating Lot Templates',
    'Adding Hidden Agendas', 'Adjusting Bell Curves',
    'Realigning Alternate Time Frames', 'Relaxing Splines',
    'Calibrating Blue Skies', 'Applying Theatre Soda Layer',
    'Initializing Robotic Click-Path AI',
    'Partitioning City Grid Singularities', 'Lecturing Errant Subsystems',
    'Initializing My Sim Tracking Mechanism', 'Coalescing Cloud Formations',
    'Reconfiguring User Mental Processes', 'Binding Sapling Root System',
    'Deleting Ferry Routes', 'Scrubbing Terrain', 'Deunionizing Bulldozers',
    'Breeding Fauna',
]

TERRAFORM_RESOURCES = {
    'AWS': [
        'aws_apigatewayv2_route', 'aws_appsync_domain_name_api_association',
        'aws_autoscaling_notification',
        'aws_cloudwatch_log_subscription_filter',
        'aws_codegurureviewer_repository_association',
        'aws_ecr_pull_through_cache_rule', 'aws_glue_registry',
        'aws_keyspaces_table', 'aws_kms_alias',
        'aws_lambda_code_signing_config', 'aws_lb', 'aws_lb_listener_rule',
        'aws_rbin_rule', 'aws_redshiftserverless_resource_policy',
        'aws_s3control_access_grant', 'aws_sagemaker_human_task_ui',
        'aws_securityhub_standards_control', 'aws_sfn_activity',
        'aws_sfn_alias', 'aws_ssm_maintenance_window_target',
    ],
    'AZURE': [
        'azurerm_app_configuration',
        'azurerm_automation_hybrid_runbook_worker',
        'azurerm_hpc_cache_access_policy',
        'azurerm_iothub_endpoint_servicebus_topic',
        'azurerm_media_services_account',
        'azurerm_monitor_data_collection_rule_association',
        'azurerm_network_interface_application_security_group_association',
        'azurerm_pim_eligible_role_assignment',
        'azurerm_spring_cloud_active_deployment',
        'azurerm_template_deployment',
    ],
    'GCP': [
        'google_apigee_flowhook',
        'google_apigee_keystores_aliases_self_signed_cert',
        'google_beyondcorp_app_gateway', 'google_bigtable_table',
        'google_compute_firewall_policy', 'google_compute_node_template',
        'google_compute_project_metadata_item',
        'google_compute_target_grpc_proxy',
        'google_iam_workload_identity_pool', 'google_kms_key_ring_iam',
    ],
}

TERRAFORM_IDS = [
    'annotator', 'arranger', 'backup', 'completer', 'concealer',
    'controller', 'definer', 'foo', 'mediator', 'mutator', 'packager',
    'poller', 'programmer', 'querier', 'refresher', 'rotator', 'router',
    'tracker', 'unifier', 'watcher',
]

# mkinitcpio 用（fakeact data/boot_hooks.txt 全量 + os_releases.txt 子集）
BOOT_HOOKS = [
    'base', 'udev', 'usr', 'resume', 'autodetect', 'modconf', 'block',
    'net', 'mdadm', 'mdadm_udev', 'keyboard', 'keymap', 'consolefont',
    'encrypt', 'lvm2', 'fsck', 'filesystems',
]

OS_RELEASES = [
    '1.5.19(0.150/4/2)', '2.13-DEVELOPMENT', '2.6.38.8-g2593b11',
    '8.11.11', '3.1.9+', '8.0.1-amd64', '3.6.11+', '2.6.35.7-unity1',
    '2.6.32-431.el6.i686', '2.6.38-10-generic', '2.2.1(0.289/5/3)',
    '12.3.0', '2.6.22.5-31-default', '9.0-RELEASE', '2.6.35-22-generic',
]

COMPRESSION_FORMATS = ['gzip', 'bzip2', 'lzma', 'xz', 'lzop', 'lz4', 'zstd']

# 原作从 cfiles 里过滤 drivers/scsi 提取驱动名，此处直接内嵌
SCSI_DRIVERS = [
    'aic94xx', 'qla2xxx', 'cxgb4i', 'mpt3sas', 'megaraid_sas', 'arcmsr',
    'wd719x', 'ufs', 'pm8001', 'hpsa',
]

# julia 用（fakeact data/julia.csv 子集: (name, id, versions)）
JULIA_PACKAGES = [
    ('AAindex', '1cd36ffe', ['0.1.0', '0.2.0']),
    ('ABBAj', '6b41afa3', ['0.1.1']),
    ('ABC_jll', '73717f16', ['1.1.0+0']),
    ('ACME', 'ca8b7239', ['0.7.4', '0.9.5']),
    ('ACTRModels', 'c095b0ea', ['0.1.0', '0.6.10']),
    ('ACTRSimulators', 'c655e612', ['0.1.0', '0.2.2']),
    ('AD4SM', '7861f83d', ['0.0.1', '0.0.3']),
    ('ADCME', '07b341a0', ['0.1.0', '0.7.3']),
    ('ADCMEKit', 'b6719975', ['0.1.0', '0.2.3']),
    ('ADI', '904a6c7d', ['0.1.0', '0.8.0']),
    ('ADIOS2', 'e0ce9d3b', ['0.1.0', '1.0.1']),
    ('ADIOS2_jll', '44b1415a', ['2.7.1+0', '2.8.4+0']),
    ('ADNLPModels', '54578032', ['0.1.0', '0.4.0']),
    ('ADSeismic', '65edcd7e', ['0.1.0', '0.4.0']),
    ('AEMS', '3b430cce', ['0.1.4']),
    ('AES', '5a3fb44e', ['0.1.0', '0.1.2']),
    ('AFLplusplus_jll', '2a46d845', ['2.68.0+0']),
    ('AIBECS', 'ace601d6', ['0.1.0', '0.13.1']),
    ('AIControl', '3868d828', ['0.0.1']),
    ('AKNS', '75efc99c', ['0.1.0']),
]

# npm 用的常见包（fakeact utils/packageLists.ts 子集: name, version, deps, size, isDev）
NPM_COMMON_PACKAGES = [
    ('react', '18.2.0', {'loose-envify': '^1.1.0', 'prop-types': '^15.6.2'}, 120345, False),
    ('react-dom', '18.2.0', {'loose-envify': '^1.1.0', 'scheduler': '^0.23.0'}, 156789, False),
    ('next', '14.0.4', {'@next/env': '14.0.4', '@swc/helpers': '0.5.2', 'postcss': '8.4.31'}, 856432, False),
    ('vue', '3.4.0', {}, 345678, False),
    ('pinia', '2.1.7', {}, 76543, False),
    ('tailwindcss', '3.4.0', {'autoprefixer': '^10.4.16', 'postcss': '^8.4.31'}, 345678, False),
    ('@mui/material', '5.15.1', {'@mui/base': '^5.0.0-beta.28', '@mui/system': '^5.15.1'}, 567890, False),
    ('typescript', '5.3.3', {}, 220567, False),
    ('vite', '5.0.10', {'esbuild': '^0.19.9', 'rollup': '^4.9.1'}, 234567, False),
    ('webpack', '5.89.0', {}, 567890, False),
    ('lodash', '4.17.21', {}, 543210, False),
    ('axios', '1.6.2', {}, 156789, False),
    ('express', '4.18.2', {}, 234567, False),
    ('@nestjs/core', '10.3.0', {}, 345678, False),
    ('prisma', '5.7.1', {}, 567890, False),
    ('mongoose', '8.0.3', {}, 345678, False),
    ('jest', '29.7.0', {'@jest/core': '^29.7.0', '@jest/types': '^29.7.0'}, 432789, True),
    ('vitest', '1.1.0', {}, 234567, True),
    ('eslint', '8.56.0', {'eslint-scope': '^7.2.2', 'eslint-visitor-keys': '^3.4.3'}, 167890, True),
    ('prettier', '3.1.1', {}, 87654, True),
    ('@testing-library/react', '14.1.2', {}, 123456, True),
    ('playwright', '1.40.1', {}, 678901, True),
    ('@storybook/react', '7.6.6', {}, 567890, True),
]

# nextBuild 用（fakeact utils/pageLists.ts 子集）
NEXT_PRESET_PAGES = [
    'pages/_app.tsx', 'pages/_document.tsx', 'pages/404.tsx',
    'pages/500.tsx', 'pages/index.tsx', 'pages/auth/login.tsx',
    'pages/auth/register.tsx', 'pages/auth/forgot-password.tsx',
    'pages/user/profile.tsx', 'pages/user/settings.tsx',
    'pages/user/[id].tsx', 'pages/admin/index.tsx',
    'pages/admin/dashboard.tsx', 'pages/admin/users/[id].tsx',
    'pages/blog/index.tsx', 'pages/blog/[slug].tsx',
    'pages/blog/category/[category].tsx', 'pages/shop/index.tsx',
    'pages/shop/products/[id].tsx', 'pages/shop/cart.tsx',
    'pages/shop/checkout.tsx', 'pages/shop/orders/[id].tsx',
    'pages/api/users/[id].ts', 'pages/api/orders/index.ts',
    'app/layout.tsx', 'app/page.tsx', 'app/loading.tsx', 'app/error.tsx',
    'app/(auth)/login/page.tsx', 'app/(main)/dashboard/page.tsx',
]

NEXT_DOMAINS = [
    'auth', 'user', 'admin', 'blog', 'shop', 'product', 'order',
    'payment', 'dashboard', 'settings', 'profile', 'notification',
    'message', 'chat', 'report', 'analytics',
]

NEXT_ACTIONS = [
    'create', 'edit', 'view', 'delete', 'list', 'manage', 'export',
    'import', 'preview', 'review', 'approve', 'reject',
]

NEXT_WARNING_MESSAGES = [
    'Invalid configuration in next.config.js',
    'Duplicate atom key detected in jotai store',
    'Missing "key" prop for element in array',
    'Potential memory leak detected in useEffect',
    'Large page bundle size detected',
    'Deprecated API usage found',
    'Missing meta description tag',
]

NEXT_INFO_MESSAGES = [
    'Creating an optimized production build',
    'Compiling files with webpack',
    'Collecting page data',
    'Generating static pages',
    'Processing images',
    'Optimizing fonts',
    'Compressing assets',
]

# weblog 用（代替 faker 生成的 User-Agent 和路径单词）
USER_AGENTS = [
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
    'Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20100101 Firefox/121.0',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) Gecko/20100101 Firefox/120.0',
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Mobile/15E148 Safari/604.1',
    'Mozilla/5.0 (X11; Ubuntu; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36',
    'curl/8.4.0',
    'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)',
]

WEBLOG_WORDS = [
    'lorem', 'ipsum', 'dolor', 'amet', 'elit', 'tempor', 'magna',
    'aliqua', 'labore', 'dolore', 'incididunt', 'commodo', 'culpa',
    'officia', 'deserunt', 'mollit', 'anim', 'excepteur', 'occaecat',
    'cupidatat', 'proident', 'voluptate', 'cillum', 'fugiat', 'nulla',
]

# weblog 用（fakeact dataLoader EXTENSIONS_LIST）
WEBLOG_EXTENSIONS = [
    'gif', 'mkv', 'webm', 'mp4', 'html', 'php', 'md', 'png', 'jpg',
    'opus', 'ogg', 'mp3', 'flac', 'iso', 'zip', 'rar', 'tar.gz',
    'tar.bz2', 'tar.xz', 'tar.zstd', 'deb', 'rpm', 'exe',
]

# geminiCli / claudeCode 用的文件与工具
AI_CLI_FILES = [
    'src/components/LoginForm.tsx', 'src/components/Button.tsx',
    'src/pages/dashboard.tsx', 'src/utils/format.ts', 'src/api/auth.ts',
    'src/pages/index.tsx', 'src/utils/helpers.ts', 'src/api/users.ts',
    'src/components/Modal.tsx',
]


# =====================================================================
# 工具函数（移植自 fakeact utils/helpers.ts / utils/format.ts）
# =====================================================================

def randint(a, b):
    return random.randint(a, b)


def hex_string(length):
    return ''.join(random.choice('0123456789abcdef') for _ in range(length))


def gen_package_version():
    """移植 helpers.ts genPackageVersion：指数分布 + 卡方分布。"""
    def chi_squared_1():
        z = random.gauss(0, 1)
        return z * z

    def exponential(lam):
        return -math.log(1 - random.random()) / lam

    major = int(exponential(2.0))
    minor = int(10.0 * chi_squared_1())
    patch = int(10.0 * chi_squared_1())
    return '%d.%d.%d' % (major, minor, patch)


def fmt_bytes(n):
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            if unit == 'B':
                return '%dB' % n
            return '%.2f%s' % (n, unit)
        n /= 1024.0


def fmt_duration(seconds):
    s = int(seconds)
    if s < 60:
        return '%ds' % s
    m, s = divmod(s, 60)
    if m < 60:
        return '%dm%ds' % (m, s)
    h, m = divmod(m, 60)
    return '%dh%dm' % (h, m)


# =====================================================================
# 模拟模块（移植自 fakeact src/modules/*.ts）
#
# 每个模块是一个 Python 生成器，产出 (delay_ms, op)：
#   op = ('line', segments)  追加一行
#   op = ('same', segments)  原地刷新最后一行（进度条 / 打字机效果）
#   segments = [(text, color), ...]，支持一行多色（对应 chalk 的拼接）
# =====================================================================

def type_command(cmd):
    """打字机效果敲出模块的 signature 命令。"""
    prompt = '$ '
    yield 400, ('line', [(prompt, GREEN)])
    text = ''
    for ch in cmd:
        text += ch
        yield randint(15, 60), ('same', [(prompt, GREEN), (text + '█', BRIGHT)])
    yield 350, ('same', [(prompt, GREEN), (text, BRIGHT)])


# ---- kernelCompile.ts ----

def _k_header(arch):
    if random.random() < 1 / 15:
        cmd = random.choice(['SYSTBL ', 'SYSHDR '])
    else:
        cmd = random.choice(['WRAP   ', 'CHK    ', 'UPD    '])
    cfile = random.choice(CFILES)
    file = cfile[:-1] + 'h'
    if file.startswith('arch'):
        file = re.sub(r'arch/([a-z0-9_])+/', 'arch/%s/' % arch, file, count=1)
    return '  %s %s' % (cmd, file)


def _k_object(arch):
    if random.random() < 1 / 15:
        cmd = random.choice(['HOSTCC ', 'AS     '])
    elif random.random() < 0.33:
        cmd = 'AR     '
    else:
        cmd = 'CC     '
    cfile = random.choice(CFILES)
    file = cfile[:-1] + 'o'
    if file.startswith('arch'):
        file = re.sub(r'arch/([a-z0-9_])+/', 'arch/%s/' % arch, file, count=1)
    return '  %s %s' % (cmd, file)


def _k_special(arch):
    specials = [
        'HOSTLD  arch/ARCH/tools/relocs',
        'HOSTLD  scripts/mod/modpost',
        'MKELF   scripts/mod/elfconfig.h',
        'LDS     arch/ARCH/entry/vdso/vdso32/vdso32.lds',
        'LDS     arch/ARCH/kernel/vmlinux.lds',
        'LDS     arch/ARCH/realmode/rm/realmode.lds',
        'LDS     arch/ARCH/boot/compressed/vmlinux.lds',
        'EXPORTS arch/ARCH/lib/lib-ksyms.o',
        'EXPORTS lib/lib-ksyms.o',
        'MODPOST vmlinux.o',
        'SORTEX  vmlinux',
        'SYSMAP  System.map',
        'VOFFSET arch/ARCH/boot/compressed/../voffset.h',
        'OBJCOPY arch/ARCH/entry/vdso/vdso32.so',
        'OBJCOPY arch/ARCH/realmode/rm/realmode.bin',
        'OBJCOPY arch/ARCH/boot/compressed/vmlinux.bin',
        'OBJCOPY arch/ARCH/boot/vmlinux.bin',
        'VDSO2C  arch/ARCH/entry/vdso/vdso-image-32.c',
        'VDSO    arch/ARCH/entry/vdso/vdso32.so.dbg',
        'RELOCS  arch/ARCH/realmode/rm/realmode.relocs',
        'PASYMS  arch/ARCH/realmode/rm/pasyms.h',
        'XZKERN  arch/ARCH/boot/compressed/vmlinux.bin.xz',
        'MKPIGGY arch/ARCH/boot/compressed/piggy.S',
        'DATAREL arch/ARCH/boot/compressed/vmlinux',
        'ZOFFSET arch/ARCH/boot/zoffset.h',
    ]
    return '  ' + random.choice(specials).replace('ARCH', arch)


def module_kernel_compile():
    yield from type_command('sudo make install')
    arch = random.choice(ARCHES)
    for _ in range(randint(50, 500)):
        if random.random() < 1 / 50:
            line = _k_special(arch)
        elif random.random() < 0.1:
            line = _k_header(arch)
        else:
            line = _k_object(arch)
        yield randint(10, 1000), ('line', [(line, WHITE)])
    yield 300, ('line', [('BUILD   arch/%s/boot/bzImage' % arch, WHITE)])
    yield 100, ('line', [('', WHITE)])
    nbytes = randint(9000, 1000000)
    padded = randint(nbytes, 1100000)
    yield 200, ('line', [('Setup is %d bytes (padded to %d bytes).' % (nbytes, padded), WHITE)])
    yield 150, ('line', [('System is %d kB' % randint(300, 3000), WHITE)])
    yield 150, ('line', [('CRC %x' % randint(0x10000000, 0xffffffff), WHITE)])
    yield 300, ('line', [('Kernel: arch/%s/boot/bzImage is ready  (#1)' % arch, WHITE)])


# ---- composer.ts ----

def module_composer():
    yield from type_command('composer install')
    yield 300, ('line', [('Loading composer repositories with package information', GREEN)])
    yield 300, ('line', [('Updating dependencies (including require-dev)', GREEN)])
    num = randint(10, 100)
    pkgs = random.sample(COMPOSER_PACKAGES, min(num, len(COMPOSER_PACKAGES)))
    for name in pkgs:
        ver = gen_package_version()
        segs = [('  - Installing ', WHITE), (name, GREEN), (' (', WHITE),
                (ver, YELLOW), (')', WHITE), (': Loading from cache', WHITE)]
        yield randint(100, 2000), ('line', segs)
    yield 400, ('line', [('Writing lock file', GREEN)])
    yield 300, ('line', [('Generating autoload files', GREEN)])


# ---- download.ts ----

def module_download():
    yield from type_command('wget -i downloads.txt')
    num_files = randint(20, 60)
    yield 400, ('line', [('Download files %d' % num_files, BRIGHT)])
    for _ in range(num_files):
        ext = random.choice(EXTENSIONS)
        base = random.choice(CFILES).split('/')[-1][:-2]  # 去掉 .c
        fname = '%s.%s' % (base, ext)
        file_bytes = randint(30_000_000, 300_000_000)
        speed = randint(10_000_000, 100_000_000)
        done = 0
        first = True
        while done < file_bytes:
            actual = max(100_000, speed + randint(-5_000_000, 5_000_000))
            # 与原作一致：每 50ms 刷新一次，按速度推进字节数
            done = min(done + int(actual / 1000 * 50), file_bytes)
            pct = done * 100 // file_bytes
            remaining = file_bytes - done
            eta = math.ceil(remaining / actual) if remaining > 0 else 0
            bar_w = 22
            filled = int(pct / 100 * bar_w)
            bar = '[' + '=' * filled + ' ' * (bar_w - filled) + ']'
            segs = [('%-20s ' % fname[:20], WHITE),
                    ('%3d%%' % pct, GREEN), (bar, GREEN),
                    (' %-10s %-12s eta %s' % (fmt_bytes(done),
                                              fmt_bytes(actual) + '/s',
                                              fmt_duration(eta)), GRAY)]
            yield 50, ('line' if first else 'same', segs)
            first = False


# ---- dockerBuild.ts ----

def module_docker_build():
    yield from type_command('docker build -t image .')
    # 发送构建上下文
    target = randint(100, 1000)
    cur = 0.0
    first = True
    while cur <= target:
        yield randint(50, 300), (
            'line' if first else 'same',
            [('Sending build context to Docker daemon  %.2fMB' % cur, WHITE)])
        first = False
        remaining = target - cur
        cur += 5 if remaining <= 5 else randint(5, 30)
    yield 200, ('line', [('', WHITE)])
    # 构建步骤（原作每步还会递归执行整个子模块，屏保场景缩减为短输出）
    total = randint(8, 20)
    signatures = ['sudo make install', 'composer install', 'wget -i downloads.txt']
    for step in range(1, total + 1):
        instruction = random.choice(signatures + OTHER_COMMANDS)
        yield randint(200, 600), ('line', [('Step %d/%d : RUN %s' % (step, total, instruction), CYAN)])
        if random.random() > 0.5:
            yield randint(100, 500), ('line', [(' ---> Using cache', GRAY)])
        else:
            yield randint(100, 300), ('line', [(' ---> Running in %s' % hex_string(12), GRAY)])
            arch = random.choice(ARCHES)
            for _ in range(randint(2, 8)):
                yield randint(100, 800), ('line', [(_k_object(arch), WHITE)])
        yield randint(100, 400), ('line', [(' ---> %s' % hex_string(12), GRAY)])
    yield 400, ('line', [('Successfully built %s' % hex_string(12), GREEN)])
    yield 300, ('line', [('Successfully tagged %s:%s' % (
        random.choice(DOCKER_PKGS), random.choice(DOCKER_TAGS)), GREEN)])


# ---- bootlog.ts ----

def module_bootlog():
    yield from type_command('bcdedit /set {current} bootlog Yes && shutdown /r')
    num_lines = randint(50, 200)
    burst_mode = False
    burst_count = 0
    burst_total = 0
    for _ in range(num_lines):
        line = random.choice(BOOTLOG)
        line_sleep = randint(10, 1000)
        char_sleep = 5
        burst_total = randint(10, 50)
        if burst_mode and burst_count < burst_total:
            # 突发模式：整行瞬间输出，行间只停 30ms
            line_sleep = 30
            char_sleep = 0
        elif burst_count == burst_total:
            burst_mode = False
            burst_count = 0
        elif not burst_mode:
            burst_mode = random.random() < 1 / 20

        # 10% 概率首词加粗（用亮白代替粗体），1% 概率红色 ERROR
        bold = random.random() < 0.1
        error = random.random() < 0.01
        color = RED if error else (BRIGHT if bold else WHITE)
        text = ('ERROR: ' if error else '') + line

        if char_sleep > 0:
            # 打字机效果：逐字符刷新最后一行
            for j in range(1, len(text) + 1):
                yield char_sleep, ('line' if j == 1 else 'same',
                                   [(text[:j], color)])
            yield line_sleep, ('same', [(text, color)])
        else:
            yield line_sleep, ('line', [(text, color)])
        if burst_mode:
            burst_count += 1


# ---- ansible.ts ----
# 注：原作规模（主机 2-40、role 3-10、task 3-10）单次运行可达数分钟，
# 屏保轮播场景下按比例缩减，视觉风格保持一致。

def _gen_ipv4():
    return '.'.join(str(randint(0, 255)) for _ in range(4))


def _gen_ipv6():
    return ':'.join('%04x' % randint(0, 65535) for _ in range(8))


def _normal(mean, std):
    """Box-Muller 正态分布（helpers.ts normalDistribution）。"""
    u1 = max(random.random(), 1e-12)
    u2 = random.random()
    z0 = math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)
    return z0 * std + mean


def _ansible_process_hosts(hosts, is_gather):
    global_outcome = randint(1, 20)
    for host in hosts:
        host_outcome = randint(1, 50)
        if is_gather:
            text, color = 'ok: [%s]' % host, GREEN
        elif global_outcome == 1:
            text, color = 'skipping: [%s]' % host, CYAN
        elif global_outcome == 2:
            text, color = 'failed: [%s]' % host, RED
        elif global_outcome == 3:
            text, color = 'changed: [%s]' % host, YELLOW
        elif host_outcome == 1:
            text, color = 'skipping: [%s]' % host, CYAN
        elif host_outcome == 2:
            text, color = 'failed: [%s]' % host, RED
        elif 3 <= host_outcome <= 5:
            text, color = 'changed: [%s]' % host, YELLOW
        else:
            text, color = 'ok: [%s]' % host, GREEN
        yield max(10, round(_normal(500, 100))), ('line', [(text, color)])


def module_ansible():
    yield from type_command('ansible-playbook')
    width = 90
    username = random.choice(['server', 'host', 'node', 'web']) + \
        '%03d' % randint(0, 999) + random.choice(['prod', 'dev', 'staging', 'test'])
    yield 0, ('line', [('PLAY [setup %s] ' % username, WHITE)])
    yield randint(1000, 3000), ('same', [('PLAY [setup %s] ' % username, WHITE)])
    yield 0, ('line', [('', WHITE)])

    hosts = [_gen_ipv4() for _ in range(randint(1, 8))] + \
            [_gen_ipv6() for _ in range(randint(1, 8))]
    random.shuffle(hosts)

    yield randint(1000, 3000), ('line', [('TASK [Gathering Facts] '.ljust(width, '*'), WHITE)])
    yield from _ansible_process_hosts(hosts, True)
    yield randint(1000, 3000), ('line', [('', WHITE)])

    for _ in range(randint(2, 5)):
        role = random.choice(ANSIBLE_ROLES)
        for _ in range(randint(2, 5)):
            task = random.choice(ANSIBLE_TASKS)
            yield 0, ('line', [('', WHITE)])
            yield randint(1000, 3000), ('line', [
                ('TASK [%s : %s] ' % (role, task), WHITE)])
            yield from _ansible_process_hosts(hosts, False)


# ---- botnet.ts ----

def module_botnet():
    yield from type_command('./botnet.sh')
    clusters = [randint(100, 200) for _ in range(randint(8, 17))]
    size = sum(clusters)

    # 建立连接计数（单行原地刷新）
    connected = 0
    first = True
    while connected <= size:
        yield random.random() ** 50 * 50, (
            'line' if first else 'same',
            [('Establishing connections: %4d/%4d' % (connected, size), WHITE)])
        first = False
        connected += 1
    yield 300, ('line', [('', WHITE)])

    # 逐字符打出集群列表
    for i, nodes in enumerate(clusters):
        text = '  Cluster #%02d (%3d nodes)' % (i, nodes)
        for j in range(1, len(text) + 1):
            yield 10, ('line' if j == 1 else 'same', [(text[:j], WHITE)])
        yield 100, ('same', [(text, WHITE)])

    # 集群启动循环（多行区域整体刷新，对应原作的 cursorUp + eraseLine）
    onlines = [False] * len(clusters)
    while True:
        block = []
        for i, nodes in enumerate(clusters):
            block.append([
                ('  Cluster #%02d (%3d nodes) [' % (i, nodes), WHITE),
                ('online' if onlines[i] else 'booting',
                 GREEN if onlines[i] else YELLOW),
                (']', WHITE)])
        yield 100, ('block', block)
        if all(onlines):
            break
        onlines = [o or random.random() < 0.05 for o in onlines]

    # 最终任务
    for task in ('Synchronizing clocks...', 'Sending login information...',
                 'Sending command...'):
        yield 300, ('line', [('', WHITE)])
        text = '+ %s ' % task
        for j in range(1, len(text) + 1):
            yield 10, ('line' if j == 1 else 'same', [(text[:j], WHITE)])
        yield 600, ('same', [(text, WHITE)])
        done = '[done]'
        for j in range(1, len(done) + 1):
            yield 10, ('same', [(text + done[:j], WHITE)])
    yield 300, ('line', [('', WHITE)])
    final = '>> Botnet update complete.'
    for j in range(1, len(final) + 1):
        yield 10, ('line' if j == 1 else 'same', [(final[:j], WHITE)])


# ---- bruteforce.ts ----

RAINBOW = [
    (1.0, 0.0, 0.0), (1.0, 0.5, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0),
    (0.0, 0.0, 1.0), (0.29, 0.0, 0.51), (0.58, 0.0, 0.83),
]


def _rainbow_segs(s):
    """逐字符彩虹上色（bruteforce.ts rainbow）。"""
    n = len(s)
    return [(ch, RAINBOW[min(6, int(i / n * 7))]) for i, ch in enumerate(s)]


class _HashGuesser:
    """bruteforce.ts HashGuesser：逐位"猜解"哈希。"""

    def __init__(self, target):
        self.target = target
        self.guesses = ''
        self.progress = 0

    def tick(self):
        if self.progress < len(self.target):
            self.guesses = hex_string(len(self.target))
            while self.progress < len(self.target) and \
                    self.guesses[self.progress] == self.target[self.progress]:
                self.progress += 1

    def done(self):
        return self.progress == len(self.target)

    def segs(self):
        return [(' :: ', WHITE),
                (self.target[:self.progress], GREEN),
                (self.guesses[self.progress:], RED),
                (' ::', WHITE)]


def module_bruteforce():
    yield from type_command('./bruteforce.sh ./hashes.txt')
    names = ['james', 'john', 'robert', 'michael', 'william', 'david',
             'richard', 'joseph']
    pairs = []
    for _ in range(randint(2, 10)):
        passwd = random.choice(names) + '%02d' % randint(0, 99)
        pairs.append((passwd, hex_string(64)))

    yield 500, ('line', [('=> Hashes to decrypt', WHITE)])
    for _, h in pairs:
        yield 30, ('line', [('  ' + h, WHITE)])
    yield 500, ('line', [('', WHITE)])

    # 彩虹表提取进度条（彩虹色，逐字符上色）
    width = 30
    spinner_chars = '|/-\\'
    for i in range(width):
        spinner = '=' if i == width - 1 else spinner_chars[i % 4]
        bar = '=' * i + spinner + ' ' * (width - i - 1)
        segs = [('=> Extracting Rainbow Table [', WHITE)] + \
               _rainbow_segs(bar) + [(']', WHITE)]
        yield 2500 // width, ('line' if i == 0 else 'same', segs)
    yield 300, ('line', [('', WHITE)])
    yield 500, ('line', [('=> Begin matching', WHITE)])

    guessers = [_HashGuesser(h) for _, h in pairs]
    for g in guessers:
        g.tick()
        yield 0, ('line', g.segs())
    while not all(g.done() for g in guessers):
        for g in guessers:
            g.tick()
        yield 10, ('block', [g.segs() for g in guessers])

    yield 300, ('line', [('', WHITE)])
    yield 300, ('line', [('=> Match found', WHITE)])
    for passwd, h in pairs:
        yield 80, ('line', [('  %s:' % h, WHITE), (passwd, BRIGHT)])


# ---- cargo.ts ----

def module_cargo():
    yield from type_command('cargo run')
    num = randint(10, 100)
    pkgs = random.sample(CARGO_PACKAGES, min(num, len(CARGO_PACKAGES)))
    elapsed_ms = 0
    for stage in ('Downloading', 'Compiling'):
        for name in pkgs:
            ver = gen_package_version()
            d = randint(100, 2000)
            elapsed_ms += d
            yield d, ('line', [('%12s' % stage, GREEN),
                               (' %s v%s' % (name, ver), WHITE)])
    yield 300, ('line', [('%12s' % 'Finished', GREEN),
                         (' release [optimized] target(s) in %.2f secs'
                          % (elapsed_ms / 1000.0), WHITE)])


# ---- cc.ts ----

CC_FLAGS_OPT = ['-O0', '-O1', '-O2', '-O3', '-Og', '-Os']
CC_FLAGS_WARN_BASE = ['-Wall', '-Wall -Wextra']
CC_FLAGS_WARN = [
    '-Wno-unused-variable', '-Wno-sign-compare', '-Wno-unknown-pragmas',
    '-Wno-parentheses', '-Wundef', '-Wwrite-strings',
    '-Wold-style-definition',
]
CC_FLAGS_F = ['-fsigned-char', '-funroll-loops', '-fgnu89-inline', '-fPIC']
CC_FLAGS_ARCH = ['-march=x86-64', '-mtune=generic', '-pipe']
CC_FLAGS_DEF_BASE = ['-DDEBUG', '-DNDEBUG']
CC_FLAGS_DEF = [
    '-D_REENTRANT', '-DMATH_LOOP', '-D_LIBS_REENTRANT', '-DNAMESPACE=lib',
    '-DMODULE_NAME=lib', '-DPIC', '-DSHARED',
]


def _cc_random_flags(flags, max_count):
    return ' '.join(random.sample(flags, randint(0, min(max_count, len(flags)))))


def module_cc():
    yield from type_command('gcc app.c')
    compiler = random.choice(['gcc', 'clang'])
    package = random.choice(CARGO_PACKAGES)
    # 原作从 2.6 万个文件中不重复抽取，词表子集场景改为有放回抽取
    chosen = sorted(random.choices(CFILES, k=randint(60, 300)))

    opt = random.choice(CC_FLAGS_OPT)
    warn = '%s %s' % (random.choice(CC_FLAGS_WARN_BASE),
                      _cc_random_flags(CC_FLAGS_WARN, len(CC_FLAGS_WARN)))
    fflags = _cc_random_flags(CC_FLAGS_F, len(CC_FLAGS_F))
    arch = _cc_random_flags(CC_FLAGS_ARCH, len(CC_FLAGS_ARCH))
    defs = '%s %s' % (random.choice(CC_FLAGS_DEF_BASE),
                      _cc_random_flags(CC_FLAGS_DEF, len(CC_FLAGS_DEF)))

    dirs = sorted({f.rsplit('/', 1)[0] for f in chosen if '/' in f})
    includes = ' '.join('-I' + d for d in random.sample(
        dirs, min(20, len(dirs))))
    linker = ' '.join('-l' + p for p in random.sample(
        CARGO_PACKAGES, randint(0, 10)))

    for cfile in chosen:
        output = cfile.replace('.c', '.o')
        cmd = '%s -c %s %s %s %s %s %s -o %s' % (
            compiler, opt, warn, fflags, arch, includes, defs, output)
        yield randint(30, 200), ('line', [(cmd, WHITE)])
        yield 0, ('line', [('', WHITE)])

    objects = ' '.join(f.replace('.c', '.o') for f in chosen)
    yield randint(300, 1000), ('line', [
        ('%s -o %s %s %s' % (compiler, package, objects, linker), WHITE)])


# ---- cryptomining.ts ----

def module_cryptomining():
    yield from type_command('./cryptominer.sh --gpu all --provider stratum')
    num_lines = randint(300, 1000)
    new_job_every = randint(20, 50)
    approx_mhs = randint(1, 99)
    num_gpus = randint(1, 8)
    solution_every = randint(80, 200)
    until_job = new_job_every
    until_solution = solution_every
    solutions = 0
    start = time.time()

    for _ in range(num_lines):
        now = time.strftime('%H:%M:%S')
        head = [('ℹ  ', CYAN), (now, MAGENTA), ('|', GRAY)]
        if until_job == 0:
            until_job = new_job_every
            yield 300, ('line', head + [
                ('stratum', BLUE),
                ('    Received new job #%s  seed: #%s  target: #%s' % (
                    hex_string(8), hex_string(32), hex_string(24)), WHITE)])
        elif until_solution == 0:
            until_solution = solution_every
            solutions += 1
            yield 300, ('line', head + [
                ('CUDA0', BLUE),
                ('     Solution found; Submitted to stratum.buttcoin.org', WHITE)])
            yield 100, ('line', head + [
                ('CUDA0', BLUE), ('     Nonce: 0x%s' % hex_string(16), WHITE)])
            yield 100, ('line', head + [
                ('stratum', BLUE), ('    ', WHITE), ('Accepted.', GREEN)])
        else:
            until_job -= 1
            until_solution -= 1
            total = 0.0
            gpu_segs = []
            for gpu in range(num_gpus):
                mhs = approx_mhs + _normal(0, 0.2)
                total += mhs
                gpu_segs.append(('gpu/%d ' % gpu, WHITE))
                gpu_segs.append(('%.2f ' % mhs, CYAN))
            elapsed = time.time() - start
            hh = int(elapsed // 3600)
            mm = int((elapsed % 3600) // 60)
            yield 300, ('line', [('m  ', GREEN), (now, MAGENTA), ('|', GRAY),
                                 ('cryptominer', BLUE), (' Speed ', WHITE),
                                 ('%.2f' % total, CYAN), (' Mh/s    ', WHITE)]
                        + gpu_segs +
                        [('  [A%d+0:R0+0:F0] Time: %02d:%02d' % (solutions, hh, mm), WHITE)])


# ---- dockerImageRm.ts ----

def module_docker_image_rm():
    yield from type_command('docker image rm 04880416f1bf')
    num = randint(20, 100)
    pkgs = random.sample(DOCKER_PKGS, min(num, len(DOCKER_PKGS)))
    for name in pkgs:
        tag = random.choice(DOCKER_TAGS)
        yield 0, ('line', [('Untagged: %s:%s' % (name, tag), DIM)])
        yield 0, ('line', [('Untagged: %s:%s@sha256:%s' % (name, tag, hex_string(64)), DIM)])
        num_hashes = randint(10, 30)
        for i in range(num_hashes):
            # 最后一条 Deleted 行携带包间隔的休眠（原作是打印完后 sleep）
            d = randint(500, 5000) if i == num_hashes - 1 else 0
            yield d, ('line', [('Deleted: sha256:%s' % hex_string(64), DIM)])


# ---- julia.ts ----

class _ProgressBar:
    """julia.ts ProgressBar。"""

    def __init__(self, total, width=41, numbers=False):
        self.total = total
        self.width = width
        self.numbers = numbers
        self.cur = 0

    def update(self, value):
        self.cur = min(self.cur + value, self.total)

    def __str__(self):
        progress = self.cur / self.total
        filled = int(progress * self.width)
        bar = '=' * filled + ' ' * (self.width - filled)
        if self.numbers:
            return '[%s] %d/%d' % (bar, self.cur, self.total)
        return '[%s] %d%%' % (bar, int(progress * 100))


def _julia_log(action, message):
    return [('%12s' % action, GREEN), (' ' + message, WHITE)]


def module_julia():
    yield from type_command('julia --threads auto --project .')
    num_packages = randint(10, 60)
    num_artifacts = randint(1, 8)
    shuffled = random.sample(JULIA_PACKAGES, len(JULIA_PACKAGES))
    packages = shuffled[:min(num_packages, len(shuffled))]
    artifacts = shuffled[len(packages):len(packages) + num_artifacts] or shuffled[:2]
    project = '@v1.7' if random.random() < 0.3 else shuffled[0][0]

    # 启动 banner（原作多色 ASCII art）
    banner = [
        [('               ', WHITE), ('_', GREEN)],
        [('   ', WHITE), ('_', BLUE), ('       _ ', WHITE), ('(_)', RED),
         ('(_)', GREEN), ('_', MAGENTA),
         ('     |  Documentation: https://docs.julialang.org', WHITE)],
        [('  ', WHITE), ('(_)', BLUE), ('     | ', WHITE), ('(_)', RED),
         (' ', WHITE), ('(_)', MAGENTA), ('    |', WHITE)],
        [('   _ _   _| |_  __ _   |  Type "?" for help, "]?" for Pkg help.', WHITE)],
        [("  | | | | | | |/ _` |  |", WHITE)],
        [('  | | |_| | | | (_| |  |  Version 1.7.3 (2022-05-06)', WHITE)],
        [(" _/ |\\__'_|_|_|\\__'_|  |  Fedora 35 build", WHITE)],
        [('|__/                   |', WHITE)],
    ]
    for segs in banner:
        yield 40, ('line', segs)
    yield randint(50, 150), ('line', [('', WHITE)])
    yield randint(500, 2500), ('line', [('julia> ', GREEN)])

    prompt = '(%s) pkg> ' % project
    yield randint(500, 1500), ('line', [(prompt, BLUE)])
    # 敲入 update
    yield randint(100, 500), ('same', [(prompt, BLUE), ('up', WHITE)])
    yield randint(500, 1500), ('same', [(prompt, BLUE), ('update', WHITE)])
    yield randint(200, 1000), ('line', [('', WHITE)])

    yield 0, ('line', _julia_log('Updating', 'registry at `~/.julia/registries/General.toml`'))
    yield randint(1500, 5000), ('line', _julia_log('Resolving', 'package versions...'))
    yield randint(500, 2500), ('same', _julia_log('Resolving', 'package versions...'))

    # installPackages
    max_name = max(len(p[0]) for p in packages)
    for name, _, versions in packages:
        padding = '─' * (max_name - len(name) + 1)
        pkg_ver = '%s %s v%s' % (name, padding, versions[-1])
        if random.random() < 0.1:
            yield randint(250, 1000), ('line', _julia_log('Installing', pkg_ver))
            yield 0, ('same', _julia_log('Installed', pkg_ver))
        else:
            yield randint(10, 200), ('line', _julia_log('Installed', pkg_ver))
    yield randint(250, 1000), ('line', [('', WHITE)])

    # downloadArtifacts
    for name, _, _ in artifacts:
        yield randint(50, 100), ('line', _julia_log('Downloading', 'artifact: %s' % name))
        yield randint(100, 150), ('same', _julia_log('Downloading', 'artifact: %s' % name))
        bar = _ProgressBar(10000)
        first = True
        while bar.cur < bar.total:
            bar.update(min(randint(0, 500), 10000))
            yield randint(50, 75), ('line' if first else 'same',
                                    [('%15s' % 'Downloading', CYAN), (' ' + str(bar), WHITE)])
            first = False
        yield randint(100, 200), ('same', _julia_log('Downloaded', 'artifact: %s' % name))
    yield randint(250, 1000), ('line', [('', WHITE)])

    # updateProjectAndManifest
    if project.startswith('@'):
        base = '~/.julia/environments/%s' % project[1:]
    else:
        base = '~/Documents/code/julia/projects/%s.jl' % project
    if random.random() < 0.9:
        yield randint(10, 100), ('line', _julia_log('Updating', '`%s/Project.toml`' % base))
    else:
        yield randint(10, 100), ('line', _julia_log('No Changes', 'to `%s/Project.toml`' % base))
    yield randint(10, 100), ('line', _julia_log('Updating', '`%s/Manifest.toml`' % base))

    # reportPackages
    for name, pkg_id, versions in packages:
        prefix = ('  [%s] ' % pkg_id[:8], GRAY)
        if len(versions) > 1 and random.random() < 0.75:
            segs = [prefix, ('↑ %s %s ⇒ %s' % (name, versions[0], versions[1]), YELLOW)]
        elif random.random() < 0.9:
            segs = [prefix, ('+ %s %s' % (name, versions[0]), GREEN)]
        else:
            segs = [prefix, ('- %s %s' % (name, versions[0]), RED)]
        yield randint(10, 100), ('line', segs)
    yield randint(150, 500), ('line', [('', WHITE)])

    # buildArtifacts
    max_name = max(len(a[0]) for a in artifacts)
    for name, _, _ in artifacts:
        padding = '─' * (max_name - len(name) + 1)
        log_path = '%s %s→ ~/.julia/scratchspaces/%s-%s-%s-%s-%s/%s/build.log' % (
            name, padding, hex_string(8), hex_string(4), hex_string(4),
            hex_string(4), hex_string(12), hex_string(40))
        yield randint(10, 100), ('line', _julia_log('Building', log_path))
        bar = _ProgressBar(10000)
        first = True
        while bar.cur < bar.total:
            bar.update(min(randint(0, 500), 10000))
            yield randint(50, 75), ('line' if first else 'same',
                                    [('%15s' % 'Progress', CYAN), (' ' + str(bar), WHITE)])
            first = False
    yield randint(150, 500), ('line', [('', WHITE)])

    # precompile
    yield randint(50, 250), ('line', _julia_log('Precompiling', 'project...'))
    bar = _ProgressBar(len(packages))
    first = True
    while bar.cur < bar.total:
        bar.update(min(randint(0, max(1, len(packages) // 4)), len(packages)))
        yield randint(50, 1000), ('line' if first else 'same',
                                  [('%15s' % 'Progress', CYAN), (' ' + str(bar), WHITE)])
        first = False
    yield 200, ('line', [('  %d dependencies successfully precompiled in %d seconds (%d already precompiled)'
                          % (len(packages), randint(1, 59), randint(10, 500)), WHITE)])

    # gc（25% 概率）
    if random.random() < 0.25:
        yield randint(50, 250), ('line', [('[ Info:', CYAN), (' We haven\'t cleaned this depot up for a bit, running Pkg.gc()...', WHITE)])
        yield randint(100, 250), ('line', _julia_log('Active', 'manifest files: %d found' % randint(1, 10)))
        yield randint(100, 250), ('line', _julia_log('Active', 'artifact files: %d found' % randint(10, 200)))
        yield randint(100, 250), ('line', _julia_log('Active', 'scratchspaces: %d found' % randint(10, 20)))
        yield randint(100, 250), ('line', _julia_log('Deleted', '%d artifact installations %d MiB' % (randint(2, 10), randint(10, 250))))
        yield randint(100, 250), ('line', _julia_log('Deleted', '%d scratchspaces %d byte' % (randint(2, 10), randint(10, 250))))

    # 退回 julia 提示符
    yield randint(50, 250), ('line', [('', WHITE)])
    yield randint(500, 5000), ('line', [(prompt, BLUE)])
    yield randint(1000, 7000), ('same', [('julia> ', GREEN)])


# ---- memdump.ts ----

MEM_PATTERNS = ['00', 'CC', 'DD', 'CD', 'FD', 'FE']


def _mem_random_bytes(count):
    use_pattern = random.random() < 0.7
    current = ''
    out = []
    for i in range(count):
        if use_pattern and i % 4 == 0:
            current = random.choice(MEM_PATTERNS)
        if use_pattern and current:
            out.append(current)
        else:
            out.append('%02X' % randint(0, 255))
    return out


def _mem_line_bytes(region):
    # (pattern, probability)，对应原作的区域模式
    table = {
        'CODE': (['48', '89', 'E5', '53', '48', '83', 'EC', '20'], 0.7),
        'HEAP': (['CD', 'FF', '00', 'FE'], 0.6),
        'STACK': (['FF', 'FF', 'FD', '00'], 0.5),
        'NULL_PAGE': (['00'] * 8, 0.9),
    }
    if region in table:
        pattern, prob = table[region]
        if random.random() < prob:
            return pattern + _mem_random_bytes(16 - len(pattern))
    return _mem_random_bytes(16)


def module_memdump():
    yield from type_command('memdump -k -v')
    regions = ['CODE', 'HEAP', 'STACK', 'MAPPED', 'NULL_PAGE']
    bases = [0x400000, 0x7ffffff, 0x8048000, 0x0]
    loc = random.choice(bases) + randint(0, 0x10000) * 16
    region = 'CODE'
    for i in range(randint(50, 200)):
        if i % 16 == 0:
            region = random.choice(regions)
        addr = '%016x  ' % loc
        values = _mem_line_bytes(region)
        # 逐字节输出（对应原作的按字节延迟打印）
        for j, val in enumerate(values):
            gap = ' ' if j == 8 else ''
            prefix = addr if j == 0 else ' ' * len(addr)
            shown = ' '.join(values[:j + 1])
            yield randint(10, 50), ('line' if j == 0 else 'same',
                                    [(prefix, GRAY), (shown, HEXGRAY)])
        # ASCII 表示
        ascii_repr = ''.join(
            chr(int(v, 16)) if 0x20 <= int(v, 16) <= 0x7e else '.'
            for v in values)
        yield randint(20, 80), ('same', [(addr, GRAY),
                                         (' '.join(values[:8]) + '  ' + ' '.join(values[8:]), HEXGRAY),
                                         (' |%s|' % ascii_repr, DIM)])
        loc += 16


# ---- mkinitcpio.ts ----

MKINITCPIO_REQUIRED_HOOKS = [
    'base', 'udev', 'autodetect', 'modconf', 'block', 'fsck', 'filesystems',
]


def _mkinitcpio_build(hooks, preset, mode, zipfmt, drivers, os_release):
    image = '/boot/initramfs-%s%s.img' % (preset, '' if mode == 'default' else '-' + mode)
    msg1 = lambda m: [('==> ', GREEN), (m, BRIGHT)]
    msg2 = lambda m: [('  -> ', BLUE), (m, BRIGHT)]
    warn = lambda m: [('==> WARNING: ', YELLOW), (m, BRIGHT)]

    yield 100, ('line', msg1("Building image from preset: /etc/mkinitcpio.d/%s.preset: '%s'" % (preset, mode)))
    yield 100, ('line', msg2('-k /boot/vmlinuz-%s -c /etc/mkinitcpio.conf -g %s' % (preset, image)))
    yield 100, ('line', msg1('Starting build: %s' % os_release))
    for hook in hooks:
        yield randint(50, 1000), ('line', msg2('Running build hook: [%s]' % hook))
        if hook == 'block' and mode == 'fallback':
            for driver in drivers:
                yield 100, ('line', warn('Possibly missing firmware for module: %s' % driver))
    yield randint(200, 500), ('line', msg1('Generating module dependencies'))
    yield randint(500, 2500), ('line', msg1('Creating %s-compressed initcpio image: %s' % (zipfmt, image)))
    yield 300, ('line', msg1('Image generation successful'))


def module_mkinitcpio():
    yield from type_command('mkinitcpio --generate /boot/initramfs-custom2.img --kernel 5.7.12-arch1-1')
    hooks = [h for h in BOOT_HOOKS
             if h in MKINITCPIO_REQUIRED_HOOKS or randint(0, 10) < 3]
    drivers = random.sample(SCSI_DRIVERS, randint(0, min(5, len(SCSI_DRIVERS))))
    os_release = random.choice(OS_RELEASES)
    zipfmt = random.choice(COMPRESSION_FORMATS)
    yield 200, ('line', [('', WHITE)])
    for mode in ('default', 'fallback'):
        yield from _mkinitcpio_build(hooks, 'linux', mode, zipfmt, drivers, os_release)
        yield 200, ('line', [('', WHITE)])


# ---- rkhunter.ts ----
# 注：原作无限循环扫描，屏保轮播场景改为随机轮数后退出

def module_rkhunter():
    yield from type_command('rkhunter --check')
    yield 500, ('line', [('Running Rootkit Hunter version %s on localhost' % gen_package_version(), WHITE)])
    yield 100, ('line', [('', WHITE)])
    date = time.strftime('%a, %d %b %Y %I:%M:%S %p %Z').strip()
    yield 100, ('line', [('Info: Start date is %s' % date, WHITE)])
    yield 100, ('line', [('', WHITE)])
    yield 100, ('line', [("Info: Detected operating system is 'Linux'", WHITE)])
    yield 500, ('line', [('Found O/S name: Ubuntu %s' % gen_package_version(), WHITE)])

    for line in (
        'Info: Environment shell is /bin/bash; rkhunter is using dash',
        "Info: Using configuration file '/etc/rkhunter.conf'",
        "Info: Installation directory is '/usr'",
        "Info: Using language 'en'",
        "Info: Using '/var/lib/rkhunter/db' as the database directory",
        "Info: Using '/usr/share/rkhunter/scripts' as the support script directory",
        "Info: Using '/usr/local/sbin /usr/local/bin /usr/sbin /usr/bin /sbin /bin /usr/games /usr/local/games /snap/bin /usr/libexec' as the command directories",
        "Info: Using '/var/lib/rkhunter/tmp' as the temporary directory",
        'Info: No mail-on-warning address configured',
    ):
        yield 60, ('line', [(line, WHITE)])
    yield 500, ('line', [('', WHITE)])
    yield 500, ('line', [('Checking if the O/S has changed since last time...', WHITE)])
    yield 100, ('line', [('Info: Nothing seems to have changed.', WHITE)])
    yield 500, ('line', [('Info: Locking is not being used', WHITE)])
    yield 500, ('line', [('', WHITE)])
    yield 500, ('line', [('Starting system checks...', WHITE)])
    yield 100, ('line', [('', WHITE)])

    for _ in range(randint(5, 15)):
        yield 200, ('line', [(random.choice(RKHUNTER_TASKS), WHITE)])
        is_rootkit = random.random() < 0.5
        rootkit = random.choice(RKHUNTER_ROOTKITS)
        rk_pad = '  ' if is_rootkit else ''
        if is_rootkit:
            yield 200, ('line', [('  Checking for %s...' % rootkit, WHITE)])
        num_checks = randint(2, 30)
        checks = sorted(random.sample(RKHUNTER_CHECKS, min(num_checks, len(RKHUNTER_CHECKS))))
        pad = max(40, max(len(c) for c in checks))
        rootkit_found = False
        for check in checks:
            d = randint(200, 1000)
            positive = random.random() < 0.05
            if positive:
                rootkit_found = True
            if positive:
                status, color = 'Found', RED
            elif random.random() < 0.01:
                status, color = 'Skipped', WHITE
            else:
                status, color = 'Not found', WHITE
            yield d, ('line', [('%s  %s [ ' % (rk_pad, check.ljust(pad)), WHITE),
                               (status, color), (' ]', WHITE)])
        if is_rootkit:
            pad += 2
            yield 300, ('line', [('  %s [ ' % rootkit.ljust(pad), WHITE),
                                 ('Found' if rootkit_found else 'Not found',
                                  RED if rootkit_found else WHITE), (' ]', WHITE)])
        yield 500, ('line', [('', WHITE)])


# ---- simcity.ts ----
# 注：原作固定 500 轮，屏保轮播场景缩减为 60-120 轮

def module_simcity():
    yield from type_command('./start-sumcity.sh')
    spinners = ['/', '-', '\\', '|']
    last = ''
    for _ in range(randint(60, 120)):
        msg = random.choice(SIMCITY)
        while msg == last:
            msg = random.choice(SIMCITY)
        last = msg
        resolution_id = randint(1, 100)
        if resolution_id <= 4:
            resolution = 'FAIL'
        elif resolution_id <= 9:
            resolution = 'YES'
        elif resolution_id <= 14:
            resolution = 'SUCCESS'
        else:
            resolution = 'OK'

        # 首次打印逐字符，之后转轮动画原地刷新
        text = '[ ] %s... ' % msg
        for j in range(1, len(text) + 1):
            yield 15, ('line' if j == 1 else 'same', [(text[:j], WHITE)])
        for _ in range(randint(1, 19)):
            for sp in spinners:
                yield 50, ('same', [(text + sp, WHITE)])

        # 最终状态：FAIL 必红；resolutionId>50 白色；其余随机上色
        if resolution == 'FAIL':
            color = RED
        elif resolution_id > 50:
            color = WHITE
        else:
            color_id = randint(1, 20)
            if color_id <= 2:
                color = RED
            elif color_id <= 4:
                color = GREEN
            elif color_id <= 6:
                color = CYAN
            elif color_id <= 10:
                color = BLUE
            else:
                color = WHITE
        yield randint(10, 100), ('same', [('[o] %s... ' % msg, WHITE),
                                          (resolution, color)])


# ---- terraform.ts ----

def module_terraform():
    yield from type_command('terraform --check')
    added = changed = destroyed = 0
    yield 500, ('line', [('Acquiring state lock. This may take a few moments...', WHITE)])
    cloud = random.choice(['AWS', 'AZURE', 'GCP'])
    resources = TERRAFORM_RESOURCES[cloud]
    elapsed = 0.0
    for _ in range(randint(30, 300)):
        resource = random.choice(resources)
        rid = random.choice(TERRAFORM_IDS)
        elapsed_secs = int(elapsed)
        action = randint(0, 9)
        if action == 0:
            msg = '%s.%s: Refreshing state... [id=%s]' % (resource, rid, rid)
        elif action == 1:
            msg = '%s.%s: Creating...' % (resource, rid)
        elif action == 2:
            msg = '%s.%s: Creation complete after %ds [id=%s]' % (resource, rid, elapsed_secs, rid)
            added += 1
        elif action == 3:
            msg = '%s.%s: Still creating... [%ds elapsed]' % (resource, rid, elapsed_secs)
        elif action == 4:
            msg = '%s.%s: Modifying... [id=%s]' % (resource, rid, rid)
        elif action == 5:
            msg = '%s.%s: Still modifying... [id=%s, %ds elapsed]' % (resource, rid, rid, elapsed_secs)
        elif action == 6:
            msg = '%s.%s: Modifications complete after %ds [id=%s]' % (resource, rid, elapsed_secs, rid)
            changed += 1
        elif action == 7:
            msg = '%s.%s: Destroying... [id=%s]' % (resource, rid, rid)
        elif action == 8:
            msg = '%s.%s: Destruction complete after %ds' % (resource, rid, elapsed_secs)
            destroyed += 1
        else:
            msg = None  # 原作 case 9 无输出
        d = int(200.0 * (random.random() * 2 + 0.5))
        elapsed += d / 1000.0
        if msg is not None:
            yield d, ('line', [(msg, BRIGHT)])
    yield 300, ('line', [('Apply complete! Resources: %d added, %d changed, %d destroyed.'
                          % (added, changed, destroyed), WHITE)])


# ---- weblog.ts ----

def _weblog_path():
    dirs = [random.choice(WEBLOG_WORDS) for _ in range(randint(1, 3))]
    pkg = random.choice(CARGO_PACKAGES)
    ext = random.choice(WEBLOG_EXTENSIONS)
    return '/%s/%s%s' % ('/'.join(dirs), pkg, ext)


def module_weblog():
    yield from type_command('tail -f /var/log/nginx/access.log')
    http_codes = [200, 201, 400, 401, 403, 404, 500, 502, 503]
    burst_mode = False
    burst_count = 0
    burst_total = 0
    for _ in range(randint(50, 200)):
        ip = _gen_ipv4() if random.random() > 0.5 else _gen_ipv6()
        date = time.strftime('%d/%b/%Y:%H:%M:%S %z')
        line = '%s - - [%s] "GET %s HTTP/1.0" %d %d "-" "%s"' % (
            ip, date, _weblog_path(), random.choice(http_codes),
            randint(99, 5_000_000), random.choice(USER_AGENTS))
        line_sleep = randint(50, 1000)
        burst_total = randint(10, 50)
        if burst_mode and burst_count < burst_total:
            line_sleep = 60
        elif burst_count == burst_total:
            burst_mode = False
            burst_count = 0
        elif not burst_mode:
            burst_mode = random.random() < 1 / 20
        yield line_sleep, ('line', [(line, WHITE)])
        if burst_mode:
            burst_count += 1


# ---- npm.ts ----

def _npm_package_name():
    prefixes = ['@types/', '@babel/', '@vue/', '@typescript-eslint/',
                '@jest/', '@testing-library/', '']
    names = ['util', 'core', 'plugin', 'helper', 'tool', 'lib', 'common',
             'config', 'preset', 'loader', 'parser']
    suffix = '-' + random.choice(names) if random.random() > 0.6 else ''
    return random.choice(prefixes) + random.choice(names) + suffix


def _npm_version():
    pre = ''
    if random.random() > 0.9:
        pre = '-%s.%d' % (random.choice(['alpha', 'beta', 'rc']), randint(1, 5))
    return '%d.%d.%d%s' % (randint(0, 9), randint(0, 20), randint(0, 99), pre)


def _npm_size(bytes_):
    size = float(bytes_)
    for unit in ('B', 'kB', 'MB', 'GB'):
        if size < 1024 or unit == 'GB':
            return '%.1f %s' % (size, unit)
        size /= 1024


def module_npm():
    yield from type_command('npm install')
    yield 0, ('line', [('Resolving dependencies...', WHITE)])
    yield 1000, ('same', [('✓ Dependencies resolved', GREEN)])

    packages = [list(p) for p in NPM_COMMON_PACKAGES]
    total = randint(20, 40)
    while len(packages) < total:
        packages.append([_npm_package_name(), _npm_version(), {},
                         randint(1000, 1000000), random.random() > 0.7])
    random.shuffle(packages)

    # 依赖树
    yield 200, ('line', [('', WHITE)])
    yield 100, ('line', [('Dependencies:', GRAY)])

    def tree_lines(deps):
        out = []
        for idx, pkg in enumerate(deps[:6]):
            is_last = idx == len(deps[:6]) - 1
            branch = '└── ' if is_last else '├── '
            out.append([('%s%s@%s' % (branch, pkg[0], pkg[1]), GRAY)])
            sub = list(pkg[2].items())[:3]
            prefix = '    ' if is_last else '│   '
            for didx, (dn, dv) in enumerate(sub):
                dbranch = '└── ' if didx == len(sub) - 1 else '├── '
                out.append([('%s%s%s@%s' % (prefix, dbranch, dn, dv), GRAY)])
            if len(pkg[2]) > 3:
                out.append([('%s└── ...' % prefix, GRAY)])
        if len(deps) > 6:
            out.append([('└── ... and %d more' % (len(deps) - 6), GRAY)])
        return out

    regular = [p for p in packages if not p[4]]
    dev = [p for p in packages if p[4]]
    yield 100, ('line', [('Regular dependencies:', GRAY)])
    for segs in tree_lines(regular):
        yield 30, ('line', segs)
    if dev:
        yield 100, ('line', [('', WHITE)])
        yield 100, ('line', [('Dev dependencies:', GRAY)])
        for segs in tree_lines(dev):
            yield 30, ('line', segs)

    yield 500, ('line', [('', WHITE)])
    yield 100, ('line', [('Packages (%d):' % len(packages), WHITE)])

    status_messages = [
        'Generating type definitions...', 'Verifying tree...',
        'Resolving peer dependencies...', 'Running install scripts...',
        'Building fresh packages...', 'Optimizing dependencies...',
        'Auditing package tree...', 'Linking dependencies...',
        'Checking for native build requirements...',
        'Processing source maps...', 'Validating package.json...',
        'Checking compatibility...',
    ]

    # 安装进度（进度条单行原地刷新；状态消息先顶替旧进度条再另起新行，
    # 保证屏幕上始终只有一条进度条，对应原作的 \x1B[1A\x1B[2K 清行重绘）
    width = 30
    for i, pkg in enumerate(packages):
        show_status = random.random() > 0.7
        if show_status:
            yield 0, ('line' if i == 0 else 'same',
                      [(random.choice(status_messages), GRAY)])
        progress = (i + 1) / len(packages)
        completed = int(width * progress)
        remaining = width - completed
        bar_segs = [('[', WHITE), ('=' * completed, GREEN),
                    (('>' if remaining > 0 else '') + ' ' * max(0, remaining - 1), WHITE),
                    (']', WHITE)]
        segs = bar_segs + [
            (' %.1f%% ' % (progress * 100), WHITE),
            ('added %s@%s' % (pkg[0], pkg[1]), GREEN),
            ((' (dev)' if pkg[4] else '') + ' (%s)' % _npm_size(pkg[3]), GRAY)]
        yield randint(100, 300), ('line' if show_status or i == 0 else 'same', segs)

    # 安装总结
    total_size = sum(p[3] for p in packages)
    yield 300, ('line', [('', WHITE)])
    yield 100, ('line', [('✓', GREEN), (' Installation completed successfully', WHITE)])
    yield 100, ('line', [('Added %d packages (%d dev) in %.1fs' % (
        len(packages), len(dev), 2 + random.random() * 2), GRAY)])
    yield 100, ('line', [('Total size: %s' % _npm_size(total_size), GRAY)])

    # 各类警告提示
    warnings = []
    if random.random() > 0.6:
        warnings.append('%d packages are looking for funding\n  Run npm fund for details'
                        % randint(3, 8))
    if random.random() > 0.7:
        critical, high = randint(0, 2), randint(0, 3)
        moderate, low = randint(1, 4), randint(0, 5)
        total_v = critical + high + moderate + low
        if total_v > 0:
            details = []
            if critical:
                details.append('%d critical' % critical)
            if high:
                details.append('%d high' % high)
            if moderate:
                details.append('%d moderate' % moderate)
            if low:
                details.append('%d low' % low)
            warnings.append('Found %d vulnerabilities (%s)\n  Run npm audit fix to fix them'
                            % (total_v, ', '.join(details)))
    if random.random() > 0.8:
        warnings.append('%d packages are outdated\n  Run npm outdated to see them'
                        % randint(2, 6))
    for w in warnings:
        for part in w.split('\n'):
            yield 100, ('line', [(part, YELLOW)])
        yield 0, ('line', [('', WHITE)])


# ---- nextBuild.ts ----

def _next_random_page():
    depth = randint(1, 3)
    segments = ['pages' if random.random() > 0.3 else 'app']
    if random.random() > 0.7:
        segments.append('(%s)' % random.choice(NEXT_DOMAINS))
    for _ in range(depth):
        kind = random.random()
        if kind < 0.4:
            segments.append(random.choice(NEXT_DOMAINS))
        elif kind < 0.7:
            segments.append('%s-%s' % (random.choice(NEXT_DOMAINS),
                                       random.choice(NEXT_ACTIONS)))
        elif kind < 0.85:
            segments.append('[%s]' % random.choice(['id', 'slug', 'uuid', 'username']))
        else:
            segments.append('[...%s]' % random.choice(['slug', 'path', 'params']))
    if segments[0] == 'app':
        segments.append(random.choice(['page', 'loading', 'error', 'layout', 'template']))
    return '%s%s' % ('/'.join(segments),
                     random.choice(['.tsx', '.ts', '.jsx', '.js']))


def module_nextbuild():
    yield from type_command('next build')
    yield 100, ('line', [('', WHITE)])
    yield 100, ('line', [('Next.js Build Simulator', BRIGHT)])
    yield 100, ('line', [('', WHITE)])

    has_warnings = False
    total_pages = 0

    def info_segs(msg):
        return [('info', BLUE), ('  - ' + msg, WHITE)]

    yield 50, ('line', info_segs('Creating an optimized production build...'))

    for phase in ('Setup', 'Compile', 'Optimize', 'Bundle', 'Build'):
        yield 50, ('line', info_segs('%s phase starting...' % phase))
        yield 500, ('same', info_segs('%s phase starting...' % phase))
        if phase == 'Compile':
            yield 100, ('line', [('', WHITE)])
            yield 100, ('line', [('Compiling pages...', WHITE)])
            yield 100, ('line', [('', WHITE)])
            yield 100, ('line', [('Page'.ljust(46) + 'Size'.ljust(17) + 'Times', BRIGHT)])
            yield 50, ('line', [('├── ○ ', WHITE), ('/', DIM)])
            pages = sorted(p for p in
                           (NEXT_PRESET_PAGES +
                            [_next_random_page() for _ in range(10)])
                           if random.random() > 0.4)
            for page in pages:
                if random.random() < 0.2:
                    has_warnings = True
                    yield 50, ('line', [('warn', YELLOW), ('  - %s in %s' % (
                        random.choice(NEXT_WARNING_MESSAGES), page), WHITE)])
                size = '%.1f' % (random.random() * 500 + 50)
                build_time = '%.2f' % (random.random() * 2 + 0.5)
                yield randint(30, 100), ('line', [
                    ('├── ○ ', WHITE),
                    (page.ljust(max(1, 40)), DIM),
                    ('%s kB' % size, WHITE),
                    (' ' * 8, WHITE),
                    ('%ss' % build_time, WHITE)])
                total_pages += 1
        if random.random() > 0.7:
            yield 50, ('line', info_segs(random.choice(NEXT_INFO_MESSAGES)))

    duration = '%.2f' % (random.random() * 30 + 10)
    yield 200, ('line', [('', WHITE)])
    yield 100, ('line', [('─' * 50, WHITE)])
    yield 100, ('line', [('', WHITE)])
    yield 200, ('line', [('✓ Compiled successfully in %ss' % duration, GREEN)])
    yield 100, ('line', [('', WHITE)])
    yield 100, ('line', [('○ Pages: %d' % total_pages, WHITE)])
    if has_warnings:
        yield 100, ('line', [('', WHITE)])
        yield 100, ('line', [('⚠ Found some non-critical issues (see above)', YELLOW)])
    yield 100, ('line', [('', WHITE)])
    yield 200, ('line', [('✨ Done!', GREEN)])


# ---- ganache.ts ----

def module_ganache():
    yield from type_command('ganache-cli')
    num_accounts = 10
    accounts = [('0x' + hex_string(40), '0x' + hex_string(64))
                for _ in range(num_accounts)]

    yield 200, ('line', [('', WHITE)])
    yield 200, ('line', [('Ganache CLI v2.13.2 (ganache-core: 2.13.2)', GREEN)])
    yield 300, ('line', [('', WHITE)])

    yield 100, ('line', [('Available Accounts', GREEN)])
    yield 100, ('line', [('==================', GREEN)])
    for i, (addr, _) in enumerate(accounts):
        yield 20, ('line', [('(%d) %s (%d ETH)' % (i, addr, 1000), WHITE)])
    yield 200, ('line', [('', WHITE)])

    yield 100, ('line', [('Private Keys', GREEN)])
    yield 100, ('line', [('==================', GREEN)])
    for i, (_, key) in enumerate(accounts):
        yield 20, ('line', [('(%d) %s' % (i, key), WHITE)])
    yield 200, ('line', [('', WHITE)])

    yield 100, ('line', [('HD Wallet', GREEN)])
    yield 100, ('line', [('==================', GREEN)])
    yield 20, ('line', [('Mnemonic:       surround taste account animal auto dumb label impact fork wild lawsuit dumb', WHITE)])
    yield 20, ('line', [("Base HD Path:   m/44'/60'/0'/0/{account_index}", WHITE)])
    yield 200, ('line', [('', WHITE)])

    yield 100, ('line', [('Gas Price', GREEN)])
    yield 100, ('line', [('==================', GREEN)])
    yield 20, ('line', [('20000000000 wei', WHITE)])
    yield 100, ('line', [('', WHITE)])
    yield 100, ('line', [('Gas Limit', GREEN)])
    yield 100, ('line', [('==================', GREEN)])
    yield 20, ('line', [('6721975', WHITE)])
    yield 100, ('line', [('', WHITE)])
    yield 100, ('line', [('Listening on', GREEN)])
    yield 100, ('line', [('==================', GREEN)])
    yield 200, ('line', [('http://127.0.0.1:8545', WHITE)])

    yield 100, ('line', [('', WHITE)])
    yield 100, ('line', [('Blockchain Started', GREEN)])
    yield 100, ('line', [('==================', GREEN)])
    yield 100, ('line', [('', WHITE)])

    current_block = 0
    tx_total = 0
    for _ in range(randint(30, 60)):
        current_block += 1
        yield 100, ('line', [('Block Number: %d Timestamp: %d' % (
            current_block, int(time.time())), DIM)])
        num_tx = randint(1, 3)
        for t in range(num_tx):
            yield randint(300, 800), ('line', [('eth_sendTransaction', DIM)])
            frm, to = random.sample(accounts, 2)
            yield 0, ('line', [('  Transaction: 0x%s' % hex_string(64), DIM)])
            yield 0, ('line', [('  From:       %s' % frm[0], DIM)])
            yield 0, ('line', [('  To:         %s' % to[0], DIM)])
            yield 0, ('line', [('  Value:      %.4f ETH' % (random.random() * 10), DIM)])
            # 最后一笔交易的末行携带块间隔休眠（原作是交易打印完后 sleep）
            d = randint(700, 1000) if t == num_tx - 1 else 0
            yield d, ('line', [('  Gas used:   %d' % randint(21000, 71000), DIM)])
            tx_total += 1
        if random.random() > 0.7:
            method = random.choice(['eth_getBalance', 'eth_getTransactionCount',
                                    'eth_getCode', 'eth_call'])
            yield 100, ('line', [('', WHITE)])
            yield 100, ('line', [(method, DIM)])

    yield 200, ('line', [('', WHITE)])
    yield 100, ('line', [('Ganache CLI stopped after %.2fs' % (random.random() * 60 + 30), YELLOW)])
    yield 100, ('line', [('Generated %d blocks' % current_block, YELLOW)])
    yield 100, ('line', [('Processed %d transactions' % tx_total, YELLOW)])


# ---- pip.ts ----

PIP_WARNING_TYPES = [
    'WARNING: Retrying (Retry(total=4, connect=None, read=None, redirect=None, status=None)) after connection broken',
    'WARNING: You are using pip version 21.2.4; however, version 23.3.1 is available.',
    'WARNING: Package {package} requires Python >=3.7, but you have Python 3.6.9',
    'WARNING: Ignoring invalid distribution -ip ({package})',
    'WARNING: {package} was installed using pip from legacy index',
    'WARNING: Directory {package}-0.0.0.dist-info is not owned by current user',
]

PIP_ERROR_MESSAGES = [
    'ERROR: Could not find a version that satisfies the requirement {package}',
    "ERROR: Invalid requirement: '{package}'",
    'ERROR: Hash verification failed for {package}',
]


def _pip_fmt_bytes(n):
    if n < 1024:
        return '%d B' % n
    if n < 1024 * 1024:
        return '%.1f kB' % (n / 1024)
    return '%.1f MB' % (n / (1024 * 1024))


def _pip_fmt_time(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return '0:00:%02d' % seconds
    return '0:%02d:%02d' % (seconds // 60, seconds % 60)


def module_pip():
    yield from type_command('pip install -r requirements.txt')
    num = randint(18, 36)
    packages = random.sample(PYPI_PACKAGES, min(num, len(PYPI_PACKAGES)))

    yield randint(100, 500), ('line', [('Collecting packages from requirements.txt...', CYAN)])
    yield randint(100, 500), ('line', [('Resolving dependencies...', DIM)])

    for name in packages:
        if random.random() < 0.2:
            warning = random.choice(PIP_WARNING_TYPES).replace('{package}', name)
            yield randint(100, 500), ('line', [(warning, YELLOW)])

        version = '%d.%d.%d' % (randint(0, 10), randint(0, 20), randint(0, 100))
        yield randint(100, 300), ('line', [('Collecting %s' % name, WHITE)])
        size = randint(100 * 1024, 10 * 1024 * 1024)
        yield randint(100, 300), ('line', [('Downloading %s-%s.whl (%s)' % (
            name, version, _pip_fmt_bytes(size)), DIM)])

        # 下载进度（正弦波动的速度，原地刷新）
        duration = randint(2000, 5000)
        steps = duration // 100
        downloaded = 0.0
        speed = 0.0
        first = True
        for i in range(steps):
            progress = i / steps
            variation = 1 + math.sin(progress * math.pi) * 0.5
            increment = (size / steps) * variation
            downloaded = min(size, downloaded + increment)
            speed = increment * 10
            filled = round(downloaded / size * 30)
            bar_done = filled >= 30
            bar_segs = [('  ', WHITE)]
            if bar_done:
                bar_segs.append(('━' * filled, GREEN))
            else:
                bar_segs.append(('━' * filled, RED))
                bar_segs.append(('━' * (30 - filled), DIM))
            eta = _pip_fmt_time(math.ceil((size - downloaded) / speed)) if speed > 0 else '0:00:00'
            segs = bar_segs + [
                (' %s/%s' % (_pip_fmt_bytes(downloaded), _pip_fmt_bytes(size)), GREEN),
                (' %.1f MB/s' % (speed / (1024 * 1024)), RED),
                (' eta ', WHITE), (eta, CYAN)]
            yield 100, ('line' if first else 'same', segs)
            first = False

        if random.random() < 0.05:
            error = random.choice(PIP_ERROR_MESSAGES).replace('{package}', name)
            yield randint(100, 500), ('line', [(error, RED)])
            continue

        yield randint(100, 500), ('line', [('Installing collected packages: %s' % name, WHITE)])
        yield randint(100, 500), ('line', [('Successfully installed %s-%s' % (name, version), GREEN)])

    yield 300, ('line', [('', WHITE)])
    yield 300, ('line', [('Successfully installed %d packages' % len(packages), GREEN)])


# ---- geminiCli.ts ----

def module_gemini_cli():
    yield from type_command('gemini cli')
    yield 100, ('line', [('Gemini CLI · Build, debug & deploy with AI', BRIGHT)])
    tools = ['read_file', 'run_shell_command', 'write_file']
    for _ in range(randint(4, 8)):
        tool = random.choice(tools)
        yield randint(200, 900), ('line', [('Tool: %s' % tool, WHITE)])
        yield 0, ('line', [('  path: %s' % random.choice(AI_CLI_FILES), WHITE)])
        if tool == 'run_shell_command':
            yield randint(300, 800), ('line', [('  $ npm test', WHITE)])
        yield randint(100, 500), ('line', [('  ✓ %s completed' % tool, GREEN)])
    yield 300, ('line', [('Summary: Refactored a component to use a form library.', WHITE)])


# ---- claudeCode.ts ----

def module_claude_code():
    yield from type_command('claude code')
    yield 100, ('line', [('Claude Code · AI coding assistant', BRIGHT)])
    yield 400, ('line', [('Reading user request...', WHITE)])
    tools = ['read_file', 'search_replace', 'write_file', 'run_terminal_cmd']
    for _ in range(randint(4, 8)):
        tool = random.choice(tools)
        yield randint(200, 900), ('line', [('Running tool: %s' % tool, WHITE)])
        yield 0, ('line', [('  path: %s' % random.choice(AI_CLI_FILES), WHITE)])
        if tool == 'run_terminal_cmd':
            yield randint(300, 800), ('line', [('  $ npm run build', WHITE)])
        elif tool in ('search_replace', 'write_file'):
            yield randint(200, 600), ('line', [('Applying edit...', WHITE)])
            yield 100, ('line', [('  ✓ Edit applied', GREEN)])
        else:
            yield randint(100, 500), ('line', [('  ✓ Tool completed', GREEN)])
    yield 300, ('line', [('Done.', GREEN)])


MODULES = [
    module_kernel_compile,
    module_composer,
    module_download,
    module_docker_build,
    module_bootlog,
    module_ansible,
    module_botnet,
    module_bruteforce,
    module_cargo,
    module_cc,
    module_cryptomining,
    module_docker_image_rm,
    module_julia,
    module_memdump,
    module_mkinitcpio,
    module_rkhunter,
    module_simcity,
    module_terraform,
    module_weblog,
    module_npm,
    module_nextbuild,
    module_ganache,
    module_pip,
    module_gemini_cli,
    module_claude_code,
]


# =====================================================================
# 终端渲染：维护滚动的行缓冲，按帧驱动当前模块生成器
# =====================================================================

class FakeTerminal:
    """与绘制目标无关的"假终端"逻辑：给定 cairo context 画一帧。"""

    MAX_LINES = 2000

    def __init__(self, font_size=15, speed=1.0):
        self.font_size = max(8, font_size)
        self.speed = max(0.1, speed)
        self.pad = 10

        self.lines = []       # [segments]，segments = [(text, color)]
        self._gen = None      # 当前模块生成器
        self._wait_ms = 0.0   # 距离下一次输出的剩余等待
        self._last_module = None

        self._layout = None
        self._line_h = int(self.font_size * 1.45)
        self._surface = None    # 离屏双缓冲 surface（嵌入模式用）

    def _ensure_surface(self, w, h):
        """返回一个尺寸为 (w,h) 的离屏 ARGB surface，尺寸变化时重建。"""
        if (self._surface is None or
                self._surface.get_width() != w or
                self._surface.get_height() != h):
            self._surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        return self._surface

    # ---- 懒加载 Pango 布局 ----
    def _ensure_layout(self, cr):
        if self._layout is None:
            self._layout = PangoCairo.create_layout(cr)
            fd = Pango.FontDescription()
            fd.set_family('Monospace')
            fd.set_size(self.font_size * Pango.SCALE)
            self._layout.set_font_description(fd)

    def _apply(self, op):
        kind, segs = op
        if kind == 'line':
            self.lines.append(segs)
        elif kind == 'same':  # same：原地替换最后一行
            if self.lines:
                self.lines[-1] = segs
            else:
                self.lines.append(segs)
        else:  # block：整体替换最后 N 行（多行区域原地刷新，对应原作的 cursorUp/eraseLine）
            block = segs
            n = len(block)
            if n <= len(self.lines):
                self.lines[-n:] = block
            else:
                self.lines[:] = block
        if len(self.lines) > self.MAX_LINES:
            del self.lines[:len(self.lines) - self.MAX_LINES]

    # ---- 每帧推进：elapsed_ms 为真实流逝时间 ----
    def step(self, elapsed_ms):
        self._wait_ms -= elapsed_ms * self.speed
        pulled = 0
        while self._wait_ms <= 0:
            if self._gen is None:
                # 上一个模块结束，挑一个不同的模块接着演
                choices = [m for m in MODULES if m is not self._last_module]
                if not choices:
                    choices = MODULES
                self._last_module = random.choice(choices)
                self._gen = self._last_module()
            try:
                delay, op = next(self._gen)
            except StopIteration:
                self._gen = None
                self._apply(('line', [('', WHITE)]))
                self._wait_ms = 1500  # 模块之间稍作停顿
                break
            self._apply(op)
            self._wait_ms += max(0, delay)
            pulled += 1
            if pulled > 500:  # 安全上限，防止 0 延时输出卡死主循环
                self._wait_ms = max(self._wait_ms, 16)
                break

    # ---- 画一帧到任意 cairo context ----
    def draw(self, cr, w, h):
        self._ensure_layout(cr)
        cr.set_source_rgb(0.02, 0.03, 0.04)  # 终端底色
        cr.paint()

        rows = max(1, (h - 2 * self.pad) // self._line_h)
        visible = self.lines[-rows:]
        y = h - self.pad - len(visible) * self._line_h

        for i, segs in enumerate(visible):
            x = self.pad
            for text, color in segs:
                if not text:
                    continue
                self._layout.set_text(text, -1)
                cr.move_to(x, y + i * self._line_h)
                cr.set_source_rgb(*color)
                PangoCairo.show_layout(cr, self._layout)
                x += self._layout.get_pixel_extents()[1].width

        # 末行闪烁光标
        if visible and int(time.monotonic() * 2) % 2 == 0:
            last = visible[-1]
            x = self.pad
            for text, color in last:
                if not text:
                    continue
                self._layout.set_text(text, -1)
                x += self._layout.get_pixel_extents()[1].width
            self._layout.set_text('█', -1)
            cr.move_to(x, y + (len(visible) - 1) * self._line_h)
            cr.set_source_rgb(*GRAY)
            PangoCairo.show_layout(cr, self._layout)


def run_preview(args):
    """独立窗口预览模式（wid == 0 时使用）。"""
    win = Gtk.Window(title='Fakeact 屏保预览 (Esc 或关闭窗口退出)')
    win.set_default_size(900, 600)
    win.set_app_paintable(True)

    term = FakeTerminal(font_size=args.font_size, speed=args.speed)
    da = Gtk.DrawingArea()

    def on_draw(da, cr):
        term.draw(cr, da.get_allocated_width(), da.get_allocated_height())
        return False

    da.connect('draw', on_draw)
    win.add(da)

    def tick():
        term.step(1000 / FPS)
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
        sys.stderr.write('fakeact: no Gdk display (DISPLAY=%r)\n' % os.environ.get('DISPLAY'))
        return 1

    try:
        fw = GdkX11.X11Window.foreign_new_for_display(display, wid)
    except Exception:
        sys.stderr.write('fakeact: foreign_new_for_display failed for %#x\n' % wid)
        traceback.print_exc()
        return 1
    if fw is None:
        sys.stderr.write('fakeact: foreign window is None for %#x\n' % wid)
        return 1

    term = FakeTerminal(font_size=args.font_size, speed=args.speed)

    def tick():
        try:
            w, h = fw.get_width(), fw.get_height()
            if w <= 0 or h <= 0:
                return True  # 窗口尚未配置好，下一帧再试
            # 离屏双缓冲：先把整帧完整绘制到 ImageSurface，再一次性贴到窗口，
            # 避免直接在 X11 窗口上「先清屏后逐段画字」造成的闪烁
            # （cryptomining 等模块每行色段多、绘制耗时长，直绘时黑帧尤其明显）。
            surf = term._ensure_surface(w, h)
            ocr = cairo.Context(surf)
            try:
                term.draw(ocr, w, h)
            finally:
                del ocr
            surf.flush()
            cr = Gdk.cairo_create(fw)
            try:
                cr.set_source_surface(surf, 0, 0)
                cr.paint()
            finally:
                del cr  # 释放 cairo context
            term.step(1000 / FPS)
        except Exception:
            sys.stderr.write('fakeact tick error:\n')
            traceback.print_exc()
        return True

    GLib.timeout_add(int(1000 / FPS), tick)
    # xfce4-screensaver 负责子进程生命周期（停止时发信号）；这里仅跑主循环
    Gtk.main()
    return 0


def main():
    parser = argparse.ArgumentParser(
        description='Fakeact 假装忙碌终端屏保 (xfce4-screensaver 主题)')
    parser.add_argument('--font-size', type=int, default=15,
                        help='字体大小（像素），默认 15')
    parser.add_argument('--speed', type=float, default=1.0,
                        help='输出速度倍率，默认 1.0')
    parser.add_argument('--window-id', default=None,
                        help='覆盖 XSCREENSAVER_WINDOW（十六进制），一般不用手动传')
    args = parser.parse_args()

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
