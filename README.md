# Nautilus Python 扩展

在 GNOME 文件管理器（Nautilus）右键菜单中，快速用外部程序打开文件夹/文件，以及复制路径、文件名、文本内容。

扩展脚本位于：

`~/.local/share/nautilus-python/extensions/`

（即本目录。）

---

## 安装与生效

1. 确认 `nautilus-right-menus.py` 已在上述目录中。
2. 安装系统依赖（见下文「依赖」）。
3. **重启 Nautilus** 后菜单才会出现：

```bash
nautilus -q && nautilus &
```

若菜单未出现，可检查是否已安装 `nautilus-python`（或发行版提供的 Nautilus Python 支持包）。

---

## 架构：动作表 + 统一入口 fm-act

外部程序动作（Edit in / Run in / View in）不在扩展里直接拼命令，而是统一交给
`~/.local/bin/fm-act` 执行：

```
Nautilus 扩展  ──►  ~/.local/bin/fm-act  ──►  ghostty / code / zeditor / gthumb ...
```

- **动作定义**集中在扩展顶部的 `EXTERNAL_ITEMS` 表里（一行一个动作）。
- **执行细节**（`-n` 参数、工作目录、深链格式）集中在 `fm-act` 里。
- 两边通过 `fm-act <子命令> <程序> <路径>` 通信，改程序或改参数只动一处。

`fm-act` 的子命令：

| 子命令 | 用法 | 说明 |
|--------|------|------|
| `edit` | `fm-act edit <程序> <路径>` | 打开路径**所在目录**；只有 `zeditor` 直开目标文件本身 |
| `open` | `fm-act open <程序> <路径>` | 程序打开路径所在目录 |
| `term` | `fm-act term <路径>` | Ghostty 在所在目录打开 |
| `warp` | `fm-act warp <路径>` | Warp 在所在目录开新窗口（走 `warp://` 深链） |
| `copy` | `fm-act copy path\|name\|stem\|dir\|content <路径...>` | 写入剪贴板与主选择区 |

> ⚠️ `fm-act` 的 `edit` 分支用 `case "$(basename -- "$bin")"` 匹配程序名。
> 传进来的是绝对路径（`/usr/bin/zeditor`），若直接写 `case "$bin" in zeditor)` 则**永远匹配不上**，
> 「直开文件」的特判会静默失效。

---

## 功能一览

| 右键菜单文案 | 适用对象 | 调用的程序 |
|-------------|----------|------------|
| **Run in Ghostty** | 文件、文件夹、空白处 | `ghostty --working-directory=<目录>` |
| **Run in Warp** | 同上 | `warp-terminal <scheme>://action/new_window?path=<目录>` |
| **Edit in VSCode** | 同上 | `code -n <目录>`（Code - OSS） |
| **Edit in Zed** | 同上 | `zeditor -n <路径>` |
| **View in gThumb** | 同上 | `gthumb <目录>` |
| **Copy Full Path(s) / File Name(s) / Dir Path(s) / Content(s)** | 文件、文件夹、空白处（当前目录）；支持多选 | 无（写入剪贴板） |

菜单文案按动作类型分三组：**Run in**（终端：Ghostty / Warp）、**Edit in**（编辑器：VSCode / Zed）、**View in**（图片查看：gThumb）。三组都是**平铺**的，不折叠成子菜单。

---

## 行为规则

**外部程序扩展（Edit in / Run in / View in）：**

- 一次只能选中 **1 项**；多选时不显示菜单。
- 在文件夹 **空白处** 右键：对 **当前所在目录** 显示与选中文件夹时相同的菜单（空白处即当前目录）。
- 选中文件夹后右键：Nautilus 每次刷新扩展菜单都会成对调用 `get_file_items(当前选区)` 与 `get_background_items(当前目录)`；两处 MenuItem 的 name 用 `Sel`/`Bg` 前缀区分，避免生成的 action 名冲突导致菜单重复/错乱。
- **空白处右键（即使仍有选中项）**：Nautilus 右键时不清空选区，但弹的是背景菜单，由 `get_background_items` 提供完整菜单；空选区时 `get_file_items` 返回空列表，同样由背景接口提供。

**按二进制存在性过滤**：`EXTERNAL_ITEMS` 里每个动作都会先 `which` 目标程序，程序不存在就**不生成菜单项**。所以卸载某个编辑器后，右键菜单里不会残留点了报错的死条目（历史上 gitg / gThumb 卸载后出现过残留）。

**直开文件 vs 打开目录**（有意为之的设计约定）：所有外部程序动作中，**只有 Zed 会直开选中的文件本身**，其余程序（VS Code / Ghostty / Warp / gThumb）一律以选中文/当前项的**所在目录**为入口。VS Code 不直开文件是刻意的——以目录为工程入口，便于在完整目录上下文中浏览。

| 扩展 | 右键选中「文件夹」 | 右键选中「文件」 | 空白处右键 |
|------|------------------|----------------|------------|
| Run in Ghostty / Run in Warp | 在该目录打开 | 在**文件所在目录**打开 | 在当前目录打开 |
| Edit in VSCode | 打开该目录 | 打开**文件所在目录** | 打开当前目录 |
| Edit in Zed | 打开该目录 | 打开**该文件** | 打开当前目录 |
| View in gThumb | 打开该目录 | 打开**文件所在目录** | 打开当前目录 |

**复制路径扩展：**

- 支持多选文件/文件夹。
- 在文件夹空白处右键，复制的是当前目录的信息。

---

## 各功能说明

### 1. 在 Ghostty 中运行（Run in Ghostty）

- 命令：`ghostty --working-directory=<目录路径>`
- Ghostty 不继承 `cwd`，需通过 `--working-directory` 参数显式指定工作目录。
- 对文件右键时工作目录为**文件所在目录**。
- 必须用 `--k=v` 形式；`--working-directory dir` 里的空格分隔会被静默忽略并回落成继承 cwd。

### 2. 在 Warp 中运行（Run in Warp）

- 命令：`warp-terminal warp://action/new_window?path=<目录路径>`
- Warp 终端的 URL scheme 是 `warp`（系统的 MIME `x-scheme-handler/warp` 默认注册到 `dev.warp.Warp.desktop`），Warp 启动器识别 `warp://action/new_window` 路径后**始终开新窗口**，不会复用现有窗口加 tab。
- 如果想要「在现有窗口加 tab」的行为，把 URL 改成 `warp://action/new_tab?path=<dir>` 即可。
- 对文件右键时传 `warp://action/new_window?path=<文件路径>`，Warp 会 fallback 到**文件所在目录**作为新窗口的工作目录。
- `/usr/bin/warp-terminal` 是个 Bash wrapper，实际调用 `/opt/warpdotdev/warp-terminal/warp`。同一个二进制默认进入 Oz CLI 模式，但只要第一个参数是 `warp://` URL，就会被分派到 URL handler（走 GUI）。
- scheme 随安装的 channel 变化（stable → `warp`，oss → `warposs`，preview → `warppreview`…），所以 `fm-act` 直接读 Warp 自己 desktop 项的 `MimeType` 声明，不写死。
- `warp agent ...` 子命令（`agent run` 等）与本菜单无关，那是另一套 Oz agent 功能。

### 3. 在 VS Code 中编辑（Edit in VSCode）

- 命令：`code -n <目录路径>`（本机 `/usr/bin/code` → `code-oss`，即 Code - OSS）
- **只处理目录，不直开文件**：右键文件时传入该文件**所在目录**的路径，右键文件夹时传入该文件夹本身。
- 这是**有意为之的行为**：编辑器类动作里只有 Zed 会直开文件本身，VS Code 统一以目录为入口，
  便于在目录上下文中浏览整个工程。
- `-n` 即 `--new-window`：每次都新开一个窗口打开该目录。

### 4. 在 Zed 中编辑（Edit in Zed）

- 命令：`zeditor -n <路径>`
- `-n` 参数确保以新窗口/标签页打开。
- **文件和文件夹均可**；若为文件，直接打开该文件。
- 这是本菜单里**唯一**会直开文件本身的程序。

### 5. 在 gThumb 中查看（View in gThumb）

- 命令：`gthumb <目录路径>`
- 浏览图片目录；对文件右键时打开**所在目录**。

### 6. 复制路径 / 文件名 / 目录 / 内容

不启动外部程序，把信息写入 **剪贴板** 和 **主选择区**（中键粘贴）。

**右键菜单（单选/多选文案不同）：**

| 菜单项 | 作用 |
|--------|------|
| Copy Full Path(s) | 绝对路径 |
| Copy File Name(s) | 文件名（可配置是否去掉扩展名） |
| Copy Dir Path(s) | 所在目录路径 |
| Copy Content(s) | 文件全文（仅 `text/*`、`application/x-shellscript`、`application/json`） |

**快捷键（在 Nautilus 窗口内）：**

| 快捷键 | 作用 |
|--------|------|
| `Ctrl+Shift+C` | 复制路径 |
| `Ctrl+Shift+D` | 复制文件名 |
| `Ctrl+Shift+G` | 复制文本内容 |

多选时，多项之间默认用 `", "` 连接。可在脚本内 `self.config` 中修改分隔符、是否 `shlex.quote`、是否忽略扩展名等。

---

## 依赖

| 类型 | 要求 |
|------|------|
| 文件管理器 | GNOME Nautilus **4.x**（声明 `Nautilus 4.1` API） |
| Python 绑定 | `python-nautilus` / `nautilus-python`（由发行版提供） |
| 统一入口 | `~/.local/bin/fm-act`（必须存在且可执行，否则外部动作菜单整体不显示） |
| 外部程序 | 下表中的可执行文件需已安装 |

检查命令是否在 PATH 或固定路径：

```bash
which code zeditor ghostty warp-terminal gthumb
ls -l /usr/bin/code /usr/bin/zeditor /usr/bin/ghostty /usr/bin/warp-terminal /usr/bin/gthumb
```

程序不在 PATH 时，扩展会**自动隐藏**对应的菜单项，不会留下死条目。

---

## 修改可执行文件路径

外部程序动作统一定义在扩展顶部的 `EXTERNAL_ITEMS` 表里：

```python
EXTERNAL_ITEMS = [
    ("Run in Ghostty", "term", "ghostty", "在所在目录打开 Ghostty"),
    ("Run in Warp", "warp", "warp-terminal", "在所在目录新开 Warp 窗口（深链）"),
    ("Edit in VSCode", "edit", "code", "VS Code (OSS) 打开所在目录"),
    ("Edit in Zed", "edit", "zeditor", "Zed 打开该文件"),
    ("View in gThumb", "open", "gthumb", "gThumb 打开所在目录"),
]
```

四个字段分别是：**菜单文案** / **fm-act 子命令** / **目标程序名**（`which` 用的名字，不是路径）/ **悬停提示**。

改完保存并重启 Nautilus。

---

## 调试日志

在终端中先导出变量再启动 Nautilus，可在 stderr 看到 `logging.debug` 输出：

```bash
export NAUTILUS_DEBUG=True
nautilus
```

复制路径功能无内置调试开关。

---

## 文件结构

```
extensions/
├── README.md
├── nautilus-right-menus.py       # 核心右键菜单（外部程序动作 + 复制路径）
├── nautilus-md2docx.py           # Markdown → Word 动作
├── nautilus-da-actions.py        # DA-* 图片原图查看动作（部署副本）
```

相关但在项目外的文件：

```
~/.local/bin/fm-act               # 外部程序动作的统一执行入口
```

---

## 改进备忘

- [x] 全部外部程序（Ghostty / Warp / VSCode / Zed / gThumb）：支持右键文件。
- [x] 按目标程序是否存在过滤菜单项，卸载后不残留死条目。
- [x] **只有 Zed 直开文件本身**；VS Code / Ghostty / Warp / gThumb 一律以**所在目录**为入口。
- [ ] 把 `EXTERNAL_ITEMS` 与 `fm-act` 的动作定义合并到单一配置文件（消除两处维护）。
