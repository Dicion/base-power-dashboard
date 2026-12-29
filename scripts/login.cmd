@echo off
rem Sign in to Base with an emailed code, then start the dashboard.
setlocal
cd /d "%~dp0.."
call "%~dp0check-docker.cmd"
if errorlevel 1 goto failed

docker compose build --quiet
if errorlevel 1 goto failed
docker compose run --rm dashboard python -m app.login
if errorlevel 1 goto failed
call "%~dp0start.cmd"
exit /b %errorlevel%

:failed
echo.
echo Not signed in.
pause
exit /b 1
