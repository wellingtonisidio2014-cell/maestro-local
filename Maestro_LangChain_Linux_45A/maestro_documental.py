def consultar(d):
    from ponte_documental_maestro import responder_documentos
    return responder_documentos(d['pergunta'],'qwen3:1.7b',d['modo'])
