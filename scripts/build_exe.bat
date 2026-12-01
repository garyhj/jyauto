@echo off
chcp 65001 >nul
echo [jyauto] 开始本地打包 Windows 单文件可执行程序...

python -m pip install --upgrade pip
pip install -e . pyinstaller

pyinstaller ^
  --noconfirm ^
  --clean ^
  --onefile ^
  --windowed ^
  --uac-admin ^
  --name jyauto ^
  --paths src ^
  --add-data "configs;configs" ^
  --add-data "assets;assets" ^
  src/jyauto/main.py

if %errorlevel% neq 0 (
  echo [ERROR] 打包失败，请检查上方输出。
  pause
  exit /b %errorlevel%
)

echo [OK] 打包完成: dist\jyauto.exe
pause
