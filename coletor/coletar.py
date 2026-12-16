"""Coletor de concursos de Sete Lagoas e região.

Lê as páginas por cidade do PCI Concursos e as notícias de concursos do
SeteLagoas.com.br, junta com os editais cadastrados à mão em site/manual.json
e grava tudo em site/dados.json, que o site lê. Os concursos nacionais ainda
sem edital vêm da lista da Folha Dirigida (Qconcursos). O que o robô já leu
fica guardado em coletor/estado.json.

Só usa a biblioteca padrão do Python 3.10+. Rodar:  python coletor/coletar.py
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "site" / "dados.json"
MANUAL = RAIZ / "site" / "manual.json"
ESTADO = RAIZ / "coletor" / "estado.json"

# Cidade -> distância aproximada de Sete Lagoas por estrada (km)
CIDADES = {
    "Sete Lagoas": 0, "Prudente de Morais": 13, "Capim Branco": 25, "Funilândia": 25,
    "Inhaúma": 25, "Matozinhos": 30, "Caetanópolis": 30, "Fortuna de Minas": 35,
    "Paraopeba": 37, "Pedro Leopoldo": 40, "Cachoeira da Prata": 45, "Jequitibá": 45,
    "Araçaí": 50, "Baldim": 60, "Cordisburgo": 70, "Santana de Pirapama": 75, "Curvelo": 90,
}
UA = "Mozilla/5.0 (compatible; ColetorConcursosRegiao/1.0)"
PAUSA = 1.5            # segundos entre pedidos, para não sobrecarregar os sites
MAX_DETALHES = 90      # páginas de detalhe lidas por execução
MINIMO_PCI = 30        # menos que isso: o PCI mudou ou está fora do ar
GUARDAR_DIAS = 400     # descarta editais encerrados há mais tempo que isso

MESES = {m: i for i, m in enumerate(
    "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split(), 1)}


def sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", sem_acento(s)).strip("-")


def baixar(url: str) -> str | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR"})
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                corpo = r.read()
                cs = r.headers.get_content_charset()
            if not cs:
                m = re.search(rb'charset=["\']?([\w-]+)', corpo[:4000])
                cs = m.group(1).decode() if m else "utf-8"
            try:
                return corpo.decode(cs)
            except (LookupError, UnicodeDecodeError):
                return corpo.decode("latin-1")
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                print(f"  ! {e.code} em {url}", file=sys.stderr)
                return None
        except Exception as e:  # rede instável: tenta de novo
            print(f"  ! erro em {url}: {e}", file=sys.stderr)
        time.sleep(3 * (tentativa + 1))
    return None


def texto(fragmento: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragmento))).strip()


def data_br(d: str) -> str:
    """'03/12/2025' -> '2025-12-03'."""
    dia, mes, ano = (int(x) for x in d.split("/"))
    try:
        return dt.date(ano, mes, dia).isoformat()
    except ValueError:
        return ""


def ler_prazo(s: str) -> tuple[str, str]:
    """Interpreta a coluna de datas do PCI. Devolve (início, fim) em ISO."""
    m = re.search(r"(?<![\d/])(\d{1,2})(?:/(\d{1,2}))?(?:/(\d{4}))?\s*a\s*(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        mes, ano = int(m[2] or m[5]), int(m[6])
        ano_ini = int(m[3]) if m[3] else ano - (mes > int(m[5]))
        return data_br(f"{m[1]}/{mes}/{ano_ini}"), data_br(f"{m[4]}/{m[5]}/{m[6]}")
    datas = re.findall(r"\d{1,2}/\d{1,2}/\d{4}", s)
    return ("", data_br(datas[-1])) if datas else ("", "")


NIVEIS = [("F", "fundamental"), ("M", "medio"), ("T", "tecnico"), ("S", "superior")]


def ler_niveis(s: str) -> str:
    s = sem_acento(s)
    return "".join(c for c, n in NIVEIS if re.search(r"\b" + n, s))


def tipo_de(titulo: str) -> str:
    t = sem_acento(titulo)
    if "estagi" in t or "residencia" in t:
        return "Estágio / residência"
    if "concurso" in t:
        return "Concurso público"
    return "Processo seletivo"


def cidade_de(titulo: str) -> str | None:
    t = sem_acento(titulo)
    # cidades de nome mais longo primeiro ("Prudente de Morais" antes de qualquer outra)
    for c in sorted(CIDADES, key=len, reverse=True):
        if re.search(r"\b" + re.escape(sem_acento(c)) + r"\b", t):
            return c
    return None


def orgao_de(titulo: str) -> str:
    return re.split(r"\s*-\s*[A-Z]{2}\b", titulo)[0].strip()


BLOCO = re.compile(
    r'<div class="\w\w" onclick="myClick\(event\)" data-url="(?P<url>[^"]+)".*?'
    r'<div class="ca"><a [^>]*title="(?P<titulo>[^"]*)".*?</a>.*?'
    r'<div class="cc">(?P<uf>.*?)</div>\s*<div class="cd">(?P<cd>.*?)</div>\s*'
    r'<div class="ce">(?P<ce>.*?)</div>', re.S)


def coletar_pci() -> list[dict]:
    achados: dict[str, dict] = {}
    for cidade in CIDADES:
        url = f"https://www.pciconcursos.com.br/concursos/mg/{slug(cidade)}"
        pagina = baixar(url)
        time.sleep(PAUSA)
        if not pagina:
            continue
        n = 0
        for m in BLOCO.finditer(pagina):
            link = m["url"]
            if link in achados or "MG" not in m["uf"]:
                continue
            titulo = html.unescape(m["titulo"]).strip()
            c = cidade_de(titulo)
            if not c:  # item de outra cidade ("arredores")
                continue
            it = ler_bloco(m)
            if not it:  # notícia antiga sem prazo (suspensões, resultados)
                continue
            it["c"] = c
            org = orgao_nacional(titulo)
            if org:
                it["nac"] = org
            achados[link] = it
            n += 1
        print(f"PCI {cidade}: {n} itens")
    return list(achados.values())


def ler_bloco(m: re.Match) -> dict | None:
    """Transforma um item da lista do PCI num edital."""
    titulo = html.unescape(m["titulo"]).strip()
    partes = [texto(x) for x in re.split(r"<br\s*/?>", m["cd"])]
    partes = [p for p in partes if p]
    bruto = texto(m["cd"])
    ini, fim = ler_prazo(texto(m["ce"]))
    if not fim:
        return None
    vagas = re.match(r"^([\d.]+\s+vagas?|Cadastro de reserva|Vagas)", bruto, re.I)
    sal = re.search(r"até R\$\s*[\d.,]+", bruto)
    link = m["url"]
    return {
        "id": "pci-" + slug(link.rsplit("/", 1)[-1]),
        "t": titulo, "org": orgao_de(titulo), "c": "", "y": tipo_de(titulo),
        "lv": ler_niveis(partes[-1]) if partes else "", "esc": partes[-1] if partes else "",
        "v": (vagas.group(1) if vagas and vagas.group(1).lower() != "vagas" else ""),
        "sal": sal.group(0) if sal else "", "cargos": partes[1] if len(partes) >= 3 else "",
        "i": ini, "f": fim, "u": link, "fonte": "PCI Concursos",
    }


# Órgãos nacionais acompanhados na aba Nacional: nome curto -> padrão no título
ORGAOS = {
    "Caixa": r"\bCaixa Econ[oô]mica|\bCaixa\b(?! Escolar)",
    "Correios": r"\bCorreios\b",
    "Banco do Brasil": r"\bBanco do Brasil\b",
    "INSS": r"\bINSS\b",
    "PRF": r"\bPRF\b|Pol[ií]cia Rodovi[aá]ria Federal",
    "Polícia Federal": r"Pol[ií]cia Federal|^PF\b",
    "Receita Federal": r"Receita Federal",
    "IBGE": r"\bIBGE\b",
    "CNU": r"\bCNU\b|Concurso Nacional Unificado|Concurso P[uú]blico Nacional Unificado",
    "Petrobras": r"\bPetrobras\b",
    "Banco Central": r"Banco Central|\bBACEN\b|\bBCB\b",
    "BNDES": r"\bBNDES\b",
    "Banco do Nordeste": r"Banco do Nordeste|\bBNB\b",
    "Banco da Amazônia": r"Banco da Amaz[oô]nia|\bBASA\b",
    "Forças Armadas": r"\bEx[ée]rcito\b|\bMarinha\b|\bAeron[aá]utica\b|\bFAB\b|\bEsSA\b|\bEsPCEx\b|\bEEAR\b",
    "Ebserh": r"\bEbserh\b",
    "Tribunais federais": r"\bSTF\b|\bSTJ\b|\bTST\b|\bTSE\b|\bSTM\b|\bTRF\d*\b|\bTRT\d*\b|\bTRE\b|\bTCU\b|\bCNJ\b",
    "Institutos e universidades federais": r"\bIF[A-Z][A-Za-z]{0,6}\b|Instituto Federal|Universidade Federal|\bUF[A-Z]{2,5}\b|\bCEFET\b",
    "MPU / DPU / AGU": r"\bMPU\b|\bMPF\b|\bDPU\b|\bAGU\b|\bCGU\b|Defensoria P[uú]blica da Uni[aã]o|Advocacia-Geral da Uni[aã]o",
    "Agências e autarquias": r"\bANAC\b|\bANATEL\b|\bANVISA\b|\bANS\b|\bANEEL\b|\bANP\b|\bANTT\b|\bIBAMA\b|\bICMBio\b|\bFUNAI\b|\bINCRA\b|\bCVM\b|\bSUSEP\b"
                              r"|Ag[êe]ncia Nacional|Chico Mendes|Povos Ind[ií]genas",
    "Ministérios": r"Minist[ée]rio d[aeo]s? ",
    "Dataprev / Serpro": r"\bDataprev\b|\bSerpro\b",
    "Embrapa": r"\bEmbrapa\b",
    "Senado e Câmara": r"Senado Federal|C[aâ]mara dos Deputados",
}


def orgao_nacional(titulo: str) -> str | None:
    for nome, padrao in ORGAOS.items():
        if re.search(padrao, titulo):
            return nome
    return None


def coletar_nacional() -> list[dict]:
    """Seção Nacional do PCI + editais de órgãos federais listados em qualquer região."""
    achados: dict[str, dict] = {}
    for url in ("https://www.pciconcursos.com.br/concursos/nacional/", "https://www.pciconcursos.com.br/concursos/",
                "https://www.pciconcursos.com.br/concursos/df/", "https://www.pciconcursos.com.br/concursos/mg/"):
        pagina = baixar(url)
        time.sleep(PAUSA)
        if not pagina:
            continue
        for m in BLOCO.finditer(pagina):
            if m["url"] in achados:
                continue
            titulo = html.unescape(m["titulo"]).strip()
            org = orgao_nacional(titulo)
            uf = texto(m["uf"])
            if not org and (uf or "nacional/" not in url):
                continue
            it = ler_bloco(m)
            if not it:
                continue
            it["nac"] = org or "Outros nacionais"
            it["uf"] = uf
            achados[m["url"]] = it
    print(f"PCI nacional: {len(achados)} itens")
    return list(achados.values())


_MES = "|".join(MESES)
DATA = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b|\b(\d{1,2})º? de (" + _MES + r") de (\d{4})", re.I)


def datas_no_texto(s: str) -> list[str]:
    """Datas na ordem do texto. Entende 'de 2 a 18 de dezembro de 2026' e
    'de 14 de setembro a 14 de outubro de 2026'."""
    s = re.sub(r"\b(\d{1,2})º? (a|e) (\d{1,2}º? de (" + _MES + r") de (\d{4}))",
               r"\1 de \4 de \5 \2 \3", s, flags=re.I)

    def com_ano(m: re.Match) -> str:
        ano = int(m[5]) - (MESES[m[2].lower()] > MESES[m[4].lower()])
        return f"{m[1]} de {m[2]} de {ano}{m[3]}{m[4]} de {m[5]}"

    s = re.sub(r"\b(\d{1,2})º? de (" + _MES + r")((?: às? \S+)?,? (?:a|até|e)\b[^.;]{0,30}?\d{1,2}º? de )("
               + _MES + r") de (\d{4})", com_ano, s, flags=re.I)
    out = []
    for m in DATA.finditer(s):
        dia, mes, ano = (m[1], int(m[2]), m[3]) if m[1] else (m[4], MESES[m[5].lower()], m[6])
        try:
            out.append(dt.date(int(ano), mes, int(dia)).isoformat())
        except ValueError:
            pass
    return out


def ler_noticia(corpo: str, fim: str) -> dict:
    """Tira do texto da notícia: início das inscrições, data da prova, taxa e site.

    Na dúvida não devolve nada: é melhor faltar uma data do que mostrar a errada.
    """
    r: dict = {}
    taxas: list[str] = []
    for frase in re.split(r"(?<=[.;])\s+", corpo):
        f = sem_acento(frase)
        isencao = "isen" in f
        if "inscri" in f and not isencao:
            ds = datas_no_texto(frase)
            if "i" not in r and fim in ds:
                antes = [d for d in ds[:ds.index(fim)] if d <= fim]
                if antes:
                    r["i"] = antes[-1]
            m = re.search(r"\b((?:[a-z0-9-]+\.)+(?:br|com|org|net))\b", frase)
            if m and "site" not in r and "@" not in frase and "pciconcursos" not in m[1]:
                r["site"] = m[1]
        antes_da_data = re.split(r"\d{1,2}(?:/\d{1,2}/|º? (?:e|a|de) )", f)[0]
        if "pd" not in r and re.search(r"\bprovas?\b", antes_da_data) \
                and re.search(r"previst|marcad|agendad|realizad|aplicad|ocorr|acontec", f) \
                and not re.search(r"titulo|inscri|isen|envi|gabarito|resultado|formulario|recurso|local de", antes_da_data):
            ds = [d for d in datas_no_texto(frase) if d > fim]
            if ds:
                r["pd"] = ds[0]
                r["px"] = "Prova " + dt.date.fromisoformat(ds[0]).strftime("%d/%m")
        if "taxa" in f and not isencao:
            if re.search(r"nao havera (?:cobranca de )?taxa|sem (?:cobranca de )?taxa|nao ha (?:cobranca de )?taxa", f):
                r["tax"] = "Gratuita"
            taxas += re.findall(r"R\$\s*\d[\d.]*,\d{2}", frase)
    if taxas and "tax" not in r:
        v = sorted({float(t[2:].strip().replace(".", "").replace(",", ".")) for t in taxas})
        reais = [f"R$ {x:.2f}".replace(".", ",") for x in (v[0], v[-1])]
        r["tax"] = reais[0] if len(v) == 1 else " a ".join(reais)
    return r


def detalhar(item: dict, hoje: str) -> None:
    """Lê (ou relê) a notícia. Retificações mudam datas, por isso relê enquanto vale."""
    pagina = baixar(item["u"])
    time.sleep(PAUSA)
    if not pagina:
        return
    m = re.search(r"<article.*?</article>", pagina, re.S)
    if not m:
        return
    item["lido_em"] = hoje
    for k in ("pd", "px", "tax", "site"):
        item.pop(k, None)
    for k, v in ler_noticia(texto(m.group(0)), item["f"]).items():
        if k != "i" or not item.get("i"):
            item[k] = v
    # Quando a notícia é atualizada, o endereço antigo leva ao novo
    canonico = re.search(r'<link rel="canonical" href="(https://www\.pciconcursos\.com\.br/noticias/[^"]+)"', pagina)
    if canonico:
        item["u"] = canonico.group(1)


def coletar_previstos(hoje: dt.date) -> list[dict]:
    """Concursos federais sem edital, da lista mantida pela Folha Dirigida (Qconcursos)."""
    for ano in (hoje.year + 1, hoje.year):
        url = f"https://folha.qconcursos.com/n/concursos-{ano}"
        pagina = baixar(url)
        time.sleep(PAUSA)
        m = re.search(r'<h2 id="concursos-federais.*?(?=<h2 )', pagina or "", re.S)
        if not m:
            continue
        out = []
        for titulo, lista in re.findall(r"<h3[^>]*>(.*?)</h3>\s*<ul>(.*?)</ul>", m.group(0), re.S):
            nome = texto(titulo)
            campos = {}
            for li in re.findall(r"<li[^>]*>(.*?)</li>", lista, re.S):
                k, sep, v = texto(li).partition(":")
                if sep and not re.match(r"a (definir|confirmar)|em defini", v.strip(), re.I):
                    campos[sem_acento(k).strip()] = v.strip()
            situacao = campos.get("status") or campos.get("situacao atual")
            # com edital na rua, quem informa é o PCI
            if not situacao or re.search(r"edital publicado|inscri|suspens", situacao, re.I):
                continue
            link = re.search(r'href="(https://folha\.qconcursos\.com/n/[^"?#]+)', lista)
            org = campos.get("instituto", nome)
            out.append({
                "id": "prev-" + slug(re.sub(r"^Concurso ", "", nome)), "t": nome, "org": org, "c": "",
                "nac": orgao_nacional(f"{nome} {org}") or "Outros nacionais", "y": "Concurso público",
                "lv": ler_niveis(campos.get("escolaridade", "")), "v": campos.get("vagas", ""),
                "sal": re.sub(r"\s*(a?)\s*R\$?\s*(?=\d)", r" \1 R$ ", campos.get("salario") or campos.get("remuneracao") or "")
                       .replace("  ", " ").strip(),
                "cargos": campos.get("cargos", ""), "banca": campos.get("banca", ""), "sit": situacao,
                "u": link.group(1) if link else url, "fonte": "Folha Dirigida",
            })
        if out:
            print(f"Previstos {ano}: {len(out)} itens")
            return out
    return []


PALAVRAS_NOTICIA = re.compile(r"concurso|processo seletivo|sele[cç][aã]o|edital|est[aá]gio", re.I)
NAO_NOTICIA = re.compile(r"\bcursos?\b|\bsine\b|vaga para|vagas de trabalho", re.I)


def coletar_noticias() -> list[dict]:
    pagina = baixar("https://setelagoas.com.br/noticias/concursos-e-vagas/")
    if not pagina:
        return []
    vistos, out = set(), []
    for url, t in re.findall(r'<a[^>]+href="(https://setelagoas\.com\.br/noticias/concursos-e-vagas/[^"]+)"[^>]*>(.*?)</a>', pagina, re.S):
        t = texto(t)
        if url in vistos or len(t) < 20 or NAO_NOTICIA.search(t) or not PALAVRAS_NOTICIA.search(t):
            continue
        vistos.add(url)
        out.append({"t": t, "u": url, "c": cidade_de(t) or ""})
    print(f"SeteLagoas.com.br: {len(out)} notícias")
    return out[:20]


def mesmo_edital(a: dict, b: dict) -> bool:
    """O mesmo edital pode ter duas notícias: a original e a da retificação."""
    if a["u"] == b["u"]:
        return True
    return (a["c"] == b["c"] and a["f"] == b["f"] and a["org"] == b["org"] and a["cargos"] == b["cargos"]
            and bool(re.search(r"retific|prorrog|reabr|reabert", a["t"] + b["t"], re.I)))


def carregar(caminho: Path) -> dict:
    return json.loads(caminho.read_text("utf-8")) if caminho.exists() else {}


def gravar(caminho: Path, dados: dict) -> None:
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=1), "utf-8", newline="\n")


def main() -> None:
    agora = dt.datetime.now(dt.timezone(dt.timedelta(hours=-3)))  # horário de Brasília
    hoje = agora.date()
    iso = hoje.isoformat()

    def dias(n: int) -> str:
        return (hoje - dt.timedelta(days=n)).isoformat()

    estado = carregar(ESTADO)
    por_url = {x["u"]: x for x in estado.get("editais", [])}

    novos = coletar_pci()
    if len(novos) < MINIMO_PCI:
        # Falha visível (o GitHub avisa por e-mail) em vez de publicar dados velhos como novos
        sys.exit(f"Só {len(novos)} itens no PCI: a página mudou ou está fora do ar. Dados anteriores mantidos.")
    regionais = {x["u"] for x in novos}
    novos += [x for x in coletar_nacional() if x["u"] not in regionais]

    for it in novos:
        velho = por_url.get(it["u"], {})
        for k in ("lido_em", "pd", "px", "tax", "site", "i"):
            if velho.get(k) and not it.get(k):
                it[k] = velho[k]
        por_url[it["u"]] = it
    editais = [x for x in por_url.values() if x["f"] >= dias(GUARDAR_DIAS)]

    # Uma vez por dia, relê o que ainda está valendo; o resto é lido uma vez só
    def precisa_ler(x: dict) -> bool:
        if x["f"] >= dias(10) or x.get("pd", "") >= iso:
            return x.get("lido_em") != iso
        return x["f"] >= dias(150) and not x.get("lido_em")

    for it in sorted(filter(precisa_ler, editais), key=lambda x: x["f"], reverse=True)[:MAX_DETALHES]:
        print("detalhe:", it["t"][:70])
        detalhar(it, iso)

    # Fica o de prazo mais longo quando o mesmo edital aparece duas vezes
    unicos: list[dict] = []
    for it in sorted(editais, key=lambda x: x["f"], reverse=True):
        if not any(mesmo_edital(it, u) for u in unicos):
            unicos.append(it)
    previstos = coletar_previstos(hoje) or estado.get("previstos", [])
    gravar(ESTADO, {"editais": unicos, "previstos": previstos})

    # Daqui para baixo só muda o que vai para o site, não o estado do robô
    manual = carregar(MANUAL)
    ajustes, esconder = manual.get("ajustes", {}), set(manual.get("esconder", []))
    saida = [{**x, **ajustes.get(x["u"], {}), **ajustes.get(x["id"], {})} for x in unicos + previstos
             if x["u"] not in esconder and x["id"] not in esconder]
    saida += [{"fonte": "Cadastro manual", **m} for m in manual.get("editais", [])]
    for x in saida:
        x.pop("lido_em", None)
    gravar(SAIDA, {
        "atualizado_em": agora.strftime("%Y-%m-%d %H:%M"),
        "cidades": CIDADES,
        "orgaos": [*ORGAOS, "Outros nacionais"],
        "editais": saida,
        "noticias": coletar_noticias(),
    })
    print(f"Gravado {SAIDA.relative_to(RAIZ)}: {len(saida)} itens")


if __name__ == "__main__":
    main()
