@echo off
setlocal
echo ============================================
echo  Sawtivo build
echo  Owner: Faraz Ahmed Shakeel
echo  Coded and developed by Faraz Ahmed Shakeel.
echo  Do not claim work that is not yours.
echo ============================================
where python >nul 2>&1
if errorlevel 1 (
    echo Python was not found on PATH. Install Python 3.12 and try again.
    exit /b 1
)
python -m pip install -r requirements.txt -r requirements-build.txt || exit /b 1
python tools\make_brand.py || exit /b 1
python -c "import sawtivo" || exit /b 1

echo.
echo [1/3] Building the desktop app
python -m PyInstaller --noconsole --onefile --name Sawtivo --icon assets\sawtivo.ico ^
    --add-data "assets;assets" --collect-submodules pynput --noconfirm --clean sawtivo.py || exit /b 1
if not exist dist\Sawtivo.exe (
    echo The app executable was not produced.
    exit /b 1
)

echo.
echo [2/3] Building the setup wizard
python -m PyInstaller --noconsole --onefile --name SawtivoSetup --icon assets\sawtivo.ico ^
    --add-data "dist\Sawtivo.exe;payload" --add-data "assets;assets" ^
    --noconfirm --clean installer.py || exit /b 1
if not exist dist\SawtivoSetup.exe (
    echo The setup executable was not produced.
    exit /b 1
)

echo.
echo [3/3] Done
echo   dist\Sawtivo.exe
echo   dist\SawtivoSetup.exe
endlocal
