@echo off
chcp 65001 >nul
rem SE Gap Finder - Copyright (c) 2026 Fabrice B. MOUVEAU. MIT License (see LICENSE.txt).
rem Drag a .vtt onto this file to remove the [GAP] bookmarks the tool created (your own bookmarks are kept).
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% "%~dp0se_gap_finder.py" --clear %*
pause
