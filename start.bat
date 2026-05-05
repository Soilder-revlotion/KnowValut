@echo off
chcp 65001 >nul
echo ========================================
echo   KnowVault 个人知识库
echo ========================================
echo.
cd /d D:\ProgramWorkspace\2_2photo\KnowVault
echo 正在启动服务...
echo 请稍候...
echo.
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
echo.
pause
