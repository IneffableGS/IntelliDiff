@echo off
rem 控制台切到 UTF-8，避免 Windows PowerShell 5.1 把中文打成乱码。
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
setlocal
cd /d "%~dp0"

echo.
echo [IntelliDiff] starting...
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
set "ERR=%ERRORLEVEL%"

if not "%ERR%"=="0" (
  echo.
echo [IntelliDiff] failed with exit code %ERR%.
echo Diagnostic report:
echo   .data\diagnostics\latest.txt
echo Please copy that file. Common causes:
echo   - Port 8011 already in use ^(script now auto-stops old uvicorn; retry start.bat^)
echo   - Python 3.11+ installed from python.org ^(Add to PATH^)
echo   - Node.js 22+ installed, or an existing dist\ folder
echo   - Delete backend\.venv if copied from another PC, then rerun
  echo.
  pause
  exit /b %ERR%
)

endlocal
