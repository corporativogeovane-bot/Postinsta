# Estúdio IA — vídeos originais com IA

Projeto independente (não altera nenhum outro programa). Roda no seu PC com Windows; a GPU do
Kaggle é usada só para a narração com Chatterbox (e, depois, imagens de IA).

## O que já funciona (testado)

| Parte | Situação |
|---|---|
| Motor de cenas feitas em código (gráficos, contadores, rankings, linha do tempo, comparações, texto animado) | ✅ testado nos formatos 9:16, 16:9 e 1:1 |
| Legendas palavra por palavra sincronizadas com a voz | ✅ |
| Música e efeitos sonoros gerados pelo programa (sem direitos autorais de terceiros), abaixar música quando há voz, volume final -14 LUFS | ✅ |
| Roteiro, pesquisa com fontes, revisão e tradução pela OpenAI (respostas em JSON com esquema) | ✅ com testes simulados — falta testar com sua chave |
| Controle de gastos e tokens por dia e por projeto | ✅ |
| Histórico de temas para não repetir assunto | ✅ |
| Fila do Kaggle (enviar, acompanhar, baixar, retomar, conferir a cota oficial de GPU) | ✅ com testes simulados — falta testar com seu token |
| Narração Chatterbox em lote no Kaggle, com reserva Edge TTS | ✅ com testes simulados |
| Mídia do Pexels, Pixabay e pasta própria com registro de licença e sem repetição | ✅ com testes simulados |
| Prévia antes do vídeo final, aprovação humana, controle de qualidade | ✅ |
| Pasta pronta para publicar (vídeo, legendas, título, descrição, hashtags, fontes e licenças, capa) | ✅ |
| Interface gráfica (abas) | ⏳ próxima etapa |
| Imagens e vídeos de IA no Kaggle, tendências do YouTube | ⏳ depois |

## Instalação no Windows

1. Instale o **Python 3.11** (python.org, marque *Add python.exe to PATH*).
2. Dê dois cliques em `instalar.bat`. Ele instala o FFmpeg (via winget), as dependências e gera um vídeo de teste em `projetos\demo_9x16\previa.mp4`.
3. Cadastre as chaves. O valor fica no Gerenciador de Credenciais do Windows, nunca em arquivo:
   ```
   iniciar.bat credencial definir openai
   iniciar.bat credencial definir pexels
   iniciar.bat credencial definir pixabay
   iniciar.bat credencial definir kaggle_token
   iniciar.bat credencial estado
   ```
4. Copie `config.toml.example` para `config.toml` (o instalador já faz) e preencha os preços do modelo para o controle de custos.

Não precisa de CUDA nem de placa NVIDIA. A RX 580 é usada para codificar o vídeo (AMD AMF) quando disponível; se não der, o programa usa a CPU sozinho.

## Uso

```
iniciar.bat temas --perfil exemplo_financas              (sugere temas inéditos)
iniciar.bat novo --perfil exemplo_financas --tema "Juros compostos em 30 anos"
   -> para na prévia: projetos\<pasta>\previa.mp4
iniciar.bat aprovar projetos\<pasta>                     (gera o final e a pasta publicar\)
iniciar.bat repetir projetos\<pasta> roteiro             (refaz a partir de uma etapa)
iniciar.bat idioma projetos\<pasta> en es                (versões em outros idiomas)
iniciar.bat novo --perfil exemplo_financas --tema "..." --audio minha_voz.mp3   (narração própria)
iniciar.bat lote --perfil exemplo_financas --quantidade 3
iniciar.bat kaggle cota | kaggle fila | kaggle retomar
iniciar.bat custos
iniciar.bat voz adicionar voz.wav --nome narrador --dono "Fulano" --autorizacao "termo assinado em 10/12/2026"
```

Etapas de cada projeto: pesquisa → roteiro → revisão → narração → alinhamento → mídia → prévia →
(aprovação) → final → qualidade → exportar. Tudo fica salvo; se cair a luz, `continuar` retoma.

## Narração com Chatterbox no Kaggle

O programa cria um dataset **privado** com o texto, envia o script `kaggle_notebooks/chatterbox_lote.py`
como notebook privado com GPU T4, acompanha a execução e baixa os áudios. Antes de enviar, confere a
cota semanal oficial de GPU e respeita uma reserva (padrão 2 h). Não há nenhum mecanismo para contornar
cotas ou limites. Se o Kaggle falhar, a narração usa Edge TTS e o motivo fica registrado no projeto.

Vozes clonadas só com autorização: `vozes/` guarda cada voz com o registro de quem autorizou.

## Perfis e nichos

- Nichos: `estudio/dados/nichos/*.yaml` (14 prontos). Para criar outro, copie um arquivo e edite — sem mexer em código.
- Perfis de canal: `estudio/dados/perfis/` ou `perfis/` na pasta do projeto (nome do canal, nicho, idioma, voz, cores, formatos, limite de gasto).

## Segurança

- Chaves: variável de ambiente → Gerenciador de Credenciais do Windows (`keyring`) → `.env` (último recurso, ignorado pelo git). Mensagens de erro mascaram as chaves.
- Nada é publicado automaticamente: todo vídeo passa por prévia e aprovação.
- A trilha musical que vem com o MoneyPrinterTurbo **não** é usada (veja `docs/AUDITORIA.md`).

## Testes

```
.venv\Scripts\python -m pytest -q
```
Resultado atual: veja `docs/AUDITORIA.md`.
