import re
PRINCIPAL = "qwen3:4b-instruct-2507-q4_K_M"
ALTERNATIVO = "qwen2.5:3b"
RAPIDO = "qwen3:1.7b"
def selecionar(pergunta, disponiveis, ram_gib, rota="chat", modo="normal"):
    # Rotas legadas conservam o modelo exigido pelos contratos.
    if rota in ("historico", "documental", "rag", "langchain", "langgraph", "agentes", "skills"):
        return RAPIDO if RAPIDO in disponiveis and ram_gib >= 3 else None
    if rota != "chat": return None
    simples = modo == "rapido" and bool(re.fullmatch(r"(?:oi|ola|olá|bom dia|boa tarde|boa noite|obrigado|obrigada)[!?. ]*", pergunta.strip(), re.I))
    ordem = (RAPIDO, PRINCIPAL, ALTERNATIVO) if simples else (PRINCIPAL, ALTERNATIVO)
    limites = {PRINCIPAL:5.5, ALTERNATIVO:4.5, RAPIDO:3.0}
    return next((m for m in ordem if m in disponiveis and ram_gib >= limites[m]), None)
