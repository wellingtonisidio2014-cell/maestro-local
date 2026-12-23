"""Testes offline do Maestro Memory 0.5.6; somente arquivos temporarios."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sqlite3
import unittest
import zipfile

from maestro_memory_v051 import carregar_documentos, listar_conversas_importadas, preparar_conversas
from maestro_memory_v054 import criar_projeto, listar_classificacoes, listar_projetos
from maestro_memory_v056 import (
    FILTRO_SEM_PROJETO, JanelaMaestroMemory056,
    classificar_conversas_em_lote, importar_conversas_para_projeto,
)

DATA = "2026-11-13T12:00:00+00:00"


def exemplo_chatgpt():
    return [{
        "id": "gpt-056", "title": "Python em 20 minutos", "create_time": DATA,
        "current_node": "resposta",
        "mapping": {
            "pergunta": {"parent": None, "message": {
                "id": "gpt-p-056", "author": {"role": "user"},
                "content": {"parts": ["Quero praticar Python diariamente."]},
                "create_time": DATA,
            }},
            "resposta": {"parent": "pergunta", "message": {
                "id": "gpt-r-056", "author": {"role": "assistant"},
                "content": {"parts": ["Faca exercicios pequenos."]},
                "create_time": DATA,
            }},
        },
    }]


def exemplo_claude():
    return [{
        "uuid": "claude-056", "name": "Gravar audio em Python", "created_at": DATA,
        "chat_messages": [
            {"uuid": "claude-p-056", "sender": "human", "created_at": DATA,
             "content": [{"type": "text", "text": "Posso gravar audio em Python?"}]},
            {"uuid": "claude-r-056", "sender": "assistant", "created_at": DATA,
             "content": [{"type": "text", "text": "Sim, com ferramentas locais."}]},
        ],
    }]


class Testes056(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="maestro_v056_teste_")
        self.addCleanup(self.temp.cleanup)
        self.pasta = Path(self.temp.name)
        self.banco = self.pasta / "mensagens.sqlite3"
        self.projetos_db = self.pasta / "projetos.sqlite3"
        self.backups = self.pasta / "backups_mensagens"
        self.zip = self.pasta / "conversas_exportadas.zip"
        with zipfile.ZipFile(self.zip, "w") as saida:
            saida.writestr("chatgpt_conversations.json",
                           json.dumps(exemplo_chatgpt(), ensure_ascii=False))
            saida.writestr("claude_conversations.json",
                           json.dumps(exemplo_claude(), ensure_ascii=False))
        self.conversas = preparar_conversas(carregar_documentos(self.zip))

    def importar(self, projeto=FILTRO_SEM_PROJETO, conversas=None):
        return importar_conversas_para_projeto(
            self.conversas if conversas is None else conversas,
            projeto, banco=self.banco, projetos_db=self.projetos_db,
            pasta_backup=self.backups)

    def test_previa_de_duas_origens_nao_cria_bancos(self):
        self.assertEqual(len(self.conversas), 2)
        self.assertEqual(sum(len(c.mensagens) for c in self.conversas), 4)
        self.assertFalse(self.banco.exists())
        self.assertFalse(self.projetos_db.exists())

    def test_sem_projeto_importa_sem_criar_classificacoes(self):
        rel = self.importar()
        self.assertEqual((rel.conversas, rel.mensagens_novas, rel.mensagens_no_banco), (2, 4, 4))
        self.assertEqual((rel.mensagens_atualizadas, rel.mensagens_inalteradas), (0, 0))
        self.assertFalse(rel.classificacao_pendente)
        self.assertFalse(self.projetos_db.exists())
        self.assertEqual(len(listar_conversas_importadas(self.banco)), 2)

    def test_projeto_atribuido_em_lote_backup_unico(self):
        identificador = criar_projeto("Python", caminho=self.projetos_db)
        rel = self.importar("Python")
        self.assertEqual(rel.conversas_classificadas, 2)
        self.assertFalse(rel.classificacao_pendente)
        self.assertEqual(set(listar_classificacoes(self.projetos_db).values()), {identificador})
        self.assertEqual(listar_projetos(self.projetos_db)[0]["quantidade"], 2)
        backups_projetos = list((self.projetos_db.parent / "backups").glob("*.sqlite3"))
        self.assertEqual(len(backups_projetos), 1)
        with sqlite3.connect(self.banco) as con:
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_classificar_nao_escreve_no_banco_de_mensagens(self):
        self.importar()
        criar_projeto("Python", caminho=self.projetos_db)
        soma_antes = sha256(self.banco.read_bytes()).digest()
        quantidade = classificar_conversas_em_lote(
            self.conversas, "Python", banco=self.banco, projetos_db=self.projetos_db)
        self.assertEqual(quantidade, 2)
        self.assertEqual(sha256(self.banco.read_bytes()).digest(), soma_antes)

    def test_reimportar_mesmo_projeto_nao_duplica(self):
        criar_projeto("Python", caminho=self.projetos_db)
        self.importar("Python")
        rel = self.importar("Python")
        self.assertEqual((rel.mensagens_novas, rel.mensagens_atualizadas,
                          rel.mensagens_inalteradas, rel.conversas_classificadas),
                         (0, 0, 4, 0))
        self.assertEqual(len(listar_conversas_importadas(self.banco)), 2)
        self.assertEqual(len(list((self.projetos_db.parent / "backups").glob("*.sqlite3"))), 1)
        self.assertEqual(len(list(self.backups.glob("*.sqlite3"))), 1)

    def test_sem_projeto_preserva_associacoes_anteriores(self):
        id_python = criar_projeto("Python", caminho=self.projetos_db)
        self.importar("Python")
        rel = self.importar(FILTRO_SEM_PROJETO)
        self.assertEqual(rel.conversas_classificadas, 0)
        self.assertEqual(set(listar_classificacoes(self.projetos_db).values()), {id_python})

    def test_mudar_de_projeto_durante_reimportacao(self):
        criar_projeto("Python", caminho=self.projetos_db)
        outro_id = criar_projeto("IA Local", caminho=self.projetos_db)
        self.importar("Python")
        rel = self.importar("IA Local")
        self.assertEqual(rel.conversas_classificadas, 2)
        self.assertEqual(set(listar_classificacoes(self.projetos_db).values()), {outro_id})

    def test_projeto_inexistente_recusado_antes_de_importar(self):
        with self.assertRaisesRegex(ValueError, "Projeto de destino invalido"):
            self.importar("Projeto nao encontrado")
        self.assertFalse(self.banco.exists())
        self.assertFalse(self.projetos_db.exists())

    def test_backup_falhou_e_banco_ficou_inalterado(self):
        self.importar()
        soma_antes = sha256(self.banco.read_bytes()).digest()
        with patch("maestro_memory_v056.backup_laboratorio",
                   side_effect=RuntimeError("falha de backup")):
            with self.assertRaisesRegex(RuntimeError, "falha de backup"):
                self.importar()
        self.assertEqual(sha256(self.banco.read_bytes()).digest(), soma_antes)

    def test_falha_classificacao_nao_esconde_importacao_concluida(self):
        criar_projeto("Python", caminho=self.projetos_db)
        with patch("maestro_memory_v056.classificar_conversas_em_lote",
                   side_effect=RuntimeError("falha simulada apos importacao")):
            rel = self.importar("Python")
        self.assertEqual(rel.mensagens_novas, 4)
        self.assertTrue(rel.classificacao_pendente)
        self.assertIn("falha simulada", rel.erro_classificacao)
        self.assertEqual(len(listar_conversas_importadas(self.banco)), 2)
        self.assertEqual(listar_classificacoes(self.projetos_db), {})

    def test_mensagem_alterada_contada_como_atualizada(self):
        self.importar()
        original = self.conversas[0]
        modificadas = list(original.mensagens)
        modificadas[0] = replace(modificadas[0], texto="Mensagem alterada na origem.")
        alterada = replace(original, mensagens=tuple(modificadas))
        rel = self.importar(conversas=[alterada])
        self.assertEqual((rel.mensagens_novas, rel.mensagens_atualizadas,
                          rel.mensagens_inalteradas), (0, 1, 1))

    def test_heranca_preserva_indexacao_da_051(self):
        from maestro_memory_v051 import JanelaMaestroMemory
        self.assertIs(JanelaMaestroMemory056._confirmar_indexacao,
                      JanelaMaestroMemory._confirmar_indexacao)


if __name__ == "__main__":
    unittest.main(verbosity=2)
