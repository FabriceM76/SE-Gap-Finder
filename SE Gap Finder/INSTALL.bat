@echo off
chcp 65001 >nul
rem SE Gap Finder - Copyright (c) 2026 Fabrice B. MOUVEAU. MIT License (see LICENSE.txt).
echo Installing the Python packages needed by SE Gap Finder (numpy, onnxruntime)...
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% --version >nul 2>nul || (echo Python is not installed. Get it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^) & pause & exit /b 1)
%PY% -m pip install --upgrade numpy
%PY% -m pip install --upgrade onnxruntime || echo onnxruntime is not available for this Python version: the plugin will use loudness only.
echo.
echo Done. You also need ffmpeg: if Subtitle Edit already shows waveforms you probably have it;
echo otherwise put ffmpeg.exe in this folder.
pause
