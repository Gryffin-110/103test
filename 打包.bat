@echo off
chcp 65001 >nul
title 103压缩机强度测试HMI - 打包工具

echo ╔══════════════════════════════════════════════════════════╗
echo ║       103压缩机强度测试HMI - 智能打包工具                 ║
echo ╚══════════════════════════════════════════════════════════╝
echo.

cd /d "%~dp0"

echo [1/4] 清理旧文件...
if exist "dist" rmdir /s /q "dist"
if exist "build" rmdir /s /q "build"
if exist "__pycache__" rmdir /s /q "__pycache__"
echo        ✓ 清理完成

echo.
echo [2/4] 检查配置文件...
if not exist "main.py" (
    echo        ✗ 错误：找不到 main.py 文件！
    pause
    exit /b 1
)
if not exist "103_compressor_hmi.spec" (
    echo        ⚠ 警告：找不到 spec 文件，正在使用桌面上的配置...
    if exist "C:\Users\9527\Desktop\103压缩机强度测试HMI.spec" (
        copy "C:\Users\9527\Desktop\103压缩机强度测试HMI.spec" "103_compressor_hmi.spec"
        echo        ✓ 已复制 spec 文件
    ) else (
        echo        ✗ 错误：找不到任何 spec 配置文件！
        pause
        exit /b 1
    )
) else (
    echo        ✓ 配置文件正常
)

echo.
echo [3/4] 开始打包（请耐心等待约1-3分钟）...
echo        正在编译 Python 代码...
echo.

pyinstaller --clean --noconfirm "103_compressor_hmi.spec"

if exist "dist\103_compressor_hmi.spec" (
    ren "dist\103_compressor_hmi.spec" "103压缩机强度测试HMI.exe"
)

echo.
echo [4/4] 复制必要文件...
if exist "compressor_test.db" (
    copy "compressor_test.db" "dist\compressor_test.db" >nul
    echo        ✓ 已复制数据库文件
)
copy "部署说明.txt" "dist\部署说明.txt" >nul
echo        ✓ 已复制说明文件

echo.
echo ╔══════════════════════════════════════════════════════════╗
echo ║                      打包完成！                            ║
echo ╠══════════════════════════════════════════════════════════╣
echo ║                                                          ║
echo ║   📁 发布包位置:                                          ║
echo ║      %~dp0dist\                                            ║
echo ║                                                          ║
echo ║   📄 可执行文件:                                          ║
echo ║      103压缩机强度测试HMI.exe                             ║
echo ║                                                          ║
echo ╚══════════════════════════════════════════════════════════╝
echo.
echo 按任意键打开输出目录...
pause >nul
explorer "%~dp0dist"
