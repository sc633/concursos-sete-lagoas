"""Coletor de concursos de Sete Lagoas e região.

Lê as páginas por cidade do PCI Concursos e as notícias de concursos do
SeteLagoas.com.br, junta com os editais cadastrados à mão em site/manual.json
e grava tudo em site/dados.json, que o site lê.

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

# Cidade -> distância aproximada de Sete Lagoas por estrada (km)
CIDADES = {
    "Sete Lagoas": 0, "Prudente de Morais": 13, "Capim Branco": 25, "Funilândia": 25,
    "Inhaúma": 25, "Matozinhos": 30, "Caetanópolis": 30, "Fortuna de Minas": 35,
    "Paraopeba": 37, "Pedro Leopoldo": 40, "Cachoeira da Prata": 45, "Jequitibá": 45,
    "Araçaí": 50, "Baldim": 60, "Cordisburgo": 70, "Santana de Pirapama": 75, "Curvelo": 90,
}
UA = "Mozilla/5.0 (compatible; ColetorConcursosRegiao/1.0)"
PAUSA = 1.5            # segundos entre pedidos, para não sobrecarregar os sites
MAX_DETALHES = 40      # páginas de detalhe novas lidas por execução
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


def data_br(d: str, ano_padrao: str | None = None) -> str:
    """'03/12/2025' ou '16/12' -> '2025-12-03'."""
    p = d.split("/")
    if len(p) == 2 and ano_padrao:
        p.append(ano_padrao)
    if len(p) != 3:
        return ""
    dia, mes, ano = (int(x) for x in p)
    try:
        return dt.date(ano, mes, dia).isoformat()
    except ValueError:
        return ""


def ler_prazo(s: str) -> tuple[str, str]:
    """Interpreta a coluna de datas do PCI. Devolve (início, fim) em ISO."""
    m = re.search(r"(\d{1,2}(?:/\d{1,2})?)\s*a\s*(\d{1,2}/\d{1,2}/\d{4})", s)
    if m:
        fim = data_br(m.group(2))
        ini_txt = m.group(1)
        mes_ano = m.group(2).split("/", 1)[1]
        ini = data_br(ini_txt + "/" + mes_ano) if "/" not in ini_txt else data_br(ini_txt, fim[:4])
        return ini, fim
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
    return re.split(r"\s*-\s*MG\b", titulo)[0].strip()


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
        "id": "pci-" + slug(link.rsplit("/", 1)[-1])[:60],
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
    "MPU / DPU / AGU": r"\bMPU\b|\bMPF\b|\bDPU\b|\bAGU\b|\bCGU\b",
    "Agências e autarquias": r"\bANAC\b|\bANATEL\b|\bANVISA\b|\bANS\b|\bANEEL\b|\bANP\b|\bANTT\b|\bIBAMA\b|\bICMBio\b|\bFUNAI\b|\bINCRA\b|\bCVM\b|\bSUSEP\b",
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


DATA_EXTENSO = re.compile(r"(\d{1,2})º? de (" + "|".join(MESES) + r") de (\d{4})", re.I)


def datas_no_texto(s: str) -> list[str]:
    out = [data_br(d) for d in re.findall(r"\b\d{1,2}/\d{1,2}/\d{4}\b", s)]
    for d, mes, ano in DATA_EXTENSO.findall(s):
        try:
            out.append(dt.date(int(ano), MESES[mes.lower()], int(d)).isoformat())
        except ValueError:
            pass
    return [d for d in out if d]


def detalhar(item: dict) -> None:
    """Lê a notícia do PCI para achar banca, data de prova e taxa."""
    pagina = baixar(item["u"])
    time.sleep(PAUSA)
    item["detalhado"] = True
    if not pagina:
        return
    m = re.search(r"<article.*?</article>", pagina, re.S)
    corpo = texto(m.group(0) if m else pagina)
    desc = re.search(r'<meta name="description" content="([^"]+)"', pagina)
    if desc:
        item["resumo"] = html.unescape(desc.group(1)).strip()[:300]
    banca = re.search(r"(?:organizad[oa]|realizad[oa]|executad[oa]|conduzid[oa]|aplicad[oa])s? pel[oa] "
                      r"([A-ZÀ-Ú][\w\-–À-ú ]{2,60}?)(?:\s*\(|,|\.| e )", corpo)
    if banca and "prefeitura" not in banca.group(1).lower():
        item["banca"] = banca.group(1).strip()
    taxa = re.search(r"taxa[^.]{0,80}?(R\$\s*[\d.,]+)", corpo, re.I)
    if taxa:
        item["tax"] = taxa.group(1)
    for frase in re.split(r"(?<=[.;])\s+", corpo):
        f = sem_acento(frase)
        if "prova" in f and "inscri" not in f:
            ds = [d for d in datas_no_texto(frase) if not item.get("f") or d > item["f"]]
            if ds:
                item["pd"] = ds[0]
                item["px"] = "Prova " + dt.date.fromisoformat(ds[0]).strftime("%d/%m")
                break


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
    """Retificação e edital original aparecem como dois itens no PCI."""
    if a["c"] != b["c"] or not a.get("f") or a.get("f") != b.get("f"):
        return False
    oa, ob = sem_acento(a["org"]), sem_acento(b["org"])
    return oa.split()[:3] == ob.split()[:3]


def main() -> None:
    hoje = dt.date.today()
    antigo = {}
    if SAIDA.exists():
        try:
            antigo = {x["u"]: x for x in json.loads(SAIDA.read_text("utf-8")).get("editais", [])
                      if x.get("u") and x.get("fonte") == "PCI Concursos"}
        except (json.JSONDecodeError, KeyError):
            antigo = {}

    novos = coletar_pci()
    regionais = {x["u"] for x in novos}
    novos += [x for x in coletar_nacional() if x["u"] not in regionais]
    if not novos and antigo:
        print("Nenhum item coletado; mantendo os dados anteriores.", file=sys.stderr)

    # Junta com o que já se sabia, preservando detalhes já lidos
    por_url = dict(antigo)
    for it in novos:
        velho = por_url.get(it["u"], {})
        for k in ("detalhado", "banca", "pd", "px", "tax", "resumo", "visto_em"):
            if k in velho and k not in it:
                it[k] = velho[k]
        it.setdefault("visto_em", hoje.isoformat())
        por_url[it["u"]] = it

    limite = (hoje - dt.timedelta(days=GUARDAR_DIAS)).isoformat()
    editais = [x for x in por_url.values() if x.get("f") and x["f"] >= limite]

    # Detalha primeiro os editais ainda abertos ou recentes
    pendentes = sorted((x for x in editais if not x.get("detalhado") and x.get("fonte") == "PCI Concursos"
                        and (x.get("f") or "9") >= (hoje - dt.timedelta(days=60)).isoformat()),
                       key=lambda x: x.get("f") or "9", reverse=True)
    for it in pendentes[:MAX_DETALHES]:
        print("detalhe:", it["t"][:70])
        detalhar(it)

    # Remove duplicatas de retificação (fica o mais recente: o primeiro da lista do PCI)
    unicos: list[dict] = []
    for it in editais:
        if not any(mesmo_edital(it, u) for u in unicos):
            unicos.append(it)

    # Editais e ajustes cadastrados à mão
    manual = json.loads(MANUAL.read_text("utf-8")) if MANUAL.exists() else {}
    ajustes = manual.get("ajustes", {})
    for it in unicos:
        it.update(ajustes.get(it["u"], {}))
    escondidos = set(manual.get("esconder", []))
    unicos = [x for x in unicos if x["u"] not in escondidos]
    for m in manual.get("editais", []):
        m = {**m, "fonte": m.get("fonte", "Cadastro manual")}
        if any((m.get("id") and m["id"] == x.get("id")) or (not m.get("id") and m.get("u") == x.get("u")) for x in unicos):
            continue
        unicos.append(m)

    unicos.sort(key=lambda x: x.get("f") or x.get("pd") or "9999", reverse=True)
    dados = {
        "atualizado_em": dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).strftime("%Y-%m-%d %H:%M"),
        "cidades": CIDADES,
        "orgaos": list(ORGAOS),
        "editais": unicos,
        "noticias": coletar_noticias(),
    }
    SAIDA.write_text(json.dumps(dados, ensure_ascii=False, indent=1), "utf-8")
    print(f"Gravado {SAIDA.relative_to(RAIZ)}: {len(unicos)} editais")


if __name__ == "__main__":
    main()
