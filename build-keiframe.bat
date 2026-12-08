@echo off
chcp 65001 >nul
setlocal enableextensions enabledelayedexpansion

:: ================= 配置区 =================
set "SCRIPT_DIR=%~dp0"
set "PROJECT_NAME=Keiframe"
set "SPEC_FILE=Keiframe.spec"
set "RELEASE_NAME=Keiframe_Release_v200"
set "RELEASE_DIR=%SCRIPT_DIR%dist\%RELEASE_NAME%"
set "ARCHIVE_PATH=%SCRIPT_DIR%dist\%RELEASE_NAME%.7z"
set "OCR_SOURCE_DIR=%SCRIPT_DIR%resources\ocr\ppocrv5"
set "MEMO_SOURCE_DIR=%SCRIPT_DIR%resources\memo"
:: =========================================

cd /d "%SCRIPT_DIR%"

:: 在清理旧发布目录前确认 OCR 资源、地图笔记背景图和压缩工具都可用。
for %%F in (ch_PP-OCRv5_rec_mobile.onnx ppocrv5_dict.txt SOURCE.txt) do (
    if not exist "%OCR_SOURCE_DIR%\%%F" (
        echo [错误] 缺少 PP-OCRv5 资源：%OCR_SOURCE_DIR%\%%F
        pause
        exit /b 1
    )
)
if not exist "%MEMO_SOURCE_DIR%\background.png" (
    echo [错误] 缺少地图笔记背景图：%MEMO_SOURCE_DIR%\background.png
    pause
    exit /b 1
)
set "SEVEN_ZIP="
for /f "delims=" %%I in ('where 7z.exe 2^>nul') do if not defined SEVEN_ZIP set "SEVEN_ZIP=%%I"
if not defined SEVEN_ZIP if exist "%ProgramFiles%\7-Zip\7z.exe" set "SEVEN_ZIP=%ProgramFiles%\7-Zip\7z.exe"
if not defined SEVEN_ZIP if exist "%ProgramFiles(x86)%\7-Zip\7z.exe" set "SEVEN_ZIP=%ProgramFiles(x86)%\7-Zip\7z.exe"
if not defined SEVEN_ZIP (
    echo [错误] 找不到 7z.exe，请安装 7-Zip 并将其加入 PATH。
    pause
    exit /b 1
)

echo [1/5] 正在清理旧的打包文件...
if exist "%SCRIPT_DIR%build" rmdir /s /q "%SCRIPT_DIR%build"
if exist "%SCRIPT_DIR%dist" rmdir /s /q "%SCRIPT_DIR%dist"
if exist "%RELEASE_DIR%" rmdir /s /q "%RELEASE_DIR%"

echo [2/5] 正在使用 PyInstaller 进行打包...
.\python\python.exe -m PyInstaller --clean %SPEC_FILE%

if errorlevel 1 (
    echo [错误] 打包过程出错！
    pause
    exit /b 1
)

echo [3/5] 正在组装主发布文件夹...
mkdir "%RELEASE_DIR%"

:: Keiframe.spec 的 onedir 输出固定为 dist\Keiframe。
echo 复制 PyInstaller 输出目录...
xcopy /e /i /y "%SCRIPT_DIR%dist\%PROJECT_NAME%" "%RELEASE_DIR%\"
if errorlevel 1 (
    echo [错误] PyInstaller 输出目录复制失败！
    pause
    exit /b 1
)

:: OCR 资源随主程序发布；memo 目录只发布 background.png。
if exist "%SCRIPT_DIR%resources" (
    echo 正在复制主程序资源（包含 OCR，memo 仅保留 background.png）...
    robocopy "%SCRIPT_DIR%resources" "%RELEASE_DIR%\resources" /E /XD "%MEMO_SOURCE_DIR%" /NFL /NDL /NJH /NJS /NP
    if errorlevel 8 (
        echo [错误] 主程序资源复制失败！
        pause
        exit /b 1
    )
)
mkdir "%RELEASE_DIR%\resources\memo" || (
    echo [错误] 无法创建地图笔记目录！
    pause
    exit /b 1
)
copy /y "%MEMO_SOURCE_DIR%\background.png" "%RELEASE_DIR%\resources\memo\background.png" >nul || (
    echo [错误] 地图笔记背景图复制失败！
    pause
    exit /b 1
)
for %%F in (ch_PP-OCRv5_rec_mobile.onnx ppocrv5_dict.txt SOURCE.txt) do (
    if not exist "%RELEASE_DIR%\resources\ocr\ppocrv5\%%F" (
        echo [错误] 发布目录缺少 PP-OCRv5 资源：%%F
        pause
        exit /b 1
    )
)

:: 复制端口修复脚本
if exist "%SCRIPT_DIR%端口修复.bat" copy /y "%SCRIPT_DIR%端口修复.bat" "%RELEASE_DIR%\"

echo [4/5] 正在以 7z 最高等级压缩发布目录...
pushd "%SCRIPT_DIR%dist"
"%SEVEN_ZIP%" a -t7z -mx=9 "%ARCHIVE_PATH%" "%RELEASE_NAME%"
if errorlevel 1 (
    echo [错误] 7z 压缩失败！
    popd
    pause
    exit /b 1
)
"%SEVEN_ZIP%" t "%ARCHIVE_PATH%"
if errorlevel 1 (
    echo [错误] 7z 压缩包校验失败！
    popd
    pause
    exit /b 1
)
popd

echo [5/5] 打包完成！
echo 最终软件位于: %RELEASE_DIR%
echo 7z 压缩包位于: %ARCHIVE_PATH%
echo ----------------------------------------------------
pause
