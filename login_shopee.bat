@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Dang mo trinh duyet dang nhap Shopee Affiliate ca nhan...
python main.py login-shopee
pause
