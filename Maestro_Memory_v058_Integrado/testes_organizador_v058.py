"""Testes do organizador 0.5.8 usando somente bancos ficticios temporarios."""

from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sqlite3
import unittest

from maestro_memory_v051 import (
    ConversaPrevia, MensagemUnificada,
    abrir_banco_laboratorio, importar_selecionadas,
)
from maestro_memory_v054 import (
    atribuir_projeto, criar_projeto, listar_classificacoes,
)
from organizador_v058 import (
    SugestaoProjeto, aplicar_sugestoes_em_lote,
    sugerir_projetos, MAX_CONVERSAS_ANALISAR,
)


def fabrica(origem: str, ident: str, titulo: str, textos: list[str]):
    mensagens = tuple(MensagemUnificada(
        origem=origem, conversa_id=ident, titulo=titulo,
        mensagem_id=f"{ident}-{i}", papel="user" if i % 2 == 0 else "assistant",
        data_utc=f"2026-11-14T12:0{i}:00+00:00", texto=texto,
        chave=f"{origem}-{ident}-{i}",
    ) for i, texto in enumerate(textos))
    return ConversaPrevia(
        origem, ident, titulo, "2026-11-14T12:00:00+00:00", mensagens)


class TestesOrganizador058(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(prefix="maestro_organizador058_")
        self.addCleanup(self.tmp.cleanup)
        self.pasta = Path(self.tmp.name)
        self.banco = self.pasta / "mensagens.sqlite3"
        self.projetos = self.pasta / "projetos.sqlite3"
        self.conversas = [
            fabrica("ChatGPT", "aprendendo", "Aprendendo Python",
                    ["Praticar Python com exercicios curtos.",
                     "Python e programacao para automacao."]),
            fabrica("Claude", "gravador", "Gravador de audio em Python",
                    ["Criar gravador em Python usando bibliotecas locais."]),
            fabrica("Claude", "tdah", "Aprendizado com TDAH e procrastinação",
                    ["Como melhorar o foco com TDAH?"]),
            fabrica("Claude", "direito", "Recursos jurídicos para advogados",
                    ["Um advogado estuda recursos e processos."]),
            fabrica("ChatGPT", "semtema", "Ola",
                    ["Bom dia, tudo bem?"]),
            fabrica("Claude", "financas", "Investimentos e carteira",
                    ["Acompanhar investimentos, dividendos e carteira."]),
        ]

    def preparar(self, rotular_python=True, rotular_financas=False):
        with closing(abrir_banco_laboratorio(self.banco)) as con:
            importar_selecionadas(con, self.conversas)
        id_python = criar_projeto("Python", caminho=self.projetos)
        if rotular_python:
            atribuir_projeto("ChatGPT", "aprendendo", id_python,
                             banco=self.banco, caminho=self.projetos)
        id_financas = None
        if rotular_financas:
            id_financas = criar_projeto("Finanças", caminho=self.projetos)
        return id_python, id_financas

    def gerar(self, **kw):
        return sugerir_projetos(banco=self.banco, projetos_db=self.projetos, **kw)

    def aplicar(self, sugestoes):
        return aplicar_sugestoes_em_lote(
            sugestoes, banco=self.banco, projetos_db=self.projetos)

    def test_sem_banco_nao_cria_arquivos(self):
        rel = self.gerar()
        self.assertEqual(rel.sugestoes, ())
        self.assertEqual(list(self.pasta.iterdir()), [])

    def test_sem_projetos_sugere_novos_sem_criar_db(self):
        with closing(abrir_banco_laboratorio(self.banco)) as con:
            importar_selecionadas(con, self.conversas)
        rel = self.gerar()
        novos = {s.projeto_nome for s in rel.sugestoes if s.tipo == "novo"}
        self.assertIn("TDAH e hábitos", novos)
        self.assertIn("Direito", novos)
        self.assertFalse(self.projetos.exists())

    def test_sugestao_projeto_existente_python(self):
        self.preparar()
        rel = self.gerar()
        gravador = next(s for s in rel.sugestoes if s.conversa_id == "gravador")
        self.assertEqual((gravador.projeto_nome, gravador.tipo), ("Python", "existente"))
        self.assertIsNotNone(gravador.projeto_id)
        self.assertIn("similaridade", gravador.motivo)
        self.assertNotEqual(gravador.forca, "100%")

    def test_ja_classificadas_ficam_fora(self):
        self.preparar()
        rel = self.gerar()
        self.assertNotIn("aprendendo", {s.conversa_id for s in rel.sugestoes})
        self.assertEqual(rel.sem_projeto, 5)

    def test_tema_desconhecido_fica_sem_sugestao(self):
        self.preparar()
        rel = self.gerar()
        self.assertNotIn("semtema", {s.conversa_id for s in rel.sugestoes})
        self.assertGreaterEqual(rel.sem_sugestao, 1)

    def test_novos_projetos_nunca_criados_automaticamente(self):
        self.preparar()
        rel = self.gerar()
        tdah = next(s for s in rel.sugestoes if s.conversa_id == "tdah")
        self.assertEqual((tdah.projeto_nome, tdah.tipo, tdah.projeto_id),
                         ("TDAH e hábitos", "novo", None))
        with self.assertRaisesRegex(ValueError, "Primeiro crie"):
            self.aplicar([tdah])
        with sqlite3.connect(self.projetos) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM projetos").fetchone()[0], 1)

    def test_sugestao_read_only_preserva_shas(self):
        self.preparar()
        antes_m = sha256(self.banco.read_bytes()).digest()
        antes_p = sha256(self.projetos.read_bytes()).digest()
        self.gerar()
        self.gerar()
        self.assertEqual(sha256(self.banco.read_bytes()).digest(), antes_m)
        self.assertEqual(sha256(self.projetos.read_bytes()).digest(), antes_p)

    def test_aplicar_uma_sugestao_com_backup(self):
        self.preparar()
        antes_m = sha256(self.banco.read_bytes()).digest()
        s = next(x for x in self.gerar().sugestoes if x.conversa_id == "gravador")
        self.assertEqual(self.aplicar([s]), 1)
        classificacoes = listar_classificacoes(self.projetos)
        self.assertEqual(classificacoes[(s.origem, s.conversa_id)], s.projeto_id)
        self.assertEqual(sha256(self.banco.read_bytes()).digest(), antes_m)
        self.assertTrue(list((self.projetos.parent / "backups").glob("*.sqlite3")))

    def test_lote_duas_conversas_backup_unico(self):
        self.preparar(rotular_financas=True)
        rel = self.gerar()
        python = next(x for x in rel.sugestoes if x.conversa_id == "gravador")
        fin = next(x for x in rel.sugestoes if x.conversa_id == "financas")
        self.assertEqual(fin.tipo, "existente")
        anteriores = set((self.projetos.parent / "backups").glob("*.sqlite3"))
        self.assertEqual(self.aplicar([python, fin]), 2)
        posteriores = set((self.projetos.parent / "backups").glob("*.sqlite3"))
        self.assertEqual(len(posteriores - anteriores), 1)

    def test_ja_classificada_rejeitada_sem_mudar(self):
        self.preparar()
        s = next(x for x in self.gerar().sugestoes if x.conversa_id == "gravador")
        self.aplicar([s])
        anterior = sha256(self.projetos.read_bytes()).digest()
        with self.assertRaisesRegex(ValueError, "ja tem projeto"):
            self.aplicar([s])
        self.assertEqual(sha256(self.projetos.read_bytes()).digest(), anterior)

    def test_duplicada_no_lote_rejeitada(self):
        self.preparar()
        s = next(x for x in self.gerar().sugestoes if x.conversa_id == "gravador")
        with self.assertRaisesRegex(ValueError, "repetida"):
            self.aplicar([s, s])
        self.assertNotIn((s.origem, s.conversa_id), listar_classificacoes(self.projetos))

    def test_projeto_alterado_rejeitado(self):
        self.preparar()
        s = next(x for x in self.gerar().sugestoes if x.conversa_id == "gravador")
        adulterada = replace(s, projeto_nome="Nome falsificado")
        with self.assertRaisesRegex(ValueError, "alterado"):
            self.aplicar([adulterada])

    def test_conversa_inexistente_rejeitada(self):
        self.preparar()
        s = next(x for x in self.gerar().sugestoes if x.conversa_id == "gravador")
        falsa = replace(s, conversa_id="nao-existe")
        with self.assertRaisesRegex(ValueError, "nao existe"):
            self.aplicar([falsa])

    def test_backup_falhou_nenhuma_gravacao(self):
        self.preparar()
        s = next(x for x in self.gerar().sugestoes if x.conversa_id == "gravador")
        anterior = sha256(self.projetos.read_bytes()).digest()
        with patch("maestro_memory_v054.backup_projetos",
                   side_effect=RuntimeError("backup indisponivel")):
            with self.assertRaisesRegex(RuntimeError, "backup indisponivel"):
                self.aplicar([s])
        self.assertEqual(sha256(self.projetos.read_bytes()).digest(), anterior)

    def test_classificacao_falha_preserva_mensagens(self):
        self.preparar()
        s = next(x for x in self.gerar().sugestoes if x.conversa_id == "gravador")
        banco_antes = sha256(self.banco.read_bytes()).digest()
        with patch("organizador_v058._editar", side_effect=RuntimeError("falha")):
            with self.assertRaisesRegex(RuntimeError, "falha"):
                self.aplicar([s])
        self.assertEqual(sha256(self.banco.read_bytes()).digest(), banco_antes)

    def test_sem_selecao_recusado(self):
        with self.assertRaisesRegex(ValueError, "Selecione"):
            self.aplicar([])

    def test_limites_nao_excedem_teto(self):
        self.preparar()
        rel = self.gerar(limite_conversas=9999, limite_sugestoes=9999)
        self.assertLessEqual(rel.analisadas, MAX_CONVERSAS_ANALISAR)

    def test_mensagens_nao_sao_movidas_ao_sugerir(self):
        self.preparar()
        antes = listar_classificacoes(self.projetos)
        self.gerar()
        self.assertEqual(antes, listar_classificacoes(self.projetos))

    def test_nao_transforma_sugestao_em_probabilidade(self):
        self.preparar()
        rel = self.gerar()
        self.assertTrue(all(x.forca in ("Forte", "Revisar") for x in rel.sugestoes))


if __name__ == "__main__":
    unittest.main(verbosity=2)
