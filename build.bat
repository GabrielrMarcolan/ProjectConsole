@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1

rem Version this script builds. Keep in sync with BUILD in app\qt_main.py
rem and AppVersion in LSH-Installer.iss (the version check enforces it).
set "BUILD_VERSION=10.13.0"

echo.
echo ==========================================
echo       LSH DATA BANK BUILD SYSTEM
echo       Version %BUILD_VERSION%
echo ==========================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python was not found on PATH.
    goto :failed
)

if not exist "LSH.spec" (
    echo ERROR: LSH.spec was not found.
    goto :failed
)
if not exist "LSH-Installer.iss" (
    echo ERROR: LSH-Installer.iss was not found.
    goto :failed
)
if not exist "root.crt" (
    echo ERROR: root.crt was not found. Restore the PostgreSQL CA bundle before building.
    goto :failed
)

rem A running copy of dist\LSH.exe can't be replaced ("Acesso negado" at
rem the end of the build), so check before spending time on the tests.
set "EXE_LOCKED="
if exist "dist\LSH.exe" 2>nul (>>"dist\LSH.exe" call ) || set "EXE_LOCKED=1"
if defined EXE_LOCKED (
    echo ERROR: dist\LSH.exe is open ^(LSH DATA BANK is running from the dist folder^).
    echo Close every LSH DATA BANK window started from dist\LSH.exe and run build.bat again.
    echo Tip: install with dist\LSH-Setup.exe instead of running dist\LSH.exe directly.
    goto :failed
)

echo [1/5] Checking app and installer versions...
python check_version.py "%BUILD_VERSION%"
if errorlevel 1 goto :failed

echo.
echo [2/5] Running tests...
python -m unittest discover -s tests
if errorlevel 1 (
    echo ERROR: Tests failed. Build cancelled.
    goto :failed
)

set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC (
    for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%I"
)
if not defined ISCC (
    echo ERROR: Inno Setup 6 compiler ISCC.exe was not found.
    echo Install Inno Setup 6 from https://jrsoftware.org/isdl.php
    goto :failed
)
echo Found Inno Setup compiler: "%ISCC%"

if not exist "dist" mkdir "dist"
if exist "dist\LSH.exe" del /f /q "dist\LSH.exe"
if exist "dist\LSH.exe" (
    echo ERROR: dist\LSH.exe could not be removed - close LSH DATA BANK and run build.bat again.
    goto :failed
)
if exist "dist\LSH-Setup.exe" del /f /q "dist\LSH-Setup.exe"

echo.
echo [3/5] Building LSH.exe...
python -m PyInstaller --noconfirm --clean LSH.spec
if errorlevel 1 (
    echo ERROR: PyInstaller failed.
    goto :failed
)
if not exist "dist\LSH.exe" (
    echo ERROR: PyInstaller did not create dist\LSH.exe.
    goto :failed
)

echo.
echo [4/5] Compiling LSH-Setup.exe...
"%ISCC%" /Qp "LSH-Installer.iss"
if errorlevel 1 (
    echo ERROR: Inno Setup failed to compile LSH-Setup.exe.
    goto :failed
)
if not exist "dist\LSH-Setup.exe" (
    echo ERROR: Inno Setup returned without creating dist\LSH-Setup.exe.
    echo Check OutputDir and OutputBaseFilename in LSH-Installer.iss.
    goto :failed
)

echo.
echo [5/5] Verifying output files...
echo Application: dist\LSH.exe
echo Installer:   dist\LSH-Setup.exe
echo Version:     %BUILD_VERSION% (app and installer version check passed)

echo.
echo BUILD SUCCESS - both files were generated.
popd
pause
exit /b 0

:failed
echo.
echo BUILD FAILED. Read the error above. No success is reported unless both files exist.
popd
pause
exit /b 1
