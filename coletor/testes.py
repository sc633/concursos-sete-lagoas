"""Testes da leitura de datas e taxas, com frases reais do PCI.  python coletor/testes.py"""
from coletar import datas_no_texto, ler_noticia, ler_prazo

assert ler_prazo("16 a21/12/2026") == ("2026-12-16", "2026-12-21")
assert ler_prazo("14/12/2026 a04/02/2027") == ("2026-12-14", "2027-02-04")
assert ler_prazo("28/12 a 10/01/2027") == ("2026-12-28", "2027-01-10")
assert ler_prazo("Prorrogado até30/11/2026") == ("", "2026-11-30")
assert datas_no_texto("de 2 a 18 de dezembro de 2026") == ["2026-12-02", "2026-12-18"]
assert datas_no_texto("de 14 de dezembro a 4 de janeiro de 2027") == ["2026-12-14", "2027-01-04"]

# O prazo para enviar títulos (7/1) não pode virar data da prova (17/1)
r = ler_noticia(
    "As inscrições, abertas em 12 de novembro de 2026, foram prorrogadas até as 20h de 21 de dezembro de 2026. "
    "A taxa é de R$ 60,00, com pagamento até as 23h59 de 21 de dezembro. O novo cronograma mantém a data da prova. "
    "Para a avaliação de títulos e experiência, o formulário pode ser preenchido até as 23h de 7 de janeiro de 2027. "
    "A prova objetiva está prevista para 17 de janeiro de 2027, em Belém (PA), conforme a escolha do candidato na inscrição.", "2026-12-21")
assert r == {"i": "2026-11-12", "tax": "R$ 60,00", "pd": "2027-01-17", "px": "Prova 17/01"}, r

r = ler_noticia(
    "As inscrições deverão ser feitas pelo site www.gestaodeconcursos.com.br das 9h do dia 19 de outubro de 2026 às "
    "17h do dia 18 de novembro de 2026. As taxas são: R$ 60,00 para nível fundamental, R$ 70,00 para nível médio e "
    "R$ 80,00 para nível superior. A prova objetiva está prevista para o dia 20 de dezembro de 2026.", "2026-11-18")
assert r == {"i": "2026-10-19", "site": "www.gestaodeconcursos.com.br", "tax": "R$ 60,00 a R$ 80,00",
             "pd": "2026-12-20", "px": "Prova 20/12"}, r

assert ler_noticia("Não haverá cobrança de taxa de inscrição.", "2026-12-21") == {"tax": "Gratuita"}
print("Testes OK")
