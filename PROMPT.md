# Prompt de execução

## Objetivo

Bot pessoal que procura anúncios no CustoJusto e no AutoUncle (motas, carros, casas, terrenos, outras coisas), calcula o preço normal de mercado (mediana) de cada procura e avisa por Telegram quando aparece algo bem abaixo desse preço. Corre de graça no GitHub Actions (acordado de 15 em 15 min por um Worker do Cloudflare) com uma página no GitHub Pages para gerir regras e procuras.

## Fonte

- Pasta do projeto: `C:\Projetos de AI\Caçador de Oportunidades\`
- `CLAUDE.md` tem o contexto completo e as decisões do utilizador a respeitar.

## Estado atual

- Já publicado e a correr sozinho (GitHub Actions + Worker do Cloudflare).
- Base do Drive ligada (2026-11-07): lê CSVs de uma pasta partilhada do Google Drive para as famílias/localidades que o utilizador escolher.
- Responder sempre em português de Portugal; o utilizador não é programador — confirmar antes de ações irreversíveis.

## O que fazer agora

1. Ler `CLAUDE.md` (contexto, decisões do utilizador e estrutura) antes de qualquer alteração.
2. Testar localmente antes de publicar:
   ```
   pip install -r requirements.txt
   python -m unittest discover -s tests -t .
   python -m bot --sem-avisos          # correr sem enviar alertas, para testar
   ```
3. Confirmar que o GitHub Actions (`cacador.yml`) continua a correr sem erros.
4. Abrir a página (`docs/index.html` publicada) e confirmar que as regras e procuras ainda fazem sentido.
5. Nunca descartar anúncios com problemas automaticamente — só vão para "A rever"; e nunca desenvolver recolha de notícias aqui (fica no Agregador de Notícias).
