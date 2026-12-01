#!/usr/bin/python3
"""Nautilus 右键：Markdown → Word（md2docx）。

定位
----
常用长期动作（不像 `DA-*` 那样用完即弃），所以菜单文案不加 `DA-` 前缀。

为什么用 nautilus-python 而不是内置 Scripts
-------------------------------------------
Nautilus 自带「Scripts」机制（`~/.local/share/nautilus/scripts/`），但脚本会
永远挂在右键「Scripts ▸」二级菜单里、对**任何**选区都可见，框架层面没有按文件
类型过滤的能力。要满足「针对 md 文件出现」，只能走 `Nautilus.MenuProvider`。

执行方式
--------
点中菜单项后用 `bash -c` 拉起独立会话的子进程跑 md2docx（默认参数：商务蓝主题、
`-w 4`），Nautilus 不等结果，不会卡窗口；结束/失败后用 `notify-send` 弹桌面通知，
完整输出留在 `~/.cache/md2docx-nautilus/run-*.log`（留最近 20 份）。

不与外部程序动作共用入口：后者是「用某个程序打开路径」（见 nautilus-right-menus.py
的 _build_argv），本动作是「跑一次批处理并回来报告结果」，语义不同，逻辑放在扩展里更直接。
"""
import logging
import os
import shlex
import shutil
import subprocess
import time

from gi import require_version

require_version("Nautilus", "4.1")

from gi.repository import GObject, Nautilus

if os.environ.get("NAUTILUS_DEBUG", "False") == "True":
    logging.basicConfig(level=logging.DEBUG)

# 只认这两种后缀（不分大小写）；.markdown 是为了兼容别的工具链
MD_SUFFIXES = (".md", ".markdown")
LOG_KEEP = 20             # 保留最近多少份日志
DOUBLE_CLICK_GUARD = 5.0  # 秒；重复点同一批文件的防抖窗口

CACHE_DIR = os.path.join(
    os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
    "md2docx-nautilus",
)
# Nautilus 由 systemd 会话拉起，PATH 里未必有 ~/.local/bin 与 ~/.npm-global/bin；
# md2docx 自己要找 mmdc（npm 全局），补齐后再交给子进程
EXTRA_PATH = [
    os.path.expanduser("~/.local/bin"),
    os.path.expanduser("~/.npm-global/bin"),
    "/usr/local/bin",
    "/usr/bin",
    "/bin",
]


def _child_env():
    """补全 PATH 后的子进程环境。"""
    env = dict(os.environ)
    path = [p for p in env.get("PATH", "").split(":") if p]
    for p in EXTRA_PATH:
        if p not in path:
            path.append(p)
    env["PATH"] = ":".join(path)
    return env


def _prune_logs():
    try:
        logs = sorted(
            (os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR) if f.startswith("run-")),
            key=os.path.getmtime,
        )
        for old in logs[:-LOG_KEEP]:
            os.remove(old)
    except OSError:
        pass


def build_runner(targets, md2docx_bin, log_path):
    """生成后台执行的 bash：转换 + 开始/完成/失败通知，输出进日志。"""
    n = len(targets)
    if n == 1:
        src = os.path.basename(targets[0])
        stem = os.path.splitext(src)[0]
        start_body = f"{src} → {stem}.docx"
        ok_body = f"已生成 {stem}.docx"
    else:
        start_body = f"{n} 个 Markdown 文件"
        ok_body = f"{n} 个文件已生成 docx"

    q = shlex.quote
    files = " ".join(q(t) for t in targets)
    return f"""set -u
export PATH={q(_child_env()["PATH"])}
mkdir -p {q(CACHE_DIR)}
log={q(log_path)}
notify-send -a md2docx -i x-office-document -t 3000 {q("md2docx 开始转换")} {q(start_body)} 2>/dev/null || true
printf '[%s] start n=%d\\n' "$(date '+%F %T')" {n} >> "$log"
{q(md2docx_bin)} {files} >> "$log" 2>&1
rc=$?
printf '[%s] end rc=%d\\n' "$(date '+%F %T')" "$rc" >> "$log"
if [ "$rc" -eq 0 ]; then
  notify-send -a md2docx -i x-office-document -t 5000 {q("md2docx 完成")} {q(ok_body)} 2>/dev/null || true
else
  notify-send -a md2docx -u critical -i dialog-error -t 0 {q("md2docx 转换失败")} {q("详见日志：" + log_path)} 2>/dev/null || true
fi
"""


class NautilusMd2Docx(GObject.GObject, Nautilus.MenuProvider):
    """Markdown → Word 的右键菜单提供者。"""

    # MenuItem name 前缀全局唯一，避免与其它扩展的 action 撞名
    _prefix = "NautilusMd2Docx"
    _name_tag = "Sel"

    def __init__(self):
        super().__init__()
        self._md2docx = shutil.which("md2docx") or (
            os.path.expanduser("~/.local/bin/md2docx")
            if os.access(os.path.expanduser("~/.local/bin/md2docx"), os.X_OK)
            else None
        )
        self._last = {}
        if self._md2docx is None:
            logging.debug("md2docx 不在 PATH 中，MD2Docx 动作不显示")
        logging.debug("MD2Docx 动作已加载（md2docx=%s）", self._md2docx)

    # -- 菜单入口 ----------------------------------------------------------
    def get_file_items(self, *args):
        files = args[-1]
        if not files or self._md2docx is None:
            return []

        paths = self._md_paths(files)
        if not paths:
            return []

        n = len(paths)
        if n == 1:
            label = "转换为 Word（md2docx）"
            tip = "md2docx 默认参数转换，输出到同目录的同名 .docx"
        else:
            label = f"转换为 Word（md2docx，{n} 个文件）"
            tip = f"md2docx 默认参数批量转换 {n} 个文件，各自输出到同目录的同名 .docx"

        item = Nautilus.MenuItem(
            name=f"{self._prefix}::{self._name_tag}::convert",
            label=label,
            tip=tip,
            icon="x-office-document",
        )
        item.connect("activate", self._on_activate, tuple(paths))
        return [item]

    # 不提供背景菜单：空白处右键没有「要转换哪个文件」的概念
    def get_background_items(self, *args):
        return []

    # -- 内部 --------------------------------------------------------------
    @staticmethod
    def _md_paths(files):
        """选中项全部是本地 .md 文件才返回路径列表，否则返回空（不显示菜单）。"""
        paths = []
        for f in files:
            try:
                location = f.get_location()
                path = location.get_path() if location else None
            except Exception:  # FileInfo 已失效
                return []
            # trash:// / 远程 URI / 目录：一律视为「不是 md」
            if not path or f.is_directory():
                return []
            if not path.lower().endswith(MD_SUFFIXES):
                return []
            paths.append(path)
        return paths

    def _on_activate(self, _menu, targets):
        now = time.monotonic()
        if now - self._last.get(targets, 0.0) < DOUBLE_CLICK_GUARD:
            return
        self._last[targets] = now

        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
        except OSError:
            pass
        _prune_logs()
        log_path = os.path.join(
            CACHE_DIR,
            time.strftime("run-%Y%m%d-%H%M%S") + f"-{int(now * 1000) % 1000:03d}.log",
        )
        script = build_runner(list(targets), self._md2docx, log_path)
        try:
            subprocess.Popen(
                ["bash", "-c", script],
                cwd=os.path.dirname(targets[0]) or os.path.expanduser("~"),
                env=_child_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
        except OSError as e:
            logging.error("md2docx 转换进程启动失败：%s", e)
