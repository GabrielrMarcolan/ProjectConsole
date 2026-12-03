@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1

rem Version this script builds. Keep in sync with BUILD in app\qt_main.py
rem and AppVersion in LSH-Installer.iss (the version check enforces it).
set "BUILD_VERSION=11.0.20"
rem 11.0.0: dev or stable. Keep in sync with CHANNEL in app\channel.py and
rem AppChannel in LSH-Installer.iss. publish-dist.bat refuses a dev build.
set "BUILD_CHANNEL=dev"

echo.
echo ==========================================
echo       LSH DATA BANK BUILD SYSTEM
echo       Version %BUILD_VERSION% (%BUILD_CHANNEL%)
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

rem A running copy of dist-dev\LSH.exe can't be replaced ("Acesso negado" at
rem the end of the build), so check before spending time on the tests.
set "EXE_LOCKED="
if exist "dist-dev\LSH.exe" 2>nul (>>"dist-dev\LSH.exe" call ) || set "EXE_LOCKED=1"
if defined EXE_LOCKED (
    echo ERROR: dist-dev\LSH.exe is open ^(LSH DATA BANK is running from the dist-dev folder^).
    echo Close every LSH DATA BANK window started from dist-dev\LSH.exe and run build.bat again.
    echo Tip: install with dist-dev\LSH-Setup.exe instead of running dist-dev\LSH.exe directly.
    goto :failed
)

echo [1/5] Checking app and installer versions...
python check_version.py "%BUILD_VERSION%" "%BUILD_CHANNEL%"
if errorlevel 1 goto :failed

echo.
echo [2/5] Running tests...
rem tests\run_all.py exits 0 only when every test passed. "if errorlevel 1"
rem misses negative (crash) codes: any code but 0 cancels the build.
python tests\run_all.py
if not "%errorlevel%"=="0" (
    echo ERROR: Tests failed. Build cancelled.
    goto :failed
)

rem 11.0.0: the PostgreSQL server LSH hosts games with (bin / lib / share of
rem an installed PostgreSQL, copied outside the project and packed by Setup).
if not defined LSH_PGSRC set "LSH_PGSRC=C:\Program Files\PostgreSQL\18"
if not defined LSH_PGSTAGE set "LSH_PGSTAGE=%TEMP%\lsh-pgsql-stage\pgsql"
if not exist "%LSH_PGSRC%\bin\initdb.exe" (
    echo ERROR: PostgreSQL binaries were not found in "%LSH_PGSRC%".
    echo Install PostgreSQL 18 ^(or set LSH_PGSRC to its folder^) and run build.bat again.
    goto :failed
)
echo Staging PostgreSQL from "%LSH_PGSRC%"...
if exist "%LSH_PGSTAGE%" rmdir /s /q "%LSH_PGSTAGE%"
robocopy "%LSH_PGSRC%\bin" "%LSH_PGSTAGE%\bin" /E /NFL /NDL /NJH /NJS /NP /XF wx*.dll stackbuilder.exe >nul
if errorlevel 8 goto :pgstage_failed
robocopy "%LSH_PGSRC%\lib" "%LSH_PGSTAGE%\lib" *.dll /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto :pgstage_failed
robocopy "%LSH_PGSRC%\share" "%LSH_PGSTAGE%\share" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto :pgstage_failed
if not exist "%LSH_PGSTAGE%\bin\postgres.exe" goto :pgstage_failed
rem The Visual C++ runtime PostgreSQL needs (EDB's installer puts it in
rem Windows; a GM's PC may not have it): next to postgres.exe (app-local).
for %%D in (vcruntime140.dll vcruntime140_1.dll msvcp140.dll) do (
    if not exist "%SystemRoot%\System32\%%D" (
        echo ERROR: %%D was not found in %SystemRoot%\System32 ^(install the Visual C++ 2015-2022 x64 runtime^).
        goto :failed
    )
    copy /y "%SystemRoot%\System32\%%D" "%LSH_PGSTAGE%\bin\" >nul || goto :pgstage_failed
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

if not exist "dist-dev" mkdir "dist-dev"
if exist "dist-dev\LSH.exe" del /f /q "dist-dev\LSH.exe"
if exist "dist-dev\LSH.exe" (
    echo ERROR: dist-dev\LSH.exe could not be removed - close LSH DATA BANK and run build.bat again.
    goto :failed
)
if exist "dist-dev\LSH-Setup.exe" del /f /q "dist-dev\LSH-Setup.exe"

echo.
echo [3/5] Building LSH.exe...
if not defined LSH_WORKPATH set "LSH_WORKPATH=%TEMP%\lsh-pyi-work"
python -m PyInstaller --noconfirm --clean --distpath dist-dev --workpath "%LSH_WORKPATH%" LSH.spec
if errorlevel 1 (
    echo ERROR: PyInstaller failed.
    goto :failed
)
if not exist "dist-dev\LSH.exe" (
    echo ERROR: PyInstaller did not create dist-dev\LSH.exe.
    goto :failed
)

echo.
echo [4/5] Compiling LSH-Setup.exe...
"%ISCC%" /Qp "/DPgStage=%LSH_PGSTAGE%" "LSH-Installer.iss"
if errorlevel 1 (
    echo ERROR: Inno Setup failed to compile LSH-Setup.exe.
    goto :failed
)
if not exist "dist-dev\LSH-Setup.exe" (
    echo ERROR: Inno Setup returned without creating dist-dev\LSH-Setup.exe.
    echo Check OutputDir and OutputBaseFilename in LSH-Installer.iss.
    goto :failed
)

> "dist-dev\VERSION.txt" echo %BUILD_VERSION% %BUILD_CHANNEL% - test build ^(built %DATE% %TIME:~0,5%^)

echo.
echo [5/5] Verifying output files...
echo Application: dist-dev\LSH.exe
echo Installer:   dist-dev\LSH-Setup.exe
echo Version:     %BUILD_VERSION% %BUILD_CHANNEL% (app and installer version check passed)

echo.
echo BUILD SUCCESS - both files were generated.
popd
pause
exit /b 0

:pgstage_failed
echo ERROR: copying the PostgreSQL binaries to "%LSH_PGSTAGE%" failed.

:failed
echo.
echo BUILD FAILED. Read the error above. No success is reported unless both files exist.
popd
pause
exit /b 1
