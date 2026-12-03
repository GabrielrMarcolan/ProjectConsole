@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1

rem Two build folders only:
rem   dist-dev\        the newest build (build.bat writes here) - for testing
rem   dist-published\  the version the players have
rem Run this AFTER you give dist-dev\LSH-Setup.exe to the players
rem (PUBLISH AN UPDATE in the app, or installing it on every PC):
rem it replaces dist-published with dist-dev.

if not exist "dist-dev\LSH.exe" (
    echo ERROR: dist-dev\LSH.exe is missing. Run build.bat first.
    goto :failed
)
if not exist "dist-dev\LSH-Setup.exe" (
    echo ERROR: dist-dev\LSH-Setup.exe is missing. Run build.bat first.
    goto :failed
)
set "VERSION=?"
set "CHANNEL=?"
if exist "dist-dev\VERSION.txt" for /f "usebackq tokens=1,2" %%V in ("dist-dev\VERSION.txt") do (
    set "VERSION=%%V"
    set "CHANNEL=%%W"
)
rem 11.0.0: a dev build never goes to the players.
if /i "%CHANNEL%"=="dev" (
    echo ERROR: dist-dev holds a DEV build ^(%VERSION% dev^). Only a stable build can go to the players.
    goto :failed
)

if exist "dist-published\LSH.exe" 2>nul (>>"dist-published\LSH.exe" call ) || (
    echo ERROR: dist-published\LSH.exe is open. Close the LSH windows started from dist-published and try again.
    goto :failed
)

echo Copying dist-dev ^(%VERSION%^) to dist-published...
if not exist "dist-published" mkdir "dist-published"
copy /y "dist-dev\LSH.exe" "dist-published\LSH.exe" >nul || goto :failed
copy /y "dist-dev\LSH-Setup.exe" "dist-published\LSH-Setup.exe" >nul || goto :failed
> "dist-published\VERSION.txt" echo %VERSION% - the last version given to the players (copied %DATE% %TIME:~0,5%)

echo DONE: dist-published is now %VERSION%.
popd
pause
exit /b 0

:failed
echo PUBLISH COPY FAILED. dist-published was not changed ^(or only partly: run it again^).
popd
pause
exit /b 1
