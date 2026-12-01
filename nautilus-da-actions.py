#!/usr/bin/python3
"""Nautilus 右键 DA-* 动作（DataAnalysis 系列）。

本文件是 `~/Code/Agents/multi-server/machines/eXile/nautilus-DAs/` 的部署副本，
真源在那个目录；不要直接改这里，改完用 `nautilus-DAs/install.sh` 重新部署。

约定（与 thunar-DAs 一致）
--------------------------
* 名称一律 `DA-` 开头，短名 PascalCase，平铺不折叠。
* 每个动作 = `DA_ACTIONS` 里的一个 dict，加动作就加一条，不用改别的代码。
* 底层命令统一走 `~/.local/bin/da-view-orig`（由 thunar-DAs 部署，单一真源）。
* 只在「选中了文件」时出现；空白处右键不出现。
"""
import logging
import os
import shutil
import subprocess

from gi import require_version

require_version("Nautilus", "4.1")

from gi.repository import GObject, Nautilus

if os.environ.get("NAUTILUS_DEBUG", "False") == "True":
    logging.basicConfig(level=logging.DEBUG)

# `da-view-orig` 由 thunar-DAs/install.sh 部署到 ~/.local/bin
DA_VIEW_ORIG = "da-view-orig"

# 只对图片显示（与 Thunar uca.xml 的 <patterns> 等价）
IMAGE_MIMES_PREFIX = "image/"


# ---------------------------------------------------------------------------
# 动作表 —— 加一个 DA 动作就是往下加一个 dict
#
#   key      菜单项内部标识（唯一即可，不进 UI）
#   label    右键菜单文案，必须 DA- 开头
#   sibling  同级目录名，交给 da-view-orig 的第一个参数
#   tip      悬停说明（对应 Thunar 动作的 <description>）
# ---------------------------------------------------------------------------
DA_ACTIONS = [
    {
        "key": "ViewVisual",
        "label": "DA-ViewVisual",
        "sibling": "Visual",
        "tip": "按文件名去同级 Visual/ 打开原图（xx-cut1.jpg → Visual/xx.jpg|png）",
    },
    {
        "key": "ViewJPEGImages",
        "label": "DA-ViewJPEGImages",
        "sibling": "JPEGImages",
        "tip": "按文件名去同级 JPEGImages/ 打开原图（xx-cut1.jpg → JPEGImages/xx.jpg|png）",
    },
]


class NautilusDAActions(GObject.GObject, Nautilus.MenuProvider):
    """DA-* 动作提供者。

    注意：只实现 get_file_items（选区菜单）。
    故意不实现 get_background_items，因为「看原图」在空白处右键没有意义，
    对应 Thunar 动作的 Selection=notnone。
    """

    _name_tag = "DA"

    def __init__(self):
        super().__init__()
        self._da_view = shutil.which(DA_VIEW_ORIG)

    def get_file_items(self, *args):
        files = args[-1]
        if not files:
            return []

        # 底层脚本缺失就整组不显示，避免出现点了报错的死条目
        if self._da_view is None:
            logging.debug("%s 不在 PATH 中，跳过 DA 动作", DA_VIEW_ORIG)
            return []

        # 只对图片出现
        if not all(self._is_image(f) for f in files):
            return []

        # 多选时 da-view-orig 只处理第一个；为免误解，多选不显示
        if len(files) != 1:
            return []

        path = files[0].get_location().get_path()
        if path is None:  # trash:// / 远程 URI 取不到本地路径
            return []

        items = []
        for action in DA_ACTIONS:
            item = Nautilus.MenuItem(
                name=f"NautilusDAActions::{self._name_tag}::{action['key']}",
                label=action["label"],
                tip=action.get("tip", ""),
            )
            item.connect("activate", self._on_activate, action["sibling"], path)
            items.append(item)
        return items

    @staticmethod
    def _is_image(fileinfo):
        mime = fileinfo.get_mime_type() or ""
        return mime.startswith(IMAGE_MIMES_PREFIX)

    def _on_activate(self, menu, sibling, path):
        try:
            subprocess.Popen(
                [self._da_view, sibling, path],
                start_new_session=True,
            )
        except OSError as e:
            logging.error("da-view-orig 启动失败：%s", e)
