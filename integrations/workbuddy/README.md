# 拾星 · WorkBuddy 轻量技能包

本目录包含可直接本地测试并上传至 WorkBuddy 开放平台（技能市场）的轻量 Skill 包源码与一键打包脚本。

## 目录结构

- `shixing-nightscape/`：技能包源码目录（打包时以此目录内容为 ZIP 根层）
  - `SKILL.md`：包含开放平台必填的 8 项 frontmatter 字段、中英文示例与标准工作流
  - `references/cli-reference.md`：本机拾星 CLI 与桥接脚本命令速查
  - `references/color-and-qc.md`：口语调色映射表、版本概念与质检红线
  - `references/setup-guide.md`：Windows / macOS 本机环境安装与 MCP 配置指引
  - `scripts/shixing_bridge.py`：零第三方依赖的 Python 桥接脚本（环境自检、初始化与 CLI 透传）
  - `templates/mcp.windows.json` / `mcp.macos.json`：本机 stdio MCP 配置模板
- `pack_workbuddy_skill.py`：上架前自检 + 无外层目录 ZIP 打包脚本
- `打包WorkBuddy技能包.cmd`：Windows 下双击运行即可在 `dist/` 生成可上传的 `.zip`

## 本地测试（WorkBuddy 客户端）

将 `shixing-nightscape/` 整个文件夹复制到 WorkBuddy 本地技能目录（如 `~/.workbuddy/skills/shixing-nightscape/`），重启或刷新技能列表后，在对话中测试：
- “先检查我本机的拾星环境准备好了吗”
- “先看看这批星空 ARW 照片里哪些能一起堆，先别算”

## 打包并上传开放平台

1. 在 Windows 下双击 `打包WorkBuddy技能包.cmd`，或在终端运行：
   ```powershell
   python -B pack_workbuddy_skill.py
   ```
2. 脚本会自动校验 frontmatter 必填字段、引用文件完整性、无杂文件、且 ZIP 第一层直接是 `SKILL.md`，输出到 `dist/shixing-nightscape-workbuddy-v0.3.1.zip`。
3. 登录 WorkBuddy 开放平台（`open.workbuddy.cn`），选择**技能市场 / 技能上传**入口上传该 ZIP 包即可。
