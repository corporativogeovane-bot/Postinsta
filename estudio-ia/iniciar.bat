@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (echo Rode instalar.bat primeiro. & pause & exit /b 1)
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
if "%~1"=="" (
  python -m estudio --help
  echo.
  echo Exemplo: iniciar.bat novo --perfil exemplo_financas --tema "Juros compostos em 30 anos"
  cmd /k
) else (
  python -m estudio %*
)
