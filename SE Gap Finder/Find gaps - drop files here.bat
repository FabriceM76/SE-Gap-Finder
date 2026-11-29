@echo off
chcp 65001 >nul
rem SE Gap Finder - Copyright (c) 2026 Fabrice B. MOUVEAU. MIT License (see LICENSE.txt).
rem Drag a .vtt + its video (or a whole folder) onto this file.
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
if "%~1"=="" (
  echo Drag and drop a subtitle .vtt/.srt together with its video, or a folder, onto this .bat file.
  pause & exit /b
)
%PY% "%~dp0se_gap_finder.py" %* --open
pause
