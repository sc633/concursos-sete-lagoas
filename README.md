# Concursos em Sete Lagoas e região

Site que reúne concursos, processos seletivos e estágios de Sete Lagoas e de 16 cidades vizinhas. Tem também uma aba com os principais concursos nacionais. Um robô atualiza os dados todo dia e o site é publicado de graça no GitHub Pages.

## Como funciona

```
coletor/coletar.py      robô: lê o PCI Concursos, os previstos da Folha Dirigida e as notícias do SeteLagoas.com.br
coletor/testes.py       confere se o robô lê datas e taxas direito
coletor/estado.json     memória do robô (não edite à mão)
site/manual.json        editais e correções que você cadastra à mão
site/dados.json         resultado gerado pelo robô (não edite à mão)
site/index.html         o site, que lê dados.json
.github/workflows/atualizar.yml   agenda o robô e publica o site
```

O robô junta três coisas: o que coletou agora, o que já tinha coletado antes (editais que somem da fonte continuam no site por cerca de 13 meses) e o que está em `manual.json`.

## Colocar no ar (uma vez só, uns 10 minutos)

1. Crie uma conta em https://github.com, se ainda não tiver.
2. Clique em **New repository**. Dê o nome `concursos-sete-lagoas`, marque **Public** e clique em **Create repository**.
3. Na página do repositório novo, clique em **uploading an existing file**. Arraste o **conteúdo** desta pasta (`coletor`, `site`, `.github`, `README.md`) e clique em **Commit changes**.
   - A pasta `.github` começa com ponto e pode ficar oculta no Windows. No Explorador de Arquivos, ative **Exibir > Itens ocultos**. Se o arrastar não levar a pasta, crie o arquivo pelo site em **Add file > Create new file**, com o nome `.github/workflows/atualizar.yml`, e cole o conteúdo.
4. Vá em **Settings > Pages**. Em **Source**, escolha **GitHub Actions**.
5. Vá em **Settings > Actions > General > Workflow permissions**, marque **Read and write permissions** e salve.
6. Vá na aba **Actions**, abra **Atualizar concursos** e clique em **Run workflow**.
7. Em 1 ou 2 minutos o site estará em `https://SEU-USUARIO.github.io/concursos-sete-lagoas/`.

Depois disso, o robô roda sozinho. Há três horários por dia, mas o GitHub costuma atrasar horas ou pular alguns, então conte com uma atualização por dia. Para forçar uma atualização, repita o passo 6.

### Domínio próprio (opcional)
Registre um domínio, por exemplo no Registro.br (cerca de R$ 40/ano). Em **Settings > Pages > Custom domain**, informe o domínio e siga as instruções de DNS do GitHub.

## Corrigir ou acrescentar editais

Edite `site/manual.json` direto no GitHub (abra o arquivo e clique no lápis). O site é republicado quando você salva.

- **editais**: editais que o robô não encontra, como os que só saem no site da prefeitura.
- **ajustes**: completa ou corrige um edital coletado. A chave é o link da notícia ou o `id` do edital em `dados.json`. Exemplo:
  ```json
  "https://www.pciconcursos.com.br/noticias/...": {"banca": "IBGP", "pd": "2027-02-14", "px": "Prova 14/02"}
  ```
- **esconder**: lista de links coletados que não devem aparecer.

Campos: `t` título, `c` cidade (igual à lista em `coletar.py`), `y` tipo, `lv` níveis (`F` fundamental, `M` médio, `T` técnico, `S` superior), `i`/`f` início e fim das inscrições, `pd` data da prova ou do resultado, `px` texto dessa etapa, `v` vagas, `sal` salário, `banca`, `note` observação, `u` link. Datas no formato `AAAA-MM-DD`.

## Rodar no seu computador

Precisa de Python 3.10 ou mais novo. Não há dependências para instalar.

```
python coletor/coletar.py
python -m http.server 8000 --directory site
```

Depois abra http://localhost:8000.

## Limites

- O PCI Concursos é um agregador. Datas e valores podem mudar por retificação, então confirme sempre no edital oficial.
- A data da prova e a taxa vêm de uma leitura automática do texto da notícia e podem falhar. Corrija em `ajustes` quando precisar.
- Se o PCI mudar o layout das páginas, a execução falha na aba Actions, o GitHub avisa por e-mail e o site mantém os dados anteriores. Depois de 3 dias sem atualizar, o site mostra um aviso.
- O robô espera 1,5 segundo entre pedidos e lê poucas páginas por execução, para não sobrecarregar os sites.
