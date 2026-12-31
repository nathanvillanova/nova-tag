@echo off
setlocal

rem This script only asks Task Scheduler to wake Nova Tag in the logged-in user session.
rem Album discovery, tagging checks and processing are performed by Nova Tag itself.
echo Nova Tag: requesting the interactive-session wake task.

schtasks.exe /run /tn "\NovaTagProcessLidarrImport"
set "task_exit=%errorlevel%"

if not "%task_exit%"=="0" (
    echo ERROR: schtasks.exe could not run task "\NovaTagProcessLidarrImport". Exit code: %task_exit%.
    echo Check that Nova Tag's scheduled task exists and that LocalService has permission to run it.
    exit /b %task_exit%
)

echo SUCCESS: Nova Tag wake-up request was accepted by Task Scheduler.
exit /b 0
