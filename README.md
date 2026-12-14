# MBA - Estudo

Páginas semanais de estudo do MBA: seis pílulas por semana, de segunda a sábado, escritas a partir do material do
curso, sem reprodução de material da escola. Site: https://jaimenms.github.io/mba-estudo/

## Como uma semana é publicada

1. O Claude Duet grava a semana em `semanas/<AAAA>-W<nn>/`: um arquivo por pílula (`seg.json` … `sab.json`) e, por
   último, `geral.json`. Sem o `geral.json` a semana está em andamento e não aparece no site.
2. A cada push, o workflow `publicar` (`.github/workflows/publicar.yml`) roda `ferramentas/construir.py`, que confere
   cada semana e monta o site: `<ano>/semana-<nn>.html` (a página) e `<ano>/semana-<nn>.json` (o que o bot do
   Telegram entrega à turma). Se uma semana tiver erro, o job falha, nada é publicado e o resumo do job diz o porquê.
3. O GitHub Pages publica o resultado. As páginas antigas, em `2026/`, entram como estão.

Conferir antes de gravar, no próprio computador: `PALAVRAS_PROIBIDAS=… python3 ferramentas/construir.py --so-conferir`.

## Formato

`semanas/2026-W52/seg.json` (um por dia com pílula):

```json
{
  "dia": "seg",
  "data": "2026-12-21",
  "disciplina": "cultura",
  "disciplina_nome": "Cultura e Mudança Organizacional",
  "parte": 1,
  "material": {"arquivo": "01 - Choosing Strategies for Change.pdf", "drive_id": "…", "unidade": "p.", "pagina_ini": 1, "pagina_fim": 10},
  "titulo": "uma afirmação, não um assunto",
  "resumo": "texto puro, 90 a 200 palavras, termina com a pergunta",
  "pergunta": "a mesma pergunta, sozinha?",
  "complemento_html": "<p>…</p> com pelo menos um <svg> inline, tabela ou <div class=\"esquema\">",
  "tempo_leitura_min": 40,
  "tempo_complemento_min": 20,
  "referencias": [{"texto": "01 - Choosing Strategies for Change.pdf, p. 1-10"}],
  "errata": null
}
```

- `material.unidade` é `"p."` ou `"slides"`. O link para o arquivo no Drive sai do `drive_id`.
- `referencias`: pelo menos uma sem `url` (o material do curso). Fonte externa só dos domínios permitidos em
  `ferramentas/construir.py` (`FONTES`), com `"url"` e `"acesso": "AAAA-MM-DD"`.
- `complemento_html`: sem `<script>`, `<iframe>`, `<style>`, atributos de evento nem imagem externa.
- `errata`: `null` ou `{"texto": "onde estava X, leia Y", "em": "AAAA-MM-DD"}`. O bot manda a errata a quem já
  recebeu a pílula.

`semanas/2026-W52/geral.json` (por último):

```json
{
  "semana": "2026-W52",
  "dias": ["seg", "ter", "qua", "qui", "sex", "sab"],
  "visao_geral": "<p>…</p>",
  "ted": {"titulo": "…", "palestrante": "…", "duracao_min": 13, "link": "https://www.ted.com/talks/<slug>",
          "embed": "https://embed.ted.com/talks/<slug>", "porque": "…", "verificado_em": "AAAA-MM-DD"},
  "aviso_domingo": "opcional: a mensagem de domingo; sem ela, o texto padrão"
}
```

`ted` pode ser `null`. `calendario` (lista de textos, opcional): sem ele a página não tem a parte de atividades do curso. Para TEDx no YouTube, `embed` é `https://www.youtube-nocookie.com/embed/<id>`.

Semana de aulas presenciais: `semanas/2027-W08/presencial.json` no lugar das pílulas:

```json
{"semana": "2027-W08", "fonte": "programação do módulo",
 "dias": [{"data": "2027-02-22", "inicio": "08h30", "fim": "18h", "almoco": "12h30 às 14h", "manha": ["Marketing"], "tarde": ["Marketing"], "obs": "opcional"}]}
```

Um item por dia com aula, do domingo anterior ao sábado da semana. Sem nome de professor: a página é pública.

Iniciativa de um aluno da turma, sem qualquer relação com a FDC.
