"""Testes dos agentes do Maestro Local (12F, 45C/46D, supervisor 15/16.4, verificador 16).

Só lógica local: sem Ollama, sem rede, sem bancos reais, sem executar código gerado.
Comando: .venv/bin/python -B -m unittest testes_agentes_maestro
"""
from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
import os
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "Maestro_Agentes_Linux_45C"))

import maestro_agentes_12f as ag  # noqa: E402
import maestro_agentes_linux_46d as linux46d  # noqa: E402
import maestro_modelos_15 as modelos  # noqa: E402
import maestro_verificador_16 as verificador  # noqa: E402
from maestro_planejamento import planejador, supervisor  # noqa: E402
from maestro_verificador_seguranca import conferir_permissoes  # noqa: E402


class TesteEntradaAgente(unittest.TestCase):
    def test_comando_valido_para_cada_papel(self):
        for papel in sorted(ag.ROLES):
            with self.subTest(papel=papel):
                r = ag.interpretar(f"/agente {papel} tarefa curta", "rapido")
                self.assertEqual(r, {"agente": papel, "pedido": "tarefa curta", "modo": "rapido"})

    def test_texto_comum_nao_e_comando(self):
        self.assertIsNone(ag.interpretar("Explique Python", "rapido"))

    def test_papel_inexistente_mostra_ajuda(self):
        with self.assertRaises(ValueError) as ctx:
            ag.interpretar("/agente hacker faça algo", "rapido")
        self.assertIn("Use /agente", str(ctx.exception))

    def test_modo_invalido_recusado(self):
        with self.assertRaises(ValueError):
            ag.interpretar("/agente professor Explique for", "turbo")

    def test_acentos_no_papel(self):
        self.assertEqual(ag.interpretar("/agente memória decisões", "rapido")["agente"], "memoria")
        self.assertEqual(ag.interpretar("/agente segurança programacao: revise", "rapido")["agente"], "seguranca")


class TesteTarefasEPlano(unittest.TestCase):
    def req(self, papel, pedido):
        return ag.interpretar(f"/agente {papel} {pedido}", "rapido")

    def test_rotas_individuais(self):
        esperado = {"professor": "ensino", "redator": "redacao", "programador": "programacao",
                    "analista": "analise", "memoria": "historico", "pesquisador": "documental"}
        for papel, tipo in esperado.items():
            with self.subTest(papel=papel):
                self.assertEqual(ag.tarefas(self.req(papel, "algo"))[0]["tipo"], tipo)

    def test_supervisor_exige_tipo_declarado(self):
        with self.assertRaises(ValueError):
            ag.tarefas(self.req("supervisor", "Explique Python"))
        ts = ag.tarefas(self.req("planejador", "ensino: Explique Python; redacao: Crie um convite"))
        self.assertEqual([t["tipo"] for t in ts], ["ensino", "redacao"])

    def test_verificador_aceita_uma_consulta_de_fonte(self):
        self.assertEqual(len(ag.tarefas(self.req("verificador", "documental: Python"))), 1)
        with self.assertRaises(ValueError):
            ag.tarefas(self.req("verificador", "ensino: Python"))

    def test_plano_numerado_com_agentes(self):
        ts = ag.tarefas(self.req("planejador", "ensino: Explique; redacao: Escreva"))
        plano = planejador(supervisor(ts))
        self.assertEqual([(p["etapa"], p["agente"]) for p in plano], [(1, "professor"), (2, "redator")])

    def test_mais_de_quatro_etapas_recusado(self):
        ts = [{"tipo": "ensino", "pergunta": f"p{i}", "modo": "rapido"} for i in range(5)]
        with self.assertRaises(ValueError):
            supervisor(ts)

    def test_pedido_acima_de_300_caracteres_recusado_no_plano(self):
        ts = [{"tipo": "ensino", "pergunta": "x" * 301, "modo": "rapido"}]
        with self.assertRaises(ValueError):
            supervisor(ts)

    def test_seguranca_recusa_plano_adulterado(self):
        ts = ag.tarefas(self.req("professor", "Explique for"))
        plano = planejador(ts)
        self.assertTrue(conferir_permissoes(ts, plano))
        adulterado = [dict(plano[0], ferramentas=["documental", "escrita"])]
        with self.assertRaises(ValueError):
            conferir_permissoes(ts, adulterado)

    def test_campo_extra_recusado(self):
        with self.assertRaises(ValueError):
            supervisor([{"tipo": "ensino", "pergunta": "x", "modo": "rapido", "executar": True}])


class TesteTravaDeHashLinux(unittest.TestCase):
    def test_modulos_atuais_conferem(self):
        for nome, h in linux46d.EXPECTED.items():
            real = hashlib.sha256((RAIZ / "Maestro_Agentes_Linux_45C" / nome).read_bytes()).hexdigest()
            self.assertEqual(real, h, nome)

    def test_modulo_adulterado_bloqueia_antes_de_executar(self):
        with tempfile.TemporaryDirectory() as tmp:
            copia = Path(tmp).resolve()
            shutil.copytree(RAIZ / "Maestro_Agentes_Linux_45C", copia / "Maestro_Agentes_Linux_45C")
            alvo = copia / "Maestro_Agentes_Linux_45C" / "maestro_planejamento.py"
            alvo.write_text(alvo.read_text() + "\n# adulterado\n")
            with mock.patch.object(linux46d, "R", copia), mock.patch.object(linux46d.subprocess, "run") as run:
                with self.assertRaises(RuntimeError):
                    linux46d.transporte({"agente": "professor", "pedido": "x", "modo": "rapido"},
                                        lockdir=copia / "estado")
                run.assert_not_called()


class TesteRecusaComMotivo(unittest.TestCase):
    """O processo isolado do /agente devolve o motivo da recusa, sem chamar o Ollama."""
    def rodar(self, req):
        import json, subprocess
        p = subprocess.run([sys.executable, "-I", "-B", "-c", linux46d.WORKER, str(RAIZ)],
                           input=json.dumps(req), text=True, capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-300:])
        return json.loads(p.stdout)

    def raiz_falsa(self, d, com_banco=True):
        """Cópia mínima do projeto com um banco de projetos falso (o real não é aberto)."""
        import sqlite3
        raiz = Path(d)
        shutil.copy2(RAIZ / "maestro_agentes_12f.py", raiz)
        shutil.copytree(RAIZ / "Maestro_Agentes_Linux_45C", raiz / "Maestro_Agentes_Linux_45C")
        (raiz / "Maestro_Dados").mkdir()
        if com_banco:
            c = sqlite3.connect(raiz / "Maestro_Dados" / "projetos_v054.sqlite3")
            c.executescript("""CREATE TABLE projetos (id INTEGER PRIMARY KEY, nome TEXT NOT NULL UNIQUE, criado_utc TEXT NOT NULL);
                CREATE TABLE classificacoes (origem TEXT NOT NULL, conversa_id TEXT NOT NULL, projeto_id INTEGER NOT NULL,
                    atualizado_utc TEXT NOT NULL, PRIMARY KEY (origem, conversa_id));
                INSERT INTO projetos VALUES (1,'Projeto A','x'),(2,'Projeto B','x');
                INSERT INTO classificacoes VALUES ('chatgpt','c1',1,'x'),('claude','c2',1,'x');""")
            c.commit(); c.close()
        return raiz

    def rodar_em(self, raiz, req):
        import json, subprocess
        p = subprocess.run([sys.executable, "-I", "-B", "-c", linux46d.WORKER, str(raiz)],
                           input=json.dumps(req), text=True, capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-300:])
        return json.loads(p.stdout)

    def test_analista_lista_projetos_somente_leitura(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = self.raiz_falsa(d)
            banco = raiz / "Maestro_Dados" / "projetos_v054.sqlite3"
            antes = hashlib.sha256(banco.read_bytes()).hexdigest()
            r = self.rodar_em(raiz, {"agente": "analista", "pedido": "projetos", "modo": "rapido"})
            self.assertEqual(hashlib.sha256(banco.read_bytes()).hexdigest(), antes)
        self.assertTrue(r.startswith("Analista - projetos (somente leitura"), r)
        self.assertIn("1 - Projeto A (2 conversa(s)", r)
        self.assertIn("2 - Projeto B (0 conversa(s)", r)

    def test_analista_sem_banco_mostra_motivo(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.rodar_em(self.raiz_falsa(d, com_banco=False), {"agente": "analista", "pedido": "projetos", "modo": "rapido"})
        self.assertEqual(r, "Consulta recusada: Banco de projetos ausente")

    def test_verificador_nao_diz_mais_pendente(self):
        self.assertNotIn("ainda pendente", linux46d.WORKER)
        self.assertNotIn("nao foi reconferido", linux46d.WORKER)
        self.assertIn("reconferida no banco de conversas", linux46d.WORKER)

    def banco_documentos(self, d):
        import sqlite3
        p = Path(d) / "documentos_maestro.sqlite3"
        c = sqlite3.connect(p)
        c.executescript("""CREATE TABLE trechos (id INTEGER PRIMARY KEY, documento_id INTEGER, ordem INTEGER,
            localizacao TEXT, pagina INTEGER, texto TEXT NOT NULL);
            INSERT INTO trechos VALUES (1,1,1,'p1',1,'A função print mostra um texto na tela. Exemplo: print(1).');""")
        c.commit(); c.close()
        return p

    def test_verificador_documental_confere_trecho_real(self):
        resposta = "Encontrei estes trechos:\n\n[F1] apostila.pdf — Página 1\n“A função print mostra um texto na tela.”"
        with tempfile.TemporaryDirectory() as d:
            banco = self.banco_documentos(d)
            antes = hashlib.sha256(banco.read_bytes()).hexdigest()
            linha = linux46d.conferir_trechos_documentais(resposta, banco)
            self.assertEqual(hashlib.sha256(banco.read_bytes()).hexdigest(), antes)
        self.assertIn("1 trecho(s) citado(s) foram reconferidos", linha)

    def test_verificador_documental_recusa_trecho_inventado(self):
        resposta = "[F1] apostila.pdf — Página 1\n“A função print apaga arquivos.”"
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                linux46d.conferir_trechos_documentais(resposta, self.banco_documentos(d))

    def test_verificador_documental_sem_trechos(self):
        self.assertIn("nada a conferir", linux46d.conferir_trechos_documentais("Não encontrei trechos.", "/inexistente"))

    def test_instrucao_de_idioma_reforcada(self):
        self.assertIn("Responda somente em português do Brasil", linux46d.WORKER)

    def test_supervisor_sem_tipo_mostra_motivo(self):
        r = self.rodar({"agente": "supervisor", "pedido": "Explique Python", "modo": "rapido"})
        self.assertTrue(r.startswith("Consulta recusada: Declare tipo"))

    def test_plano_valido_continua_funcionando(self):
        r = self.rodar({"agente": "supervisor", "pedido": "ensino: Explique Python", "modo": "rapido"})
        self.assertTrue(r.startswith("Proposta conferida"))


class TesteModeloDosAgentes(unittest.TestCase):
    """21/12/2026: modelo dos agentes escolhido fora do processo isolado, só de uma lista fixa."""
    def test_padrao_por_agente(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("MAESTRO_AGENTES_4B", None)
            for a in ("redator", "programador", "analista"):
                self.assertEqual(linux46d.modelo_agentes(a), "qwen3:4b-instruct-2507-q4_K_M", a)
            for a in ("professor", "supervisor", ""):
                self.assertEqual(linux46d.modelo_agentes(a), "qwen3:1.7b", a)

    def test_variavel_forca_todos(self):
        with mock.patch.dict(os.environ, {"MAESTRO_AGENTES_4B": "1"}):
            self.assertEqual(linux46d.modelo_agentes("professor"), "qwen3:4b-instruct-2507-q4_K_M")
        with mock.patch.dict(os.environ, {"MAESTRO_AGENTES_4B": "0"}):
            self.assertEqual(linux46d.modelo_agentes("redator"), "qwen3:1.7b")

    def test_processo_isolado_recusa_modelo_fora_da_lista(self):
        import json, subprocess
        p = subprocess.run([sys.executable, "-I", "-B", "-c", linux46d.WORKER, str(RAIZ), "llama3:70b"],
                           input=json.dumps({"agente": "professor", "pedido": "oi", "modo": "rapido"}),
                           text=True, capture_output=True, timeout=60)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Modelo fora da lista", p.stderr)


class TesteSupervisorDeModelos(unittest.TestCase):
    def test_modo_rapido_nunca_especializa(self):
        self.assertFalse(modelos.classificar("Crie um programa Python que some dois números", "rapido"))

    def test_programacao_vai_para_instruct(self):
        q = "Crie um programa Python que some dois números"
        self.assertTrue(modelos.classificar(q, "detalhado"))
        self.assertEqual(modelos.alvo_164r1(q), modelos.INSTRUCT)

    def test_logica_vai_para_instruct_sem_pensamento(self):
        """21/12/2026: o qwen3:4b com pensamento esgotava os tokens sem responder (medido)."""
        q = "Resolva este problema de lógica: três caixas com rótulos trocados"
        self.assertTrue(modelos.classificar(q, "detalhado"))
        self.assertEqual(modelos.ALT, modelos.INSTRUCT)
        self.assertEqual(modelos.alvo_164r1(q), modelos.INSTRUCT)
        capturado = {}
        with mock.patch.object(modelos, "receber_164", side_effect=lambda payload, *a: capturado.setdefault("p", payload) or "ok"):
            modelos.gerar([{"role": "system", "content": "x"}, {"role": "user", "content": q}])
        self.assertEqual(capturado["p"]["model"], modelos.INSTRUCT)
        self.assertNotIn("think", capturado["p"])
        self.assertEqual(modelos.METRICAS_164["tempo_limite"], 300)
        self.assertEqual(modelos.METRICAS_164["perfil"], "raciocínio")
        self.assertIn("no máximo 10 linhas", capturado["p"]["messages"][0]["content"])

    def test_principal_mantem_180_segundos(self):
        capturado = {}
        with mock.patch.object(modelos, "receber_164", side_effect=lambda payload, *a: capturado.setdefault("p", payload) or "ok"):
            modelos.gerar([{"role": "system", "content": "x"}, {"role": "user", "content": "oi"}], alvo=modelos.PRIMARY)
        self.assertEqual(modelos.METRICAS_164["tempo_limite"], 180)
        self.assertEqual(capturado["p"]["messages"][0]["content"], "x")

    def test_detalhado_4b_ligado_por_padrao_e_desligavel(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("MAESTRO_DETALHADO_4B", None)
            self.assertTrue(modelos.classificar("Qual é o maior oceano do mundo?", "detalhado"))
        with mock.patch.dict(os.environ, {"MAESTRO_DETALHADO_4B": "0"}):
            self.assertFalse(modelos.classificar("Qual é o maior oceano do mundo?", "detalhado"))

    def test_detalhado_4b_ligado_so_para_perguntas_gerais(self):
        with mock.patch.dict(os.environ, {"MAESTRO_DETALHADO_4B": "1"}):
            self.assertTrue(modelos.classificar("Qual é o maior oceano do mundo?", "detalhado"))
            self.assertEqual(modelos.alvo_164r1("Qual é o maior oceano do mundo?"), modelos.INSTRUCT)
            self.assertFalse(modelos.classificar("Qual é o maior oceano do mundo?", "rapido"))
            self.assertFalse(modelos.classificar("Qual é a minha cor favorita?", "detalhado"))
            self.assertFalse(modelos.classificar("O que diz o documento?", "detalhado"))
            self.assertFalse(modelos.classificar("oi", "detalhado"))

    def test_pessoal_e_historico_ficam_no_principal(self):
        self.assertFalse(modelos.classificar("Analise o problema de lógica do meu histórico", "detalhado"))

    def test_modelo_fora_da_lista_recusado(self):
        with self.assertRaises(ValueError):
            modelos.gerar([{"role": "user", "content": "oi"}], alvo="llama3:70b")


class TesteVerificador(unittest.TestCase):
    def test_autoteste_embutido(self):
        self.assertIn("OK", verificador.autoteste())

    def test_calculos_locais_sem_modelo(self):
        self.assertTrue(verificador.resposta_local("Calcule 15% de 200")[0].endswith("30."))
        self.assertEqual(verificador.calcular("(10+20)*3/2"), 45)

    def test_expressao_perigosa_nao_e_avaliada(self):
        with self.assertRaises(Exception):
            verificador.calcular("__import__('os').system('ls')")


if __name__ == "__main__":
    unittest.main(verbosity=2)
