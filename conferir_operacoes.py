"""Conferência local do exercício de três prints, sem executar a resposta do modelo."""
import ast
import re
import unicodedata

ATRIBUICOES = r"a\s*=\s*(\d{1,8}) e b\s*=\s*(\d{1,8})[.,]\s*"
PEDIDO = re.compile(
    r"(?:monte|escreva|crie) (?:um |o )?(?:codigo|programa)(?: em)? python com "
    + ATRIBUICOES +
    r"mostre em (?:tres|3) prints? a divisao inteira de a por b, o resto e o quadrado de ([ab])"
    r"[.!]?(?: explique cada saida[.!]?)?"
)
PEDIDO_EM_LINHAS = re.compile(
    r"use " + ATRIBUICOES +
    r"mostre em (?:tres|3) linhas quantas vezes b cabe em a, quanto sobra "
    r"e quanto vale ([ab]) vezes ele mesmo[.!?]?(?: explique cada saida[.!]?)?"
)


def ler_pedido(pergunta):
    texto = unicodedata.normalize("NFD", pergunta.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = " ".join(texto.replace("`", "").split())
    texto = re.sub(r"^maestro,?\s+", "", texto)
    pedido = PEDIDO.fullmatch(texto) or PEDIDO_EM_LINHAS.fullmatch(texto)
    if pedido:
        a, b, base = pedido.groups()
        return int(a), int(b), base
    return None


def valores_do_pedido(pergunta):
    pedido = ler_pedido(pergunta)
    return pedido[:2] if pedido else None


def expressao(no, nomes):
    if isinstance(no, ast.Name):
        return nomes.get(no.id)
    if isinstance(no, ast.Constant) and type(no.value) is int:
        return no.value
    if isinstance(no, ast.BinOp):
        return type(no.op), expressao(no.left, nomes), expressao(no.right, nomes)
    return None


def argumentos_impressos(chamada, nomes):
    valores = []
    for arg in chamada.args:
        partes = arg.values if isinstance(arg, ast.JoinedStr) else [arg]
        for parte in partes:
            if isinstance(parte, ast.Constant) and isinstance(parte.value, str):
                continue
            if isinstance(parte, ast.FormattedValue):
                if parte.format_spec or parte.conversion != -1:
                    return []
                parte = parte.value
            valores.append(expressao(parte, nomes))
    return valores


def conferir_codigo(resposta, a, b, base="a"):
    if b == 0:
        return ["O divisor precisa ser diferente de zero."]
    blocos = re.findall(r"^\s*```(?:python|py)?[ \t]*\n(.*?)^[ \t]*```[ \t]*$", resposta,
                        re.MULTILINE | re.DOTALL | re.IGNORECASE)
    if len(blocos) != 1:
        return ["Esperava um bloco de código."]
    try:
        comandos = ast.parse(blocos[0]).body
    except (SyntaxError, ValueError, RecursionError):
        return ["O bloco de código está incompleto ou inválido."]
    nomes = {}
    prints = []
    problemas = []
    for comando in comandos:
        if isinstance(comando, ast.Assign) and len(comando.targets) == 1 and isinstance(comando.targets[0], ast.Name):
            nome = comando.targets[0].id
            valor = expressao(comando.value, nomes)
            if nome in ("a", "b"):
                esperado = a if nome == "a" else b
                if valor != esperado:
                    problemas.append(f"A atribuição de {nome} difere do enunciado.")
                nomes[nome] = nome
            elif nome == "print" or valor is None:
                return ["Atribuição fora do formato verificável."]
            else:
                nomes[nome] = valor
        elif isinstance(comando, ast.Expr) and isinstance(comando.value, ast.Call):
            chamada = comando.value
            if not isinstance(chamada.func, ast.Name) or chamada.func.id != "print" or chamada.keywords:
                return ["Chamada fora do formato verificável."]
            prints.append(argumentos_impressos(chamada, nomes))
        else:
            return ["Comando fora do formato verificável."]
    if any((ast.Pow, "a", "b") in argumentos for argumentos in prints):
        problemas.append(f"O código calcula a ** b ({a} elevado a {b}). O pedido exige {base} ** 2.")
    explicacao = resposta.rsplit("```", 1)[-1]
    valor_base = a if base == "a" else b
    operando = rf"(?: de (?:a|{a})(?: por {b})?)?"
    rotulos = ((rf"divisão(?: inteira)?{operando}", a // b), (rf"resto(?: da divisão)?{operando}", a % b),
               (rf"(?:valor quadrado|quadrado)(?: de (?:{base}|{valor_base}))?", valor_base ** 2))
    for rotulo, esperado in rotulos:
        padrao = rf"\b{rotulo}\s*:\s*(-?\d+)(?!\d|[.,]\d)"
        for trecho in re.finditer(padrao, explicacao, re.IGNORECASE):
            if trecho.group(1) != str(esperado):
                problemas.append(f"Saída anunciada «{trecho.group()}». O valor pedido é {esperado}.")
    if len(prints) != 3:
        problemas.append(f"Foram encontrados {len(prints)} prints. O pedido exige três.")
    operacoes = (((ast.FloorDiv, "a", "b"),), ((ast.Mod, "a", "b"),),
                 ((ast.Pow, base, 2), (ast.Mult, base, base)))
    rotulos_codigo = ("a // b", "a % b", f"{base} ** 2")
    for i, alternativas in enumerate(operacoes):
        # Uma f-string pode exibir os operandos no rótulo, antes do resultado.
        if i >= len(prints) or not prints[i] or prints[i][-1] not in alternativas or any(
                v not in ("a", "b") for v in prints[i][:-1]):
            problemas.append(f"O print {i + 1} deve mostrar {rotulos_codigo[i]}.")
    return problemas


def resposta_conferida(pergunta, resposta, historico=()):
    pedido = ler_pedido(pergunta)
    if pedido is None:
        caixas = conferir_pedido_de_caixas(pergunta, resposta)
        if caixas is not None:
            return caixas
        return conferir_explicacao_dos_prints(pergunta, resposta, historico)
    a, b, base = pedido
    if b == 0:
        return "A divisão inteira e o resto exigem um divisor diferente de zero. Qual valor deseja usar para b?"
    problemas = conferir_codigo(resposta, a, b, base)
    # Código, rótulos e explicações são emitidos juntos para evitar conservar
    # uma afirmação incorreta da resposta bruta mesmo quando o código está certo.
    q, r = divmod(a, b)
    valor_base = a if base == "a" else b
    quadrado = valor_base ** 2
    titulo = "Código corrigido" if problemas else "Código conferido"
    return (f'{titulo}\n\n```python\na = {a}\nb = {b}\n\n'
            'print("Divisão inteira:", a // b)\nprint("Resto:", a % b)\n'
            f'print("Quadrado de {base}:", {base} ** 2)\n```\n\n'
            f'1. Divisão inteira: {q}. Em {a} cabem {q} grupos completos de {b}.\n'
            f'2. Resto: {r}. Depois desses grupos, sobram {a} − ({b} × {q}) = {r}.\n'
            f'3. Quadrado de {base}: {quadrado}. A conta é {valor_base} × {valor_base} = {quadrado}.')


def pede_explicacao_dos_prints(pergunta):
    texto = unicodedata.normalize("NFD", pergunta.casefold())
    texto = " ".join("".join(c for c in texto if not unicodedata.combining(c)).split())
    if re.search(r"\b(?:troque|altere|mude|substitua|crie|monte|escreva|reescreva|outro|nova|novo|primeiro exercicio|penultimo)\b"
                 r"|\b(?:em vez de|ao inves de)\b", texto):
        return False
    return (bool(re.search(r"\b(?:prints?|saidas?)\b", texto))
            and bool(re.search(r"\b(?:expli\w+|mostre|diga|detalhe|justifi\w+)\b", texto))
            and bool(re.search(r"\b(?:programa|codigo|cada|anterior|dois|duas|primeiro|segundo)\b", texto)))


def operandos_dos_prints(texto):
    """Lê duas expressões de um programa linear. Somente interpreta a estrutura."""
    blocos = re.findall(r"(?im)^[ \t]*```(python3?|py)?[ \t]*\r?\n([\s\S]*?)^[ \t]*```[ \t]*\r?$", texto)
    candidatos = [fonte for linguagem, fonte in blocos if linguagem or re.search(r"(?m)^\s*print\s*\(", fonte)]
    if not blocos:
        candidatos = [texto.strip()]
    if len(candidatos) != 1 or len(candidatos[0]) > 16000:
        return None
    try:
        comandos = ast.parse(candidatos[0]).body
    except (SyntaxError, ValueError, RecursionError):
        return None

    nomes, prints = {}, []
    for cmd in comandos:
        if isinstance(cmd, ast.Assign) and len(cmd.targets) == 1:
            alvo = cmd.targets[0]
            chamada = cmd.value
            if (isinstance(alvo, (ast.Tuple, ast.List)) and len(alvo.elts) == 2
                    and all(isinstance(t, ast.Name) for t in alvo.elts)
                    and isinstance(chamada, ast.Call) and isinstance(chamada.func, ast.Name)
                    and chamada.func.id == "divmod" and len(chamada.args) == 2 and not chamada.keywords):
                args = tuple(expressao(arg, nomes) for arg in chamada.args)
                for t, op in zip(alvo.elts, (ast.FloorDiv, ast.Mod)):
                    if t.id in ("print", "divmod"):
                        return None
                    nomes[t.id] = (op, *args)
            elif isinstance(alvo, ast.Name) and alvo.id not in ("print", "divmod"):
                v = expressao(cmd.value, nomes)
                if v is None:
                    return None
                nomes[alvo.id] = v
            else:
                return None
        elif (isinstance(cmd, ast.Expr) and isinstance(cmd.value, ast.Call)
              and isinstance(cmd.value.func, ast.Name) and cmd.value.func.id == "print"
              and not cmd.value.keywords):
            valores = argumentos_impressos(cmd.value, nomes)
            if not valores or not all(type(v) is int for v in valores[:-1]):
                return None
            prints.append(valores[-1])
        else:
            return None
    if len(prints) != 2:
        return None
    divisao, resto = prints
    if not isinstance(divisao, tuple) or len(divisao) != 3 or divisao[0] is not ast.FloorDiv:
        return None
    _, total, capacidade = divisao
    if not (type(total) is int and type(capacidade) is int and 0 <= total <= 10**12 and 0 < capacidade <= 10**12):
        return None
    if resto == (ast.Mod, total, capacidade):
        return total, capacidade
    return None


def ultimo_programa_dos_prints(historico):
    # Percorre somente pares adjacentes da conversa. Uma nova pergunta delimita o exercício.
    fim = len(historico)
    while fim >= 2:
        pedido, resposta = historico[fim - 2:fim]
        if (not isinstance(pedido, dict) or not isinstance(resposta, dict)
                or pedido.get("role") != "user" or resposta.get("role") != "assistant"):
            break
        enunciado = pedido.get("content")
        texto = resposta.get("content")
        if not isinstance(enunciado, str) or not isinstance(texto, str):
            break
        if pede_explicacao_dos_prints(enunciado) and not re.search(r"(?m)^\s*(?:```|print\s*\()", texto):
            fim -= 2
            continue
        try:
            operandos = operandos_dos_prints(texto)
        except RecursionError:
            return None
        if operandos:
            return operandos[0], operandos[1], enunciado
        break
    return None


# Igualdades inteiras simples que aparecem na explicação em português.
CONTA_DOS_PRINTS = re.compile(
    r"(?<![\w.,])(-?\d{1,15})\s*(//|%|[×x*−-])\s*(-?\d{1,15})\s*=\s*(-?\d{1,15})(?!\w|[.,]\d)")


def precisa_corrigir_contas(texto, total, capacidade):
    q, resto = divmod(total, capacidade)
    usados = q * capacidade
    operacoes = {"//": [], "%": [], "*": [], "-": []}
    texto = re.sub(r"\*\*(?=\S)([^*\n]+?)\*\*", r"\1", texto)
    texto = texto.translate(str.maketrans({"−": "-", "×": "*"}))
    for m in CONTA_DOS_PRINTS.finditer(texto):
        # Um trecho de igualdade composta, como 52 - 6 * 8 = 4, não é uma conta isolada.
        antes = m.string[:m.start()].rstrip(" \t")
        depois = m.string[m.end():].lstrip(" \t")
        if (re.search(r"[\w)]\s*[+*/%x=-]$", antes.split("\n")[-1])
                or depois.startswith(("+", "*", "/", "%", "-", "="))):
            continue
        a, b, informado = (int(m[i]) for i in (1, 3, 4))
        op = m[2].replace("x", "*")
        if op in ("//", "%") and b == 0:
            return True
        if op == "//":
            calculado = a // b
        elif op == "%":
            calculado = a % b
        elif op == "*":
            calculado = a * b
        else:
            calculado = a - b
        if informado != calculado:
            return True
        operacoes[op].append((a, b))
    for op in ("//", "%"):
        if operacoes[op] and (total, capacidade) not in operacoes[op]:
            return True
    # Mesmo uma igualdade verdadeira pode usar as caixas do exercício errado.
    multiplicacoes, subtracoes = operacoes["*"], operacoes["-"]
    if multiplicacoes and subtracoes:
        produto_certo = (q, capacidade) in multiplicacoes or (capacidade, q) in multiplicacoes
        subtracao_certa = (total, usados) in subtracoes or (total, resto) in subtracoes
        if not subtracao_certa and (not produto_certo or any(a == usados or a - b == resto for a, b in subtracoes)):
            return True
    return False


def conferir_explicacao_dos_prints(pergunta, resposta, historico):
    if not historico or not pede_explicacao_dos_prints(pergunta):
        return resposta
    programa = ultimo_programa_dos_prints(historico)
    if programa is None:
        return resposta
    total, capacidade, enunciado = programa
    numeros_pedido = {int(n) for n in re.findall(r"\b\d{1,12}\b", pergunta)}
    if numeros_pedido - {1, 2, total, capacidade}:
        return resposta
    if not precisa_corrigir_contas(resposta, total, capacidade):
        texto = normalizar_pedido_de_caixas(pergunta)
        pede_contas = "multiplicacao" in texto and "subtracao" in texto
        if not pede_contas or ler_exercicio_de_caixas(enunciado) != (total, capacidade):
            return resposta
        if explicacao_de_caixas_completa(resposta, total, capacidade):
            return resposta
    caixas, sobra = divmod(total, capacidade)
    usados = capacidade * caixas
    if re.search(r"\bcaixas?\b", enunciado, re.I) and re.search(r"\bconector(?:es)?\b", enunciado, re.I):
        return (f"O primeiro print mostra {caixas}. A conta das caixas cheias é "
                f"{caixas} × {capacidade} = {usados} conectores usados.\n\n"
                f"O segundo print mostra {sobra}. Dos {total} conectores, tiramos os {usados} usados "
                f"nas caixas. A conta da sobra é {total} − {usados} = {sobra}.")
    return (f"O primeiro print mostra {caixas}. A multiplicação dos grupos completos é "
            f"{caixas} × {capacidade} = {usados}.\n\nO segundo print mostra {sobra}. "
            f"O resto vem da subtração {total} − {usados} = {sobra}.")


import operator

OPERADORES_DAS_CAIXAS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                         ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}


def valor_no_programa_de_caixas(no, nomes):
    if isinstance(no, ast.Constant) and type(no.value) in (str, int):
        return no.value
    if isinstance(no, ast.Name):
        return nomes[no.id]
    if isinstance(no, ast.BinOp) and type(no.op) in OPERADORES_DAS_CAIXAS:
        a, b = valor_no_programa_de_caixas(no.left, nomes), valor_no_programa_de_caixas(no.right, nomes)
        if type(a) is int and type(b) is int and max(abs(a), abs(b)) < 10**10:
            return OPERADORES_DAS_CAIXAS[type(no.op)](a, b)
    if isinstance(no, ast.Tuple):
        return tuple(valor_no_programa_de_caixas(parte, nomes) for parte in no.elts)
    if isinstance(no, ast.JoinedStr):
        return "".join(str(valor_no_programa_de_caixas(parte, nomes)) for parte in no.values)
    if isinstance(no, ast.FormattedValue) and no.format_spec is None and no.conversion in (-1, 115):
        return valor_no_programa_de_caixas(no.value, nomes)
    if (isinstance(no, ast.Call) and isinstance(no.func, ast.Name) and no.func.id == "divmod"
            and no.func.id not in nomes and len(no.args) == 2 and not no.keywords):
        a, b = (valor_no_programa_de_caixas(arg, nomes) for arg in no.args)
        if type(a) is int and type(b) is int:
            return divmod(a, b)
    raise ValueError("Expressão que precisa de revisão manual.")


def saidas_do_programa_de_caixas(arvore):
    nomes, linhas = {}, []
    for cmd in arvore.body:
        if isinstance(cmd, ast.Assign) and len(cmd.targets) == 1:
            v = valor_no_programa_de_caixas(cmd.value, nomes)
            alvo = cmd.targets[0]
            if isinstance(alvo, ast.Name):
                nomes[alvo.id] = v
            elif (isinstance(alvo, (ast.List, ast.Tuple)) and isinstance(v, tuple)
                  and len(alvo.elts) == len(v) and all(isinstance(t, ast.Name) for t in alvo.elts)):
                nomes.update({t.id: n for t, n in zip(alvo.elts, v)})
            else:
                raise ValueError("Atribuição fora do exemplo simples.")
        elif isinstance(cmd, ast.Expr) and isinstance(cmd.value, ast.Constant) and isinstance(cmd.value.value, str):
            continue
        elif isinstance(cmd, ast.Expr) and isinstance(cmd.value, ast.Call):
            chamada = cmd.value
            if not (isinstance(chamada.func, ast.Name) and chamada.func.id == "print"
                    and "print" not in nomes and not chamada.keywords):
                raise ValueError("Chamada fora do exemplo simples.")
            linhas.append(" ".join(str(valor_no_programa_de_caixas(arg, nomes)) for arg in chamada.args))
        else:
            raise ValueError("Programa fora do formato analisado.")
    return nomes, linhas


def normalizar_pedido_de_caixas(texto):
    sem_acentos = unicodedata.normalize("NFD", texto.casefold())
    return " ".join("".join(c for c in sem_acentos if not unicodedata.combining(c) and c != "`").split())


def ler_exercicio_de_caixas(pedido):
    texto = normalizar_pedido_de_caixas(pedido)
    padrao = (
        r"tenho (\d{1,9}) conector(?:es)?(?: de rede)?(?: e |[.,] )cada caixa comporta (\d{1,9})"
        r"(?: conector(?:es)?)?[.!] escreva um programa em python com (?:dois|2) prints?(?:\(\))?[.!] "
        r"(?:mostre quantas caixas ficam cheias e quantos conectores sobram|"
        r"o primeiro deve mostrar quantas caixas consigo encher[.!] o segundo deve mostrar quantos conectores ficam de fora)"
        r"[.!?]?(?: explique (?:as duas contas|como chegou aos dois resultados)[.!]?)?"
    )
    achado = re.fullmatch(padrao, texto)
    if achado:
        total, capacidade = map(int, achado.groups())
        if capacidade > 0:
            return total, capacidade
    return None


def programa_de_caixas(total, capacidade):
    return (f"```python\nconectores = {total}\npor_caixa = {capacidade}\n\n"
            'print("Caixas cheias:", conectores // por_caixa)\n'
            'print("Conectores que sobram:", conectores % por_caixa)\n```')


def contas_das_caixas(total, capacidade):
    q, r = divmod(total, capacidade)
    usados = q * capacidade
    return (f"O primeiro print mostra {q} (caixas cheias). A multiplicação é {q} × {capacidade} = {usados} "
            f"conectores usados.\n\nO segundo print mostra {r} (conectores de fora). "
            f"Subtraindo os usados do total, temos {total} − {usados} = {r}.")


def bloco_de_caixas_conferido(texto, total, capacidade):
    try:
        if operandos_dos_prints(texto) != (total, capacidade):
            return None
        blocos = re.findall(r"(?im)^[ \t]*```(?:python3?|py)?[ \t]*\r?\n([\s\S]*?)^[ \t]*```[ \t]*\r?$", texto)
        fontes = [b for b in blocos if re.search(r"(?m)^\s*print\s*\(", b)] if blocos else [texto]
        if len(fontes) != 1:
            return None
        _, linhas = saidas_do_programa_de_caixas(ast.parse(fontes[0].strip()))
        numeros = [re.findall(r"(?<!\w)-?\d+(?:[.,]\d+)?(?!\w)", linha)[-1:] for linha in linhas]
        if numeros == [[str(n)] for n in divmod(total, capacidade)]:
            return fontes[0].strip()
    except (SyntaxError, ValueError, RecursionError, TypeError, KeyError, ArithmeticError):
        return None
    return None


def explicacao_de_caixas_completa(texto, total, capacidade):
    q, r = divmod(total, capacidade)
    usados = q * capacidade
    s = normalizar_pedido_de_caixas(texto).replace("**", "").replace("−", "-").replace("×", "*")
    produto = rf"(?<![\w.,])(?:{q}\s*[*x]\s*{capacidade}|{capacidade}\s*[*x]\s*{q})\s*=\s*{usados}(?!\w|[.,]\d)"
    subtracao = rf"(?<![\w.,]){total}\s*-\s*{usados}\s*=\s*{r}(?!\w|[.,]\d)"
    if not re.search(produto, s) or not re.search(subtracao, s):
        return False

    # Exige resultados associados às suas saídas, independentemente de aparecerem nas contas.
    saidas_nomeadas = (
        (r"(?:primeiro print(?:\(\))?\s+(?:mostra|imprime|exibe)\s*:?\s*|caixas cheias\s*:\s*)(\d+)\b", q),
        (r"(?:segundo print(?:\(\))?\s+(?:mostra|imprime|exibe)\s*:?\s*|sobram\s*:?\s*|resto\s*:\s*)(\d+)\b", r),
    )
    substantivos = (r"\b(\d+)\s+caixas? cheias?\b", r"\b(\d+)\s+conector(?:es)? (?:sobrando|de fora|restantes)\b")
    contas_nomeadas = (
        rf"primeiro print(?:\(\))?[^.!?\n]*?\b{total}\s*//\s*{capacidade}\s*=\s*(\d+)\b",
        rf"segundo print(?:\(\))?[^.!?\n]*?\b{total}\s*%\s*{capacidade}\s*=\s*(\d+)\b",
    )
    for (padrao, esperado), alternativo, calculo in zip(saidas_nomeadas, substantivos, contas_nomeadas):
        valores = re.findall(padrao, s) + re.findall(alternativo, s) + re.findall(calculo, s)
        if not valores or any((n.lstrip("0") or "0") != str(esperado) for n in valores):
            return False
    return True


def conferir_pedido_de_caixas(pergunta, resposta):
    dados = ler_exercicio_de_caixas(pergunta)
    if dados is None:
        return None
    total, capacidade = dados
    bloco = bloco_de_caixas_conferido(resposta, total, capacidade)
    pede_contas = " explique " in normalizar_pedido_de_caixas(pergunta)
    if bloco is not None:
        if not pede_contas:
            return resposta
        if (not precisa_corrigir_contas(resposta, total, capacidade)
                and explicacao_de_caixas_completa(resposta, total, capacidade)):
            return resposta
        programa = f"```python\n{bloco}\n```"
    else:
        programa = programa_de_caixas(total, capacidade)
    if pede_contas:
        return programa + "\n\n" + contas_das_caixas(total, capacidade)
    return programa
