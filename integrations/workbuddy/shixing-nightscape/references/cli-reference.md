# 拾星本机 CLI 与桥接脚本速查

当宿主环境未直接接入 `shixing` MCP 服务时，统一通过技能内置的零依赖桥接脚本 `scripts/shixing_bridge.py` 调用本机拾星命令。该脚本仅使用 Python 标准库，不会调用 `input()` 阻塞会话。

## 1. 环境自检

```bash
python scripts/shixing_bridge.py doctor
```

可显式指定本机拾星解释器或源码根目录：

```bash
python scripts/shixing_bridge.py --python "D:\path\to\shixing\.venv\Scripts\python.exe" doctor
# 或通过环境变量：SHIXING_PYTHON / SHIXING_HOME
```

## 2. 初始化新项目（仅执行一次）

原片目录保持只读；项目 JSON 与工作目录必须在原片目录之外且互不包含。

```bash
python scripts/shixing_bridge.py init \
  --project "/path/to/Shixing/first/night.json" \
  --source "/path/to/RAW_Folder" \
  --work "/path/to/Shixing/first/night.work"
```

## 3. 核心业务命令

所有命令均通过 `run` 子命令透传至 `shixing.adapters.cli`，标准输出为结构化 JSON：

| 场景 | 桥接调用命令 |
| --- | --- |
| 查询项目最新状态 | `python scripts/shixing_bridge.py run --project "<night.json>" get_project_state` |
| 扫描原片目录（不堆栈） | `python scripts/shixing_bridge.py run --project "<night.json>" scan` |
| 递归扫描子目录 | `python scripts/shixing_bridge.py run --project "<night.json>" scan --recursive` |
| 一键堆栈并导出自然版 | `python scripts/shixing_bridge.py run --project "<night.json>" develop <PLAN_ID>` |
| 仅执行单组堆栈 | `python scripts/shixing_bridge.py run --project "<night.json>" stack <PLAN_ID>` |
| 传入已确认蒙版堆栈 | `python scripts/shixing_bridge.py run --project "<night.json>" stack <PLAN_ID> --params '{"mask_id":"<MASK_ID>"}'` |
| 基于母版渲染自然版 | `python scripts/shixing_bridge.py run --project "<night.json>" render_look --params '{"stack_id":"<STACK_ID>"}'` |
| 口语化参数微调 | `python scripts/shixing_bridge.py run --project "<night.json>" adjust_look --params '{"base_revision_id":"<REV_ID>","action":"patch","delta":{"sky_coolness":-0.1,"star_prominence":-0.1}}'` |
| 撤销 / 重做（移动版本头） | `python scripts/shixing_bridge.py run --project "<night.json>" adjust_look --params '{"base_revision_id":"<REV_ID>","action":"undo"}'` |
| 对比两个版本 | `python scripts/shixing_bridge.py run --project "<night.json>" compare_versions --params '{"left_revision_id":"<LEFT_ID>","right_revision_id":"<RIGHT_ID>"}'` |
| 查看版本历史 | `python scripts/shixing_bridge.py run --project "<night.json>" history` |
| 导出全尺寸成片与配方 | `python scripts/shixing_bridge.py run --project "<night.json>" export_master --params '{"revision_id":"<REV_ID>","formats":["jpg","tiff16","recipe"]}'` |
| 查询 / 取消异步任务 | `python scripts/shixing_bridge.py run --project "<night.json>" get <JOB_ID>` / `cancel <JOB_ID>` |
| 登记手工二值蒙版 PNG | `python scripts/shixing_bridge.py run --project "<night.json>" import-mask <PLAN_ID> --png "<sky.png>"` |
| 按配方复跑 | `python scripts/shixing_bridge.py run --project "<night.json>" replay "<recipe.json>"` |

## 4. 启动审片灯箱

审片灯箱是常驻本地 Web 服务，不要在同步命令中阻塞等待其退出。可通过以下命令打印启动指令供用户在本机终端运行：

```bash
python scripts/shixing_bridge.py lightbox-cmd --project "<night.json>"
```

## 5. 状态并发与幂等约定

- 同一项目同时只允许运行一个重计算任务；收到 `PROJECT_BUSY` 时先用 `get <JOB_ID>` 查询活动任务，不要忙循环。
- 收到 `STALE_STATE` 或 `REVISION_CONFLICT` 时，先重新执行 `get_project_state` 与用户确认最新选择或版本头。
- 重复提交同一请求时可通过 `--request <REQUEST_ID>` 保证幂等，重放时参数必须保持一致。
