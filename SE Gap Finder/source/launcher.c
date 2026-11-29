/*
 * SE Gap Finder - Subtitle Edit 5 plugin launcher (Windows).
 * Copyright (c) 2026 Fabrice B. MOUVEAU. MIT License (see LICENSE.txt).
 *
 * Subtitle Edit runs:  SeGapFinder.exe <request.json>
 * This launcher runs:  py -3 se_gap_finder.py --se-plugin <request.json>   (hidden, no console)
 * If the executable's name contains "Clear" it passes --se-plugin-clear instead.
 * If Python is missing or crashes, it writes an error response.json itself so
 * Subtitle Edit shows a readable message.
 *
 * Build: x86_64-w64-mingw32-windres version.rc -O coff -o version.o
 *        x86_64-w64-mingw32-gcc -O2 -municode -mwindows launcher.c version.o -o SeGapFinder.exe
 */
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <wchar.h>

#define BIG 4096

static int file_exists(const wchar_t *p)
{
    DWORD a = GetFileAttributesW(p);
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

static void dir_of(const wchar_t *path, wchar_t *out)
{
    wcsncpy(out, path, BIG - 1);
    out[BIG - 1] = 0;
    wchar_t *s = wcsrchr(out, L'\\');
    wchar_t *s2 = wcsrchr(out, L'/');
    if (s2 > s) s = s2;
    if (s) *s = 0; else wcscpy(out, L".");
}

static void write_error(const wchar_t *request, const char *msg)
{
    wchar_t dir[BIG], resp[BIG];
    dir_of(request, dir);
    _snwprintf(resp, BIG, L"%ls\\response.json", dir);
    if (file_exists(resp)) return;               /* the script already answered */
    FILE *f = _wfopen(resp, L"wb");
    if (!f) return;
    fputs("{\"apiVersion\":1,\"status\":\"error\",\"message\":\"", f);
    for (const char *c = msg; *c; c++) {
        if (*c == '"' || *c == '\\') fputc('\\', f);
        if (*c == '\n') { fputs("\\n", f); continue; }
        fputc(*c, f);
    }
    fputs("\"}", f);
    fclose(f);
}

/* Find a usable Python: <plugin>\python\python.exe, then the py launcher, then python.exe on PATH
   (ignoring the Microsoft Store stub in ...\WindowsApps\). */
static int find_python(const wchar_t *plugin_dir, wchar_t *exe, int *use_py_launcher)
{
    wchar_t buf[BIG];
    *use_py_launcher = 0;
    _snwprintf(buf, BIG, L"%ls\\python\\python.exe", plugin_dir);
    if (file_exists(buf)) { wcscpy(exe, buf); return 1; }
    if (SearchPathW(NULL, L"py.exe", NULL, BIG, buf, NULL)) { wcscpy(exe, buf); *use_py_launcher = 1; return 1; }
    if (SearchPathW(NULL, L"python.exe", NULL, BIG, buf, NULL) && !wcsstr(buf, L"\\WindowsApps\\")) {
        wcscpy(exe, buf);
        return 1;
    }
    return 0;
}

int wmain(int argc, wchar_t **argv)
{
    if (argc < 2) {
        MessageBoxW(NULL, L"This is a Subtitle Edit plugin.\n\nRun it from Subtitle Edit's Plugins menu.",
                    L"SE Gap Finder", MB_ICONINFORMATION);
        return 0;
    }
    const wchar_t *request = argv[1];

    wchar_t self[BIG], plugin_dir[BIG], script[BIG], python[BIG], cmd[BIG * 3], logp[BIG];
    GetModuleFileNameW(NULL, self, BIG);
    dir_of(self, plugin_dir);
    const wchar_t *name = wcsrchr(self, L'\\');
    name = name ? name + 1 : self;
    wchar_t lname[MAX_PATH];
    wcsncpy(lname, name, MAX_PATH - 1);
    lname[MAX_PATH - 1] = 0;
    _wcslwr(lname);
    int clear = wcsstr(lname, L"clear") != NULL;

    _snwprintf(script, BIG, L"%ls\\se_gap_finder.py", plugin_dir);
    if (!file_exists(script)) {
        _snwprintf(script, BIG, L"%ls\\..\\SE Gap Finder\\se_gap_finder.py", plugin_dir);
        if (!file_exists(script)) {
            write_error(request, "SE Gap Finder: se_gap_finder.py is missing from the plugin folder. Re-install the plugin.");
            return 0;
        }
    }

    int py_launcher;
    if (!find_python(plugin_dir, python, &py_launcher)) {
        write_error(request, "SE Gap Finder needs Python 3.\n"
                             "Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), "
                             "then run INSTALL.bat in the plugin folder (Plugins > Manage plugins > Open folder).");
        return 0;
    }

    _snwprintf(cmd, BIG * 3, L"\"%ls\"%ls -u \"%ls\" %ls \"%ls\"", python, py_launcher ? L" -3" : L"",
               script, clear ? L"--se-plugin-clear" : L"--se-plugin", request);

    /* stdout/stderr of Python -> launcher.log in the plugin folder (useful if something goes wrong) */
    _snwprintf(logp, BIG, L"%ls\\launcher.log", plugin_dir);
    SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
    HANDLE log = CreateFileW(logp, GENERIC_WRITE, FILE_SHARE_READ, &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);
    if (log != INVALID_HANDLE_VALUE) {
        si.dwFlags = STARTF_USESTDHANDLES;
        si.hStdOutput = log;
        si.hStdError = log;
        si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    }

    /* PYTHONIOENCODING keeps printing of non-ASCII text safe */
    SetEnvironmentVariableW(L"PYTHONIOENCODING", L"utf-8");
    if (!CreateProcessW(NULL, cmd, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, plugin_dir, &si, &pi)) {
        if (log != INVALID_HANDLE_VALUE) CloseHandle(log);
        write_error(request, "SE Gap Finder could not start Python. Re-install Python 3 and run INSTALL.bat.");
        return 0;
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 0;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    if (log != INVALID_HANDLE_VALUE) CloseHandle(log);

    if (code != 0) {
        char msg[1024];
        _snprintf(msg, sizeof(msg),
                  "SE Gap Finder: Python stopped with code %lu.\n"
                  "Make sure the packages are installed: run INSTALL.bat in the plugin folder.\n"
                  "Details are in launcher.log in the plugin folder.", (unsigned long)code);
        write_error(request, msg);
    } else {
        write_error(request, "SE Gap Finder: Python finished without an answer. See launcher.log in the plugin folder.");
    }
    return 0;
}
