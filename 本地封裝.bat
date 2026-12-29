@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 公路橋梁填報助手 - 本地封裝
rem 在這台電腦封裝，不使用 GitHub 額度。用專用的 .venv-build，不動平常開程式的 .venv
rem 參數：--tests 先跑核心測試、--no-zip 只產生資料夾；不給參數時會詢問要不要跑測試
set "PY=.venv-build\Scripts\python.exe"

if not exist "%PY%" (
    echo 第一次執行：建立封裝專用的 Python 3.12 環境...
    py -3.12 -m venv .venv-build 2>nul
)
if not exist "%PY%" if exist "C:\Python312\python.exe" "C:\Python312\python.exe" -m venv .venv-build
if not exist "%PY%" python -m venv .venv-build 2>nul
if not exist "%PY%" (
    echo 找不到 Python。請先安裝 Python 3.12（勾選 Add to PATH）後再執行。
    pause
    exit /b 1
)
"%PY%" -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))"
if errorlevel 1 (
    echo 封裝要用 Python 3.12，目前建立的環境不是：
    "%PY%" --version
    echo 請安裝 Python 3.12，刪除本資料夾的 .venv-build 後再執行一次。
    pause
    exit /b 1
)

set "ARGS=%*"
if not "%~1"=="" goto build
choice /C YN /T 20 /D N /M "打包前先跑核心測試嗎？20 秒沒有選擇就不跑"
if errorlevel 2 goto build
set "ARGS=--tests"

:build
"%PY%" packaging\build_local.py %ARGS%
set "CODE=%errorlevel%"
echo.
pause
exit /b %CODE%
