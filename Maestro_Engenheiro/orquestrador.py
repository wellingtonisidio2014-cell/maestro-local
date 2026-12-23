"""Orquestrador mecânico: estado, contratos e portões de autorização humana.

Não chama modelos, não executa artefatos e não publica Skills sem auditoria,
testes e confirmação humana explícita.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

APP_ID = 0x4D454E47
USER_VERSION = 2
VERSOES_SUPORTADAS = (1, 2)
MAX_TENTATIVAS = 3
ALVOS = {"linux_portatil", "appimage", "deb", "windows_exe", "windows_instalador", "windows_portatil"}
AGENTES = {"engenheiro_sistemas", "engenheiro_construcao", "engenheiro_validacao"}
ETAPAS = {
    "engenheiro_sistemas": "planejamento",
    "engenheiro_construcao": "construcao",
    "engenheiro_validacao": "validacao",
}

# Versão 2: rastreabilidade das execuções dos agentes.
# Registra somente saídas já validadas pelo contrato e de projetos existentes.
# Não guarda prompts de sistema. "modelo_solicitado" é o modelo pedido ao
# Ollama; não há comprovação automática do modelo efetivamente carregado.
SQL_V2 = (
    """CREATE TABLE execucoes_agentes(
        id INTEGER PRIMARY KEY,
        projeto_id TEXT NOT NULL REFERENCES projetos(id),
        agente TEXT NOT NULL CHECK(agente IN ('engenheiro_sistemas','engenheiro_construcao','engenheiro_validacao')),
        etapa TEXT NOT NULL CHECK(etapa IN ('planejamento','construcao','validacao')),
        tentativa INTEGER NOT NULL CHECK(tentativa >= 1),
        modelo_solicitado TEXT NOT NULL,
        origem TEXT NOT NULL CHECK(origem IN ('real','simulada')),
        tarefa_json TEXT NOT NULL,
        resposta_json TEXT NOT NULL,
        hash_tarefa TEXT NOT NULL CHECK(length(hash_tarefa)=64),
        hash_resposta TEXT NOT NULL CHECK(length(hash_resposta)=64),
        duracao_ms INTEGER NOT NULL CHECK(duracao_ms >= 0),
        status TEXT NOT NULL DEFAULT 'validada' CHECK(status IN ('validada','aceita','rejeitada')),
        motivo TEXT,
        criado TEXT NOT NULL
    )""",
    "CREATE INDEX idx_execucoes_projeto ON execucoes_agentes(projeto_id, id)",
    "CREATE INDEX idx_execucoes_agente ON execucoes_agentes(agente, criado)",
    """CREATE TRIGGER trg_execucoes_sem_exclusao BEFORE DELETE ON execucoes_agentes
       BEGIN SELECT RAISE(ABORT, 'execucoes_agentes: exclusao proibida'); END""",
    """CREATE TRIGGER trg_execucoes_imutaveis BEFORE UPDATE OF
       id, projeto_id, agente, etapa, tentativa, modelo_solicitado, origem,
       tarefa_json, resposta_json, hash_tarefa, hash_resposta, duracao_ms, criado
       ON execucoes_agentes
       BEGIN SELECT RAISE(ABORT, 'execucoes_agentes: registro imutavel'); END""",
    """CREATE TRIGGER trg_execucoes_status_unico BEFORE UPDATE OF status, motivo ON execucoes_agentes
       WHEN OLD.status <> 'validada' OR NEW.status NOT IN ('aceita','rejeitada')
       BEGIN SELECT RAISE(ABORT, 'execucoes_agentes: status ja definido'); END""",
)
OBJETOS_V2 = {
    ("table", "execucoes_agentes"),
    ("index", "idx_execucoes_projeto"),
    ("index", "idx_execucoes_agente"),
    ("trigger", "trg_execucoes_sem_exclusao"),
    ("trigger", "trg_execucoes_imutaveis"),
    ("trigger", "trg_execucoes_status_unico"),
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_texto(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _dict(s):
    def pairs(items):
        out = {}
        for k, v in items:
            if k in out:
                raise ValueError("Chave JSON duplicada.")
            out[k] = v
        return out
    return json.loads(s, object_pairs_hook=pairs, parse_constant=lambda x: (_ for _ in ()).throw(ValueError("Constante JSON inválida.")))


class Repositorio:
    def __init__(self, path: str | Path):
        self.path = Path(path).absolute()
        self.versao = None

    def inicializar(self):
        p = self.path
        if p.is_symlink() or p.resolve() != p:
            raise ValueError("Banco redirecionado.")
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists():
            self._verificar()
            return
        fd, tmpname = tempfile.mkstemp(prefix=".engenheiro_", suffix=".sqlite3", dir=p.parent)
        os.close(fd)
        tmp = Path(tmpname)
        try:
            c = sqlite3.connect(str(tmp))
            try:
                c.executescript(f"""
                    PRAGMA application_id={APP_ID};
                    PRAGMA user_version={USER_VERSION};
                    PRAGMA journal_mode=DELETE;
                    CREATE TABLE projetos(
                        id TEXT PRIMARY KEY, nome TEXT NOT NULL, objetivo TEXT NOT NULL,
                        estado TEXT NOT NULL, tentativa INTEGER NOT NULL DEFAULT 0,
                        plano TEXT, construcao TEXT, auditoria TEXT,
                        criado TEXT NOT NULL, atualizado TEXT NOT NULL
                    );
                    CREATE TABLE eventos(
                        id INTEGER PRIMARY KEY, projeto_id TEXT, tipo TEXT NOT NULL,
                        detalhe TEXT NOT NULL, criado TEXT NOT NULL
                    );
                    CREATE TABLE skills(
                        id TEXT NOT NULL, versao TEXT NOT NULL, agente TEXT NOT NULL,
                        estado TEXT NOT NULL, definicao TEXT NOT NULL, hash TEXT NOT NULL,
                        autor TEXT NOT NULL, auditor TEXT, testes_ok INTEGER NOT NULL DEFAULT 0,
                        aprovacao_humana INTEGER NOT NULL DEFAULT 0, criado TEXT NOT NULL,
                        PRIMARY KEY(id, versao)
                    );
                """)
                for sql in SQL_V2:
                    c.execute(sql)
                c.commit()
            finally:
                c.close()
            os.chmod(tmp, 0o600)
            try:
                os.link(tmp, p)
            except FileExistsError:
                self._verificar()
            tmp.unlink()
        finally:
            if tmp.exists():
                tmp.unlink()
        self._verificar()

    def _verificar(self):
        if not self.path.is_file() or self.path.is_symlink():
            raise ValueError("Banco ausente ou caminho inseguro.")
        c = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=2)
        try:
            c.execute("PRAGMA query_only=ON")
            if c.execute("PRAGMA application_id").fetchone() != (APP_ID,):
                raise ValueError("Banco de Engenharia incompatível.")
            versao = c.execute("PRAGMA user_version").fetchone()[0]
            if versao not in VERSOES_SUPORTADAS:
                raise ValueError("Versão do banco incompatível.")
            if c.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("Integridade do banco inválida.")
            objetos = set(c.execute("SELECT type,name FROM sqlite_master WHERE name LIKE '%execucoes%'").fetchall())
            if versao == 2 and objetos != OBJETOS_V2:
                raise ValueError("Banco versão 2 sem a estrutura completa de execuções.")
            if versao == 1 and objetos:
                raise ValueError("Banco versão 1 com estrutura de execuções inesperada.")
            self.versao = versao
        finally:
            c.close()

    @contextmanager
    def conectar(self):
        self._verificar()
        c = sqlite3.connect(str(self.path), timeout=3)
        try:
            c.execute("PRAGMA trusted_schema=OFF")
            c.execute("PRAGMA foreign_keys=ON")
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()


class Orquestrador:
    def __init__(self, db: str | Path):
        self.repo = Repositorio(db)
        self.repo.inicializar()

    def _evento(self, c, projeto, tipo, detalhe):
        c.execute("INSERT INTO eventos(projeto_id,tipo,detalhe,criado) VALUES(?,?,?,?)", (projeto, tipo, _json(detalhe), _now()))

    def estado(self, projeto_id: str) -> dict:
        with self.repo.conectar() as c:
            row = c.execute("SELECT id,nome,objetivo,estado,tentativa,plano,construcao,auditoria,criado,atualizado FROM projetos WHERE id=?", (projeto_id,)).fetchone()
        if not row:
            raise KeyError("Projeto não encontrado.")
        keys = ("id", "nome", "objetivo", "estado", "tentativa", "plano", "construcao", "auditoria", "criado", "atualizado")
        d = dict(zip(keys, row))
        for k in ("plano", "construcao", "auditoria"):
            d[k] = _dict(d[k]) if d[k] else None
        return d

    def criar_projeto(self, nome: str, objetivo: str, projeto_id: str | None = None) -> str:
        if not isinstance(nome, str) or not 1 <= len(nome.strip()) <= 120:
            raise ValueError("Nome do projeto inválido.")
        if not isinstance(objetivo, str) or not 1 <= len(objetivo.strip()) <= 2000:
            raise ValueError("Objetivo inválido.")
        ident = projeto_id or hashlib.sha256((nome + _now()).encode()).hexdigest()[:12]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{4,40}", ident):
            raise ValueError("Identificador inválido.")
        with self.repo.conectar() as c:
            c.execute("INSERT INTO projetos(id,nome,objetivo,estado,criado,atualizado) VALUES(?,?,?,?,?,?)", (ident, nome.strip(), objetivo.strip(), "em_arquitetura", _now(), _now()))
            self._evento(c, ident, "projeto_criado", {"estado": "em_arquitetura"})
        return ident

    @staticmethod
    def validar_plano(plano: dict):
        required = {"requisitos", "arquitetura", "arquivos_afetados", "criterios_aceite", "riscos", "reversao", "alvos_entrega", "perguntas_pendentes"}
        if type(plano) is not dict:
            raise ValueError("Contrato do plano inválido: a resposta não é um objeto JSON.")
        if set(plano) != required:
            faltando = sorted(required - set(plano))
            sobrando = sorted(str(k)[:40] for k in set(plano) - required)
            raise ValueError("Contrato do plano inválido: faltando " + (", ".join(faltando) or "nada")
                             + "; sobrando " + (", ".join(sobrando[:10]) or "nada") + ".")
        for key in ("requisitos", "arquivos_afetados", "criterios_aceite", "riscos", "alvos_entrega", "perguntas_pendentes"):
            if type(plano[key]) is not list or any(type(x) is not str for x in plano[key]):
                raise ValueError("Campo de lista inválido: " + key)
        if not plano["requisitos"] or not plano["criterios_aceite"]:
            raise ValueError("Plano sem requisitos ou critérios de aceite.")
        if type(plano["arquitetura"]) is not str or not plano["arquitetura"].strip():
            raise ValueError("Arquitetura ausente.")
        if type(plano["reversao"]) is not str or not plano["reversao"].strip():
            raise ValueError("Plano de reversão ausente.")
        if not plano["alvos_entrega"] or any(x not in ALVOS for x in plano["alvos_entrega"]):
            raise ValueError("Informe ao menos um alvo de entrega válido.")
        for key in ("requisitos", "arquivos_afetados", "criterios_aceite", "riscos", "alvos_entrega", "perguntas_pendentes"):
            if any(not x.strip() for x in plano[key]):
                raise ValueError("Há item vazio no campo: " + key)
        if len(plano["arquivos_afetados"]) > 100 or len(plano["requisitos"]) > 100:
            raise ValueError("Plano excede limites.")

    def registrar_plano(self, projeto_id: str, plano: dict, agente: str = "engenheiro_sistemas"):
        if agente != "engenheiro_sistemas":
            raise PermissionError("Somente o Engenheiro de Sistemas registra o plano.")
        self.validar_plano(plano)
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado FROM projetos WHERE id=?", (projeto_id,)).fetchone()
            if not row or row[0] != "em_arquitetura":
                raise ValueError("Projeto não está na etapa de arquitetura.")
            c.execute("UPDATE projetos SET plano=?,estado='aguardando_aprovacao_plano',atualizado=? WHERE id=?", (_json(plano), _now(), projeto_id))
            self._evento(c, projeto_id, "plano_registrado", {"aguarda_aprovacao_humana": True})

    def aprovar_plano(self, projeto_id: str, confirmacao: str):
        if confirmacao != f"APROVO O PLANO {projeto_id}":
            raise PermissionError("Confirmação humana explícita não corresponde.")
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado,plano FROM projetos WHERE id=?", (projeto_id,)).fetchone()
            if not row or row[0] != "aguardando_aprovacao_plano":
                raise ValueError("Plano não está aguardando aprovação.")
            plano = _dict(row[1])
            if plano["perguntas_pendentes"]:
                raise ValueError("Há perguntas pendentes; o plano não pode ser aprovado.")
            c.execute("UPDATE projetos SET estado='em_construcao',atualizado=? WHERE id=?", (_now(), projeto_id))
            self._evento(c, projeto_id, "plano_aprovado", {"confirmacao": "humana"})

    def rejeitar_plano(self, projeto_id: str, confirmacao: str, motivo: str = ""):
        """Rejeição humana: devolve o projeto ao planejamento sem consumir tentativa.

        O plano rejeitado continua preservado em execucoes_agentes (banco v2) e seu
        hash fica no evento plano_rejeitado.
        """
        if confirmacao != f"REJEITO O PLANO {projeto_id}":
            raise PermissionError("Confirmação humana de rejeição não corresponde.")
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado,plano FROM projetos WHERE id=?", (projeto_id,)).fetchone()
            if not row or row[0] != "aguardando_aprovacao_plano":
                raise ValueError("Plano não está aguardando aprovação.")
            cur = c.execute("UPDATE projetos SET estado='em_arquitetura',plano=NULL,atualizado=? "
                            "WHERE id=? AND estado='aguardando_aprovacao_plano'", (_now(), projeto_id))
            if cur.rowcount != 1:
                raise ValueError("Estado do projeto mudou durante a rejeição.")
            self._evento(c, projeto_id, "plano_rejeitado",
                         {"confirmacao": "humana", "hash_plano": _sha256_texto(row[1] or ""),
                          "motivo": str(motivo)[:300]})

    @staticmethod
    def _validar_artefatos(artefatos):
        if type(artefatos) is not list or not artefatos:
            raise ValueError("A construção precisa apresentar ao menos um artefato candidato.")
        if sum(len(a.get("conteudo", "").encode("utf-8")) for a in artefatos if type(a) is dict and isinstance(a.get("conteudo"), str)) > 500_000:
            raise ValueError("Conjunto de artefatos excede 500 KiB.")
        for a in artefatos:
            if type(a) is not dict or set(a) != {"caminho_relativo", "conteudo", "sha256", "tipo"}:
                raise ValueError("Contrato de artefato inválido.")
            raw = a["caminho_relativo"]
            if not isinstance(raw, str):
                raise ValueError("Caminho de artefato inválido.")
            p = Path(raw)
            if (
                p.is_absolute()
                or len(p.parts) < 2
                or p.parts[0] != "staging"
                or ".." in p.parts
                or "\\" in raw
                or ":" in raw
                or "\x00" in raw
                or not raw.strip()
            ):
                raise ValueError("Caminho de artefato fora do staging.")
            if not isinstance(a["conteudo"], str) or len(a["conteudo"].encode("utf-8")) > 100_000:
                raise ValueError("Conteúdo de artefato inválido ou acima de 100 KiB.")
            if not re.fullmatch(r"[a-f0-9]{64}", a["sha256"]) or hashlib.sha256(a["conteudo"].encode("utf-8")).hexdigest() != a["sha256"]:
                raise ValueError("Hash de artefato inválido ou divergente.")
            if not isinstance(a["tipo"], str) or not a["tipo"].strip():
                raise ValueError("Tipo de artefato inválido.")

    def registrar_construcao(self, projeto_id: str, entrega: dict, agente: str = "engenheiro_construcao"):
        if agente != "engenheiro_construcao":
            raise PermissionError("Somente o Engenheiro de Construção registra artefatos.")
        required = {"artefatos", "alteracoes", "dependencias", "comandos_propostos", "testes_locais", "riscos", "status"}
        if type(entrega) is not dict or set(entrega) != required or entrega["status"] not in {"candidato", "incompleto", "bloqueado"}:
            raise ValueError("Contrato de construção inválido.")
        self._validar_artefatos(entrega["artefatos"])
        for k in ("alteracoes", "dependencias", "comandos_propostos", "testes_locais", "riscos"):
            if type(entrega[k]) is not list or any(type(x) is not str for x in entrega[k]):
                raise ValueError("Campo inválido: " + k)
        if entrega["status"] != "candidato":
            raise ValueError("Construção incompleta ou bloqueada não pode ir para auditoria.")
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado FROM projetos WHERE id=?", (projeto_id,)).fetchone()
            if not row or row[0] not in {"em_construcao", "devolvido"}:
                raise ValueError("Projeto não está liberado para construção.")
            c.execute("UPDATE projetos SET construcao=?,estado='em_validacao',atualizado=? WHERE id=?", (_json(entrega), _now(), projeto_id))
            self._evento(c, projeto_id, "construcao_registrada", {"artefatos": len(entrega["artefatos"])})

    @staticmethod
    def validar_consistencia_auditoria(laudo: dict):
        """Exige correspondência explícita entre falhas e problemas."""
        checklist = laudo["itens_checklist"]
        problemas = laudo["problemas"]
        falhas = {
            item["criterio"]
            for item in checklist
            if item["ok"] is False
        }
        referencias = {item["criterio"] for item in problemas}

        if falhas != referencias:
            raise ValueError(
                "Laudo incoerente: cada critério falso deve ter problema "
                "correspondente, e nenhum problema pode apontar para critério aprovado."
            )
        return True

    def registrar_auditoria(self, projeto_id: str, laudo: dict, agente: str = "engenheiro_validacao"):
        if agente != "engenheiro_validacao":
            raise PermissionError("Somente o Engenheiro de Validação registra o laudo.")
        required = {"resultado", "itens_checklist", "problemas", "testes_passaram", "evidencias", "devolver_para", "limitacoes"}
        if type(laudo) is not dict or set(laudo) != required:
            raise ValueError("Contrato de auditoria inválido.")
        if laudo["resultado"] not in {"aprovado", "reprovado"} or type(laudo["testes_passaram"]) is not bool or laudo["devolver_para"] not in {"construcao", "humano", "nenhum"}:
            raise ValueError("Resultado de auditoria inválido.")
        if type(laudo["itens_checklist"]) is not list or type(laudo["problemas"]) is not list or type(laudo["evidencias"]) is not list or type(laudo["limitacoes"]) is not list:
            raise ValueError("Listas do laudo inválidas.")
        if any(type(x) is not dict or set(x) != {"criterio", "ok"} or type(x["criterio"]) is not str or type(x["ok"]) is not bool for x in laudo["itens_checklist"]):
            raise ValueError("Item de checklist inválido.")
        if any(
            type(x) is not dict
            or set(x) != {"criterio", "descricao"}
            or type(x["criterio"]) is not str
            or not x["criterio"].strip()
            or type(x["descricao"]) is not str
            or not x["descricao"].strip()
            for x in laudo["problemas"]
        ):
            raise ValueError("Problemas da auditoria inválidos.")
        if any(type(x) is not str for key in ("evidencias", "limitacoes") for x in laudo[key]):
            raise ValueError("Conteúdo do laudo inválido.")
        self.validar_consistencia_auditoria(laudo)
        if laudo["resultado"] == "aprovado" and laudo["devolver_para"] != "nenhum":
            raise ValueError("Laudo aprovado não pode solicitar devolução.")
        if laudo["resultado"] == "reprovado" and laudo["devolver_para"] not in {"construcao", "humano"}:
            raise ValueError("Laudo reprovado precisa indicar o destino.")
        if laudo["resultado"] == "aprovado" and (not laudo["testes_passaram"] or laudo["problemas"] or not laudo["evidencias"] or not laudo["itens_checklist"] or any(x["ok"] is not True for x in laudo["itens_checklist"])):
            raise ValueError("Auditoria não pode aprovar com testes falhos, problemas ou checklist incompleto.")
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado,tentativa FROM projetos WHERE id=?", (projeto_id,)).fetchone()
            if not row or row[0] != "em_validacao":
                raise ValueError("Projeto não está em validação.")
            tentativa = row[1]
            if laudo["resultado"] == "aprovado":
                novo = "aguardando_aprovacao_entrega"
            else:
                tentativa += 1
                novo = "devolvido" if tentativa < MAX_TENTATIVAS else "escalado_humano"
            c.execute("UPDATE projetos SET auditoria=?,tentativa=?,estado=?,atualizado=? WHERE id=?", (_json(laudo), tentativa, novo, _now(), projeto_id))
            self._evento(c, projeto_id, "auditoria_" + laudo["resultado"], {"tentativa": tentativa, "estado": novo})

    def aprovar_entrega(self, projeto_id: str, confirmacao: str):
        if confirmacao != f"APROVO A ENTREGA {projeto_id}":
            raise PermissionError("Aprovação final humana ausente.")
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado,auditoria FROM projetos WHERE id=?", (projeto_id,)).fetchone()
            if not row or row[0] != "aguardando_aprovacao_entrega":
                raise ValueError("Entrega não está pronta para aprovação final.")
            audit = _dict(row[1])
            if audit["resultado"] != "aprovado" or not audit["testes_passaram"]:
                raise ValueError("Laudo independente não autoriza a entrega.")
            c.execute("UPDATE projetos SET estado='entregue',atualizado=? WHERE id=?", (_now(), projeto_id))
            self._evento(c, projeto_id, "entrega_aprovada", {"confirmacao": "humana"})

    def retomar_validacao(self, projeto_id: str):
        """Retoma a auditoria sem reconstruir nem consumir uma tentativa."""
        with self.repo.conectar() as c:
            row = c.execute(
                "SELECT estado,tentativa,plano,construcao "
                "FROM projetos WHERE id=?",
                (projeto_id,),
            ).fetchone()

            if not row:
                raise KeyError("Projeto não encontrado.")
            estado, tentativa, plano, construcao = row

            if estado != "devolvido":
                raise ValueError("Projeto não está devolvido pela auditoria.")
            if tentativa >= MAX_TENTATIVAS:
                raise ValueError("Limite de tentativas atingido; exige intervenção humana.")
            if not plano or not construcao:
                raise ValueError("Plano aprovado ou construção preservada ausente.")

            atualizado = c.execute(
                "UPDATE projetos SET estado='em_validacao',atualizado=? "
                "WHERE id=? AND estado='devolvido' AND tentativa=?",
                (_now(), projeto_id, tentativa),
            )
            if atualizado.rowcount != 1:
                raise ValueError("Estado do projeto mudou durante a retomada.")

            self._evento(
                c,
                projeto_id,
                "retomada_validacao",
                {
                    "tentativa_preservada": tentativa,
                    "construcao_preservada": True,
                    "auditoria_anterior_preservada": True,
                },
            )

        return self.estado(projeto_id)

    def reabrir_construcao(self, projeto_id: str):
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado FROM projetos WHERE id=?", (projeto_id,)).fetchone()
            if not row or row[0] != "devolvido":
                raise ValueError("Projeto não está devolvido à construção.")
            c.execute("UPDATE projetos SET estado='em_construcao',atualizado=? WHERE id=?", (_now(), projeto_id))
            self._evento(c, projeto_id, "retorno_construcao", {"origem": "auditoria"})

    # ---------- Rastreabilidade (banco versão 2) ----------

    def rastreabilidade_ativa(self) -> bool:
        self.repo._verificar()
        return self.repo.versao == 2

    def projeto_existe(self, projeto_id) -> bool:
        if not isinstance(projeto_id, str):
            return False
        with self.repo.conectar() as c:
            return c.execute("SELECT 1 FROM projetos WHERE id=?", (projeto_id,)).fetchone() is not None

    def registrar_execucao(self, projeto_id: str, agente: str, modelo_solicitado: str, origem: str,
                           tarefa: dict, resposta: dict, duracao_ms: int) -> int:
        """Registra uma resposta JÁ VALIDADA pelo contrato. Não aceita projeto inexistente."""
        if not self.rastreabilidade_ativa():
            raise ValueError("Banco versão 1: rastreabilidade indisponível sem migração.")
        if agente not in AGENTES:
            raise ValueError("Agente desconhecido.")
        if origem not in {"real", "simulada"}:
            raise ValueError("Origem inválida.")
        if not isinstance(modelo_solicitado, str) or not modelo_solicitado.strip():
            raise ValueError("Modelo solicitado inválido.")
        if type(tarefa) is not dict or type(resposta) is not dict:
            raise ValueError("Tarefa e resposta devem ser objetos JSON.")
        if type(duracao_ms) is not int or duracao_ms < 0:
            raise ValueError("Duração inválida.")
        tarefa_json = _json(tarefa)
        resposta_json = _json(resposta)
        with self.repo.conectar() as c:
            row = c.execute("SELECT tentativa FROM projetos WHERE id=?", (projeto_id,)).fetchone()
            if not row:
                raise KeyError("Projeto inexistente: execução não registrada.")
            cur = c.execute(
                "INSERT INTO execucoes_agentes(projeto_id,agente,etapa,tentativa,modelo_solicitado,origem,"
                "tarefa_json,resposta_json,hash_tarefa,hash_resposta,duracao_ms,status,criado) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,'validada',?)",
                (projeto_id, agente, ETAPAS[agente], row[0] + 1, modelo_solicitado.strip(), origem,
                 tarefa_json, resposta_json, _sha256_texto(tarefa_json), _sha256_texto(resposta_json),
                 duracao_ms, _now()),
            )
            ident = cur.lastrowid
            self._evento(c, projeto_id, "execucao_agente_registrada",
                         {"execucao_id": ident, "agente": agente, "origem": origem,
                          "hash_resposta": _sha256_texto(resposta_json)})
        return ident

    def marcar_execucao(self, execucao_id: int, aceita: bool, motivo: str | None = None):
        """Define uma única vez se o orquestrador aceitou a resposta registrada."""
        if type(aceita) is not bool:
            raise ValueError("Valor de aceite inválido.")
        status = "aceita" if aceita else "rejeitada"
        with self.repo.conectar() as c:
            cur = c.execute("UPDATE execucoes_agentes SET status=?,motivo=? WHERE id=? AND status='validada'",
                            (status, (motivo or "")[:500] or None, execucao_id))
            if cur.rowcount != 1:
                raise ValueError("Execução inexistente ou já marcada.")

    def execucoes(self, projeto_id: str | None = None) -> list[dict]:
        keys = ("id", "projeto_id", "agente", "etapa", "tentativa", "modelo_solicitado", "origem",
                "tarefa_json", "resposta_json", "hash_tarefa", "hash_resposta", "duracao_ms",
                "status", "motivo", "criado")
        if not self.rastreabilidade_ativa():
            return []
        with self.repo.conectar() as c:
            if projeto_id is None:
                rows = c.execute("SELECT " + ",".join(keys) + " FROM execucoes_agentes ORDER BY id").fetchall()
            else:
                rows = c.execute("SELECT " + ",".join(keys) + " FROM execucoes_agentes WHERE projeto_id=? ORDER BY id",
                                 (projeto_id,)).fetchall()
        return [dict(zip(keys, r)) for r in rows]

    def verificar_execucoes(self, projeto_id: str | None = None) -> list[str]:
        """Recalcula os hashes e confere o JSON canônico. Lista vazia = sem divergências."""
        problemas = []
        for e in self.execucoes(projeto_id):
            for campo, hcampo in (("tarefa_json", "hash_tarefa"), ("resposta_json", "hash_resposta")):
                if _sha256_texto(e[campo]) != e[hcampo]:
                    problemas.append(f"execucao {e['id']}: {hcampo} divergente")
                    continue
                try:
                    if _json(_dict(e[campo])) != e[campo]:
                        problemas.append(f"execucao {e['id']}: {campo} fora do formato canônico")
                except ValueError:
                    problemas.append(f"execucao {e['id']}: {campo} não é JSON válido")
            if e["etapa"] != ETAPAS.get(e["agente"]):
                problemas.append(f"execucao {e['id']}: etapa incoerente com o agente")
        return problemas

    def registrar_skill(self, skill: dict):
        required = {"id", "versao", "agente", "definicao", "hash", "autor"}
        if type(skill) is not dict or set(skill) != required:
            raise ValueError("Proposta de Skill inválida.")
        if skill["agente"] not in AGENTES or skill["autor"] not in AGENTES or not re.fullmatch(r"[a-z0-9_]{3,64}", skill["id"]) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", skill["versao"]):
            raise ValueError("Agente ou identificador da Skill inválido.")
        if type(skill["definicao"]) is not str or not skill["definicao"].strip():
            raise ValueError("Definição da Skill ausente.")
        digest = hashlib.sha256(skill["definicao"].encode()).hexdigest()
        if digest != skill["hash"]:
            raise ValueError("Hash da Skill não confere.")
        with self.repo.conectar() as c:
            old = c.execute("SELECT estado,hash FROM skills WHERE id=? AND versao=?", (skill["id"], skill["versao"])).fetchone()
            if old:
                if old[1] == digest:
                    return "ja_registrada"
                raise ValueError("Versão da Skill já existe com conteúdo diferente.")
            c.execute("INSERT INTO skills(id,versao,agente,estado,definicao,hash,autor,criado) VALUES(?,?,?,?,?,?,?,?)", (skill["id"], skill["versao"], skill["agente"], "proposta", skill["definicao"], digest, skill["autor"], _now()))
            self._evento(c, None, "skill_proposta", {"id": skill["id"], "versao": skill["versao"]})

    def auditar_skill(self, skill_id: str, versao: str, auditor: str, aprovado: bool, testes_ok: bool, problemas: list[str]):
        if auditor != "engenheiro_validacao":
            raise PermissionError("Somente o Engenheiro de Validação pode auditar Skills.")
        if type(aprovado) is not bool or type(testes_ok) is not bool or type(problemas) is not list or any(type(x) is not str for x in problemas):
            raise ValueError("Laudo de Skill inválido.")
        ok = aprovado and testes_ok and not problemas
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado,agente,autor FROM skills WHERE id=? AND versao=?", (skill_id, versao)).fetchone()
            if not row or row[0] != "proposta":
                raise ValueError("Skill não está em proposta.")
            if row[2] == auditor:
                raise PermissionError("O agente autor não pode auditar a própria Skill.")
            state = "aguardando_aprovacao_humana" if ok else "reprovada"
            c.execute("UPDATE skills SET estado=?,auditor=?,testes_ok=? WHERE id=? AND versao=?", (state, auditor, int(testes_ok), skill_id, versao))
            self._evento(c, None, "skill_auditoria", {"id": skill_id, "estado": state, "problemas": problemas})

    def publicar_skill(self, skill_id: str, versao: str, confirmacao: str):
        expected = f"APROVO A PUBLICAÇÃO DA SKILL {skill_id} VERSÃO {versao}"
        if confirmacao != expected:
            raise PermissionError("Publicação exige aprovação humana explícita.")
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado,auditor,testes_ok,hash,definicao FROM skills WHERE id=? AND versao=?", (skill_id, versao)).fetchone()
            if not row or row[:3] != ("aguardando_aprovacao_humana", "engenheiro_validacao", 1):
                raise ValueError("Skill não passou pela auditoria e pelos testes independentes.")
            if hashlib.sha256(row[4].encode()).hexdigest() != row[3]:
                raise ValueError("Hash da Skill mudou após a auditoria.")
            c.execute("UPDATE skills SET estado='publicada',aprovacao_humana=1 WHERE id=? AND versao=?", (skill_id, versao))
            self._evento(c, None, "skill_publicada", {"id": skill_id, "versao": versao, "hash": row[3]})

    def anexar_laudo_skill(self, skill_id: str, versao: str, origem: str, modelo_solicitado: str,
                           duracao_ms: int, laudo: dict):
        """Guarda no histórico o laudo da auditoria de Skill (que não tem projeto em execucoes_agentes)."""
        if origem not in {"real", "simulada"} or type(laudo) is not dict or type(duracao_ms) is not int:
            raise ValueError("Laudo de Skill inválido para registro.")
        laudo_json = _json(laudo)
        with self.repo.conectar() as c:
            row = c.execute("SELECT estado FROM skills WHERE id=? AND versao=?", (skill_id, versao)).fetchone()
            if not row or row[0] not in ("aguardando_aprovacao_humana", "reprovada"):
                raise ValueError("Skill não está auditada.")
            self._evento(c, None, "skill_laudo", {
                "id": skill_id, "versao": versao, "origem": origem, "modelo_solicitado": modelo_solicitado,
                "duracao_ms": duracao_ms, "hash_laudo": _sha256_texto(laudo_json), "laudo": laudo})

    def detalhes_skill(self, skill_id: str, versao: str) -> dict:
        with self.repo.conectar() as c:
            row = c.execute("SELECT id,versao,agente,estado,definicao,hash,autor,auditor,testes_ok,aprovacao_humana,criado FROM skills WHERE id=? AND versao=?", (skill_id, versao)).fetchone()
        if not row:
            raise KeyError("Skill não encontrada.")
        item = dict(zip(("id", "versao", "agente", "estado", "definicao", "hash", "autor", "auditor", "testes_ok", "aprovacao_humana", "criado"), row))
        if hashlib.sha256(item["definicao"].encode()).hexdigest() != item["hash"]:
            raise ValueError("Integridade da Skill divergente.")
        return item

    def resumo_skills(self) -> list[dict]:
        with self.repo.conectar() as c:
            rows = c.execute("SELECT id,versao,agente,estado,autor,auditor,testes_ok,aprovacao_humana FROM skills ORDER BY agente,id,versao").fetchall()
        keys = ("id", "versao", "agente", "estado", "autor", "auditor", "testes_ok", "aprovacao_humana")
        return [dict(zip(keys, row)) for row in rows]

    def skills_publicadas(self, agente: str | None = None) -> list[dict]:
        if agente is not None and agente not in AGENTES:
            raise ValueError("Agente desconhecido.")
        with self.repo.conectar() as c:
            if agente:
                rows = c.execute("SELECT id,versao,agente,definicao,hash,autor,auditor,criado FROM skills WHERE estado='publicada' AND aprovacao_humana=1 AND agente=? ORDER BY id,versao", (agente,)).fetchall()
            else:
                rows = c.execute("SELECT id,versao,agente,definicao,hash,autor,auditor,criado FROM skills WHERE estado='publicada' AND aprovacao_humana=1 ORDER BY agente,id,versao").fetchall()
        result = []
        for r in rows:
            item = dict(zip(("id", "versao", "agente", "definicao", "hash", "autor", "auditor", "criado"), r))
            if hashlib.sha256(item["definicao"].encode()).hexdigest() != item["hash"]:
                raise ValueError("Integridade de Skill publicada divergente: " + item["id"])
            result.append(item)
        return result
