import json, time, urllib.request
from pathlib import Path
from contextlib import contextmanager
from maestro_seguranca_linux_46e import exclusao
LIMITES={"qwen3:1.7b":3.0,"qwen2.5:3b":4.5,"qwen3:4b-instruct-2507-q4_K_M":5.5}
class SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k): raise RuntimeError("Redirecionamento recusado")
def api(endpoint,data=None):
    if endpoint not in ("ps","tags","generate"): raise ValueError("Endpoint proibido")
    if endpoint=="generate" and (not isinstance(data,dict) or set(data)!={"model","keep_alive"} or data["model"] not in LIMITES or data["keep_alive"]!=0): raise ValueError("Somente descarregamento permitido")
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),SemRedirect())
    req=urllib.request.Request("http://127.0.0.1:11434/api/"+endpoint,data=None if data is None else json.dumps(data).encode(),headers={"Content-Type":"application/json"})
    with op.open(req,timeout=15) as f:return json.load(f)

def abrir_chat(data, timeout=240):
    if (not isinstance(data, dict)
            or data.get("model") not in LIMITES
            or data.get("keep_alive") != 0
            or type(data.get("stream")) is not bool
            or not isinstance(data.get("messages"), list)
            or not data["messages"]):
        raise ValueError("Requisicao de chat fora da politica 47D")
    op = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), SemRedirect()
    )
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    return op.open(req, timeout=timeout)


def ram():
    return int(next(l for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith("MemAvailable:")).split()[1])/1048576
def verificar(modelo,consulta=api,memoria=ram):
    if modelo not in LIMITES: raise ValueError("Modelo nao autorizado")
    if memoria()<LIMITES[modelo]: raise RuntimeError("RAM insuficiente")
    if modelo not in {x["name"] for x in consulta("tags")["models"]}: raise RuntimeError("Modelo ausente")
    if consulta("ps")["models"]: raise RuntimeError("Ollama ocupado; nenhum modelo externo sera interrompido")
def aguardar_vazio(consulta=api,espera=time.sleep,tentativas=20):
    for _ in range(tentativas):
        if not consulta("ps")["models"]:return
        espera(.5)
    raise RuntimeError("Descarregamento nao confirmado")
@contextmanager
def sessao(root,modelo,consulta=api,memoria=ram):
    # Nao aninhar em uma rota que ja possui o lock 46E.
    with exclusao(root):
        verificar(modelo,consulta,memoria)
        try:yield
        finally:aguardar_vazio(consulta)
