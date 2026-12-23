import re
def carregar(db,i,autorizado):
    if autorizado is not True or not isinstance(i,str) or not re.fullmatch('[a-f0-9]{32}',i): raise ValueError('Retomada nao autorizada')
    r=db.obter(i)
    if r['situacao']!='pausado': raise ValueError('Estado nao retomavel')
    return r
