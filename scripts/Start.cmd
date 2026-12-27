@echo off
setlocal
chcp 65001 >nul
set "ROOT=%~dp0.."
set "PY=%ROOT%\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo 未找到本地虚拟环境 .venv。
  echo 请先按 README.md 在项目根目录创建虚拟环境并安装依赖：
  echo   py -3.11 -m venv .venv
  echo   .\.venv\Scripts\python.exe -m pip install ".[compute]"
  if "%~1"=="" pause
  exit /b 1
)
"%PY%" -I -B -X utf8 -m shixing.adapters.start %*
if errorlevel 1 if "%~1"=="" pause
