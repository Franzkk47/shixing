# 本机安装与首次配置指南

「拾星」的 RAW 解码、星点配准与浮点堆栈全部在用户本机完成，原片不会上传云端。首次使用前，请在本机准备好 Python 虚拟环境。

## 1. 环境要求

- **Windows**：Python 3.11 x64（PowerShell）
- **macOS**：Apple Silicon，Python 3.12 arm64
- **磁盘空间**：单组 6024 × 4024 原片建议工作盘至少预留 **5 GiB**
- **当前支持范围（v0.3.1 公开预览版）**：固定机位连续拍摄的 Bayer ARW（实测覆盖 ILCE-6400），单组至少 3 张，建议连续拍摄且光圈与构图一致。

## 2. 安装本机拾星引擎

从开源仓库获取源码（`https://github.com/Franzkk47/shixing`），在包含 `pyproject.toml` 的目录打开终端：

### Windows（PowerShell）

```powershell
py -3.11 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install ".[compute]"
```

### macOS

```sh
python3.12 -m venv .venv
./.venv/bin/python -m pip install ".[compute]"
```

## 3. 配置环境变量（推荐，便于技能自动发现）

安装完成后，建议设置以下任意一个环境变量，让本技能内置的 `scripts/shixing_bridge.py` 自动找到你的拾星虚拟环境：

- `SHIXING_PYTHON`：指向拾星虚拟环境的 Python 可执行文件（例如 `D:\Projects\shixing\.venv\Scripts\python.exe` 或 `/Users/you/shixing/.venv/bin/python`）
- 或 `SHIXING_HOME`：指向拾星源码目录（目录下包含 `.venv`）

设置后运行自检确认：

```bash
python scripts/shixing_bridge.py doctor
```

## 4. 可选：接入本机 stdio MCP

运行 `init` 后，拾星会在项目配置文件旁自动生成 `<项目名>.mcp.json`。也可以参考本技能包中的配置模板手动填入绝对路径：

- Windows：`templates/mcp.windows.json`
- macOS：`templates/mcp.macos.json`

接入 MCP 后，在客户端刷新工具列表并调用 `get_project_state` 即可确认绑定成功。
