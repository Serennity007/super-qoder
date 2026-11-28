@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist "%~dp0super_qoder.py" (
  echo 找不到 super_qoder.py，请把本文件放在 super-qoder 目录里。
  pause
  exit /b 1
)

where pythonw.exe >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw.exe "%~dp0super_qoder.py" panel --window
  exit /b 0
)

where python.exe >nul 2>nul
if %errorlevel%==0 (
  python.exe "%~dp0super_qoder.py" panel --window
  pause
  exit /b 0
)

echo 没找到 Python，请先安装 Python 3.8 或更高版本。
pause
exit /b 1
