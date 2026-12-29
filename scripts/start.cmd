@echo off
rem Build and (re)start the dashboard. Safe to run again after any change.
setlocal
cd /d "%~dp0.."
call "%~dp0check-docker.cmd"
if errorlevel 1 goto failed

docker compose up -d --build --force-recreate
if errorlevel 1 goto failed

set "SHOWPORT=8080"
if exist .env for /f "usebackq tokens=1,2 delims==" %%A in (".env") do if "%%A"=="PORT" set "SHOWPORT=%%B"
echo.
echo Dashboard: http://localhost:%SHOWPORT%
for /f "tokens=2 delims=:" %%A in ('ipconfig ^| findstr IPv4') do for /f "tokens=1" %%B in ("%%A") do call :address %%B
echo.
pause
exit /b 0

:address
echo %1| findstr /b "192.168. 10." >nul
if not errorlevel 1 echo On your network: http://%1:%SHOWPORT%
exit /b 0

:failed
echo.
echo The dashboard was not started.
pause
exit /b 1
