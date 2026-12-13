@echo off
chcp 65001 >nul
rem 封裝前在本機跑全套測試（含畫面測試與 fixtures\private 真實橋梁資料測試；雲端 CI 沒有這些資料會略過）
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (set PY=.venv\Scripts\python.exe) else (set PY=python)
rem 只在缺測試工具時安裝 pytest；不重裝 requirements.txt（其中 PySide6 版本與本機不同，重裝會弄壞 PySide6）
%PY% -c "import pytest, pytest_timeout" 2>nul || %PY% -m pip install -q "pytest>=8,<9" pytest-timeout==2.3.1
%PY% -m pytest -q -p no:cacheprovider -ra
echo.
echo 上方「skipped」若列出 fixtures\private：請確認真實橋梁資料已放在 fixtures\private。
pause
