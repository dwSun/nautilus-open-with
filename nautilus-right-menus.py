#!/usr/bin/python3
"""Nautilus 右键核心菜单（Edit in / Run in / Copy / View in）。

设计要点
--------
1. **与 Thunar 的 uca.xml 共用同一套执行入口 `~/.local/bin/fm-act`**。
   Thunar 侧的动作命令是 `fm-act term %F` / `fm-act edit /usr/bin/code %F` 等，
   本扩展调用完全相同的子命令，因此两个文件管理器的行为不会漂移。
   换程序、改参数只需动 fm-act 一处。

2. **按二进制存在性过滤菜单项**。历史上出现过「gitg / gThumb 卸载后右键残留」
   的问题（见 eXile 文档 `thunar-右键移除gitg-gthumb-2026-11-13.md`）。
   这里对每个动作先检查目标程序是否存在，不存在就不生成菜单项，
   避免再次出现点了报错的死条目。

3. **DA-* 动作不在这里**，见 `nautilus-DAs/`（项目专属、随用随删的那一类）。
"""
import logging
import os
import shlex
import subprocess
from urllib.parse import unquote, urlparse

FM_ACT = os.path.expanduser("~/.local/bin/fm-act")


def _load_shell_env():
    """加载 Fish shell 的环境变量，使通过 Nautilus 启动的程序能继承这些变量。

    Nautilus 由 GNOME Session 启动，不经过 shell 的初始化流程，
    因此 ~/.config/fish/config.fish 中设置的 PATH、GOPATH、ANDROID_HOME 等
    环境变量不会传递给通过右键菜单启动的程序。
    此函数在模块加载时运行一次，将 Fish login shell 的环境变量合并到当前进程。
    """
    try:
        result = subprocess.run(
            ["fish", "-l", "-c", "env"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            logging.debug(
                "fish -l -c env returned %d: %s",
                result.returncode,
                result.stderr.strip(),
            )
            return

        # 需要跳过的 Fish 内部变量
        skip_vars = {
            "SHLVL",
            "_",
            "fish_pid",
            "fish_killring",
            "history",
            "fish_user_paths",
            "fish_function_path",
            "fish_complete_path",
        }

        current_env = dict(os.environ)
        loaded_count = 0
        for line in result.stdout.splitlines():
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            if key in skip_vars or key.startswith("fish_"):
                continue
            # 只在当前环境没有该变量，或值不同时更新
            if key not in current_env or current_env[key] != value:
                os.environ[key] = value
                loaded_count += 1
                logging.debug("Loaded env from fish: %s=%s", key, value)

        if loaded_count:
            logging.info(
                "Loaded %d environment variables from Fish shell", loaded_count
            )
    except FileNotFoundError:
        logging.debug("fish not found, skipping shell env loading")
    except subprocess.TimeoutExpired:
        logging.debug("fish -l -c env timed out after 5s")
    except OSError as e:
        logging.debug("Failed to load fish env: %s", e)


# 模块加载时立即加载 Fish shell 环境变量
_load_shell_env()

from gi import require_version

require_version("Nautilus", "4.1")
require_version("Gtk", "4.0")
require_version("Gdk", "4.0")

from gi.repository import Gdk, GLib, GObject, Gtk, Nautilus

if os.environ.get("NAUTILUS_DEBUG", "False") == "True":
    logging.basicConfig(level=logging.DEBUG)


# ---------------------------------------------------------------------------
# 外部程序动作表：与 Thunar uca.xml 一一对应
#
#   label   右键菜单文案
#   kind    fm-act 子命令：term / warp / edit / open
#   binary  目标程序（不存在则整条不显示）
#   tip     悬停说明
#
# 平铺顺序 = RUN → EDIT → VIEW，与 Thunar 现状一致（Run in / Edit in 不平铺成子菜单）。
# ---------------------------------------------------------------------------
EXTERNAL_ITEMS = [
    ("Run in Ghostty", "term", "ghostty", "在所在目录打开 Ghostty"),
    ("Run in Warp", "warp", "warp-terminal", "在所在目录新开 Warp 窗口（深链）"),
    ("Edit in VSCode", "edit", "code", "VS Code (OSS) 打开所在目录"),
    ("Edit in Zed", "edit", "zeditor", "Zed 打开该文件"),
    ("View in gThumb", "open", "gthumb", "gThumb 打开所在目录"),
]

# 允许「复制内容」的 MIME：与 fm-act 的判定保持一致
COPY_CONTENT_MIMES = [
    "application/x-shellscript",
    "application/json",
]


def _which(binary):
    """在 PATH 中查找可执行文件，返回绝对路径或 None。"""
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d:
            continue
        p = os.path.join(d, binary)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


class NautilusMenu(GObject.GObject, Nautilus.MenuProvider):
    """统一的 Nautilus 右键菜单扩展类"""

    # 两个接口的 MenuItem name 分别用 Sel/Bg 前缀区分。
    # Nautilus 每次刷新扩展菜单都会成对调用 get_file_items(当前选区) +
    # get_background_items(当前目录)，不加区分的话两处的 name 会生成同名
    # action（extension_extensions_N_...）互相覆盖，导致菜单项显示重复/错乱。
    _name_tag_selected = "Sel"
    _name_tag_background = "Bg"

    def __init__(self):
        super().__init__()

        self.display = Gdk.Display.get_default()
        self.clipboard = self.display.get_clipboard()
        self.primary_clipboard = self.display.get_primary_clipboard()
        self.selected_files = {}

        self.config = {
            "items": {"path": True, "name": True, "stem": True, "dir": True, "content": True},
            "selections": {"clipboard": True, "primary": True},
            "shortcuts": {
                "path": "<Ctrl><Shift>C",
                "name": "<Ctrl><Shift>D",
                "content": "<Ctrl><Shift>G",
            },
            "separator": ", ",
            "escape_value_items": False,
            "escape_value": False,
        }

        self.allow_copy_content = list(COPY_CONTENT_MIMES)

        app = Gtk.Application.get_default()
        app.connect("window-added", self._window_added)
        app.connect("window-removed", self._window_removed)

    # -- 快捷键 ------------------------------------------------------------
    def _window_added(self, application, window):
        for key, shortcut_str in self.config["shortcuts"].items():
            if shortcut_str:
                action = Gtk.CallbackAction.new(self._shortcuts_handler)
                shortcut = Gtk.Shortcut.new(
                    Gtk.ShortcutTrigger.parse_string(shortcut_str), action
                )
                shortcut.set_arguments(GLib.Variant.new_string(key))
                window.add_shortcut(shortcut)

    def _window_removed(self, application, window):
        window_id = window.get_id()
        if window_id in self.selected_files:
            del self.selected_files[window_id]

    def _shortcuts_handler(self, window, key):
        action = GLib.Variant.get_string(key)
        window_id = window.get_id()
        action_function = {
            "path": self._copy_paths,
            "name": self._copy_names,
            "content": self._copy_content,
        }[action]
        if len(self.selected_files[window_id]) > 0 and action_function:
            action_function(None, self.selected_files[window_id])

    # -- 菜单入口 ----------------------------------------------------------
    def get_file_items(self, *args):
        files = args[-1]
        # Nautilus 每次刷新扩展菜单都会调用本接口（带当前选区），
        # 即使这次弹的是背景菜单；空选区时直接返回空列表。
        if not files:
            return []

        app = Gtk.Application.get_default()
        window = app.get_active_window()
        if window:
            self.selected_files[window.get_id()] = files

        return self._build_menu_items(files, NautilusMenu._name_tag_selected)

    def get_background_items(self, *args):
        # 总是为当前目录构建菜单（选区是否非空与此无关）。
        file = args[-1]

        app = Gtk.Application.get_default()
        window = app.get_active_window()
        if window:
            self.selected_files[window.get_id()] = [file]

        return self._build_menu_items([file], NautilusMenu._name_tag_background)

    def _build_menu_items(self, files, name_tag):
        def mkname(key):
            return f"NautilusMenu::{name_tag}::{key}"

        items = []

        # ---------- Run in / Edit in / View in（平铺，与 Thunar 一致） ----------
        items.extend(self._build_external_items(files, mkname))

        # ---------- Copy 子菜单 ----------
        copy_parent = self._build_copy_menu(files, mkname)
        if copy_parent is not None:
            items.append(copy_parent)

        return items

    # -- 外部程序动作 ------------------------------------------------------
    def _build_external_items(self, files, mkname):
        """生成平铺的外部程序菜单项；单选用文件路径，多选时取首个。"""
        if not files or not os.path.exists(FM_ACT):
            return []

        path = self._local_path(files[0])
        if path is None:  # trash://、网络 URI 等取不到本地路径时不显示
            return []

        items = []
        for label, kind, binary, tip in EXTERNAL_ITEMS:
            binpath = _which(binary)
            if binpath is None:
                continue  # 目标程序不存在 → 不生成死条目

            item = Nautilus.MenuItem(name=mkname(f"ext_{kind}_{binary}"), label=label, tip=tip)
            item.connect("activate", self._run_fm_act, kind, binpath, path)
            items.append(item)
        return items

    @staticmethod
    def _local_path(fileinfo):
        """取文件的本地绝对路径；非本地（GVfs 远程、trash）返回 None。"""
        loc = fileinfo.get_location()
        # 有 native 路径才交给 fm-act（它只认本地路径）
        try:
            p = loc.get_path()
        except Exception:
            p = None
        return p

    def _run_fm_act(self, menu, kind, binpath, path):
        """通过 fm-act 执行，保证与 Thunar 的 uca.xml 行为完全一致。"""
        if kind in ("edit", "open"):
            argv = [FM_ACT, kind, binpath, path]
        else:  # term / warp 只接受路径
            argv = [FM_ACT, kind, path]

        cwd = path if os.path.isdir(path) else os.path.dirname(path)
        try:
            subprocess.Popen(argv, cwd=cwd or os.path.expanduser("~"), start_new_session=True)
        except OSError as e:
            logging.error("fm-act 启动失败（%s）：%s", " ".join(argv), e)

    # -- Copy 子菜单 -------------------------------------------------------
    def _build_copy_menu(self, files, mkname):
        copy_menu = Nautilus.Menu()
        copy_parent = Nautilus.MenuItem(name=mkname("Copy"), label="Copy ...")
        copy_parent.set_submenu(copy_menu)

        if not files:
            return None

        plural = len(files) > 1
        suffix = "s" if plural else ""
        filtered = [
            f
            for f in files
            if f.get_mime_type() in self.allow_copy_content
            or (f.get_mime_type() or "").startswith("text/")
        ]

        entries = [
            ("path", f"Copy Full Path{suffix}", self._copy_paths),
            ("name", f"Copy File Name{suffix}", self._copy_names),
            ("stem", f"Copy File Name (No Ext){suffix}", self._copy_stems),
            ("dir", f"Copy Dir Path{suffix}", self._copy_dirpaths),
        ]

        for key, label, handler in entries:
            if not self.config["items"][key]:
                continue
            item = Nautilus.MenuItem(name=mkname(f"copy_{key}"), label=label)
            item.connect("activate", handler, files)
            copy_menu.append_item(item)

        if self.config["items"]["content"] and filtered:
            item = Nautilus.MenuItem(
                name=mkname("copy_content"),
                label=f"Copy Content{suffix}",
            )
            item.connect("activate", self._copy_content, filtered)
            copy_menu.append_item(item)

        if len(copy_menu.get_items()) == 0:
            return None
        return copy_parent

    # -- 复制实现 ----------------------------------------------------------
    @staticmethod
    def _abs_path(fileinfo):
        u = urlparse(fileinfo.get_activation_uri())
        return os.path.abspath(os.path.join(u.netloc, unquote(u.path)))

    def _copy_paths(self, menu, files):
        self._copy_value([self._abs_path(f) for f in files])

    def _copy_names(self, menu, files):
        self._copy_value([os.path.basename(self._abs_path(f)) for f in files])

    def _copy_stems(self, menu, files):
        self._copy_value(
            [os.path.splitext(os.path.basename(self._abs_path(f)))[0] for f in files]
        )

    def _copy_dirpaths(self, menu, files):
        self._copy_value([os.path.dirname(self._abs_path(f)) for f in files])

    def _copy_content(self, menu, files):
        content = []
        for f in files:
            try:
                with open(self._abs_path(f), "r") as fh:
                    content.append(fh.read())
            except OSError as e:
                logging.error("读取失败 %s：%s", self._abs_path(f), e)
        self._copy_value(content)

    def _copy_value(self, value):
        if not value:
            return
        if self.config["escape_value_items"]:
            value = [shlex.quote(v) for v in value]
        text = self.config["separator"].join(value)
        if self.config["escape_value"]:
            text = shlex.quote(text)
        if self.config["selections"]["clipboard"]:
            self.clipboard.set(text)
        if self.config["selections"]["primary"]:
            self.primary_clipboard.set(text)
