@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Estudio IA - instalacao ===
where py >nul 2>nul || (echo Instale o Python 3.11 ou 3.12 em python.org e marque "Add to PATH". & pause & exit /b 1)
where ffmpeg >nul 2>nul || (
  echo Instalando FFmpeg com o winget...
  winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements || (echo Instale o FFmpeg manualmente: https://www.gyan.dev/ffmpeg/builds/ & pause & exit /b 1)
  echo Feche e abra esta janela de novo para o FFmpeg entrar no PATH.
)
if not exist .venv (
  py -3.11 -m venv .venv 2>nul || py -3 -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt || (echo Falha ao instalar dependencias. & pause & exit /b 1)
if not exist config.toml copy config.toml.example config.toml >nul
echo.
echo Testando o motor de video (sem chaves)...
python -m estudio demo --previa || (echo O teste falhou; veja a mensagem acima. & pause & exit /b 1)
echo.
echo Pronto! Agora cadastre as chaves (o valor nao aparece na tela):
echo   iniciar.bat credencial definir openai
echo   iniciar.bat credencial definir pexels
echo   iniciar.bat credencial definir kaggle_token
pause
