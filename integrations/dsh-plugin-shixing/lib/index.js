import { resolve } from 'node:path'
import Schema from '@deepseek-ai/schemastery'
import { defineTool } from '@deepseek-ai/dsh-tools'
import {
  formatMissingRuntime,
  resolveProjectPath,
  resolveShixingPython,
  runShixingModule,
} from './runner.js'

export const name = 'shixing'
export const inject = ['tools']

export const Config = Schema.object({
  pythonPath: Schema.string()
    .default('')
    .description('本机拾星虚拟环境 Python 可执行文件路径（留空则自动探测 SHIXING_PYTHON / SHIXING_HOME / .venv）'),
  projectPath: Schema.string()
    .default('')
    .description('默认拾星项目配置文件路径（night.json，不要填 .mcp.json）'),
  timeoutMs: Schema.number()
    .default(300_000)
    .description('单次拾星 CLI 执行超时时间（毫秒），默认 300000'),
})

const textOutput = {
  schema: { type: 'string' },
  render: (_args, value) => [{ type: 'text', text: String(value) }],
}

async function execCli(config, projectPathArg, cliArgs) {
  const { info, checked } = await resolveShixingPython(config?.pythonPath)
  if (!info) return formatMissingRuntime(checked)

  let projectPath
  try {
    projectPath = resolveProjectPath(projectPathArg, config?.projectPath)
  } catch (err) {
    return JSON.stringify({ ok: false, code: 'MISSING_PROJECT', message: err.message }, null, 2)
  }

  const res = await runShixingModule(
    info.python,
    'shixing.adapters.cli',
    [projectPath, ...cliArgs],
    config?.timeoutMs || 300_000,
  )
  if (res.stdout) return res.stdout
  return JSON.stringify(res, null, 2)
}

export function apply(ctx, config = {}) {
  ctx.tools.register(
    defineTool({
      name: 'shixing_doctor',
      description: '检查本机拾星（Shixing）Python 环境与计算依赖（numpy/rawpy/cv2/scipy）是否就绪。',
      parameters: {},
      output: textOutput,
      async execute() {
        const { info, checked } = await resolveShixingPython(config?.pythonPath)
        if (!info) return formatMissingRuntime(checked)
        return JSON.stringify(
          {
            ok: true,
            python: info.python,
            python_version: info.version,
            has_shixing: info.has_shixing,
            has_compute_deps: info.has_compute,
            default_project: config?.projectPath || null,
            warning: info.has_compute
              ? null
              : '检测到 shixing 包但缺少计算依赖，请在虚拟环境中执行 pip install ".[compute]"',
          },
          null,
          2,
        )
      },
    }),
  )

  ctx.tools.register(
    defineTool({
      name: 'shixing_init',
      description: '初始化一个新的拾星项目（原片目录只读，项目 JSON 与工作目录必须位于原片目录之外且互不包含）。',
      parameters: {
        project_path: { type: 'string', description: '新建项目 JSON 路径，如 D:/Shixing/first/night.json' },
        source_dir: { type: 'string', description: '只读 ARW 星野原片目录路径' },
        work_dir: { type: 'string', description: '可选工作目录路径（留空则默认放在项目文件旁边的 .work 目录）' },
      },
      output: textOutput,
      async execute({ project_path, source_dir, work_dir }) {
        const { info, checked } = await resolveShixingPython(config?.pythonPath)
        if (!info) return formatMissingRuntime(checked)

        const proj = resolve(project_path)
        const src = resolve(source_dir)
        const work = work_dir ? resolve(work_dir) : proj.replace(/\.json$/i, '') + '.work'

        const res = await runShixingModule(
          info.python,
          'shixing.adapters.start',
          [proj, 'init', src, '--work', work],
          60_000,
        )
        return JSON.stringify({ ...res, project_path: proj, source_dir: src, work_dir: work }, null, 2)
      },
    }),
  )

  ctx.tools.register(
    defineTool({
      name: 'shixing_get_state',
      description: '查询拾星项目最新状态（选组、蒙版、正式版本头 heads、当前浏览版本、标星偏好与活动任务）。',
      parameters: {
        project_path: { type: 'string', description: '可选项目 JSON 路径（留空使用插件默认 projectPath）' },
      },
      output: textOutput,
      async execute({ project_path }) {
        return execCli(config, project_path, ['get_project_state'])
      },
    }),
  )

  ctx.tools.register(
    defineTool({
      name: 'shixing_scan',
      description: '扫描固定机位星野 ARW 原片目录并按构图与参数分组，仅生成选片计划与预览，不触发堆栈。',
      parameters: {
        project_path: { type: 'string', description: '可选项目 JSON 路径（留空使用插件默认 projectPath）' },
        recursive: { type: 'boolean', description: '是否递归扫描子目录，默认 false' },
      },
      output: textOutput,
      async execute({ project_path, recursive }) {
        const args = ['scan']
        if (recursive) args.push('--recursive')
        return execCli(config, project_path, args)
      },
    }),
  )

  ctx.tools.register(
    defineTool({
      name: 'shixing_stack',
      description: '对指定连拍组 plan_id 执行星点对齐堆栈与天地分离，生成 32 位线性母版。',
      parameters: {
        plan_id: { type: 'string', description: '选片扫描返回的 plan_id' },
        project_path: { type: 'string', description: '可选项目 JSON 路径' },
        params_json: {
          type: 'string',
          description: '可选 JSON 字符串，如 {"mask_id":"...","state_version":2,"include_ids":[...],"exclude_ids":[...]}',
        },
      },
      output: textOutput,
      async execute({ plan_id, project_path, params_json }) {
        const args = ['stack', plan_id]
        if (params_json) args.push('--params', params_json)
        return execCli(config, project_path, args)
      },
    }),
  )

  ctx.tools.register(
    defineTool({
      name: 'shixing_render_look',
      description: '基于已验证的线性母版 stack_id 生成自然星野首版（默认 natural_field）。',
      parameters: {
        stack_id: { type: 'string', description: '堆栈返回的 stack_id' },
        project_path: { type: 'string', description: '可选项目 JSON 路径' },
        state_version: { type: 'number', description: '可选状态版本号，用于并发校验' },
      },
      output: textOutput,
      async execute({ stack_id, project_path, state_version }) {
        const payload = { stack_id }
        if (typeof state_version === 'number') payload.state_version = state_version
        return execCli(config, project_path, ['render_look', '--params', JSON.stringify(payload)])
      },
    }),
  )

  ctx.tools.register(
    defineTool({
      name: 'shixing_adjust_look',
      description: '对当前版本头执行口语化微调（sky_darkness / sky_coolness / star_prominence，范围 [-1,1]）或撤销/重做。',
      parameters: {
        base_revision_id: { type: 'string', description: '基准版本 ID（必须为对应母版当前头）' },
        action: { type: 'string', description: '操作类型：patch、undo 或 redo' },
        delta_json: {
          type: 'string',
          description: '当 action=patch 时传入的 JSON 增量，如 {"sky_coolness":-0.1,"star_prominence":-0.1}',
        },
        project_path: { type: 'string', description: '可选项目 JSON 路径' },
        state_version: { type: 'number', description: '可选状态版本号' },
      },
      output: textOutput,
      async execute({ base_revision_id, action, delta_json, project_path, state_version }) {
        const payload = { base_revision_id, action }
        if (delta_json) payload.delta = JSON.parse(delta_json)
        if (typeof state_version === 'number') payload.state_version = state_version
        return execCli(config, project_path, ['adjust_look', '--params', JSON.stringify(payload)])
      },
    }),
  )

  ctx.tools.register(
    defineTool({
      name: 'shixing_compare_versions',
      description: '对比两个版本的差异与质检信息（不同母版仅并排对照）。',
      parameters: {
        left_revision_id: { type: 'string', description: '左侧参考或旧版本 ID' },
        right_revision_id: { type: 'string', description: '右侧目标版本 ID' },
        project_path: { type: 'string', description: '可选项目 JSON 路径' },
      },
      output: textOutput,
      async execute({ left_revision_id, right_revision_id, project_path }) {
        const payload = { left_revision_id, right_revision_id }
        return execCli(config, project_path, ['compare_versions', '--params', JSON.stringify(payload)])
      },
    }),
  )

  ctx.tools.register(
    defineTool({
      name: 'shixing_export_master',
      description: '仅在用户明确授权后导出指定版本的全尺寸 sRGB JPG、16 位 TIFF 与 JSON 配方（质检 fail 时阻止导出）。',
      parameters: {
        revision_id: { type: 'string', description: '要导出的版本 ID' },
        formats_json: {
          type: 'string',
          description: '导出格式 JSON 数组，默认 ["jpg","tiff16","recipe"]',
        },
        project_path: { type: 'string', description: '可选项目 JSON 路径' },
        state_version: { type: 'number', description: '可选状态版本号' },
      },
      output: textOutput,
      async execute({ revision_id, formats_json, project_path, state_version }) {
        const payload = {
          revision_id,
          formats: formats_json ? JSON.parse(formats_json) : ['jpg', 'tiff16', 'recipe'],
        }
        if (typeof state_version === 'number') payload.state_version = state_version
        return execCli(config, project_path, ['export_master', '--params', JSON.stringify(payload)])
      },
    }),
  )

  ctx.tools.register(
    defineTool({
      name: 'shixing_lightbox_command',
      description: '返回本机启动拾星审片灯箱的终端命令（用于查看 100% 细节、选片与手工涂抹天地蒙版）。',
      parameters: {
        project_path: { type: 'string', description: '可选项目 JSON 路径' },
      },
      output: textOutput,
      async execute({ project_path }) {
        const { info, checked } = await resolveShixingPython(config?.pythonPath)
        if (!info) return formatMissingRuntime(checked)
        let proj
        try {
          proj = resolveProjectPath(project_path, config?.projectPath)
        } catch (err) {
          return JSON.stringify({ ok: false, code: 'MISSING_PROJECT', message: err.message }, null, 2)
        }
        const cmd =
          process.platform === 'win32'
            ? `& "${info.python}" -I -m shixing.adapters.start "${proj}" lightbox`
            : `"${info.python}" -I -m shixing.adapters.start "${proj}" lightbox`
        return JSON.stringify(
          {
            ok: true,
            command: cmd,
            note: '请在独立终端窗口运行上述命令以保持灯箱在线；灯箱地址含本机会话凭证，请勿公开分享。',
          },
          null,
          2,
        )
      },
    }),
  )
}
