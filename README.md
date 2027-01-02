# 拾星

**在灯箱里选照片，用一句话调整星空。**

拾星是一款在本机运行的星野摄影后期工具。把同一机位连续拍摄的 RAW 交给它，拾星会按构图分组，对齐星点，叠加天空，并保留参考帧里的地景。你可以在浏览器里放大检查细节，也可以通过支持 MCP 的 AI 客户端继续调色。

![四张固定机位照片叠加后的银河与草原地平线](docs/assets/milky-way-preview.jpg)

*四帧自然版快速预览 · Sony α6400 · 18 mm · f/3.5 · ISO 640 · 每帧 10 秒。上图长边 1800 像素，实测导出分辨率为 6024 × 4024。*

**0.3.1 公开预览版**　当前支持 Sony α6400（ILCE-6400）的固定机位 Bayer ARW。一组至少 3 张，建议连续拍摄、构图和光圈保持一致。其他机型、追踪拍摄及亮轨合成暂不支持。

[安装与第一次出图](#第一次出图) · [连接 AI 客户端](#用对话修图) · [命令行与常见问题](docs/quickstart.md)

## 一组照片，两个参照

固定机位连拍时，星星在移动，地平线却留在原处。拾星先确定哪些区域属于天空，按星点对齐多张照片，再把天空与一张参考帧的地景合在一起。遇到树梢、栅栏或电线，可以在灯箱里沿轮廓画线，补涂需要保护的区域。

调色时复用已经叠好的天空。每次调整都会留下版本，方便你来回看，也可以把喜欢的那一张标星。**浏览旧版、标记偏好、撤销修改是三个独立操作。** 同一母版的版本可以拉动卷帘对照，不同母版只做并排查看。

## 第一次出图

准备一组 ARW，放在独立的原片文件夹中。工作盘建议至少留出 5 GiB。下载源码后，在含有 `pyproject.toml` 的目录打开终端。以下命令把项目保存在用户主目录的 `Shixing/first` 下，原片文件夹可以放在其他位置。请把示例原片路径换成你的实际路径。

**Windows · PowerShell · Python 3.11 x64**

```powershell
py -3.11 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install ".[compute]"
$project = "$HOME\Shixing\first\night.json"
& $python -I -m shixing.adapters.start $project init "D:\Photos\Night" --work "$HOME\Shixing\first\night.work"
& $python -I -m shixing.adapters.cli $project scan
& $python -I -m shixing.adapters.start $project lightbox
```

**macOS · Apple Silicon · Python 3.12 arm64**

```sh
python3.12 -m venv .venv
python_bin=".venv/bin/python"
"$python_bin" -m pip install ".[compute]"
project="$HOME/Shixing/first/night.json"
"$python_bin" -I -m shixing.adapters.start "$project" init "$HOME/Pictures/Night" --work "$HOME/Shixing/first/night.work"
"$python_bin" -I -m shixing.adapters.cli "$project" scan
"$python_bin" -I -m shixing.adapters.start "$project" lightbox
```

`init` 只执行一次。看到扫描结果后，浏览器会打开灯箱。保留终端窗口，在「选片」里确认一组，检查橙色覆盖的地景。需要调整时先画好边界，再点「确认蒙版」。

到这里，照片还没有开始堆栈。接下来可以[连接 AI 客户端](#用对话修图)，也可以[只用命令行完成堆栈、调色和导出](docs/quickstart.md#直接出自然版)。

## 用对话修图

初始化时，项目旁会生成 `night.mcp.json`。在支持本机 stdio MCP 的客户端中导入它，或把其中的 `mcpServers.shixing` 合并到已有配置。让客户端读取[拾星摄影助手](skills/shixing/SKILL.md)，刷新工具列表，用 `get_project_state` 确认当前项目。灯箱与客户端应指向同一个 `night.json`。

| 你说 | 拾星会做什么 |
| --- | --- |
| “先看看哪些能一起堆。” | 只扫描、分组并给出推荐。已经确认过选组时，重新扫描会重置选择。 |
| “用我刚选的这组出一版自然星野。” | 按确认的选片和边界堆栈，生成首版。边界不确定时先请你确认。 |
| “天空暖一点，星星收一点，跟上版比。” | 调低天空冷度与星层强度，生成新版本，打开对照。 |
| “把我标星的那版导出 JPG、16 位 TIFF 和配方。” | 按偏好版本导出，保留其他版本。 |

客户端负责理解自然语言，拾星负责在本机处理图像。可调项目为天空明暗、天空冷暖和星层强度。星层强度影响星点的显眼程度，不能单独调节星径。

## 看图与交付

在灯箱里切到 100%，检查亮星轮廓、暗天噪点和天地接缝。快速预览只用于判断调整方向。看到「需复核」时，请查看对应局部。亮星配准通过也不能说明所有暗星都得到了保留。

导出目录中有全尺寸 sRGB JPG、带 ICC 的 16 位 RGB TIFF、JSON 配方和文件校验记录。TIFF 是调色后的显示图，线性堆栈数据保存在工作目录。质检失败时会阻止图像导出。

原片只读，计算、版本记录和灯箱服务都在本机运行。灯箱只监听本机地址。项目配置含本机路径，灯箱链接含会话凭证，请勿公开。接入外部 AI 客户端时，工具返回的选片、状态和质检摘要会交给客户端，照片无需作为对话附件上传。

## 开发与验证

安装计算依赖后，用项目虚拟环境的 Python 运行 `python -m pip install pytest` 和 `python -m pytest -q`。完整的灯箱控件测试需要 Node.js。可查看[八项 MCP 工具声明](docs/tools.v0.1.json)和[实拍验证记录](docs/validation.md)。

欢迎反馈不同星野场景下的选组、边界或调色问题。请注明系统、相机、拍摄张数、预期结果和实际表现，分享日志前先去除个人路径和会话信息。

## 本地 AI 客户端集成

- [integrations/workbuddy/](integrations/workbuddy/)：WorkBuddy 轻量技能包源码、桥接脚本与一键打包脚本。
- [integrations/dsh-plugin-shixing/](integrations/dsh-plugin-shixing/)：DeepSeek Harness（DSH）Cordis 插件，零编译 ESM，暴露 10 个拾星工具。
