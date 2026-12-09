import base64
import csv
import html
import os
import json
import re
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

ROOT = Path(__file__).resolve().parent
SEM_VERSAO = "Sem versão"
FORMATO_ROTEIRO = "suprema-roteiro-v1"
FORMATO_RESULTADOS = "suprema-resultados-v1"


def versao_do_cabecalho(cabecalho):
    identificacao = re.match(r"SUPREMA\s+(\d+\.\d+[\w.]*)\b", cabecalho, re.I)
    return identificacao[1] if identificacao else SEM_VERSAO


def listar_roteiros():
    caminhos = list(ROOT.glob("Casos de Teste - *.txt"))
    pasta = ROOT / "Suprema Testes Manuais"
    caminhos.extend(pasta.glob("**/Casos de Teste - *.txt"))
    roteiros = {}
    for caminho in sorted(caminhos):
        pastas = caminho.relative_to(ROOT).parts[:-1]
        versao = next((p.removeprefix("Versão ") for p in pastas if p.startswith("Versão ")), None)
        if not versao:
            with caminho.open(encoding="utf-8-sig") as arquivo:
                versao = versao_do_cabecalho(arquivo.readline())
        nome = caminho.stem.removeprefix("Casos de Teste - ")
        roteiros[(versao, nome)] = caminho
    return roteiros


def filtros_do_roteiro(nome):
    solicitacao, _, requisito = nome.partition(" - ")
    return solicitacao, requisito or "Geral"


def ler_roteiro_para_importar(caminho):
    texto = caminho.read_text(encoding="utf-8-sig")
    if caminho.suffix.lower() == ".txt":
        nome = caminho.stem.removeprefix("Casos de Teste - ")
        primeira_linha = texto.lstrip().partition("\n")[0]
        return versao_do_cabecalho(primeira_linha), nome, texto
    if caminho.suffix.lower() != ".json":
        raise ValueError("Selecione um roteiro em JSON ou TXT.")
    pacote = json.loads(texto)
    if not isinstance(pacote, dict) or pacote.get("formato") != FORMATO_ROTEIRO:
        raise ValueError("Este arquivo JSON não é um roteiro exportado pelo Suprema Testes Manuais.")
    campos = tuple(pacote.get(campo) for campo in ("versao", "nome", "roteiro"))
    if not all(isinstance(valor, str) for valor in campos):
        raise ValueError("O arquivo precisa informar a versão, o nome e o texto do roteiro.")
    versao, nome, roteiro = campos
    return versao, nome, roteiro.replace("\r\n", "\n").replace("\r", "\n")


STATUS = ("Não executado", "Aprovado", "Reprovado", "Bloqueado")


def ler_resultados_para_importar(caminho, versao, nome, codigos):
    pacote = json.loads(caminho.read_text(encoding="utf-8-sig"))
    if not isinstance(pacote, dict):
        raise ValueError("Selecione um arquivo JSON de resultados do Suprema Testes Manuais.")
    if "formato" in pacote:
        if pacote["formato"] != FORMATO_RESULTADOS:
            raise ValueError("Este arquivo não usa o formato de resultados.")
        if (pacote.get("versao"), pacote.get("nome")) != (versao, nome):
            raise ValueError("O arquivo pertence a outra versão, solicitação ou requisito.")
        resultados = pacote.get("resultados")
    else:
        if caminho.stem != f"Resultados - {nome}":
            raise ValueError("O nome do arquivo de resultados precisa corresponder ao roteiro aberto.")
        resultados = pacote
    if not isinstance(resultados, dict) or not resultados:
        raise ValueError("O arquivo não contém resultados para importar.")
    desconhecidos = resultados.keys() - (set(codigos) | {"_relatorio"})
    if desconhecidos:
        raise ValueError(f"O roteiro aberto não contém estes casos: {', '.join(sorted(desconhecidos))}.")
    for codigo, registro in resultados.items():
        if not isinstance(registro, dict):
            raise ValueError(f"Registro inválido em {codigo}.")
        if codigo == "_relatorio":
            if not isinstance(registro.get("assinatura", ""), str):
                raise ValueError("A assinatura do relatório precisa ser texto.")
            continue
        if registro.get("status", STATUS[0]) not in STATUS:
            raise ValueError(f"Situação inválida em {codigo}.")
        if any(not isinstance(registro.get(campo, ""), str) for campo in ("observado", "notas", "evidencias")):
            raise ValueError(f"Os campos de observação e evidências precisam ser texto em {codigo}.")
        achados = registro.get("achados", [])
        if not isinstance(achados, list) or any(
            not isinstance(achado, dict)
            or any(not isinstance(achado.get(campo), str) for campo in ("tipo", "titulo", "descricao"))
            or not isinstance(achado.get("versao", ""), str)
            for achado in achados
        ):
            raise ValueError(f"Achados inválidos em {codigo}.")
    return resultados


ASSINATURA_PADRAO = "Atenciosamente,\nJonas Arcelino de Macêdo"
TIPOS_ACHADO = ("Ajuste", "Adaptação", "Implementação", "Erro de fábrica")
MODELO_ACHADO = """PROBLEMA:


COMO SIMULAR:


RESULTADO ESPERADO:


BASE/ARQUIVOS:


EMPRESA:


PERÍODO:
"""


def assinatura_do_relatorio(resultados):
    return resultados.get("_relatorio", {}).get("assinatura", ASSINATURA_PADRAO)


def texto_achado(achado):
    titulo = f"{achado['tipo']} — {achado['titulo']}"
    if achado.get("versao"):
        titulo += f" (versão prevista: {achado['versao']})"
    return titulo + "\n" + achado["descricao"]


def exportar_txt(caminho, nome, casos, resultados, versao=None):
    identificacao = f"{versao} | {nome}" if versao else nome
    linhas = [f"Resultado da homologação — {identificacao}", ""]
    for codigo, titulo, roteiro in casos:
        registro = resultados.get(codigo, {})
        linhas += [titulo, f"Resultado: {registro.get('status', STATUS[0])}"]
        for rotulo, valor in (
            ("Resultado esperado", roteiro.partition("Esperado:")[2].strip()),
            ("Resultado observado", registro.get("observado", "")),
            ("Observações", registro.get("notas", "")),
        ):
            if valor.strip():
                linhas.append(f"{rotulo}: {valor.strip()}")
        imagens, outras = evidencias_do_caso(nome, codigo, registro.get("evidencias", ""), versao)
        if imagens or outras:
            linhas.append("Evidências para anexar:")
            linhas.extend(f"- {imagem.name}" for imagem in imagens)
            linhas.extend(f"- {ref}" for ref in outras)
        for achado in registro.get("achados", []):
            linhas.extend(("", texto_achado(achado)))
        linhas.append("")
    assinatura = assinatura_do_relatorio(resultados)
    if assinatura:
        linhas.append(assinatura)
    Path(caminho).write_text("\n".join(linhas).rstrip() + "\n", encoding="utf-8-sig")


def carregar_roteiro(caminho):
    return interpretar_roteiro(caminho.read_text(encoding="utf-8-sig"))


def interpretar_roteiro(texto):
    partes = re.split(r"(?m)^(CT\d{2} — .+)$", texto)
    return partes[0].strip(), [
        (titulo[:4], titulo, texto.strip())
        for titulo, texto in zip(partes[1::2], partes[2::2])
    ]


def secoes_do_roteiro(texto):
    rotulos = {
        "Dados": "Dados",
        "Passos": "Passos para executar",
        "Esperado": "Resultado esperado",
    }
    padrao = r"(?m)^(Dados|Passos|Esperado):[ \t]*"
    marcadores = list(re.finditer(padrao, texto))
    if not marcadores:
        return [("Roteiro", texto)]
    secoes = []
    if texto[:marcadores[0].start()].strip():
        secoes.append(("Roteiro", texto[:marcadores[0].start()].strip()))
    for indice, marcador in enumerate(marcadores):
        fim = marcadores[indice + 1].start() if indice + 1 < len(marcadores) else len(texto)
        secoes.append((rotulos[marcador[1]], texto[marcador.end():fim].strip()))
    return secoes


def salvar_resultados(caminho, resultados):
    temporario = caminho.with_suffix(".tmp")
    temporario.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")
    temporario.replace(caminho)


def exportar_csv(caminho, casos, resultados):
    with open(caminho, "w", encoding="utf-8-sig", newline="") as saida:
        escritor = csv.writer(saida, delimiter=";")
        escritor.writerow([
            "Caso", "Título", "Resultado", "Resultado esperado",
            "Resultado observado", "Observações", "Evidências",
        ])
        for codigo, titulo, roteiro in casos:
            registro = resultados.get(codigo, {})
            escritor.writerow([
                codigo, titulo.removeprefix(f"{codigo} — "),
                registro.get("status", STATUS[0]), roteiro.partition("Esperado:")[2].strip(),
                registro.get("observado", ""), registro.get("notas", ""),
                registro.get("evidencias", ""),
            ])


IMAGENS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def pasta_evidencias(nome, codigo, versao=None):
    numero, _, requisito = nome.partition(" - ")
    base = ROOT / "Suprema Testes Manuais"
    if versao and versao != SEM_VERSAO:
        base = base / f"Versão {versao}"
    diretorios = sorted(base.glob(f"**/Solicitação {numero}"))
    for diretorio in diretorios:
        pasta = diretorio / (requisito or "Evidencias") / codigo
        if pasta.is_dir():
            return pasta
    return None


def evidencias_do_caso(nome, codigo, referencias, versao=None):
    caminhos = []
    pasta = pasta_evidencias(nome, codigo, versao)
    if not referencias.strip() and pasta:
        caminhos.append(pasta)
    outras = []
    for referencia in referencias.splitlines():
        referencia = referencia.strip().strip('"')
        if referencia.startswith(("http://", "https://")):
            outras.append(referencia)
        elif referencia:
            caminhos.append(Path(referencia))
    imagens = {}
    for caminho in caminhos:
        if not caminho.is_absolute():
            caminho = ROOT / caminho
        arquivos = sorted(caminho.rglob("*")) if caminho.is_dir() else [caminho]
        for arquivo in arquivos:
            if arquivo.suffix.lower() in IMAGENS and arquivo.is_file():
                imagens.setdefault(arquivo.resolve(), None)
        if not caminho.is_dir() and caminho.resolve() not in imagens:
            outras.append(str(caminho))
    return imagens, outras


def exportar_relatorio(caminho, nome, referencia, casos, resultados, versao=None):
    e = html.escape
    estilos = """
    @page { size: A4; margin: 14mm; }
    body { margin: 0 auto; padding: 28px 20px; max-width: 1020px; color: #172b3a;
           font: 15px/1.5 'Segoe UI', sans-serif; background: #fff; }
    h1 { font-size: 28px; margin: 0; } h2 { font-size: 20px; margin: 0 0 8px; }
    header, article { border-top: 3px solid #146678; padding-top: 14px; margin-bottom: 22px; }
    article { margin-top: 24px; } p { margin: 4px 0 12px; }
    .texto { white-space: pre-wrap; overflow-wrap: anywhere; }
    .estado { display: inline-block; padding: 2px 9px; background: #e8f3f5; font-weight: 600; }
    figure { margin: 16px 0; break-inside: avoid; }
    img { display: block; max-width: 100%; max-height: 176mm; object-fit: contain; border: 1px solid #d1dee3; }
    figcaption { color: #435869; padding-top: 4px; overflow-wrap: anywhere; }
    h2, strong { break-after: avoid; }
    @media print { button { display: none; } body { padding: 0; } article + article { break-before: page; } }
    """
    trechos = [
        '<!doctype html><html lang="pt-BR"><meta charset="utf-8">',
        f'<title>Relatório QA | {e(nome)}</title><style>{estilos}</style><body>',
        '<header><h1>Relatório de testes manuais</h1>',
        f'<p>Suprema · {e(versao + " · " if versao else "")}Solicitação {e(nome)}</p>',
        '<button type="button" onclick="window.print()">Imprimir / salvar em PDF</button></header>',
    ]
    resumo = [f"{status}: {sum(resultados.get(c, {}).get('status', STATUS[0]) == status for c, _, _ in casos)}"
              for status in STATUS]
    trechos.append(f'<p><strong>{len(casos)} casos</strong> · {e(" · ".join(resumo))}</p>')
    if referencia:
        trechos.append(f'<details><summary>Preparação e dados de referência</summary><p class="texto">{e(referencia)}</p></details>')
    for codigo, titulo, roteiro in casos:
        registro = resultados.get(codigo, {})
        trechos.append(f'<article><h2>{e(titulo)}</h2><p class="estado">{e(registro.get("status", STATUS[0]))}</p>')
        for rotulo, valor in [
            ("Resultado esperado", roteiro.partition("Esperado:")[2].strip()),
            ("Resultado observado", registro.get("observado", "")),
            ("Observações", registro.get("notas", "")),
        ]:
            if valor.strip():
                trechos.append(f'<strong>{rotulo}</strong><p class="texto">{e(valor)}</p>')
        imagens, outras = evidencias_do_caso(nome, codigo, registro.get("evidencias", ""), versao)
        for numero, imagem in enumerate(imagens, 1):
            dados = base64.b64encode(imagem.read_bytes()).decode("ascii")
            legenda = e(f"{codigo} · Evidência {numero} · {imagem.name}")
            trechos.append(f'<figure><img src="data:{IMAGENS[imagem.suffix.lower()]};base64,{dados}" alt="{legenda}"><figcaption>{legenda}</figcaption></figure>')
        if outras:
            refs = e(chr(10).join(outras))
            trechos.append(f'<strong>Outras referências</strong><p class="texto">{refs}</p>')
        for achado in registro.get("achados", []):
            trechos.append(f'<strong>Achado</strong><p class="texto">{e(texto_achado(achado))}</p>')
        trechos.append('</article>')
    assinatura = assinatura_do_relatorio(resultados)
    if assinatura:
        trechos.append(f'<footer class="texto">{e(assinatura)}</footer>')
    Path(caminho).write_text("\n".join(trechos) + '</body></html>', encoding="utf-8")


class Aplicativo:
    def __init__(self, janela):
        self.janela = janela
        self.roteiros = listar_roteiros()
        if not self.roteiros:
            raise ValueError("Nenhum roteiro de testes encontrado.")
        self.roteiro_atual = None
        self.indice = 0
        janela.geometry("1080x760")
        janela.minsize(850, 675)
        quadro = ttk.Frame(janela, padding=16)
        quadro.pack(fill="both", expand=True)
        quadro.columnconfigure(1, weight=1)
        quadro.rowconfigure(1, weight=1)
        cabecalho = ttk.Frame(quadro)
        cabecalho.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        escolhas = ttk.Frame(cabecalho)
        escolhas.pack(anchor="w", pady=(4, 8))
        self.filtros = []
        for coluna, (rotulo, largura) in enumerate(
            (("Versão do Suprema", 20), ("Solicitação", 18), ("Requisito", 16))
        ):
            ttk.Label(escolhas, text=rotulo).grid(row=0, column=coluna, sticky="w")
            seletor = ttk.Combobox(escolhas, state="readonly", width=largura)
            seletor.grid(row=1, column=coluna, sticky="w", padx=(0, 8))
            seletor.bind("<<ComboboxSelected>>", self.trocar_roteiro)
            self.filtros.append(seletor)
        ttk.Button(escolhas, text="Incluir roteiro", command=lambda: self.editar_roteiro(novo=True)).grid(row=1, column=3, padx=(0, 6))
        ttk.Button(escolhas, text="Editar roteiro", command=self.editar_roteiro).grid(row=1, column=4)
        self.resumo = ttk.Label(cabecalho)
        self.resumo.pack(anchor="w")
        acoes = ttk.Frame(cabecalho)
        acoes.pack(anchor="w", pady=(5, 0))
        ttk.Button(acoes, text="Assinatura…", command=self.editar_assinatura).pack(side="left")
        ttk.Button(acoes, text="Exportar TXT", command=self.relatorio_txt).pack(side="left", padx=6)
        self.botao_achados = ttk.Button(acoes, text="Achados do caso…", command=self.editar_achados)
        self.botao_achados.pack(side="left")
        ttk.Button(acoes, text="Importar roteiro…", command=self.importar_roteiro).pack(side="left", padx=6)
        ttk.Button(acoes, text="Exportar roteiro…", command=self.exportar_roteiro).pack(side="left")
        menu_resultados = ttk.Menubutton(acoes, text="Resultados")
        opcoes_resultados = tk.Menu(menu_resultados, tearoff=False)
        opcoes_resultados.add_command(label="Importar resultados…", command=self.importar_resultados)
        opcoes_resultados.add_command(label="Exportar resultados…", command=self.exportar_resultados)
        menu_resultados.configure(menu=opcoes_resultados)
        menu_resultados.pack(side="left", padx=6)

        self.lista = tk.Listbox(quadro, width=36, exportselection=False)
        self.lista.grid(row=1, column=0, sticky="ns", padx=(0, 12))
        self.lista.bind("<<ListboxSelect>>", self.selecionar)
        detalhe = ttk.Frame(quadro)
        detalhe.grid(row=1, column=1, sticky="nsew")
        self.titulo = ttk.Label(detalhe, wraplength=560, font=("Segoe UI", 13, "bold"))
        self.titulo.pack(anchor="w")
        self.passos = scrolledtext.ScrolledText(detalhe, wrap="word", height=8, font=("Segoe UI", 10))
        self.passos.tag_configure("secao", font=("Segoe UI", 10, "bold"), foreground="#14596b")
        self.passos.pack(fill="both", expand=True, pady=8)
        ttk.Label(detalhe, text="Resultado").pack(anchor="w")
        self.status = ttk.Combobox(detalhe, values=STATUS, state="readonly")
        self.status.pack(anchor="w", pady=(0, 8))
        self.campos = {}
        for chave, rotulo, altura in (
            ("observado", "Resultado observado", 3),
            ("notas", "Observações da execução", 4),
            ("evidencias", "Evidências (um caminho ou link por linha)", 2),
        ):
            ttk.Label(detalhe, text=rotulo).pack(anchor="w")
            if chave == "notas":
                ttk.Label(detalhe, text="Registre o contexto, as ressalvas ou o motivo do bloqueio.").pack(anchor="w")
            campo = scrolledtext.ScrolledText(detalhe, wrap="word", height=altura, font=("Segoe UI", 10), undo=True)
            campo.pack(fill="x", pady=(0, 4))
            self.campos[chave] = campo
        ttk.Button(detalhe, text="Anexar imagens…", command=self.anexar_imagens).pack(anchor="w")
        botoes = ttk.Frame(detalhe)
        botoes.pack(fill="x", pady=10)
        ttk.Button(botoes, text="Salvar", command=self.salvar).pack(side="left")
        ttk.Button(botoes, text="Salvar e avançar", command=self.avancar).pack(side="left", padx=6)
        ttk.Button(botoes, text="Dados de referência", command=self.mostrar_referencia).pack(side="left")
        ttk.Button(botoes, text="Relatório QA", command=self.relatorio).pack(side="right", padx=(6, 0))
        ttk.Button(botoes, text="Exportar CSV", command=self.exportar).pack(side="right")
        janela.protocol("WM_DELETE_WINDOW", self.fechar)
        self.abrir_roteiro(self.atualizar_filtros())

    def atualizar_filtros(self, chave=None):
        preferidos = (chave[0], *filtros_do_roteiro(chave[1])) if chave else [
            seletor.get() for seletor in self.filtros
        ]
        candidatos = {chave: (chave[0], *filtros_do_roteiro(chave[1])) for chave in self.roteiros}
        for coluna, (seletor, preferido) in enumerate(zip(self.filtros, preferidos)):
            opcoes = sorted({valores[coluna] for valores in candidatos.values()},
                            key=lambda valor: (valor == SEM_VERSAO, valor.casefold()))
            escolha = preferido if preferido in opcoes else opcoes[0]
            seletor.configure(values=opcoes)
            seletor.set(escolha)
            candidatos = {chave: valores for chave, valores in candidatos.items() if valores[coluna] == escolha}
        return next(iter(candidatos))

    def exportar_resultados(self):
        if not self.salvar(atualizar=False):
            return
        codigos = {codigo for codigo, _, _ in self.casos}
        resultados = {codigo: registro for codigo, registro in self.resultados.items()
                      if codigo in codigos or codigo == "_relatorio"}
        if not resultados:
            messagebox.showinfo("Exportar resultados", "Este roteiro ainda está sem resultados gravados.", parent=self.janela)
            return
        versao, nome = self.versao_atual, self.roteiro_atual
        caminho = filedialog.asksaveasfilename(
            parent=self.janela, title="Exportar resultados", defaultextension=".json",
            initialfile=f"Resultados compartilhados - {versao} - {nome}.json",
            filetypes=[("Resultados do Suprema", "*.json")],
        )
        if not caminho:
            return
        try:
            destino = Path(caminho)
            if destino.suffix.lower() != ".json":
                raise ValueError("Use a extensão .json para exportar os resultados.")
            if destino.name.lower().startswith("resultados - "):
                raise ValueError("Use o nome sugerido ou outro nome para o arquivo de compartilhamento.")
            pacote = {"formato": FORMATO_RESULTADOS, "versao": versao, "nome": nome, "resultados": resultados}
            destino.write_text(json.dumps(pacote, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except (OSError, ValueError) as erro:
            messagebox.showerror("Falha ao exportar resultados", str(erro), parent=self.janela)

    def importar_resultados(self):
        caminho = filedialog.askopenfilename(
            parent=self.janela, title="Importar resultados", filetypes=[("Resultados do Suprema", "*.json")],
        )
        if not caminho:
            return
        versao, nome = self.versao_atual, self.roteiro_atual
        try:
            importados = ler_resultados_para_importar(
                Path(caminho), versao, nome, (codigo for codigo, _, _ in self.casos),
            )
        except (OSError, ValueError) as erro:
            messagebox.showerror("Falha ao ler resultados", str(erro), parent=self.janela)
            return
        if not self.salvar(atualizar=False):
            return
        alterados = {codigo: registro for codigo, registro in importados.items()
                     if registro != self.resultados.get(codigo)}
        if not alterados:
            messagebox.showinfo("Importar resultados", "Os registros do arquivo já estão no roteiro.", parent=self.janela)
            return
        conflitos = alterados.keys() & self.resultados.keys()
        janela = tk.Toplevel(self.janela)
        janela.title("Importar resultados")
        janela.transient(self.janela)
        janela.minsize(520, 285)
        quadro = ttk.Frame(janela, padding=12)
        quadro.pack(fill="both", expand=True)
        ttk.Label(quadro, text=f"Destino  {versao}  |  {nome}").pack(anchor="w", pady=(0, 4))
        if Path(caminho).stem == f"Resultados - {nome}":
            ttk.Label(quadro, text="Confirme a versão no destino antes de importar um arquivo local.").pack(anchor="w")
        linhas = []
        for codigo, registro in alterados.items():
            if codigo == "_relatorio":
                rotulo = "Assinatura do relatório"
            else:
                rotulo = f"{codigo} | {registro.get('status', STATUS[0])}"
            acao = "Substituir registro existente" if codigo in conflitos else "Adicionar registro"
            linhas.append(f"{rotulo}  |  {acao}")
        previa = scrolledtext.ScrolledText(quadro, width=58, height=min(len(linhas), 10), wrap="word")
        previa.insert("1.0", "\n".join(linhas))
        previa.configure(state="disabled")
        previa.pack(fill="both", expand=True, pady=8)

        def gravar():
            if conflitos and not messagebox.askyesno(
                "Substituir registros",
                "Substituir os registros existentes indicados na prévia pelos dados do arquivo?",
                parent=janela,
            ):
                return
            if self.persistir({**self.resultados, **alterados}, janela):
                janela.destroy()
                self.mostrar(self.indice)

        ttk.Button(quadro, text="Importar", command=gravar).pack(side="right")
        ttk.Button(quadro, text="Cancelar", command=janela.destroy).pack(side="right", padx=6)
        janela.grab_set()

    def exportar_roteiro(self):
        versao, nome = self.versao_atual, self.roteiro_atual
        origem = self.roteiros[versao, nome]
        caminho = filedialog.asksaveasfilename(
            parent=self.janela, title="Exportar roteiro", defaultextension=".json",
            initialfile=f"Roteiro - {versao} - {nome}.json",
            filetypes=[("Roteiro do Suprema", "*.json")],
        )
        if not caminho:
            return
        try:
            destino = Path(caminho)
            if destino.suffix.lower() != ".json":
                raise ValueError("Use a extensão .json para exportar o roteiro.")
            if destino.name.lower().startswith("resultados - "):
                raise ValueError("Use um nome diferente dos arquivos de resultados.")
            pacote = {
                "formato": FORMATO_ROTEIRO,
                "versao": versao,
                "nome": nome,
                "roteiro": origem.read_text(encoding="utf-8-sig"),
            }
            destino.write_text(json.dumps(pacote, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except (OSError, ValueError) as erro:
            messagebox.showerror("Falha ao exportar roteiro", str(erro), parent=self.janela)

    def importar_roteiro(self):
        caminho = filedialog.askopenfilename(
            parent=self.janela, title="Importar roteiro",
            filetypes=[("Roteiros do Suprema", "*.json *.txt"), ("JSON", "*.json"), ("TXT", "*.txt")],
        )
        if not caminho:
            return
        try:
            versao, nome, texto = ler_roteiro_para_importar(Path(caminho))
            _, casos = interpretar_roteiro(texto)
            codigos = [codigo for codigo, _, _ in casos]
            if not casos or len(codigos) != len(set(codigos)):
                raise ValueError("O roteiro precisa ter ao menos um caso e códigos CT únicos (ex.: CT01 — Título).")
            if any(not corpo for _, _, corpo in casos):
                raise ValueError("Preencha o conteúdo de todos os casos antes de importar.")
        except (OSError, ValueError) as erro:
            messagebox.showerror("Falha ao ler roteiro", str(erro), parent=self.janela)
            return

        solicitacao, _, requisito = nome.partition(" - ")
        janela = tk.Toplevel(self.janela)
        janela.title("Importar roteiro")
        janela.transient(self.janela)
        janela.minsize(480, 330)
        quadro = ttk.Frame(janela, padding=12)
        quadro.pack(fill="both", expand=True)
        campos = []
        for rotulo, valor in (
            ("Versão do Suprema", versao),
            ("Solicitação", solicitacao),
            ("Requisito (opcional)", requisito),
        ):
            ttk.Label(quadro, text=rotulo).pack(anchor="w")
            campo = ttk.Entry(quadro, width=48)
            campo.insert(0, valor)
            campo.pack(fill="x", pady=(0, 6))
            campos.append(campo)
        ttk.Label(quadro, text=f"Casos encontrados ({len(casos)})").pack(anchor="w")
        previa = scrolledtext.ScrolledText(quadro, width=52, height=min(len(casos), 8), wrap="word")
        previa.insert("1.0", "\n".join(titulo for _, titulo, _ in casos))
        previa.configure(state="disabled")
        previa.pack(fill="both", expand=True, pady=(0, 8))

        def gravar():
            versao, solicitacao, requisito = (campo.get().strip() for campo in campos)
            try:
                for valor in (versao, solicitacao, requisito):
                    if re.search(r'[<>:"/\\|?*\x00-\x1f]', valor) or valor.endswith("."):
                        raise ValueError("Use uma versão, solicitação e requisito sem caracteres inválidos para nomes de arquivo.")
                if not versao or not solicitacao or " - " in solicitacao:
                    raise ValueError("Informe a versão e a solicitação. Preencha o requisito no campo próprio.")
                nome = f"{solicitacao} - {requisito}" if requisito else solicitacao
                roteiros = listar_roteiros()
                for existente, nome_existente in roteiros:
                    if existente.casefold() == versao.casefold():
                        versao = existente
                        if tuple(s.casefold() for s in filtros_do_roteiro(nome_existente)) == (
                            solicitacao.casefold(), (requisito or "Geral").casefold()
                        ):
                            raise ValueError("Já existe um roteiro para esta versão, solicitação e requisito.")
                pasta = ROOT / "Suprema Testes Manuais" / f"Versão {versao}" / f"Solicitação {solicitacao}"
                destino = pasta / f"Casos de Teste - {nome}.txt"
                resultados = pasta / f"Resultados - {nome}.json"
                legado = ROOT / resultados.name
                if resultados.exists() or (
                    versao == "8.10a" and legado.exists() and not (ROOT / destino.name).exists()
                ):
                    raise ValueError("Já existe um arquivo de resultados para este roteiro.")
                if not self.salvar(atualizar=False):
                    return
                pasta.mkdir(parents=True, exist_ok=True)
                with destino.open("x", encoding="utf-8-sig") as arquivo:
                    arquivo.write(texto)
                self.roteiros = listar_roteiros()
                self.abrir_roteiro((versao, nome))
            except (OSError, ValueError) as erro:
                messagebox.showerror("Falha ao importar roteiro", str(erro), parent=janela)
                return
            janela.destroy()

        ttk.Button(quadro, text="Importar", command=gravar).pack(side="right")
        ttk.Button(quadro, text="Cancelar", command=janela.destroy).pack(side="right", padx=6)
        janela.grab_set()
        campos[0].focus_set()

    def editar_roteiro(self, novo=False):
        if not self.salvar(atualizar=False):
            return
        nome_atual = self.roteiro_atual
        versao_atual = self.versao_atual
        janela = tk.Toplevel(self.janela)
        janela.title("Incluir solicitação e requisito" if novo else "Editar roteiro")
        janela.geometry("760x580")
        janela.transient(self.janela)
        quadro = ttk.Frame(janela, padding=12)
        quadro.pack(fill="both", expand=True)
        if novo:
            campos = ttk.Frame(quadro)
            campos.pack(fill="x", pady=(0, 6))
            ttk.Label(campos, text="Versão do Suprema").grid(row=0, column=2, sticky="w", padx=12)
            versao = ttk.Combobox(campos, values=self.filtros[0]["values"], width=18)
            versao.set(versao_atual)
            versao.grid(row=1, column=2, sticky="w", padx=12)
            ttk.Label(campos, text="Nº da solicitação").grid(row=0, column=0, sticky="w")
            solicitacao = ttk.Entry(campos, width=18)
            solicitacao.grid(row=1, column=0, sticky="w", padx=(0, 12))
            ttk.Label(campos, text="Nº do requisito").grid(row=0, column=1, sticky="w")
            requisito = ttk.Entry(campos, width=12)
            requisito.grid(row=1, column=1, sticky="w")
            requisito.insert(0, "1")
        else:
            ttk.Label(quadro, text=nome_atual).pack(anchor="w", pady=(0, 6))
        ttk.Label(quadro, text="Use CT01 — Título e preencha Dados, Passos e Esperado em cada caso.").pack(anchor="w")
        campo = scrolledtext.ScrolledText(quadro, wrap="word", font=("Segoe UI", 10))
        campo.pack(fill="both", expand=True, pady=6)
        modelo = ("SUPREMA — Solicitação e requisito\n"
                  "Preparação: empresa, período, build e base de teste.\n\n"
                  "CT01 — Título do caso\n"
                  "Dados: informe a massa e as condições.\n"
                  "Passos:\n1. Descreva a primeira ação.\n"
                  "Esperado: descreva o que deve ser observado.")
        campo.insert("1.0", modelo if novo else self.roteiros[versao_atual, nome_atual].read_text(encoding="utf-8-sig"))

        def gravar():
            chave = nome_atual
            versao_destino = versao_atual
            texto = campo.get("1.0", "end-1c").strip()
            _, casos = interpretar_roteiro(texto)
            ids = [codigo for codigo, _, _ in casos]
            try:
                if novo:
                    versao_destino = versao.get().strip()
                    if versao_destino != SEM_VERSAO and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+[a-zA-Z0-9]*", versao_destino):
                        raise ValueError("Informe uma versão no formato 8.10a ou selecione Sem versão.")
                    numeros = (solicitacao.get().strip().lstrip("#"), requisito.get().strip())
                    if any(not re.fullmatch(r"[0-9]+", numero) or int(numero) == 0 for numero in numeros):
                        raise ValueError("Informe números positivos para a solicitação e o requisito.")
                    numero_solicitacao, numero_requisito = map(int, numeros)
                    chave = f"{numero_solicitacao} - Requisito {numero_requisito}"
                if not casos or len(ids) != len(set(ids)):
                    raise ValueError("Inclua ao menos um caso e use um código CT diferente para cada caso.")
                if any(not {"Passos para executar", "Resultado esperado"} <=
                       {rotulo for rotulo, valor in secoes_do_roteiro(corpo) if valor}
                       for _, _, corpo in casos):
                    raise ValueError("Preencha Passos e Esperado em todos os casos.")
                if novo:
                    if any((v.casefold(), n.casefold()) == (versao_destino.casefold(), chave.casefold())
                           for v, n in listar_roteiros()):
                        raise ValueError("Já existe um roteiro com esse nome nesta versão.")
                    pasta = (ROOT / "Suprema Testes Manuais" / f"Versão {versao_destino}"
                             / f"Solicitação {numero_solicitacao}")
                    pasta.mkdir(parents=True, exist_ok=True)
                    destino = pasta / f"Casos de Teste - {chave}.txt"
                else:
                    destino = self.roteiros[versao_atual, nome_atual]
                    if destino.parent == ROOT:
                        versao_destino = versao_do_cabecalho(texto.splitlines()[0])
                        if versao_destino != versao_atual and (versao_destino, chave) in self.roteiros:
                            raise ValueError("Já existe um roteiro com esse nome nesta versão.")
                with destino.open("x" if novo else "w", encoding="utf-8-sig") as arquivo:
                    arquivo.write(texto + "\n")
                self.roteiros = listar_roteiros()
                self.abrir_roteiro((versao_destino, chave))
            except (ValueError, OSError) as erro:
                messagebox.showerror("Falha ao salvar roteiro", str(erro), parent=janela)
                return
            janela.destroy()

        ttk.Button(quadro, text="Salvar roteiro", command=gravar).pack(anchor="e")
        janela.grab_set()
        if novo:
            solicitacao.focus_set()

    def abrir_roteiro(self, chave):
        versao, nome = chave
        caminho = self.roteiros[chave]
        referencia, casos = carregar_roteiro(caminho)
        if not casos:
            raise ValueError(f"Roteiro sem casos: {nome}")
        arquivo = caminho.with_name(f"Resultados - {nome}.json")
        legado = ROOT / arquivo.name
        if (versao == "8.10a" and not arquivo.exists() and legado.exists()
                and not (ROOT / caminho.name).exists()):
            arquivo = legado
        resultados = json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else {}
        self.referencia, self.casos = referencia, casos
        self.arquivo_resultados = arquivo
        self.resultados = resultados
        self.roteiro_atual = nome
        self.versao_atual = versao
        self.atualizar_filtros(chave)
        self.janela.title(f"Suprema | {versao} | Testes manuais #{nome}")
        self.mostrar(0)

    def trocar_roteiro(self, _evento):
        anterior = self.versao_atual, self.roteiro_atual
        chave = self.atualizar_filtros()
        if chave == anterior:
            return
        if self.salvar(atualizar=False):
            try:
                self.abrir_roteiro(chave)
                return
            except (OSError, ValueError) as erro:
                messagebox.showerror("Falha ao abrir roteiro", str(erro), parent=self.janela)
        self.atualizar_filtros(anterior)

    def mostrar(self, indice):
        self.indice = indice
        self.lista.delete(0, tk.END)
        for codigo, _, _ in self.casos:
            self.lista.insert(tk.END, f"{codigo}   {self.resultados.get(codigo, {}).get('status', STATUS[0])}")
        self.lista.selection_set(indice)
        self.lista.see(indice)
        codigo, titulo, texto = self.casos[indice]
        registro = self.resultados.get(codigo, {})
        self.titulo.config(text=titulo)
        self.passos.config(state="normal")
        self.passos.delete("1.0", tk.END)
        for rotulo, conteudo in secoes_do_roteiro(texto):
            self.passos.insert(tk.END, rotulo + "\n", "secao")
            self.passos.insert(tk.END, conteudo + "\n\n")
        self.passos.see("1.0")
        self.passos.config(state="disabled")
        self.status.set(registro.get("status", STATUS[0]))
        quantidade = len(registro.get("achados", []))
        self.botao_achados.config(text=f"Achados do caso ({quantidade})…" if quantidade else "Achados do caso…")

        for chave, campo in self.campos.items():
            campo.delete("1.0", tk.END)
            campo.insert("1.0", registro.get(chave, ""))
            campo.edit_reset()
            campo.see("1.0")
        self.resumo.config(text="   |   ".join(
            f"{status}: {sum(self.resultados.get(codigo, {}).get('status', STATUS[0]) == status for codigo, _, _ in self.casos)}"
            for status in STATUS
        ))

    def salvar(self, atualizar=True):
        codigo = self.casos[self.indice][0]
        anterior = self.resultados.get(codigo, {})
        registro = {"status": self.status.get()}
        registro.update({chave: campo.get("1.0", "end-1c") for chave, campo in self.campos.items()})
        if registro["status"] != anterior.get("status", STATUS[0]) or any(
            registro[chave] != anterior.get(chave, "") for chave in self.campos
        ):
            novos = {**self.resultados, codigo: {**anterior, **registro}}
            if not self.persistir(novos, self.janela):
                return False
        if atualizar:
            self.mostrar(self.indice)
        return True

    def selecionar(self, _evento):
        selecao = self.lista.curselection()
        if not selecao or selecao[0] == self.indice:
            return
        if self.salvar(atualizar=False):
            self.mostrar(selecao[0])
        else:
            self.lista.selection_clear(0, tk.END)
            self.lista.selection_set(self.indice)

    def avancar(self):
        if self.salvar(atualizar=False):
            self.mostrar(min(self.indice + 1, len(self.casos) - 1))

    def fechar(self):
        if self.salvar(atualizar=False):
            self.janela.destroy()

    def mostrar_referencia(self):
        janela = tk.Toplevel(self.janela)
        janela.title("Preparação e dados de referência")
        texto = tk.Text(janela, wrap="none", width=87, height=20)
        texto.pack(fill="both", expand=True, padx=12, pady=12)
        texto.insert("1.0", self.referencia)
        texto.config(state="disabled")

    def persistir(self, novos, janela):
        try:
            salvar_resultados(self.arquivo_resultados, novos)
        except OSError as erro:
            messagebox.showerror("Falha ao salvar", str(erro), parent=janela)
            return False
        self.resultados = novos
        return True

    def editar_assinatura(self):
        if not self.salvar(atualizar=False):
            return
        janela = tk.Toplevel(self.janela)
        janela.title("Assinatura do relatório")
        janela.transient(self.janela)
        janela.grab_set()
        campo = tk.Text(janela, width=46, height=4)
        campo.pack(padx=12, pady=12)
        campo.insert("1.0", assinatura_do_relatorio(self.resultados))

        def gravar():
            metadados = {**self.resultados.get("_relatorio", {}), "assinatura": campo.get("1.0", "end-1c").strip()}
            if self.persistir({**self.resultados, "_relatorio": metadados}, janela):
                janela.destroy()

        ttk.Button(janela, text="Salvar assinatura", command=gravar).pack(pady=(0, 12))

    def editar_achados(self):
        if not self.salvar(atualizar=False):
            return
        codigo = self.casos[self.indice][0]
        registro = self.resultados.get(codigo, {})
        achados = list(registro.get("achados", []))
        janela = tk.Toplevel(self.janela)
        janela.title(f"Achados | {self.roteiro_atual} | {codigo}")
        janela.geometry("760x640")
        janela.minsize(580, 450)
        janela.transient(self.janela)
        janela.grab_set()
        quadro = ttk.Frame(janela, padding=12)
        quadro.pack(fill="both", expand=True)
        ttk.Label(quadro, text="Achados do caso").pack(anchor="w")
        selecao = ttk.Combobox(quadro, state="readonly")
        selecao.pack(fill="x", pady=(0, 8))
        entradas = {}
        for chave, rotulo in (("tipo", "Tipo"), ("titulo", "Título"), ("versao", "Versão prevista (opcional)")):
            ttk.Label(quadro, text=rotulo).pack(anchor="w")
            if chave == "tipo":
                campo = ttk.Combobox(quadro, values=TIPOS_ACHADO, state="readonly")
            elif chave == "versao":
                campo = ttk.Combobox(quadro, values=[v for v in self.filtros[0]["values"] if v != SEM_VERSAO])
            else:
                campo = ttk.Entry(quadro)
            campo.pack(fill="x", pady=(0, 5))
            entradas[chave] = campo
        descricao = ttk.Frame(quadro)
        descricao.pack(fill="x", pady=(4, 4))
        ttk.Label(descricao, text="Descrição do achado").pack(side="left")
        corpo = scrolledtext.ScrolledText(quadro, wrap="word", height=12, font=("Segoe UI", 10), undo=True)
        corpo.pack(fill="both", expand=True)

        def ler_formulario():
            return {**{chave: campo.get().strip() for chave, campo in entradas.items()},
                    "descricao": corpo.get("1.0", "end-1c").strip()}

        def carregar(indice):
            nonlocal atual, original
            selecao.configure(values=("Novo achado", *(f"{i}. {a['tipo']} — {a['titulo']}"
                                                       for i, a in enumerate(achados, 1))))
            selecao.current(indice)
            achado = achados[indice - 1] if indice else {}
            entradas["tipo"].set(achado.get("tipo", TIPOS_ACHADO[0]))
            for chave in ("titulo", "versao"):
                entradas[chave].delete(0, tk.END)
                entradas[chave].insert(0, achado.get(chave, ""))
            corpo.delete("1.0", tk.END)
            corpo.insert("1.0", achado.get("descricao", ""))
            corpo.edit_reset()
            atual = indice
            original = ler_formulario()
            exportar_botao.state(["!disabled"] if indice else ["disabled"])

        def confirmar_saida():
            return ler_formulario() == original or messagebox.askyesno(
                "Alterações pendentes", "Descartar as alterações deste achado?", parent=janela
            )

        def trocar_achado(_evento):
            if confirmar_saida():
                carregar(selecao.current())
            else:
                selecao.current(atual)

        def inserir_modelo():
            if corpo.get("1.0", "end-1c").strip():
                messagebox.showinfo("Modelo de achado", "Use o modelo em uma descrição vazia.", parent=janela)
                return
            corpo.delete("1.0", tk.END)
            corpo.insert("1.0", MODELO_ACHADO)
            corpo.mark_set(tk.INSERT, "2.0")
            corpo.focus_set()

        def gravar():
            nonlocal achados
            achado = ler_formulario()
            rotulos = set(MODELO_ACHADO.splitlines())
            if not achado["titulo"] or not any(linha.strip() not in rotulos
                                                for linha in achado["descricao"].splitlines()):
                messagebox.showerror("Preencha o achado", "Informe o título e descreva o que foi observado.", parent=janela)
                return
            indice = selecao.current()
            atualizados = achados.copy()
            if indice:
                atualizados[indice - 1] = achado
            else:
                atualizados.append(achado)
            novos = {**self.resultados, codigo: {**self.resultados.get(codigo, {}), "achados": atualizados}}
            if self.persistir(novos, janela):
                achados = atualizados
                carregar(indice or len(achados))
                self.mostrar(self.indice)

        def exportar_achado():
            indice = selecao.current()
            if not indice:
                messagebox.showinfo("Exportar achado", "Salve o achado e selecione-o para exportar.", parent=janela)
                return
            caminho = filedialog.asksaveasfilename(
                parent=janela, defaultextension=".txt", initialfile=f"Achado - {self.roteiro_atual} - {codigo}.txt",
                filetypes=[("Texto", "*.txt")],
            )
            if caminho:
                try:
                    texto = (f"Suprema | {self.versao_atual} | Solicitação {self.roteiro_atual} | {codigo}\n\n"
                             + texto_achado(achados[indice - 1]))
                    assinatura = assinatura_do_relatorio(self.resultados)
                    Path(caminho).write_text(texto + ("\n\n" + assinatura if assinatura else "") + "\n", encoding="utf-8-sig")
                except OSError as erro:
                    messagebox.showerror("Falha ao exportar achado", str(erro), parent=janela)

        atual = 0
        original = {}
        janela.protocol("WM_DELETE_WINDOW", lambda: janela.destroy() if confirmar_saida() else None)
        selecao.bind("<<ComboboxSelected>>", trocar_achado)
        ttk.Button(descricao, text="Inserir modelo", command=inserir_modelo).pack(side="right")
        botoes = ttk.Frame(quadro)
        botoes.pack(fill="x", pady=(8, 0))
        ttk.Button(botoes, text="Salvar achado", command=gravar).pack(side="left")
        exportar_botao = ttk.Button(botoes, text="Exportar achado salvo em TXT", command=exportar_achado)
        exportar_botao.pack(side="left", padx=6)
        carregar(1 if achados else 0)

    def relatorio_txt(self):
        if not self.salvar():
            return
        caminho = filedialog.asksaveasfilename(
            parent=self.janela, defaultextension=".txt", initialfile=f"Relatório QA - {self.roteiro_atual}.txt",
            filetypes=[("Texto", "*.txt")],
        )
        if caminho:
            try:
                exportar_txt(caminho, self.roteiro_atual, self.casos, self.resultados, self.versao_atual)
            except OSError as erro:
                messagebox.showerror("Falha ao exportar TXT", str(erro), parent=self.janela)

    def anexar_imagens(self):
        codigo = self.casos[self.indice][0]
        pasta = pasta_evidencias(self.roteiro_atual, codigo, self.versao_atual)
        arquivos = filedialog.askopenfilenames(
            parent=self.janela, initialdir=pasta or ROOT,
            filetypes=[("Imagens", "*.png *.jpg *.jpeg *.webp")],
        )
        if arquivos:
            campo = self.campos["evidencias"]
            referencias = campo.get("1.0", "end-1c").splitlines()
            referencias.extend(str(Path(arquivo)) for arquivo in arquivos)
            campo.delete("1.0", tk.END)
            campo.insert("1.0", "\n".join(dict.fromkeys(referencias)))
            self.salvar()

    def relatorio(self):
        if not self.salvar():
            return
        arquivo = filedialog.asksaveasfilename(
            parent=self.janela, defaultextension=".html",
            initialfile=f"Relatório QA - {self.roteiro_atual}.html",
            filetypes=[("Relatório HTML", "*.html")],
        )
        if not arquivo:
            return
        try:
            exportar_relatorio(arquivo, self.roteiro_atual, self.referencia, self.casos,
                               self.resultados, self.versao_atual)
            os.startfile(arquivo)
        except OSError as erro:
            messagebox.showerror("Falha no relatório QA", str(erro), parent=self.janela)

    def exportar(self):
        if not self.salvar():
            return
        arquivo = filedialog.asksaveasfilename(
            parent=self.janela, defaultextension=".csv", initialfile=f"Resultados - {self.roteiro_atual}.csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not arquivo:
            return
        try:
            exportar_csv(arquivo, self.casos, self.resultados)
        except OSError as erro:
            messagebox.showerror("Falha ao exportar", str(erro), parent=self.janela)


if __name__ == "__main__":
    janela = tk.Tk()
    try:
        app = Aplicativo(janela)
    except (OSError, ValueError) as erro:
        messagebox.showerror("Falha ao carregar a solicitação", str(erro), parent=janela)
        janela.destroy()
    else:
        janela.mainloop()
