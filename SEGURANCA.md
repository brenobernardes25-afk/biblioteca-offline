# Segurança — pendências

Varredura feita em 05/12/2026 com a skill `blindagem-seguranca`
(`python3 .claude/skills/blindagem-seguranca/scripts/varredura.py .`).

## Resultado
- 🔴 Grave: nenhum.
- Chaves/segredos: nada no código nem no Git. O `ferramentas/espelho_r2.py` pede as chaves do R2 na hora, sem
  mostrar nem gravar no repositório. `computador/_Baixador/certificados/cacert.pem` é a lista pública de
  certificados (não é segredo).
- SQL: as consultas montadas com `+` em `computador/App/biblioteca/indice.py` e `ocr_lote.py` colam só texto fixo
  com `?` (`_faixa()` e `FILTRO`); os valores vão como parâmetros. Seguro.

## Para revisar quando mexermos nessas partes
- 🟡 Uso de `innerHTML` com conteúdo montado em JS do app (ex.: `computador/App/static/mapa/mapa.js`,
  catálogo gerado por `computador/_Baixador/instalador/gerar_catalogo.py`). Conferir, ponto a ponto, se todo dado
  que vem de arquivo, busca ou nome de documento passa por função de escape (`esc()`) antes de entrar no HTML.
  Risco baixo (o app roda local, sem login nem dados de outras pessoas), mas um PDF ou nome de arquivo com
  `<script>` poderia rodar código na página. Ainda não revisado item a item.
