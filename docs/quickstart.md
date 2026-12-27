# 拾星 · 命令行与常见问题

本文补充 [README](../README.md) 之外的命令行完整流程、手工天空蒙版导入、配方复跑及常见问题。所有示例均在包含 `pyproject.toml` 的 `shixing4` 根目录执行，请将示例路径替换为本机实际路径。

## 直接出自然版

如果你不使用 AI 客户端，可以直接通过命令行完成扫描、堆栈、自然版渲染、微调、对比和导出。

### 1. 初始化并扫描

先建立项目配置（`init` 只执行一次），再扫描素材目录。原片目录保持只读，工作目录与项目配置必须位于原片目录之外且互不包含。

**Windows（PowerShell · Python 3.11 x64）**

```powershell
$python = ".\.venv\Scripts\python.exe"
$project = "$HOME\Shixing\first\night.json"
& $python -I -m shixing.adapters.start $project init "D:\Photos\Night" --work "$HOME\Shixing\first\night.work"
& $python -I -m shixing.adapters.cli $project scan
```

**macOS（Apple Silicon · Python 3.12 arm64）**

```sh
python_bin=".venv/bin/python"
project="$HOME/Shixing/first/night.json"
"$python_bin" -I -m shixing.adapters.start "$project" init "$HOME/Pictures/Night" --work "$HOME/Shixing/first/night.work"
"$python_bin" -I -m shixing.adapters.cli "$project" scan
```

- 默认仅扫描当前目录，需要递归子目录时在 `scan` 后追加 `--recursive`。
- 扫描结果 JSON 会返回每组的 `plan_id`、`recommended_count` 和 `review_ref`（工作目录内相对路径）。扫描本身不会触发堆栈或出片。

### 2. 一键堆栈并导出自然版（`develop`）

确认 `plan_id` 后，可用 `develop` 连续完成堆栈、首版自然渲染和导出（全尺寸 sRGB JPG、16 位 RGB TIFF 与 JSON 配方）：

```powershell
& $python -I -m shixing.adapters.cli $project develop PLAN_ID
```

macOS 下将 `& $python` 替换为 `"$python_bin"`。若配准质检失败或边界无法自动确认，命令会安全中止并提示前往灯箱复核或导入手工蒙版。

### 3. 分步执行与微调

如需分步控制堆栈、调色、撤销/重做和导出：

```powershell
# 单组堆栈
& $python -I -m shixing.adapters.cli $project stack PLAN_ID

# 基于已验证母版生成自然版（将 STACK_ID 替换为上一步返回值）
& $python -I -m shixing.adapters.cli $project render_look --params '{"stack_id":"STACK_ID"}'

# 口语对应的三项参数微调（sky_darkness / sky_coolness / star_prominence，范围 [-1, 1]）
& $python -I -m shixing.adapters.cli $project adjust_look --params '{"base_revision_id":"REVISION_ID","action":"patch","delta":{"sky_coolness":-0.1,"star_prominence":-0.1}}'

# 撤销与重做（仅移动版本头，不删除历史）
& $python -I -m shixing.adapters.cli $project adjust_look --params '{"base_revision_id":"REVISION_ID","action":"undo"}'
& $python -I -m shixing.adapters.cli $project adjust_look --params '{"base_revision_id":"REVISION_ID","action":"redo"}'

# 查看版本历史
& $python -I -m shixing.adapters.cli $project history

# 按指定版本导出
& $python -I -m shixing.adapters.cli $project export_master --params '{"revision_id":"REVISION_ID","formats":["jpg","tiff16","recipe"]}'
```

- PowerShell 7.3+ 或 macOS/Linux Shell 可直接传入上述 JSON 字符串；Windows PowerShell 5.1 请对双引号做转义或改用灯箱/MCP 入口。
- 重复发送同一请求时，可显式传入 `--request REQUEST_ID`（参数须与原请求一致）。
- 查询或取消任务：`get JOB_ID`、`cancel JOB_ID`。

### 4. 按配方复跑（`replay`）

可使用导出目录中的 `recipe.json` 在同一原片集上复现历史参数（使用手工蒙版时通过 `--png` 指定原始二值蒙版）：

```powershell
& $python -I -m shixing.adapters.cli $project replay "PATH\TO\recipe.json"
```

## 手工天空蒙版

当树梢、栅栏、电线或复杂地平线导致自动边界不可靠时，推荐直接在审片灯箱中沿轮廓画线、补涂保护地景并点击「确认蒙版」。

如需通过命令行导入二值 PNG 蒙版：

1. 使用方向校正后的参考帧同尺寸画布准备 PNG，**纯白（255）为天空，纯黑（0）为地景**。
2. 仅使用单通道或三通道灰度，不含透明通道、额外旋转或灰色过渡；引擎仅在白色区域内羽化。
3. 先登记蒙版，再将返回的 `mask_id` 传入堆栈：

```powershell
& $python -I -m shixing.adapters.cli $project import-mask PLAN_ID --png "D:\private\sky.png"
& $python -I -m shixing.adapters.cli $project stack PLAN_ID --params '{"mask_id":"MASK_ID"}'
```

若同时增删了帧，两步须传入相同的 `include_ids` / `exclude_ids`。更换参考帧后须重新登记蒙版。

## MCP 配置与启动脚本

- **自动生成配置**：运行 `python -I -m shixing.adapters.start <项目.json> config`（或 `init` / `lightbox`）会在项目旁自动写出 `<项目名>.mcp.json`，直接导入支持本地 stdio 的 AI 客户端即可。
- **手动模板**：参考 [Windows 模板](../examples/client_configs/windows.json) 与 [macOS 模板](../examples/client_configs/macos.json)，把解释器和项目 JSON 替换成本机绝对路径。
- **快捷启动脚本**：按 README 在项目根目录创建 `.venv` 后，Windows 可双击 `scripts/Start.cmd` 选择或新建项目打开灯箱；macOS 可双击根目录 `拾星.command`（或使用 `scripts/shixing-mcp` 作为 stdio MCP 入口）。跨平台复制后若缺少执行权限，运行 `chmod +x 拾星.command scripts/shixing-mcp`。

## 常见问题

**工作盘需要多少空间？**
单组 6024 × 4024 建议至少留出 5 GiB。灯箱选片页与启动提示会按原片分辨率和推荐组数预估新增占用（含线性浮点堆栈、版本与导出文件）；额外调色、新建堆栈与历史版本会继续占用磁盘，原片本身不会被复制。

**提示 `PROJECT_BUSY` 或 `STALE_STATE` / `REVISION_CONFLICT` 怎么办？**
- `PROJECT_BUSY`：同一项目同时只运行一个重计算任务，等待当前任务完成或在灯箱/CLI 中取消后再试。
- `STALE_STATE` / `REVISION_CONFLICT`：项目选组、蒙版或版本头已在另一端更新。先用 `get_project_state` 或刷新灯箱核对最新状态，再重新提交。

**macOS 触控板在灯箱里怎么操作？**
在 100% 或放大状态下支持双指滚动平移、双指捏合缩放，或按住 Option 键滚动缩放；点击「适应窗口」复位。Windows 与通用鼠标环境保留滚轮缩放、拖拽平移和按住 Shift 平移。

**遇到「需复核（warn）」或导出被阻止怎么办？**
「需复核」表示部分质检项存在风险提示（例如细杆接缝新增边缘、弱星样本不足或未标定项），允许在 100% 局部复核后继续导出；质检结果为 `fail` 时会阻断图像导出，请先检查选片、配准或地景边界。

**隐私与本地数据边界**
项目 JSON 含本机路径，灯箱 URL 含会话凭证，请勿公开分享。工作目录、缩略图、线性母版和蒙版全部保存在本机，不上传原片；接入外部 AI 客户端时仅交换结构化状态、选片与质检摘要。
