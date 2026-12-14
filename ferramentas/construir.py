#!/usr/bin/env python3
"""Monta o site do MBA - Estudo a partir de semanas/<AAAA>-W<nn>/ e confere cada semana antes de publicar.

Roda no GitHub Actions (.github/workflows/publicar.yml) a cada push; só biblioteca padrão.

Entrada, escrita pelo Claude Duet (o formato está em LEIAME.md):
  semanas/<semana>/<dia>.json     uma pílula por dia (seg … sab)
  semanas/<semana>/geral.json     visão geral, TED, calendário e a lista "dias"; gravado por último: sem ele
                                  a semana está em andamento e não é publicada
  semanas/<semana>/presencial.json  semana de aulas presenciais (no lugar das pílulas)

Saída (--saida, padrão _site): o repositório como está (páginas antigas em 2026/…) mais, para cada semana
completa, <ano>/semana-<nn>.html (a página) e <ano>/semana-<nn>.json (o que o mba-jungle-bot entrega no
Telegram, contrato versão 1), e o index.html refeito.

Uma semana completa com erro faz o build falhar: nada é publicado e o site continua como estava.
Variáveis: PALAVRAS_PROIBIDAS (obrigatória; nomes que nunca entram na página, separados por vírgula),
FONTES_PERMITIDAS (opcional; senão a lista abaixo), GITHUB_STEP_SUMMARY (resumo do build no GitHub).
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
from urllib.parse import urlparse

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_URL = "https://jaimenms.github.io/mba-estudo"
DIAS = ["seg", "ter", "qua", "qui", "sex", "sab"]
DIA_NOME = {"seg": "Segunda", "ter": "Terça", "qua": "Quarta", "qui": "Quinta", "sex": "Sexta", "sab": "Sábado"}
DIA_SEMANA = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro"]
FONTES = ("valor.globo.com,exame.com,hbrbr.com.br,fgv.br,insper.edu.br,endeavor.org.br,sebrae.com.br,ibgc.org.br,"
          "hbr.org,sloanreview.mit.edu,mckinsey.com,investopedia.com,corporatefinanceinstitute.com,ft.com,economist.com")
MIN_COMPLEMENTO = 20
FORA_DA_SAIDA = {".git", ".github", "ferramentas", "semanas", "_site", "LEIAME.md", "README.md"}


class Erro(Exception):
    pass


# ----------------------------------------------------------------------------- datas

def parse_semana(s):
    m = re.fullmatch(r"(\d{4})-W(\d{2})", s)
    if not m:
        raise Erro(f"nome de pasta inválido: {s} (esperado AAAA-Wnn)")
    y, w = int(m.group(1)), int(m.group(2))
    try:
        dt.date.fromisocalendar(y, w, 1)
    except ValueError:
        raise Erro(f"semana inexistente: {s}")
    return y, w


def segunda(y, w):
    return dt.date.fromisocalendar(y, w, 1)


def data_do_dia(y, w, dia):
    return segunda(y, w) + dt.timedelta(days=DIAS.index(dia))


def fmt_data(d):
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def url_pagina(y, w):
    return f"{BASE_URL}/{y}/semana-{w:02d}.html"


def drive_url(drive_id):
    return f"https://drive.google.com/file/d/{drive_id}/view?usp=sharing"


def quando(pasta, arquivo=None, primeiro=False):
    """Data do commit (ISO) do arquivo ou da pasta: o primeiro que o criou ou o último que mexeu. Sem git: agora."""
    alvo = os.path.join(pasta, arquivo) if arquivo else pasta
    args = ["git", "-C", RAIZ, "log", "--format=%cI"] + (["--diff-filter=A"] if primeiro else ["-1"]) + ["--", alvo]
    try:
        saida = subprocess.run(args, capture_output=True, text=True, check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        saida = []
    if saida:
        return dt.datetime.fromisoformat((saida[-1] if primeiro else saida[0]).replace("Z", "+00:00")).astimezone(TZ).replace(microsecond=0).isoformat()
    return dt.datetime.now(TZ).replace(microsecond=0).isoformat()


def tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/Sao_Paulo")
    except Exception:
        return dt.timezone(dt.timedelta(hours=-3), "-03")


TZ = tz()


# ----------------------------------------------------------------------------- conferências

def ler(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            texto = f.read().strip()
    except OSError as e:
        raise Erro(f"{os.path.basename(path)}: não consegui ler ({e})")
    texto = re.sub(r"\A```[a-zA-Z]*\s*|\s*```\Z", "", texto)
    try:
        obj = json.loads(texto)
    except ValueError as e:
        raise Erro(f"{os.path.basename(path)} não é JSON válido: {e}")
    if not isinstance(obj, dict):
        raise Erro(f"{os.path.basename(path)}: esperava um objeto JSON")
    return obj


def proibidas():
    lista = [p.strip() for p in os.environ.get("PALAVRAS_PROIBIDAS", "").split(",") if p.strip()]
    if not lista:
        raise Erro("PALAVRAS_PROIBIDAS não definida (segredo do repositório). Sem ela nada é publicado.")
    return re.compile(r"\b(" + "|".join(re.escape(p) for p in lista) + r")\b", re.I)


def host_permitido(url):
    host = (urlparse(url).hostname or "").lower()
    permitidos = [h.strip().lower() for h in os.environ.get("FONTES_PERMITIDAS", FONTES).split(",") if h.strip()]
    return any(host == h or host.endswith("." + h) for h in permitidos)


def texto_obrigatorio(x, campo, onde):
    v = x.get(campo)
    if not isinstance(v, str) or not v.strip():
        raise Erro(f"{onde}: campo obrigatório vazio ou não é texto: {campo}")
    return v.strip()


def inteiro(x, campo, onde, minimo=0):
    v = x.get(campo)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v or v < minimo:
        raise Erro(f"{onde}: {campo} tem de ser um número inteiro >= {minimo}")
    return int(v)


def conferir_html(h, onde):
    baixo = h.lower()
    for proibido in ("<script", "javascript:", "<iframe", "<object", "<embed", "<link", "<meta", "<style", "<form"):
        if proibido in baixo:
            raise Erro(f"{onde}: o HTML não pode ter {proibido}")
    if re.search(r"\son[a-z]+\s*=", baixo):
        raise Erro(f"{onde}: o HTML não pode ter atributo de evento (onclick=…)")
    if re.search(r"<img[^>]+src\s*=\s*[\"']?(https?:)?//", baixo):
        raise Erro(f"{onde}: o HTML não pode ter imagem externa")


def conferir_errata(e, onde):
    if e in (None, "", {}):
        return None
    if not isinstance(e, dict):
        raise Erro(f'{onde}: "errata" tem de ser {{"texto": "...", "em": "AAAA-MM-DD"}} ou null')
    texto = texto_obrigatorio(e, "texto", onde + " (errata)")
    try:
        em = dt.date.fromisoformat(str(e.get("em"))[:10])
    except ValueError:
        raise Erro(f'{onde}: errata sem data válida em "em" (AAAA-MM-DD)')
    return {"texto": texto, "em": em.isoformat()}


def conferir_pilula(y, w, dia, x, avisos):
    onde = f"{dia}.json"
    if x.get("dia") not in (None, dia):
        raise Erro(f'{onde}: "dia" diz {x.get("dia")!r}')
    data = data_do_dia(y, w, dia).isoformat()
    if x.get("data") not in (None, data):
        raise Erro(f'{onde}: "data" diz {x.get("data")!r}; a {DIA_NOME[dia].lower()} desta semana é {data}')
    out = {"dia": dia, "data": data}
    out["disciplina"] = texto_obrigatorio(x, "disciplina", onde)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", out["disciplina"]):
        raise Erro(f'{onde}: "disciplina" é o id (minúsculas e hífens), por exemplo financas-avancadas')
    out["disciplina_nome"] = texto_obrigatorio(x, "disciplina_nome", onde)
    m = x.get("material")
    if not isinstance(m, dict):
        raise Erro(f'{onde}: falta "material" ({{"arquivo", "drive_id", "unidade", "pagina_ini", "pagina_fim"}})')
    arquivo = texto_obrigatorio(m, "arquivo", onde + " (material)")
    drive_id = texto_obrigatorio(m, "drive_id", onde + " (material)")
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,}", drive_id):
        raise Erro(f"{onde}: material.drive_id inválido: {drive_id!r}")
    unidade = m.get("unidade") or "p."
    if unidade not in ("p.", "slides"):
        raise Erro(f'{onde}: material.unidade é "p." ou "slides"')
    ini, fim = inteiro(m, "pagina_ini", onde + " (material)", 1), inteiro(m, "pagina_fim", onde + " (material)", 1)
    if fim < ini:
        raise Erro(f"{onde}: material.pagina_fim antes de pagina_ini")
    out["referencia_curta"] = f"{arquivo}, {unidade} {ini}-{fim}" if ini != fim else f"{arquivo}, {unidade} {ini}"
    out["material_url"] = drive_url(drive_id)
    out["arquivo"] = arquivo
    out["parte"] = x.get("parte") if isinstance(x.get("parte"), int) and not isinstance(x.get("parte"), bool) else None
    out["titulo"] = texto_obrigatorio(x, "titulo", onde)
    out["resumo"] = texto_obrigatorio(x, "resumo", onde)
    out["pergunta"] = texto_obrigatorio(x, "pergunta", onde)
    if not out["pergunta"].endswith("?"):
        raise Erro(f"{onde}: a pergunta tem de terminar com '?'")
    out["complemento_html"] = texto_obrigatorio(x, "complemento_html", onde)
    conferir_html(out["complemento_html"], onde + " (complemento_html)")
    out["tempo_leitura_min"] = inteiro(x, "tempo_leitura_min", onde, 1)
    out["tempo_complemento_min"] = inteiro(x, "tempo_complemento_min", onde, 1)
    refs = x.get("referencias")
    if not isinstance(refs, list) or not refs:
        raise Erro(f"{onde}: referencias vazia")
    tem_material = False
    for ref in refs:
        if not isinstance(ref, dict) or not isinstance(ref.get("texto"), str) or not ref["texto"].strip():
            raise Erro(f"{onde}: referência inválida: {ref!r}")
        if ref.get("url"):
            if not host_permitido(ref["url"]):
                raise Erro(f"{onde}: fonte externa fora da lista de fontes permitidas: {ref['url']}")
            if not ref.get("acesso"):
                raise Erro(f"{onde}: referência externa sem data de acesso: {ref['url']}")
        else:
            tem_material = True
    if not tem_material:
        raise Erro(f"{onde}: nenhuma referência ao material do curso ({out['referencia_curta']})")
    out["referencias"] = refs
    out["errata"] = conferir_errata(x.get("errata"), onde)
    palavras = len(out["resumo"].split())
    if not 60 <= palavras <= 260:
        avisos.append(f"{dia}: resumo com {palavras} palavras (alvo: 90 a 200)")
    h = out["complemento_html"]
    if "<svg" not in h and 'class="esquema"' not in h and "<table" not in h:
        avisos.append(f"{dia}: complemento sem gráfico, esquema ou tabela")
    if out["tempo_complemento_min"] < MIN_COMPLEMENTO - 5:
        avisos.append(f"{dia}: complemento estimado em {out['tempo_complemento_min']} min (mínimo {MIN_COMPLEMENTO})")
    return out


def conferir_ted(ted):
    if ted in (None, {}, ""):
        return None
    if not isinstance(ted, dict):
        raise Erro('geral.json: "ted" tem de ser um objeto ou null')
    for campo in ("titulo", "palestrante", "link", "embed", "porque", "verificado_em"):
        texto_obrigatorio(ted, campo, "geral.json (ted)")
    inteiro(ted, "duracao_min", "geral.json (ted)", 1)
    if (urlparse(ted["link"]).hostname or "").lower() not in ("www.ted.com", "ted.com", "www.youtube.com", "youtube.com", "youtu.be"):
        raise Erro(f"geral.json: ted.link tem de ser em ted.com ou YouTube: {ted['link']}")
    if (urlparse(ted["embed"]).hostname or "").lower() not in ("embed.ted.com", "www.youtube-nocookie.com"):
        raise Erro(f"geral.json: ted.embed tem de ser embed.ted.com/talks/<slug> ou www.youtube-nocookie.com/embed/<id>: {ted['embed']}")
    return ted


# ----------------------------------------------------------------------------- página

def esc(s):
    return html.escape(str(s), quote=True)


def nl2p(texto):
    paras = [p.strip() for p in re.split(r"\n\s*\n", texto.strip()) if p.strip()]
    return "\n".join("<p>" + esc(p).replace("\n", "<br>") + "</p>" for p in paras)


def render(tpl, **campos):
    out = tpl
    for k, v in campos.items():
        out = out.replace("{{" + k + "}}", v)
    resto = re.findall(r"{{(\w+)}}", out)
    if resto:
        raise Erro("modelo com campos não preenchidos: " + ", ".join(sorted(set(resto))))
    return out


def ref_html(ref, mapa):
    if ref.get("url"):
        return f'<li>{esc(ref["texto"])} — <a href="{esc(ref["url"])}" rel="noopener">{esc(ref["url"])}</a> (acesso em {esc(ref["acesso"])})</li>'
    for nome, url in sorted(mapa.items(), key=lambda kv: -len(kv[0])):
        if ref["texto"].startswith(nome):
            return f'<li><a href="{esc(url)}" rel="noopener">{esc(ref["texto"])}</a></li>'
    return f'<li>{esc(ref["texto"])}</li>'


def aviso_domingo(w, nomes, ted):
    lista = nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]
    s = f"O plano de estudos da semana {w:02d} está no ar: {lista}."
    if ted:
        s += f" TED da semana: {ted['titulo']} ({ted['palestrante']}, {int(ted['duracao_min'])} min)."
    return s


def semana_de_estudo(y, w, pasta, avisos):
    sem = f"{y}-W{w:02d}"
    geral = ler(os.path.join(pasta, "geral.json"))
    if geral.get("semana") not in (None, sem):
        raise Erro(f'geral.json: "semana" diz {geral.get("semana")!r}, a pasta é {sem}')
    dias = geral.get("dias")
    if not isinstance(dias, list) or not dias or any(d not in DIAS for d in dias) or len(set(dias)) != len(dias):
        raise Erro('geral.json: "dias" tem de listar os dias com pílula, por exemplo ["seg", "ter", "qua", "qui", "sex", "sab"]')
    dias = [d for d in DIAS if d in dias]
    faltam = [d for d in dias if not os.path.exists(os.path.join(pasta, d + ".json"))]
    if faltam:
        raise Erro("geral.json lista dias sem arquivo: " + ", ".join(f"{d}.json" for d in faltam))
    sobram = [d for d in DIAS if d not in dias and os.path.exists(os.path.join(pasta, d + ".json"))]
    if sobram:
        avisos.append("arquivos fora de \"dias\" (ignorados): " + ", ".join(f"{d}.json" for d in sobram))
    visao = texto_obrigatorio(geral, "visao_geral", "geral.json")
    conferir_html(visao, "geral.json (visao_geral)")
    ted = conferir_ted(geral.get("ted"))
    cal = geral.get("calendario") or []
    if not isinstance(cal, list) or not all(isinstance(c, str) for c in cal):
        raise Erro('geral.json: "calendario" é uma lista de textos')
    pilulas = []
    for dia in dias:
        try:
            pilulas.append(conferir_pilula(y, w, dia, ler(os.path.join(pasta, dia + ".json")), avisos))
        except Erro:
            raise
        except Exception as e:   # tipo inesperado num campo: erro da semana, não do build
            raise Erro(f"{dia}.json: campo com tipo inesperado ({type(e).__name__}: {e})")
    gerado_em = quando(pasta, "geral.json", primeiro=True)
    corrigido_em = quando(pasta)
    nomes = list(dict.fromkeys(p["disciplina_nome"] for p in pilulas))
    aviso = (geral.get("aviso_domingo") or aviso_domingo(w, nomes, ted)).strip()
    with open(os.path.join(RAIZ, "ferramentas", "modelo-semana.html"), encoding="utf-8") as f:
        tpl = f.read()
    pagina = montar_pagina(y, w, pilulas, visao, ted, cal, gerado_em, tpl)
    contrato = {"versao": 1, "semana": sem, "gerado_em": gerado_em, "pagina": url_pagina(y, w),
                "disciplinas": list(dict.fromkeys(p["disciplina"] for p in pilulas)), "aviso_domingo": aviso, "ted": ted,
                "pilulas": [{"dia": p["dia"], "data": p["data"], "disciplina": p["disciplina"], "disciplina_nome": p["disciplina_nome"],
                             "titulo": p["titulo"], "resumo": resumo_com_pergunta(p), "referencia_curta": p["referencia_curta"],
                             "link": f"{url_pagina(y, w)}#{p['dia']}", "material_url": p["material_url"],
                             "tempo_leitura_min": p["tempo_leitura_min"], "tempo_complemento_min": p["tempo_complemento_min"],
                             "errata": p["errata"]} for p in pilulas]}
    if corrigido_em > gerado_em:
        contrato["corrigido_em"] = corrigido_em
    return pagina, contrato, [f"{p['dia']} {p['disciplina_nome']}: {p['titulo']}" for p in pilulas]


def resumo_com_pergunta(p):
    resumo = p["resumo"]
    ultima = resumo.splitlines()[-1].strip() if resumo else ""
    if p["pergunta"] not in resumo and not ultima.endswith("?"):
        resumo += "\n\n" + p["pergunta"]
    return resumo


def montar_pagina(y, w, pilulas, visao, ted, cal, gerado_em, tpl):
    sem = f"{y}-W{w:02d}"
    mapa = {p["arquivo"]: p["material_url"] for p in pilulas}
    titulo = f"MBA - Estudo - Semana {w:02d}/{y}"
    seg, sab = segunda(y, w), segunda(y, w) + dt.timedelta(days=5)
    nomes = list(dict.fromkeys(p["disciplina_nome"] for p in pilulas))
    total_min = sum(p["tempo_leitura_min"] + p["tempo_complemento_min"] for p in pilulas)
    nav = " · ".join(f'<a href="#{p["dia"]}">{DIA_NOME[p["dia"]][:3]}</a>' for p in pilulas)
    linhas = "".join(
        f'<tr><td><a href="#{p["dia"]}">{DIA_NOME[p["dia"]]}</a></td><td>{esc(fmt_data(dt.date.fromisoformat(p["data"]))[:5])}</td>'
        f'<td>{esc(p["disciplina_nome"])}</td><td>{esc(p["titulo"])}</td><td class="num">{p["tempo_leitura_min"] + p["tempo_complemento_min"]} min</td></tr>'
        for p in pilulas)
    cal_html = ("<ul>" + "".join(f"<li>{esc(c)}</li>" for c in cal) + "</ul>") if cal else "<p>Nada marcado no calendário do curso para as próximas quatro semanas.</p>"
    if ted:
        ted_html = (f'<h2>TED da semana</h2><p class="ted-titulo">{esc(ted["titulo"])}</p>'
                    f'<p class="meta">{esc(ted["palestrante"])} · {int(ted["duracao_min"])} min</p>'
                    f'<div class="video"><iframe src="{esc(ted["embed"])}" title="{esc(ted["titulo"])}" loading="lazy" allowfullscreen referrerpolicy="no-referrer"></iframe></div>'
                    f'<p><a href="{esc(ted["link"])}" rel="noopener">{esc(ted["link"])}</a></p>'
                    f'{nl2p(ted["porque"])}')
    else:
        ted_html = "<h2>TED da semana</h2><p>Sem TED esta semana.</p>"
    secoes = []
    for p in pilulas:
        dia = p["dia"]
        refs = "".join(ref_html(ref, mapa) for ref in p["referencias"])
        ler_html = (f'<a href="{esc(p["material_url"])}" rel="noopener">{esc(p["referencia_curta"])}</a> '
                    '<span class="tempo">(abre o arquivo no Drive)</span>')
        errata = ""
        if p["errata"]:
            errata = (f'<div class="errata"><strong>Errata ({esc(fmt_data(dt.date.fromisoformat(p["errata"]["em"])))})</strong>'
                      f'{nl2p(p["errata"]["texto"])}</div>')
        parte = f' · parte {p["parte"]}' if p["parte"] else ""
        secoes.append(f'''<section id="{dia}" class="pilula">
<p class="meta">{DIA_NOME[dia]}, {esc(fmt_data(dt.date.fromisoformat(p["data"])))} · {esc(p["disciplina_nome"])}{parte}</p>
<h2>{esc(p["titulo"])}</h2>
<div class="resumo">{nl2p(p["resumo"])}</div>
{errata}
<h3>O que ler <span class="tempo">≈ {p["tempo_leitura_min"]} min</span></h3>
<p>{ler_html}</p>
<h3>O que entender <span class="tempo">≈ {p["tempo_complemento_min"]} min</span></h3>
<div class="complemento">
{p["complemento_html"]}
</div>
<div class="pergunta"><h3>A pergunta sem resposta</h3><p>{esc(p["pergunta"])}</p></div>
<h3>Referências</h3>
<ul class="refs">{refs}</ul>
</section>''')
    por_disc = {}
    for p in pilulas:
        por_disc.setdefault(p["disciplina_nome"], []).extend(p["referencias"])
    refs_html = ""
    for nome, refs in por_disc.items():
        vistas, itens = set(), []
        for ref in refs:
            chave = (ref["texto"], ref.get("url"))
            if chave not in vistas:
                vistas.add(chave)
                itens.append(ref_html(ref, mapa))
        refs_html += f"<h3>{esc(nome)}</h3><ul class=\"refs\">{''.join(itens)}</ul>"
    return render(tpl, titulo=esc(titulo), semana=sem, disciplinas=esc(", ".join(nomes)), gerado_em=esc(gerado_em),
                  periodo=esc(f"{fmt_data(seg)} a {fmt_data(sab)}"), horas=f"{total_min / 60:.1f}".replace(".", ","),
                  nav=nav, visao_geral=visao, tabela=linhas, calendario=cal_html, ted=ted_html,
                  pilulas="\n".join(secoes), referencias=refs_html,
                  gerado_em_fmt=esc(fmt_data(dt.datetime.fromisoformat(gerado_em).date())))


# ----------------------------------------------------------------------------- semana presencial

PRESENCIAL_TPL = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="mba-semana" content="{{semana}}">
<meta name="mba-disciplinas" content="{{disciplinas}}">
<meta name="mba-periodo" content="{{periodo}}">
<meta name="mba-gerado" content="{{gerado_em}}">
<title>{{titulo}}</title>
<style>
:root{color-scheme:light dark}
body{margin:0;padding:24px 16px 56px;font:17px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:#111;background:#fff}
main{max-width:720px;margin:0 auto}
h1{font-size:1.6rem;line-height:1.25;margin:0 0 6px}
h2{font-size:1.35rem;line-height:1.3;margin:0 0 12px}
p{margin:0 0 12px}
a{color:#0645ad}
.meta{color:#555;font-size:.95rem;margin-bottom:8px}
section{padding:24px 0;border-top:1px solid #ddd}
table{border-collapse:collapse;width:100%;font-size:.95rem;margin:12px 0}
th,td{text-align:left;padding:6px 8px 6px 0;border-bottom:1px solid #e5e5e5;vertical-align:top}
td.num{white-space:nowrap}
footer{margin-top:40px;padding-top:16px;border-top:1px solid #ddd;color:#555;font-size:.9rem}
footer p{margin:0 0 8px}
@media (prefers-color-scheme: dark){body{background:#111;color:#eee}a{color:#8ab4f8}.meta,footer{color:#bbb}section,footer{border-color:#333}th,td{border-color:#2a2a2a}}
</style>
</head>
<body>
<main>
<h1>{{titulo}}</h1>
<p class="meta">{{periodo}} · {{disciplinas}}</p>
<section id="semana">
<h2>Semana de aulas presenciais</h2>
<p>Nesta semana não há pílulas de estudo nem TED: a turma está em aula. Abaixo, a programação de cada dia, com os horários de início e de encerramento.</p>
<table>
<thead><tr><th>Dia</th><th>Horário</th><th>Manhã</th><th>Almoço</th><th>Tarde</th></tr></thead>
<tbody>{{tabela}}</tbody>
</table>
</section>
{{dias}}
<footer><p>Gerado em {{gerado_em_fmt}} a partir da programação do módulo divulgada à turma.</p><p>Iniciativa de um aluno da turma, sem qualquer relação com a FDC. Horários podem mudar: vale sempre a programação oficial da escola.</p></footer>
</main>
</body>
</html>
"""


def lista_e(nomes):
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


def atividades(x):
    return list(dict.fromkeys(list(x.get("manha") or []) + list(x.get("tarde") or [])))


def resumo_presencial(x):
    linhas = ["Hoje é dia de aula presencial: não há pílula de estudo.", "", f"Início: {x['inicio']}"]
    if x.get("manha"):
        linhas.append("Manhã: " + "; ".join(x["manha"]))
    if x.get("almoco"):
        linhas.append(f"Almoço: {x['almoco']}")
    if x.get("tarde"):
        linhas.append("Tarde: " + "; ".join(x["tarde"]))
    linhas.append(f"Encerramento: {x['fim']}")
    if x.get("obs"):
        linhas += ["", x["obs"]]
    return "\n".join(linhas)


def semana_presencial(y, w, pasta, avisos):
    sem = f"{y}-W{w:02d}"
    prog = ler(os.path.join(pasta, "presencial.json"))
    if prog.get("semana") not in (None, sem):
        raise Erro(f'presencial.json: "semana" diz {prog.get("semana")!r}, a pasta é {sem}')
    if not isinstance(prog.get("dias"), list) or not prog["dias"]:
        raise Erro("presencial.json: sem dias")
    domingo = segunda(y, w) - dt.timedelta(days=1)
    ini, fim = domingo, segunda(y, w) + dt.timedelta(days=5)
    por_data = {}
    for x in prog["dias"]:
        if not isinstance(x, dict):
            raise Erro("presencial.json: cada dia é um objeto")
        try:
            d0 = dt.date.fromisoformat(str(x.get("data")))
        except ValueError:
            raise Erro(f"presencial.json: data inválida: {x.get('data')!r}")
        if not ini <= d0 <= fim:
            raise Erro(f"presencial.json: {d0} está fora de {sem} ({ini} a {fim})")
        if d0 in por_data:
            raise Erro(f"presencial.json: dia repetido: {d0}")
        for campo in ("inicio", "fim"):
            texto_obrigatorio(x, campo, f"presencial.json ({d0})")
        for campo in ("manha", "tarde"):
            if x.get(campo) is not None and (not isinstance(x[campo], list) or not all(isinstance(a, str) for a in x[campo])):
                raise Erro(f'presencial.json ({d0}): "{campo}" é uma lista de textos')
        if not (x.get("manha") or x.get("tarde")):
            raise Erro(f"presencial.json ({d0}): sem atividade de manhã nem de tarde")
        por_data[d0] = x
    datas = sorted(por_data)
    nomes = list(dict.fromkeys(n for d0 in datas for n in atividades(por_data[d0])))
    linha = lambda d0, x: f"{DIA_SEMANA[d0.weekday()][:3]} {fmt_data(d0)[:5]}, {x['inicio']} às {x['fim']}: {lista_e(atividades(x))}"
    aviso = (prog.get("aviso_domingo") or
             (f"Semana {w:02d} é de aulas presenciais ({fmt_data(datas[0])[:5]} a {fmt_data(datas[-1])[:5]}): não há pílulas de estudo. "
              "Em cada dia de aula, a mensagem do dia traz a programação com início e encerramento.\n\n"
              + "\n".join(linha(d0, por_data[d0]) for d0 in datas))).strip()
    gerado_em = quando(pasta, "presencial.json", primeiro=True)
    pilulas = []
    for dia, d0 in ([("dom", domingo)] if domingo in por_data else []) + [(dia, data_do_dia(y, w, dia)) for dia in DIAS]:
        x = por_data.get(d0)
        base = {"dia": dia, "data": d0.isoformat(), "tipo": "presencial", "disciplina": "presencial", "link": f"{url_pagina(y, w)}#{dia}",
                "material_url": None, "tempo_leitura_min": 0, "tempo_complemento_min": 0, "errata": None}
        if x:
            base.update({"disciplina_nome": lista_e(atividades(x)), "titulo": f"Aula presencial: {lista_e(atividades(x))}, das {x['inicio']} às {x['fim']}",
                         "resumo": resumo_presencial(x), "referencia_curta": "Programação do módulo presencial",
                         "inicio": x["inicio"], "fim": x["fim"], "almoco": x.get("almoco")})
        else:
            base.update({"disciplina_nome": "Sem aula", "titulo": "Hoje não há aula nem pílula de estudo",
                         "resumo": "Hoje não há aula presencial nem pílula de estudo. As pílulas voltam depois do módulo presencial.",
                         "referencia_curta": "Programação do módulo presencial", "inicio": None, "fim": None, "almoco": None})
        pilulas.append(base)
    por_dia = {data_do_dia(y, w, dia): dia for dia in DIAS}
    por_dia[domingo] = "dom"
    linhas, secoes = "", []
    for d0 in datas:
        x = por_data[d0]
        linhas += (f'<tr><td>{esc(DIA_SEMANA[d0.weekday()])} {esc(fmt_data(d0)[:5])}</td><td class="num">{esc(x["inicio"])} às {esc(x["fim"])}</td>'
                   f'<td>{esc("; ".join(x.get("manha") or []) or "-")}</td><td class="num">{esc(x.get("almoco") or "-")}</td>'
                   f'<td>{esc("; ".join(x.get("tarde") or []) or "-")}</td></tr>')
        secoes.append(f'<section id="{por_dia[d0]}">\n<p class="meta">{esc(DIA_SEMANA[d0.weekday()])}, {esc(fmt_data(d0))}</p>\n'
                      f'<h2>{esc(lista_e(atividades(x)))}</h2>\n{nl2p(resumo_presencial(x).split(chr(10), 2)[2])}\n</section>')
    pagina = render(PRESENCIAL_TPL, titulo=esc(f"MBA - Estudo - Semana {w:02d}/{y} - Aulas presenciais"), semana=sem,
                    disciplinas=esc(", ".join(nomes)), gerado_em=esc(gerado_em), periodo=esc(f"{fmt_data(datas[0])} a {fmt_data(datas[-1])}"),
                    tabela=linhas, dias="\n".join(secoes), gerado_em_fmt=esc(fmt_data(dt.datetime.fromisoformat(gerado_em).date())))
    contrato = {"versao": 1, "tipo": "presencial", "semana": sem, "gerado_em": gerado_em, "pagina": url_pagina(y, w),
                "disciplinas": [], "aviso_domingo": aviso, "ted": None, "pilulas": pilulas}
    corrigido_em = quando(pasta)
    if corrigido_em > gerado_em:
        contrato["corrigido_em"] = corrigido_em
    return pagina, contrato, [linha(d0, por_data[d0]) for d0 in datas]


# ----------------------------------------------------------------------------- índice e montagem

INDEX_TPL = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MBA - Estudo</title>
<style>
body{margin:0;padding:24px 16px 48px;font:17px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:#111;background:#fff}
main{max-width:720px;margin:0 auto}h1{font-size:1.6rem;margin:0 0 4px}p.sub{color:#444;margin:0 0 24px}
ul{list-style:none;padding:0;margin:0}li{padding:14px 0;border-top:1px solid #ddd}li:last-child{border-bottom:1px solid #ddd}
a{color:#0645ad}li .d{display:block;color:#444;font-size:.95rem}
footer{margin-top:40px;color:#555;font-size:.9rem}footer p{margin:0 0 8px}
@media (prefers-color-scheme: dark){body{background:#111;color:#eee}p.sub,li .d,footer{color:#bbb}li{border-color:#333}a{color:#8ab4f8}}
</style>
</head>
<body>
<main>
<h1>MBA - Estudo</h1>
<p class="sub">Uma página por semana: seis pílulas de estudo, de segunda a sábado, e um TED. Mais recente primeiro.</p>
{{lista}}
<footer><p>Gerado a partir do material do curso. Sem reprodução de material da escola.</p><p>Iniciativa de um aluno da turma, sem qualquer relação com a FDC. As pílulas usam o material de referência do curso como base, mas são geradas por um modelo de linguagem e podem conter erros: use como guia de estudo, não como fonte final.</p></footer>
</main>
</body>
</html>
"""


def gerar_index(site):
    semanas = []
    for ano in sorted(os.listdir(site)):
        if not re.fullmatch(r"\d{4}", ano) or not os.path.isdir(os.path.join(site, ano)):
            continue
        for f in sorted(os.listdir(os.path.join(site, ano))):
            m = re.fullmatch(r"semana-(\d{2})\.html", f)
            if not m:
                continue
            with open(os.path.join(site, ano, f), encoding="utf-8") as fh:
                s = fh.read(8000)
            t = re.search(r"<title>(.*?)</title>", s)
            d = re.search(r'name="mba-disciplinas" content="(.*?)"', s)
            p = re.search(r'name="mba-periodo" content="(.*?)"', s)
            semanas.append((int(ano), int(m.group(1)), t.group(1) if t else f, d.group(1) if d else "", p.group(1) if p else "", f"{ano}/{f}"))
    semanas.sort(reverse=True)
    lista = ("<ul>" + "".join(f'<li><a href="{esc(h)}">{t}</a><span class="d">{esc(per)}{" · " if per and disc else ""}{disc}</span></li>'
                              for _, _, t, disc, per, h in semanas) + "</ul>") if semanas else "<p>Nenhuma semana publicada ainda.</p>"
    with open(os.path.join(site, "index.html"), "w", encoding="utf-8") as f:
        f.write(INDEX_TPL.replace("{{lista}}", lista))
    return len(semanas)


def gravar(path, texto):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(texto)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--saida", default=os.path.join(RAIZ, "_site"))
    ap.add_argument("--so-conferir", action="store_true", help="confere as semanas e não grava nada")
    a = ap.parse_args()
    resumo, erros, prontas = [], [], []
    pasta_semanas = os.path.join(RAIZ, "semanas")
    nomes = sorted(n for n in os.listdir(pasta_semanas) if os.path.isdir(os.path.join(pasta_semanas, n))) if os.path.isdir(pasta_semanas) else []
    try:
        regex_proibidas = proibidas() if nomes else None
    except Erro as e:
        erros.append(str(e))
        nomes = []
    for nome in nomes:
        pasta = os.path.join(pasta_semanas, nome)
        avisos = []
        try:
            y, w = parse_semana(nome)
            if os.path.exists(os.path.join(pasta, "presencial.json")):
                pagina, contrato, linhas = semana_presencial(y, w, pasta, avisos)
            elif os.path.exists(os.path.join(pasta, "geral.json")):
                pagina, contrato, linhas = semana_de_estudo(y, w, pasta, avisos)
            else:
                feitos = sorted(f[:-5] for f in os.listdir(pasta) if f.endswith(".json"))
                resumo.append(f"- {nome}: em andamento (sem geral.json ainda; arquivos: {', '.join(feitos) or 'nenhum'}). Não publicada.")
                continue
            achado = regex_proibidas.search(pagina + json.dumps(contrato, ensure_ascii=False))
            if achado:
                raise Erro(f"o texto menciona um nome proibido na página pública ({achado.group(0)[0]}…)")
        except Erro as e:
            erros.append(f"{nome}: {e}")
            continue
        prontas.append((y, w, pagina, contrato))
        resumo.append(f"- {nome}: pronta — {contrato['pagina']}\n" + "\n".join(f"  - {l}" for l in linhas)
                      + ("".join(f"\n  - aviso: {x}" for x in avisos)))
    if not erros and not a.so_conferir:
        if os.path.exists(a.saida):
            shutil.rmtree(a.saida)
        os.makedirs(a.saida)
        for item in os.listdir(RAIZ):
            if item in FORA_DA_SAIDA or item.startswith("."):
                continue
            origem = os.path.join(RAIZ, item)
            (shutil.copytree if os.path.isdir(origem) else shutil.copy2)(origem, os.path.join(a.saida, item))
        gravar(os.path.join(a.saida, ".nojekyll"), "")
        for y, w, pagina, contrato in prontas:
            gravar(os.path.join(a.saida, str(y), f"semana-{w:02d}.html"), pagina)
            gravar(os.path.join(a.saida, str(y), f"semana-{w:02d}.json"), json.dumps(contrato, ensure_ascii=False, indent=2) + "\n")
        n = gerar_index(a.saida)
        resumo.append(f"\nÍndice com {n} semana(s).")
    texto = "## Semanas\n\n" + ("\n".join(resumo) or "Nenhuma semana em semanas/.")
    if erros:
        texto += "\n\n## ERROS: nada foi publicado e o site continua como estava\n\n" + "\n".join(f"- {e}" for e in erros)
    print(texto)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(texto + "\n")
    return 1 if erros else 0


if __name__ == "__main__":
    sys.exit(main())
