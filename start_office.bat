@echo off
chcp 65001 >nul
cd /d "%~dp0"

netstat -ano | findstr ":8088 " | findstr "LISTENING" >nul
if %errorlevel% neq 0 (
    echo Dang khoi chay may chu Van phong AI 3D...
    start "Van phong AI 3D - Shopee Affiliate" cmd /k python main.py dashboard
    timeout /t 3 /nobreak >nul
) else (
    echo May chu Van phong AI 3D dang chay san tai cong 8088.
)

start "" "http://127.0.0.1:8088/"
