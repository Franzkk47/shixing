import { execFile } from 'node:child_process'
import { existsSync, readdirSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'

const execFileAsync = promisify(execFile)
const REPO_URL = 'https://github.com/Franzkk47/shixing'
const HERE = dirname(fileURLToPath(import.meta.url))

function isWindows() {
  return process.platform === 'win32'
}

function hasRepoLayout(dir) {
  return existsSync(join(dir, 'pyproject.toml')) && existsSync(join(dir, 'src', 'shixing'))
}

function collectRepoRoots(startDir) {
  const roots = []
  const seen = new Set()
  let dir = resolve(startDir)
  for (let depth = 0; depth <= 6; depth++) {
    const candidates = [dir]
    // Check nearby sibling directories (e.g. workspace root containing shixing4) so that
    // linked/copied plugin installs still discover the local source tree.
    if (depth <= 2) {
      try {
        for (const entry of readdirSync(dir, { withFileTypes: true })) {
          if (entry.isDirectory()) candidates.push(join(dir, entry.name))
        }
      } catch {
        // ignore unreadable directories
      }
    }
    for (const cand of candidates) {
      const key = isWindows() ? cand.toLowerCase() : cand
      if (seen.has(key)) continue
      seen.add(key)
      if (hasRepoLayout(cand)) roots.push(cand)
    }
    const parent = dirname(dir)
    if (parent === dir) break
    dir = parent
  }
  return roots
}

function candidatePythons(explicitPython) {
  const candidates = []
  const seen = new Set()

  const add = (p) => {
    if (!p) return
    const resolved = resolve(p)
    const key = isWindows() ? resolved.toLowerCase() : resolved
    if (!seen.has(key)) {
      seen.add(key)
      candidates.push(resolved)
    }
  }

  add(explicitPython)
  add(process.env.SHIXING_PYTHON)

  if (process.env.SHIXING_HOME) {
    add(join(process.env.SHIXING_HOME, '.venv', 'Scripts', 'python.exe'))
    add(join(process.env.SHIXING_HOME, '.venv', 'bin', 'python'))
  }

  for (const root of [...collectRepoRoots(HERE), ...collectRepoRoots(process.cwd())]) {
    add(join(root, '.venv', 'Scripts', 'python.exe'))
    add(join(root, '.venv', 'bin', 'python'))
  }

  const cwd = process.cwd()
  add(join(cwd, '.venv', 'Scripts', 'python.exe'))
  add(join(cwd, '.venv', 'bin', 'python'))

  return candidates
}

async function probePython(pythonPath) {
  if (!existsSync(pythonPath)) return null
  const code = [
    'import json, importlib.util, sys',
    "has_pkg = importlib.util.find_spec('shixing') is not None",
    "has_compute = all(importlib.util.find_spec(m) is not None for m in ('numpy','rawpy','cv2','scipy'))",
    "print(json.dumps({'python': sys.executable, 'version': sys.version.split()[0], 'has_shixing': has_pkg, 'has_compute': has_compute}))",
  ].join('; ')

  try {
    const { stdout } = await execFileAsync(pythonPath, ['-I', '-c', code], {
      timeout: 15_000,
      windowsHide: true,
    })
    const line = stdout.trim().split(/\r?\n/).pop()
    if (!line) return null
    const info = JSON.parse(line)
    return info.has_shixing ? info : null
  } catch {
    return null
  }
}

export async function resolveShixingPython(configPython) {
  const checked = []
  for (const cand of candidatePythons(configPython)) {
    checked.push(cand)
    const info = await probePython(cand)
    if (info) return { info, checked }
  }
  return { info: null, checked }
}

export function resolveProjectPath(argProject, configProject) {
  const target = (argProject || configProject || '').trim()
  if (!target) {
    throw new Error('缺少项目配置文件路径（project_path），请先在参数或插件配置中提供 night.json 路径，或先调用 shixing_init 初始化。')
  }
  return resolve(target)
}

export async function runShixingModule(pythonPath, moduleName, args, timeoutMs = 300_000) {
  try {
    const { stdout, stderr } = await execFileAsync(
      pythonPath,
      ['-I', '-B', '-X', 'utf8', '-m', moduleName, ...args],
      {
        timeout: timeoutMs,
        maxBuffer: 16 * 1024 * 1024,
        windowsHide: true,
      },
    )
    return {
      ok: true,
      returncode: 0,
      stdout: stdout.trim(),
      stderr: stderr.trim(),
    }
  } catch (err) {
    return {
      ok: false,
      returncode: typeof err.code === 'number' ? err.code : 1,
      stdout: (err.stdout || '').trim(),
      stderr: (err.stderr || err.message || '').trim(),
    }
  }
}

export function formatMissingRuntime(checked) {
  return JSON.stringify(
    {
      ok: false,
      code: 'SHIXING_NOT_FOUND',
      message: '未在本机找到可用的拾星（shixing）Python 虚拟环境。',
      checked_candidates: checked,
      next_steps: [
        `请先从 ${REPO_URL} 安装 shixing 虚拟环境并执行 pip install ".[compute]"`,
        '在插件配置 pythonPath 或环境变量 SHIXING_PYTHON 中指定 .venv 的 python 可执行文件路径',
      ],
    },
    null,
    2,
  )
}
