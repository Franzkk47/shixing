# dsh-plugin-shixing

面向 **DeepSeek Harness（DSH）** 的「拾星（Shixing）」Cordis Bundle 插件。零编译步骤，直接以 ESM JavaScript 暴露 10 个模型可调用工具，桥接本机拾星 Python 引擎完成固定机位星野 RAW 选片、星点对齐堆栈、口语调色、版本对照与导出。

## 暴露的工具

| 工具名 | 作用 |
| --- | --- |
| `shixing_doctor` | 检查本机拾星虚拟环境与计算依赖 |
| `shixing_init` | 初始化新项目（只读原片目录 + 独立工作目录） |
| `shixing_get_state` | 查询最新选组、蒙版、版本头与活动任务 |
| `shixing_scan` | 扫描原片目录并分组（只扫描不堆栈） |
| `shixing_stack` | 执行单组星点对齐堆栈生成线性母版 |
| `shixing_render_look` | 基于母版渲染自然星野首版 |
| `shixing_adjust_look` | 口语化三维度调色（`patch` / `undo` / `redo`） |
| `shixing_compare_versions` | 版本差异对比 |
| `shixing_export_master` | 授权后导出全尺寸 JPG / 16 位 TIFF / JSON 配方 |
| `shixing_lightbox_command` | 生成本机启动审片灯箱的终端命令 |

## 前置条件

1. 已按主仓库 [README](../../README.md) 创建 `.venv` 并安装 `pip install ".[compute]"`。
2. Node.js `^22.19.0 || >=24.0.0` 及 DeepSeek Harness（`npx @deepseek-ai/dsh web` 或桌面版）。

## 安装与挂载方式

### 方式 A：本地目录安装（推荐开发调试）

```bash
dsh plugin --profile web add "link:/ABSOLUTE/PATH/TO/shixing4/integrations/dsh-plugin-shixing"
dsh web --dump-config | grep shixing
# 重启 dsh web 生效
```

### 方式 B：临时 `--patch` 覆盖调试

复制 `cordis.local.patch.yml.example` 为 `cordis.local.patch.yml`，把其中的 `name` 改为本机 `lib/index.js` 绝对路径，按需填入 `pythonPath` / `projectPath`：

```bash
dsh web --patch ./cordis.local.patch.yml
```

### 方式 C：发布到 GitHub / 社区索引

- 若将本目录独立成仓库（或发布至 npm），在仓库加上 `dsh-plugin` topic，用户即可一行安装：
  ```bash
  dsh plugin --profile web add "github:Franzkk47/dsh-plugin-shixing#main"
  ```
- 若保留在主仓库子目录，在 DSH 插件面板的 Repository source 中可使用 subpath 语法：
  `github:Franzkk47/shixing#main&path:/integrations/dsh-plugin-shixing`

## 配置项

可在 profile 的 `cordis.patch.yml` 中按 `id: shixing` 覆盖默认配置（也可留空依赖环境变量 `SHIXING_PYTHON` / `SHIXING_HOME` 自动探测）：

- `pythonPath`：本机拾星 `.venv` 的 Python 路径
- `projectPath`：默认 `night.json` 路径
- `timeoutMs`：单次 CLI 超时毫秒数（默认 `300000`）
