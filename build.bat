@echo off
setlocal
pushd "%~dp0" || exit /b 1

where python >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python was not found on PATH.
    goto :failed
)

python -m unittest discover -s tests
if errorlevel 1 (
    echo ERROR: Tests failed; build stopped.
    goto :failed
)

python -m PyInstaller --noconfirm --clean LSH.spec
if errorlevel 1 (
    echo ERROR: PyInstaller failed.
    goto :failed
)

if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" (
    set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
)
if not defined ISCC (
    for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%I"
)
if not defined ISCC (
    echo ERROR: Inno Setup 6 compiler ISCC.exe was not found.
    echo Install Inno Setup 6 or add ISCC.exe to PATH, then retry.
    goto :failed
)

"%ISCC%" LSH-Installer.iss
if errorlevel 1 (
    echo ERROR: Inno Setup failed.
    goto :failed
)

if not exist "dist\LSH.exe" (
    echo ERROR: dist\LSH.exe was not created.
    goto :failed
)
if not exist "dist\LSH-Setup.exe" (
    echo ERROR: dist\LSH-Setup.exe was not created.
    goto :failed
)

echo.
echo Build complete:
echo   dist\LSH.exe
echo   dist\LSH-Setup.exe
popd
exit /b 0

:failed
popd
exit /b 1
