#!/usr/bin/env bash
# Prepara uma máquina Ubuntu nova da Oracle Cloud (VM.Standard.A1.Flex, ARM)
# e instala o OpenClaw. Rode dentro da máquina, depois de entrar pelo SSH:
#
#   bash preparar-servidor.sh
#
# O script pode ser rodado de novo sem problema.
set -euo pipefail

echo "==> Atualizando o sistema (pode levar alguns minutos)..."
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y curl git ca-certificates unattended-upgrades

echo "==> Ajustando o fuso horário para São Paulo..."
sudo timedatectl set-timezone America/Sao_Paulo

echo "==> Ativando atualizações de segurança automáticas..."
sudo dpkg-reconfigure -f noninteractive unattended-upgrades

# O OpenClaw só faz conexões de saída (Telegram, WhatsApp, IA), então
# nenhuma porta precisa ser aberta. O painel fica acessível só pela própria
# máquina e você chega nele por um túnel SSH (veja o guia).

if command -v openclaw >/dev/null 2>&1; then
  echo "==> OpenClaw já está instalado: $(openclaw --version 2>/dev/null || echo 'versão desconhecida')"
  echo "    Para configurar de novo: openclaw onboard --install-daemon"
else
  echo "==> Instalando o OpenClaw (o assistente de configuração abre em seguida)..."
  curl -fsSL https://openclaw.ai/install.sh | bash
fi

echo
echo "Pronto. Para conferir se está rodando: openclaw gateway status"
