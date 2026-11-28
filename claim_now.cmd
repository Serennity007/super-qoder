@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where python.exe >nul 2>nul
if not %errorlevel%==0 (
  echo 没找到 Python，请先安装 Python 3.8 或更高版本。
  pause
  exit /b 1
)

python.exe "%~dp0super_qoder.py" claim
set code=%errorlevel%
echo.
if %code%==0 (echo 完成。) else (echo 有站点领取失败，见上面的原因。)
pause
exit /b %code%
