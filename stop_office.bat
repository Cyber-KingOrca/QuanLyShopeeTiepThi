@echo off
chcp 65001 >nul
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8088 " ^| findstr "LISTENING"') do (
    echo Dang tat may chu PID %%a...
    taskkill /F /PID %%a >nul 2>&1
)
echo Da dung Van phong AI 3D.
pause
