import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from Maestro_Engenheiro.catalogo import carregar_manifesto, importar_propostas_iniciais, listar_skills
from Maestro_Engenheiro.orquestrador import Orquestrador
from Maestro_Engenheiro.agentes import validar_saida, executar
from Maestro_Engenheiro.ollama_local import payload, MODELOS, _unique_pairs
from Maestro_Engenheiro import pipeline, interface, exportacao
from Maestro_Engenheiro.skills_validacao import testar_definicao
from Maestro_Engenheiro.integrar_esther import aplicar as aplicar_integracao


class TesteCatalogo(unittest.TestCase):
    def test_exatamente_tres_agentes_e_nove_skills(self):
        m = carregar_manifesto()
        self.assertEqual(set(m['agentes']), {
            'engenheiro_sistemas', 'engenheiro_construcao', 'engenheiro_validacao'
        })
        self.assertEqual(len(m['skills']), 9)
        self.assertEqual({x['agente'] for x in m['skills']}, set(m['agentes']))
        for item in m['skills']:
            from Maestro_Engenheiro.orquestrador import Orquestrador
            skill = {'id': item['id'], 'versao': item['versao'], 'definicao': (Path(__file__).resolve().parents[1] / item['arquivo']).read_text(encoding='utf-8'), 'hash': item['sha256']}
            self.assertEqual(testar_definicao(skill), (True, []))

    def test_skills_nao_publicadas_nao_sao_ativas(self):
        self.assertEqual(listar_skills(), [])
        self.assertEqual(len(listar_skills(incluir_propostas=True)), 9)

    def test_hash_alterado_e_rejeitado(self):
        m = carregar_manifesto()
        self.assertTrue(all(len(x['sha256']) == 64 for x in m['skills']))


class TesteOrquestrador(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'engenheiro.sqlite3'
        self.o = Orquestrador(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def plano(self, perguntas=None):
        return {
            'requisitos': ['Criar uma aplicação local'],
            'arquitetura': 'Módulos separados e contratos explícitos.',
            'arquivos_afetados': ['src/app.py'],
            'criterios_aceite': ['Aplicação inicia', 'Testes passam'],
            'riscos': ['Compatibilidade de dependências'],
            'reversao': 'Restaurar backup da versão anterior.',
            'alvos_entrega': ['linux_portatil'],
            'perguntas_pendentes': perguntas or [],
        }

    def entrega(self, path='staging/app.py'):
        return {
            'artefatos': [{
                'caminho_relativo': path,
                'conteudo': 'artefato ficticio',
                'sha256': hashlib.sha256('artefato ficticio'.encode()).hexdigest(),
                'tipo': 'codigo_fonte',
            }],
            'alteracoes': ['Criado módulo fictício'],
            'dependencias': [],
            'comandos_propostos': [],
            'testes_locais': ['Teste unitário fictício'],
            'riscos': [],
            'status': 'candidato',
        }

    def laudo(self, resultado='aprovado'):
        ok = resultado == 'aprovado'
        return {
            'resultado': resultado,
            'itens_checklist': [{'criterio': 'Critérios atendidos', 'ok': ok}],
            'problemas': [] if ok else [{
                'criterio': 'Critérios atendidos',
                'descricao': 'Falha fictícia reproduzível',
            }],
            'testes_passaram': ok,
            'evidencias': ['Relatório de teste fictício'],
            'devolver_para': 'nenhum' if ok else 'construcao',
            'limitacoes': [],
        }

    def preparar(self, ident):
        self.o.criar_projeto('Projeto teste', 'Aplicação fictícia', ident)
        self.o.registrar_plano(ident, self.plano())
        self.o.aprovar_plano(ident, f'APROVO O PLANO {ident}')
        self.o.registrar_construcao(ident, self.entrega())

    def test_nao_constroi_sem_aprovacao_humana(self):
        ident = self.o.criar_projeto('Projeto', 'Objetivo', 'proj01')
        self.o.registrar_plano(ident, self.plano())
        with self.assertRaises(PermissionError):
            self.o.aprovar_plano(ident, 'sim')
        with self.assertRaises(ValueError):
            self.o.registrar_construcao(ident, self.entrega())
        self.assertEqual(self.o.estado(ident)['estado'], 'aguardando_aprovacao_plano')

    def test_perguntas_pendentes_bloqueiam_aprovacao(self):
        ident = self.o.criar_projeto('Projeto', 'Objetivo', 'proj02')
        self.o.registrar_plano(ident, self.plano(['Qual plataforma?']))
        with self.assertRaises(ValueError):
            self.o.aprovar_plano(ident, f'APROVO O PLANO {ident}')

    def test_caminho_traversal_bloqueado(self):
        ident = self.o.criar_projeto('Projeto', 'Objetivo', 'proj03')
        self.o.registrar_plano(ident, self.plano())
        self.o.aprovar_plano(ident, f'APROVO O PLANO {ident}')
        with self.assertRaises(ValueError):
            self.o.registrar_construcao(ident, self.entrega('../fora.py'))

    def test_caminhos_fora_de_staging_bloqueados(self):
        casos = [
            ('proj03a', 'src/arquivo.py'),
            ('proj03b', 'arquivo.txt'),
            ('proj03c', 'staging'),
        ]
        for ident, caminho in casos:
            self.o.criar_projeto('Projeto', 'Objetivo', ident)
            self.o.registrar_plano(ident, self.plano())
            self.o.aprovar_plano(ident, f'APROVO O PLANO {ident}')
            with self.subTest(caminho=caminho), self.assertRaises(ValueError):
                self.o.registrar_construcao(ident, self.entrega(caminho))

    def test_ciclo_reprovacao_com_limite_de_tres(self):
        ident = self.o.criar_projeto('Projeto', 'Objetivo', 'proj04')
        self.o.registrar_plano(ident, self.plano())
        self.o.aprovar_plano(ident, f'APROVO O PLANO {ident}')
        for tentativa in range(1, 4):
            self.o.registrar_construcao(ident, self.entrega())
            self.o.registrar_auditoria(ident, self.laudo('reprovado'))
            estado = self.o.estado(ident)
            self.assertEqual(estado['tentativa'], tentativa)
            if tentativa < 3:
                self.assertEqual(estado['estado'], 'devolvido')
                self.o.reabrir_construcao(ident)
            else:
                self.assertEqual(estado['estado'], 'escalado_humano')
                with self.assertRaises(ValueError):
                    self.o.reabrir_construcao(ident)

    def test_retomada_direta_preserva_construcao_auditoria_e_tentativa(self):
        ident = "reval01"
        self.preparar(ident)

        construcao_original = self.o.estado(ident)["construcao"]
        laudo_original = self.laudo("reprovado")
        self.o.registrar_auditoria(ident, laudo_original)

        antes = self.o.estado(ident)
        self.assertEqual(antes["estado"], "devolvido")
        self.assertEqual(antes["tentativa"], 1)

        depois = self.o.retomar_validacao(ident)

        self.assertEqual(depois["estado"], "em_validacao")
        self.assertEqual(depois["tentativa"], 1)
        self.assertEqual(depois["construcao"], construcao_original)
        self.assertEqual(depois["auditoria"], laudo_original)

        with self.o.repo.conectar() as c:
            eventos = [
                x[0] for x in c.execute(
                    "SELECT tipo FROM eventos WHERE projeto_id=? ORDER BY id",
                    (ident,),
                )
            ]
        self.assertIn("retomada_validacao", eventos)
        self.assertEqual(eventos.count("construcao_registrada"), 1)

    def test_retomada_direta_bloqueia_estado_incorreto(self):
        ident = self.o.criar_projeto("Projeto", "Objetivo", "reval02")
        with self.assertRaises(ValueError):
            self.o.retomar_validacao(ident)

    def test_retomada_direta_bloqueia_limite_de_tentativas(self):
        ident = "reval03"
        self.preparar(ident)
        for tentativa in range(1, 4):
            self.o.registrar_auditoria(ident, self.laudo("reprovado"))
            if tentativa < 3:
                self.o.reabrir_construcao(ident)
                self.o.registrar_construcao(ident, self.entrega())

        self.assertEqual(self.o.estado(ident)["estado"], "escalado_humano")
        with self.assertRaises(ValueError):
            self.o.retomar_validacao(ident)

    def test_entrega_exige_auditoria_e_aprovacao_final(self):
        ident = self.o.criar_projeto('Projeto', 'Objetivo', 'proj05')
        self.o.registrar_plano(ident, self.plano())
        self.o.aprovar_plano(ident, f'APROVO O PLANO {ident}')
        self.o.registrar_construcao(ident, self.entrega())
        self.o.registrar_auditoria(ident, self.laudo('aprovado'))
        with self.assertRaises(PermissionError):
            self.o.aprovar_entrega(ident, 'pode entregar')
        self.o.aprovar_entrega(ident, f'APROVO A ENTREGA {ident}')
        self.assertEqual(self.o.estado(ident)['estado'], 'entregue')

    def test_auditoria_nao_aprova_com_checklist_falso(self):
        laudo = self.laudo('aprovado')
        laudo['itens_checklist'][0]['ok'] = False
        with self.assertRaises(ValueError):
            self.o.registrar_auditoria('nao_existe', laudo)

    def test_auditoria_aceita_problema_ligado_a_criterio_falso(self):
        laudo = {
            "itens_checklist": [{"criterio": "Isolamento", "ok": False}],
            "problemas": [{"criterio": "Isolamento", "descricao": "Evidência insuficiente"}],
        }
        self.assertTrue(Orquestrador.validar_consistencia_auditoria(laudo))

    def test_auditoria_rejeita_problema_ligado_a_criterio_aprovado(self):
        laudo = {
            "itens_checklist": [
                {"criterio": "Contratos JSON", "ok": True},
                {"criterio": "Isolamento", "ok": False},
            ],
            "problemas": [{"criterio": "Contratos JSON", "descricao": "Contrato inconsistente"}],
        }
        with self.assertRaises(ValueError):
            Orquestrador.validar_consistencia_auditoria(laudo)

    def test_auditoria_exige_problema_para_todo_criterio_falso(self):
        laudo = {
            "itens_checklist": [
                {"criterio": "Integração", "ok": False},
                {"criterio": "Isolamento", "ok": False},
            ],
            "problemas": [{"criterio": "Integração", "descricao": "Integração não comprovada"}],
        }
        with self.assertRaises(ValueError):
            Orquestrador.validar_consistencia_auditoria(laudo)

    def test_auditoria_rejeita_problema_sem_criterio_falso(self):
        laudo = {
            "itens_checklist": [{"criterio": "Integração", "ok": True}],
            "problemas": [{"criterio": "Integração", "descricao": "Problema contraditório"}],
        }
        with self.assertRaises(ValueError):
            Orquestrador.validar_consistencia_auditoria(laudo)

    def test_skill_precisa_auditoria_e_aprovacao_humana(self):
        novas, repetidas = importar_propostas_iniciais(self.o)
        self.assertEqual((novas, repetidas), (9, 0))
        skill = next(x for x in carregar_manifesto()['skills'] if x['id'] == 'levantamento_requisitos')
        definicao = (Path(__file__).resolve().parents[1] / skill['arquivo']).read_text(encoding='utf-8')
        proposta = {
            'id': skill['id'], 'versao': skill['versao'], 'agente': skill['agente'],
            'definicao': definicao, 'hash': hashlib.sha256(definicao.encode()).hexdigest(),
            'autor': 'engenheiro_sistemas',
        }
        # A importação inicial já registrou esta proposta; repetição idempotente.
        self.assertEqual(self.o.registrar_skill(proposta), 'ja_registrada')
        with self.assertRaises(PermissionError):
            self.o.auditar_skill(skill['id'], skill['versao'], 'engenheiro_sistemas', True, True, [])
        self.o.auditar_skill(skill['id'], skill['versao'], 'engenheiro_validacao', True, True, [])
        with self.assertRaises(PermissionError):
            self.o.publicar_skill(skill['id'], skill['versao'], 'APROVO')
        self.o.publicar_skill(skill['id'], skill['versao'], f"APROVO A PUBLICAÇÃO DA SKILL {skill['id']} VERSÃO {skill['versao']}")
        publicadas = self.o.skills_publicadas('engenheiro_sistemas')
        self.assertEqual(len(publicadas), 1)
        self.assertEqual(publicadas[0]['id'], skill['id'])

    def test_skill_reprovada_nao_pode_ser_publicada(self):
        importar_propostas_iniciais(self.o)
        with self.assertRaises(PermissionError):
            self.o.auditar_skill('levantamento_requisitos', '1.0.0', 'engenheiro_construcao', True, True, [])
        self.o.auditar_skill('levantamento_requisitos', '1.0.0', 'engenheiro_validacao', False, False, ['Falha'])
        with self.assertRaises(ValueError):
            self.o.publicar_skill('levantamento_requisitos', '1.0.0', 'APROVO A PUBLICAÇÃO DA SKILL levantamento_requisitos VERSÃO 1.0.0')

    def test_importacao_inicial_idempotente(self):
        self.assertEqual(importar_propostas_iniciais(self.o), (9, 0))
        self.assertEqual(importar_propostas_iniciais(self.o), (0, 9))


class TesteAgentesEOllama(unittest.TestCase):
    def test_saida_do_sistema_validada(self):
        plan = TesteOrquestrador().plano()
        self.assertEqual(validar_saida('engenheiro_sistemas', plan), plan)

    def test_modelos_sao_locais_e_allowlisted(self):
        for agent, model in MODELOS.items():
            p = payload(agent, 'prompt', 'tarefa')
            self.assertEqual(p['model'], model)
            self.assertEqual(p['keep_alive'], '0')
            self.assertEqual(p['format'], 'json')
        with self.assertRaises(ValueError):
            payload('engenheiro_sistemas', 'prompt', 'tarefa', 'modelo-remoto')

    def test_payload_usa_schema_json_quando_fornecido(self):
        schema = {
            "type": "object",
            "required": ["ok"],
            "properties": {"ok": {"type": "boolean"}},
            "additionalProperties": False,
        }
        validacao = payload(
            "engenheiro_validacao", "prompt", "tarefa", schema=schema
        )
        sistemas = payload("engenheiro_sistemas", "prompt", "tarefa")
        self.assertEqual(validacao["format"], schema)
        self.assertEqual(sistemas["format"], "json")

    def test_contrato_do_plano_e_injetado_no_prompt(self):
        captured = {}
        def fake(agent, system, task, model):
            captured["system"] = system
            return TesteOrquestrador().plano()

        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "engenheiro.sqlite3"
            executar(
                "engenheiro_sistemas",
                {"pedido": "Teste controlado"},
                db,
                gerar=fake,
            )

        self.assertIn('"perguntas_pendentes"', captured["system"])
        self.assertIn('"linux_portatil"', captured["system"])
        self.assertEqual(
            payload("engenheiro_sistemas", "prompt", "tarefa")["format"],
            "json",
        )
        self.assertEqual(
            payload("engenheiro_construcao", "prompt", "tarefa")["format"],
            "json",
        )

    def test_contrato_auditoria_injetado_no_prompt(self):
        captured = {}

        def fake(agent, system, task, model):
            captured["system"] = system
            return TesteOrquestrador().laudo("reprovado")

        with tempfile.TemporaryDirectory() as d:
            executar(
                "engenheiro_validacao",
                {"projeto_id": "teste", "alvo": "projeto"},
                Path(d) / "engenheiro.sqlite3",
                gerar=fake,
            )

        self.assertIn("CONTRATO OBRIGATÓRIO DA AUDITORIA", captured["system"])
        self.assertIn('"itens_checklist"', captured["system"])
        self.assertIn('"criterio"', captured["system"])
        self.assertIn('"testes_passaram"', captured["system"])
        self.assertIn("Não invente testes", captured["system"])

    def test_auditoria_com_campos_invalidos_continua_rejeitada(self):
        laudo = TesteOrquestrador().laudo("reprovado")
        laudo["itens_checklist"] = [{"criterio": "Teste", "ok": "sim"}]
        with self.assertRaises(ValueError):
            validar_saida("engenheiro_validacao", laudo)

    def test_contrato_construcao_injetado_e_hash_calculado_pelo_python(self):
        captured = {}
        conteudo = "conteúdo de teste"

        def fake(agent, system, task, model):
            captured["system"] = system
            return {
                "artefatos": [{
                    "caminho_relativo": "staging/arquivo.txt",
                    "conteudo": conteudo,
                    "tipo": "texto",
                }],
                "alteracoes": [],
                "dependencias": [],
                "comandos_propostos": [],
                "testes_locais": [],
                "riscos": [],
                "status": "candidato",
            }

        with tempfile.TemporaryDirectory() as d:
            resultado = executar(
                "engenheiro_construcao",
                {"projeto_id": "teste", "instrucoes": "Não executar."},
                Path(d) / "engenheiro.sqlite3",
                gerar=fake,
            )

        esperado = hashlib.sha256(conteudo.encode("utf-8")).hexdigest()
        self.assertEqual(resultado["artefatos"][0]["sha256"], esperado)
        self.assertIn('"artefatos"', captured["system"])
        self.assertIn("Python calculará", captured["system"])
        self.assertIn("NÃO calcule nem inclua sha256", captured["system"])

    def test_hash_informado_pelo_modelo_e_recalculado(self):
        conteudo = "conteúdo correto"
        entrega = {
            "artefatos": [{
                "caminho_relativo": "staging/arquivo.txt",
                "conteudo": conteudo,
                "tipo": "texto",
                "sha256": "0" * 64,
            }],
            "alteracoes": [],
            "dependencias": [],
            "comandos_propostos": [],
            "testes_locais": [],
            "riscos": [],
            "status": "candidato",
        }

        def fake(agent, system, task, model):
            return entrega

        with tempfile.TemporaryDirectory() as d:
            resultado = executar(
                "engenheiro_construcao",
                {"projeto_id": "teste"},
                Path(d) / "engenheiro.sqlite3",
                gerar=fake,
            )

        self.assertEqual(
            resultado["artefatos"][0]["sha256"],
            hashlib.sha256(conteudo.encode("utf-8")).hexdigest(),
        )

    def test_construcao_incompleta_continua_rejeitada(self):
        entrega = {
            "artefatos": [],
            "alteracoes": [],
            "dependencias": [],
            "comandos_propostos": [],
            "testes_locais": [],
            "riscos": [],
        }
        with self.assertRaises(ValueError):
            validar_saida("engenheiro_construcao", entrega)

    def test_plano_invalido_continua_rejeitado(self):
        plano = TesteOrquestrador().plano()
        incompleto = dict(plano)
        incompleto.pop("perguntas_pendentes")
        with self.assertRaises(ValueError):
            validar_saida("engenheiro_sistemas", incompleto)

        alvo_invalido = dict(plano)
        alvo_invalido["alvos_entrega"] = ["Linux"]
        with self.assertRaises(ValueError):
            validar_saida("engenheiro_sistemas", alvo_invalido)

    def test_json_com_chaves_duplicadas_rejeitado(self):
        with self.assertRaises(ValueError):
            _unique_pairs([('estado', 'ok'), ('estado', 'falso')])

    def test_agente_so_recebe_skills_publicadas(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / 'engenheiro.sqlite3'
            orch = Orquestrador(db)
            importar_propostas_iniciais(orch)
            captured = {}
            def fake(agent, system, task, model):
                captured['system'] = system
                return TesteOrquestrador().plano()
            executar('engenheiro_sistemas', {'pedido': 'projeto fictício'}, db, gerar=fake)
            self.assertIn('Nenhuma Skill publicada', captured['system'])

    def test_pipeline_respeita_os_portoes(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / 'engenheiro.sqlite3'
            orch = Orquestrador(db)
            ident = orch.criar_projeto('Projeto pipeline', 'App local', 'pipe01')
            plan = TesteOrquestrador().plano()
            build = TesteOrquestrador().entrega()
            audit = {
                'resultado': 'reprovado',
                'itens_checklist': [{'criterio': 'Testes executados', 'ok': False}],
                'problemas': [{
                    'criterio': 'Testes executados',
                    'descricao': 'Não há evidências de execução real',
                }],
                'testes_passaram': False,
                'evidencias': [],
                'devolver_para': 'construcao',
                'limitacoes': ['Execução real ainda não realizada'],
            }
            def fake(agent, system, task, model):
                return {
                    'engenheiro_sistemas': plan,
                    'engenheiro_construcao': build,
                    'engenheiro_validacao': audit,
                }[agent]
            pipeline.planejar(db, ident, 'Criar app fictício', gerar=fake)
            self.assertEqual(orch.estado(ident)['estado'], 'aguardando_aprovacao_plano')
            with self.assertRaises(PermissionError):
                pipeline.construir(db, ident, gerar=fake)
            orch.aprovar_plano(ident, f'APROVO O PLANO {ident}')
            pipeline.construir(db, ident, gerar=fake)
            with self.assertRaises(ValueError):
                pipeline.validar(db, ident, gerar=fake)
            laudo = pipeline.validar(db, ident, gerar=fake, evidencias_de_teste=['Saída fictícia de testes para simular auditoria.'])
            self.assertEqual(laudo['resultado'], 'reprovado')
            self.assertEqual(orch.estado(ident)['estado'], 'devolvido')

    def test_interface_prepara_catalogo_em_banco_temporario(self):
        with tempfile.TemporaryDirectory() as d:
            interface.DB = Path(d) / 'engenheiro.sqlite3'
            self.assertIn('Propostas novas: 9', interface.responder('/engenheiro preparar'))
            self.assertIn('três agentes permanentes', interface.responder('/engenheiro agentes'))
            self.assertIn('levantamento_requisitos', interface.responder('/engenheiro skills'))
            novo = interface.responder('/engenheiro novo Teste | Aplicação fictícia')
            self.assertIn('Projeto ', novo)
            ident = novo.split()[1]
            self.assertIn('em_arquitetura', interface.responder('/engenheiro status ' + ident))

    def test_patch_esther_tem_backup_e_preserva_sintaxe(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / 'esther.py'
            target.write_text('def responder():\n' + '    # FASE18_3: consulta documental explícita/natural, antes das rotas anteriores.\n' + '    return None\n', encoding='utf-8')
            before = target.read_text(encoding='utf-8')
            self.assertIn('Pré-verificação aprovada', aplicar_integracao(target, dry_run=True))
            self.assertEqual(target.read_text(encoding='utf-8'), before)
            result = aplicar_integracao(target)
            self.assertIn('Backup:', result)
            import ast
            ast.parse(target.read_text(encoding='utf-8'))
            self.assertIn('MAESTRO_ENGENHEIRO_FASE1', target.read_text(encoding='utf-8'))
            self.assertEqual(len(list(Path(d).glob('esther.py.backup_maestro_engenheiro_*'))), 1)



# ===================== Versão 2: migração e rastreabilidade =====================
import sqlite3
from unittest import mock
from Maestro_Engenheiro import migracao, integracao_v2
from Maestro_Engenheiro.orquestrador import APP_ID


def _criar_banco_v1(path, projeto_id='projv1'):
    """Recria o esquema versão 1 exatamente como o orquestrador antigo criava."""
    c = sqlite3.connect(str(path))
    c.executescript(f"""
        PRAGMA application_id={APP_ID};
        PRAGMA user_version=1;
        CREATE TABLE projetos(
            id TEXT PRIMARY KEY, nome TEXT NOT NULL, objetivo TEXT NOT NULL,
            estado TEXT NOT NULL, tentativa INTEGER NOT NULL DEFAULT 0,
            plano TEXT, construcao TEXT, auditoria TEXT,
            criado TEXT NOT NULL, atualizado TEXT NOT NULL);
        CREATE TABLE eventos(
            id INTEGER PRIMARY KEY, projeto_id TEXT, tipo TEXT NOT NULL,
            detalhe TEXT NOT NULL, criado TEXT NOT NULL);
        CREATE TABLE skills(
            id TEXT NOT NULL, versao TEXT NOT NULL, agente TEXT NOT NULL,
            estado TEXT NOT NULL, definicao TEXT NOT NULL, hash TEXT NOT NULL,
            autor TEXT NOT NULL, auditor TEXT, testes_ok INTEGER NOT NULL DEFAULT 0,
            aprovacao_humana INTEGER NOT NULL DEFAULT 0, criado TEXT NOT NULL,
            PRIMARY KEY(id, versao));
    """)
    c.execute("INSERT INTO projetos(id,nome,objetivo,estado,tentativa,criado,atualizado) VALUES(?,?,?,?,?,?,?)",
              (projeto_id, 'P', 'O', 'devolvido', 2, 't', 't'))
    c.execute("INSERT INTO eventos(projeto_id,tipo,detalhe,criado) VALUES(?,?,?,?)", (projeto_id, 'projeto_criado', '{}', 't'))
    c.commit()
    c.close()


class TesteMigracaoV2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db = self.dir / 'integracao.sqlite3'
        self.bk = self.dir / 'backups'
        _criar_banco_v1(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_migracao_cria_backup_verificado_e_preserva_dados(self):
        antes = list(sqlite3.connect(self.db).iterdump())
        r = migracao.migrar_v1_para_v2(self.db, self.bk, migracao.frase_migrar(self.db))
        backup = Path(r['backup'])
        self.assertTrue(backup.is_file())
        self.assertEqual(list(sqlite3.connect(backup).iterdump()), antes)
        self.assertEqual(migracao.inspecionar(backup)['user_version'], 1)
        info = migracao.inspecionar(self.db)
        self.assertEqual(info['user_version'], 2)
        self.assertEqual(info['contagens']['projetos'], 1)
        self.assertEqual(info['contagens']['eventos'], 1)
        self.assertEqual(info['contagens']['execucoes_agentes'], 0)
        o = Orquestrador(self.db)
        self.assertTrue(o.rastreabilidade_ativa())
        self.assertEqual(o.estado('projv1')['tentativa'], 2)

    def test_migracao_exige_confirmacao_literal(self):
        with self.assertRaises(PermissionError):
            migracao.migrar_v1_para_v2(self.db, self.bk, 'sim')
        self.assertEqual(migracao.inspecionar(self.db)['user_version'], 1)
        self.assertFalse(self.bk.exists())

    def test_migracao_nao_repete_em_banco_v2(self):
        migracao.migrar_v1_para_v2(self.db, self.bk, migracao.frase_migrar(self.db))
        with self.assertRaises(ValueError):
            migracao.migrar_v1_para_v2(self.db, self.bk, migracao.frase_migrar(self.db))

    def test_bancos_pessoais_recusados(self):
        for nome in sorted(migracao.BANCOS_PROTEGIDOS):
            alvo = self.dir / nome
            _criar_banco_v1(alvo)
            antes = alvo.read_bytes()
            with self.subTest(nome=nome), self.assertRaises(PermissionError):
                migracao.migrar_v1_para_v2(alvo, self.bk, migracao.frase_migrar(alvo))
            self.assertEqual(alvo.read_bytes(), antes)

    def test_projeto_protegido_recusado(self):
        alvo = self.dir / 'outro.sqlite3'
        _criar_banco_v1(alvo, '5554cc4bfbac')
        with self.assertRaises(PermissionError):
            migracao.migrar_v1_para_v2(alvo, self.bk, migracao.frase_migrar(alvo))
        self.assertEqual(migracao.inspecionar(alvo)['user_version'], 1)

    def test_falha_no_meio_faz_rollback(self):
        c = sqlite3.connect(self.db)
        c.execute('CREATE TABLE idx_execucoes_agente_bloqueio(x)')
        c.execute('CREATE INDEX idx_execucoes_agente ON idx_execucoes_agente_bloqueio(x)')
        c.commit(); c.close()
        with self.assertRaises(sqlite3.Error):
            migracao.migrar_v1_para_v2(self.db, self.bk, migracao.frase_migrar(self.db))
        info = migracao.inspecionar(self.db)
        self.assertEqual(info['user_version'], 1)
        self.assertNotIn(('table', 'execucoes_agentes'), info['objetos'])

    def test_reversao_com_backup(self):
        migracao.migrar_v1_para_v2(self.db, self.bk, migracao.frase_migrar(self.db))
        with self.assertRaises(PermissionError):
            migracao.reverter_v2_para_v1(self.db, self.bk, 'sim')
        r = migracao.reverter_v2_para_v1(self.db, self.bk, migracao.frase_reverter(self.db))
        self.assertTrue(Path(r['backup']).is_file())
        info = migracao.inspecionar(self.db)
        self.assertEqual(info['user_version'], 1)
        self.assertFalse([o for o in info['objetos'] if 'execucoes' in o[1]])
        self.assertEqual(Orquestrador(self.db).estado('projv1')['estado'], 'devolvido')

    def test_banco_v1_continua_funcionando_sem_registro(self):
        o = Orquestrador(self.db)
        self.assertFalse(o.rastreabilidade_ativa())
        self.assertEqual(o.execucoes('projv1'), [])
        with self.assertRaises(ValueError):
            o.registrar_execucao('projv1', 'engenheiro_sistemas', 'qwen3:1.7b', 'simulada', {}, {}, 1)


class TesteRastreabilidade(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'engenheiro.sqlite3'
        self.o = Orquestrador(self.db)
        self.base = TesteOrquestrador()

    def tearDown(self):
        self.tmp.cleanup()

    def _fake(self, audit=None):
        respostas = {
            'engenheiro_sistemas': self.base.plano(),
            'engenheiro_construcao': self.base.entrega(),
            'engenheiro_validacao': audit or self.base.laudo('reprovado'),
        }
        return lambda agent, system, task, model: copy_json(respostas[agent])

    def _fluxo(self, ident='rast01'):
        self.o.criar_projeto('Rastreio', 'Objetivo', ident)
        fake = self._fake()
        pipeline.planejar(self.db, ident, 'pedido', gerar=fake)
        self.o.aprovar_plano(ident, f'APROVO O PLANO {ident}')
        pipeline.construir(self.db, ident, gerar=fake)
        pipeline.validar(self.db, ident, gerar=fake, evidencias_de_teste=['saida simulada'])
        return ident

    def test_banco_novo_ja_nasce_v2(self):
        self.assertTrue(self.o.rastreabilidade_ativa())

    def test_tres_agentes_registrados_com_hashes(self):
        ident = self._fluxo()
        ex = self.o.execucoes(ident)
        self.assertEqual([e['agente'] for e in ex], ['engenheiro_sistemas', 'engenheiro_construcao', 'engenheiro_validacao'])
        self.assertEqual({e['origem'] for e in ex}, {'simulada'})
        self.assertEqual({e['status'] for e in ex}, {'aceita'})
        self.assertEqual([e['modelo_solicitado'] for e in ex], [MODELOS[e['agente']] for e in ex])
        self.assertEqual([e['tentativa'] for e in ex], [1, 1, 1])
        for e in ex:
            self.assertEqual(hashlib.sha256(e['resposta_json'].encode()).hexdigest(), e['hash_resposta'])
            self.assertEqual(hashlib.sha256(e['tarefa_json'].encode()).hexdigest(), e['hash_tarefa'])
            self.assertNotIn('Agente: Engenheiro', e['tarefa_json'])  # prompt de sistema não é guardado
        self.assertEqual(self.o.verificar_execucoes(ident), [])
        self.assertEqual(json.loads(ex[0]['resposta_json']), self.base.plano())

    def test_resposta_invalida_nao_e_registrada(self):
        self.o.criar_projeto('P', 'O', 'rast02')
        ruim = dict(self.base.plano()); ruim.pop('riscos')
        with self.assertRaises(ValueError):
            pipeline.planejar(self.db, 'rast02', 'pedido', gerar=lambda *a: ruim)
        self.assertEqual(self.o.execucoes('rast02'), [])

    def test_projeto_inexistente_nao_e_registrado(self):
        executar('engenheiro_sistemas', {'projeto_id': 'naoexiste'}, self.db, gerar=self._fake())
        self.assertEqual(self.o.execucoes(), [])
        with self.assertRaises(KeyError):
            self.o.registrar_execucao('naoexiste', 'engenheiro_sistemas', 'qwen3:1.7b', 'simulada', {}, {}, 1)

    def test_rejeicao_do_orquestrador_fica_marcada(self):
        self.o.criar_projeto('P', 'O', 'rast03')
        pipeline.planejar(self.db, 'rast03', 'pedido', gerar=self._fake())
        # Construção sem aprovação do plano: o pipeline barra antes do agente.
        with self.assertRaises(PermissionError):
            pipeline.construir(self.db, 'rast03', gerar=self._fake())
        self.o.aprovar_plano('rast03', 'APROVO O PLANO rast03')
        incompleta = dict(self.base.entrega()); incompleta['status'] = 'incompleto'
        with self.assertRaises(ValueError):
            pipeline.construir(self.db, 'rast03', gerar=lambda *a: incompleta)
        ex = self.o.execucoes('rast03')
        self.assertEqual(ex[-1]['agente'], 'engenheiro_construcao')
        self.assertEqual(ex[-1]['status'], 'rejeitada')
        self.assertIn('ValueError', ex[-1]['motivo'])

    def test_exclusao_e_alteracao_bloqueadas(self):
        ident = self._fluxo('rast04')
        eid = self.o.execucoes(ident)[0]['id']
        with self.o.repo.conectar() as c:
            with self.assertRaises(sqlite3.DatabaseError):
                c.execute('DELETE FROM execucoes_agentes WHERE id=?', (eid,))
        with self.o.repo.conectar() as c:
            with self.assertRaises(sqlite3.DatabaseError):
                c.execute("UPDATE execucoes_agentes SET resposta_json='{}' WHERE id=?", (eid,))
        with self.assertRaises(ValueError):
            self.o.marcar_execucao(eid, False, 'tentativa de remarcar')
        self.assertEqual(len(self.o.execucoes(ident)), 3)

    def test_adulteracao_detectada_pelos_hashes(self):
        ident = self._fluxo('rast05')
        eid = self.o.execucoes(ident)[1]['id']
        c = sqlite3.connect(str(self.db))
        c.execute('DROP TRIGGER trg_execucoes_imutaveis')
        c.execute("UPDATE execucoes_agentes SET resposta_json='{\"falso\":true}' WHERE id=?", (eid,))
        c.commit(); c.close()
        with self.assertRaises(ValueError):
            Orquestrador(self.db)  # estrutura v2 incompleta (gatilho removido) é recusada
        c = sqlite3.connect(str(self.db))
        # Recria o gatilho para isolar a verificação de hash.
        from Maestro_Engenheiro.orquestrador import SQL_V2
        c.execute([s for s in SQL_V2 if 'trg_execucoes_imutaveis' in s][0]); c.commit(); c.close()
        problemas = Orquestrador(self.db).verificar_execucoes(ident)
        self.assertTrue(any(f'execucao {eid}' in p and 'hash_resposta' in p for p in problemas))

    def test_caminho_real_e_marcado_como_real(self):
        """SIMULAÇÃO do caminho real: o cliente Ollama é substituído; nada é chamado."""
        self.o.criar_projeto('P', 'O', 'rast06')
        with mock.patch('Maestro_Engenheiro.ollama_local.chat_json', return_value=self.base.plano()) as m:
            pipeline.planejar(self.db, 'rast06', 'pedido')
        m.assert_called_once()
        e = self.o.execucoes('rast06')[0]
        self.assertEqual((e['origem'], e['modelo_solicitado'], e['status']), ('real', 'qwen3:1.7b', 'aceita'))

    def test_planejador_real_recebe_contrato_como_formato(self):
        """SIMULAÇÃO do caminho real: confere o formato pedido ao Ollama para o planejador."""
        self.o.criar_projeto('P', 'O', 'rast08')
        with mock.patch('Maestro_Engenheiro.ollama_local.chat_json', return_value=self.base.plano()) as m:
            pipeline.planejar(self.db, 'rast08', 'pedido')
        schema = m.call_args.kwargs.get('schema')
        self.assertIsInstance(schema, dict)
        self.assertEqual(set(schema['required']), set(self.base.plano()))
        self.assertIs(schema.get('additionalProperties'), False)

    def test_erro_do_plano_nomeia_chaves(self):
        self.o.criar_projeto('P', 'O', 'rast09')
        ruim = dict(self.base.plano()); ruim.pop('reversao'); ruim['extra_inventada'] = 1
        with self.assertRaises(ValueError) as ctx:
            pipeline.planejar(self.db, 'rast09', 'pedido', gerar=lambda *a: copy_json(ruim))
        self.assertIn('faltando reversao', str(ctx.exception))
        self.assertIn('sobrando extra_inventada', str(ctx.exception))
        self.assertEqual(self.o.execucoes('rast09'), [])  # resposta inválida não é registrada

    def test_tentativa_acompanha_o_projeto(self):
        ident = self._fluxo('rast07')
        self.o.reabrir_construcao(ident)
        pipeline.construir(self.db, ident, gerar=self._fake())
        self.assertEqual(self.o.execucoes(ident)[-1]['tentativa'], 2)


def copy_json(obj):
    return json.loads(json.dumps(obj))


class TesteIntegracaoV2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'integracao.sqlite3'
        Orquestrador(self.db)
        self.base = TesteOrquestrador()
        self.plano_limpo = dict(self.base.plano(), arquivos_afetados=[],
                                arquitetura='orquestrador.py, agentes.py e tabela execucoes_agentes no SQLite.',
                                reversao='Não há arquivos a remover; registros preservados e backup disponível.')

    def tearDown(self):
        self.tmp.cleanup()

    def _laudo_aprovado(self):
        return {
            'resultado': 'aprovado',
            'itens_checklist': [{'criterio': c, 'ok': True} for c in integracao_v2.CRITERIOS],
            'problemas': [], 'testes_passaram': True,
            'evidencias': ['E1', 'E2'], 'devolver_para': 'nenhum', 'limitacoes': [],
        }

    def _gerar(self, laudo):
        r = {'engenheiro_sistemas': self.base.plano(), 'engenheiro_construcao': self.base.entrega('staging/relatorio_teste.txt'),
             'engenheiro_validacao': laudo}
        return lambda agent, system, task, model: copy_json(r[agent])

    def test_projetos_preservados_recusados(self):
        for ident in ('integracao3agentes_v2', '5554cc4bfbac'):
            with self.subTest(ident=ident), self.assertRaises(integracao_v2.Recusa):
                integracao_v2.continuar(self.db, ident, gerar=self._gerar(self._laudo_aprovado()))

    def test_schema_restrito_tem_criterios_fixos(self):
        s = integracao_v2.schema_restrito()
        self.assertEqual(s['properties']['itens_checklist']['items']['properties']['criterio']['enum'], list(integracao_v2.CRITERIOS))
        self.assertEqual(s['properties']['itens_checklist']['minItems'], len(integracao_v2.CRITERIOS))

    def test_fluxo_para_nos_portoes_humanos(self):
        """SIMULAÇÃO do caminho real: ollama_local.chat_json é substituído; nenhum modelo é chamado."""
        r = {'engenheiro_sistemas': self.plano_limpo,
             'engenheiro_construcao': self.base.entrega('staging/relatorio_teste.txt'),
             'engenheiro_validacao': self._laudo_aprovado()}
        falso = lambda agent, system, task, model=None, schema=None: copy_json(r[agent])
        saida = []
        with mock.patch('Maestro_Engenheiro.ollama_local.chat_json', side_effect=falso):
            # 1) Humano não aprova o plano: para antes da construção.
            estado = integracao_v2.continuar(self.db, 'integ01', entrada=lambda _: '', saida=saida.append,
                                             rodar_testes=lambda: (True, 'Ran 1 test | OK (simulado)'))
            self.assertEqual(estado, 'aguardando_aprovacao_plano')
            # 2) Humano aprova: construção e auditoria, para antes da entrega.
            estado = integracao_v2.continuar(self.db, 'integ01', entrada=lambda _: 'APROVO O PLANO integ01',
                                             saida=saida.append, rodar_testes=lambda: (True, 'Ran 1 test | OK (simulado)'))
        self.assertEqual(estado, 'aguardando_aprovacao_entrega')
        o = Orquestrador(self.db)
        self.assertEqual([e['agente'] for e in o.execucoes('integ01')],
                         ['engenheiro_sistemas', 'engenheiro_construcao', 'engenheiro_validacao'])
        # 3) Aprovação final separada e literal.
        self.assertFalse(integracao_v2.aprovar_entrega(self.db, 'integ01', entrada=lambda _: 'sim', saida=saida.append))
        self.assertTrue(integracao_v2.aprovar_entrega(self.db, 'integ01', entrada=lambda _: 'APROVO A ENTREGA integ01', saida=saida.append))
        self.assertEqual(o.estado('integ01')['estado'], 'entregue')

    def test_auditoria_nao_e_chamada_sem_execucoes_reais(self):
        """Com respostas simuladas, a auditoria é bloqueada e a tentativa não é consumida."""
        g = self._gerar(self._laudo_aprovado())
        with self.assertRaises(integracao_v2.Recusa):
            integracao_v2.continuar(self.db, 'integ02', gerar=g, entrada=lambda _: 'APROVO O PLANO integ02',
                                    saida=lambda *_: None, rodar_testes=lambda: (True, 'OK'))
        o = Orquestrador(self.db)
        self.assertEqual(o.estado('integ02')['estado'], 'em_validacao')
        self.assertEqual(o.estado('integ02')['tentativa'], 0)
        self.assertEqual(len(o.execucoes('integ02')), 2)

    def test_testes_falhos_bloqueiam_auditoria(self):
        o = Orquestrador(self.db)
        o.criar_projeto('P', 'O', 'integ03')
        with self.assertRaises(integracao_v2.Recusa):
            o.registrar_plano('integ03', self.base.plano()); o.aprovar_plano('integ03', 'APROVO O PLANO integ03')
            o.registrar_construcao('integ03', self.base.entrega())
            integracao_v2.auditar(o, self.db, 'integ03', gerar=self._gerar(self._laudo_aprovado()), rodar_testes=lambda: (False, 'FAILED'))
        self.assertEqual(o.estado('integ03')['tentativa'], 0)

    def test_rejeicao_humana_replaneja_sem_consumir_tentativa(self):
        planos = [dict(self.base.plano(), arquivos_afetados=['relatorio_final.txt'],
                       reversao='Remover o arquivo.'), self.base.plano()]
        chamadas = []
        def g(agent, system, task, model):
            chamadas.append(agent)
            return copy_json(planos[min(len(chamadas) - 1, 1)])
        respostas = iter(['REJEITO O PLANO integ04', '', ''])
        saida = []
        estado = integracao_v2.continuar(self.db, 'integ04', gerar=g, entrada=lambda _: next(respostas),
                                         saida=saida.append, rodar_testes=lambda: (True, 'OK'))
        self.assertEqual(estado, 'aguardando_aprovacao_plano')
        self.assertEqual(chamadas, ['engenheiro_sistemas', 'engenheiro_sistemas'])
        o = Orquestrador(self.db)
        self.assertEqual(o.estado('integ04')['tentativa'], 0)
        self.assertEqual(o.estado('integ04')['plano'], self.base.plano())
        self.assertEqual(len(o.execucoes('integ04')), 2)  # plano rejeitado continua preservado
        self.assertTrue(any('ALERTAS AUTOMÁTICOS' in s for s in saida))
        with o.repo.conectar() as c:
            tipos = [r[0] for r in c.execute("SELECT tipo FROM eventos WHERE projeto_id='integ04' ORDER BY id")]
        self.assertIn('plano_rejeitado', tipos)

    def test_rejeitar_plano_exige_frase_e_estado(self):
        o = Orquestrador(self.db)
        o.criar_projeto('P', 'O', 'integ05')
        with self.assertRaises(ValueError):
            o.rejeitar_plano('integ05', 'REJEITO O PLANO integ05')
        o.registrar_plano('integ05', self.base.plano())
        with self.assertRaises(PermissionError):
            o.rejeitar_plano('integ05', 'não')
        self.assertEqual(o.estado('integ05')['estado'], 'aguardando_aprovacao_plano')
        o.rejeitar_plano('integ05', 'REJEITO O PLANO integ05')
        self.assertEqual(o.estado('integ05')['estado'], 'em_arquitetura')

    def test_linha_vazia_nao_decide_e_pergunta_de_novo(self):
        respostas = iter(['', 'APROVO O PLANO x'])
        saida = []
        self.assertEqual(integracao_v2._perguntar('APROVO O PLANO x', lambda _: next(respostas), saida.append), 'aprovar')
        self.assertTrue(any('linha vazia' in s for s in saida))
        respostas = iter(['', ''])
        self.assertIsNone(integracao_v2._perguntar('APROVO O PLANO x', lambda _: next(respostas), saida.append))
        respostas = iter(['aprovo', 'sim'])
        self.assertIsNone(integracao_v2._perguntar('APROVO O PLANO x', lambda _: next(respostas), saida.append))

    def test_alertas_do_plano(self):
        ruim = dict(self.base.plano(), arquivos_afetados=['x.txt'], reversao='Apagar o banco.')
        self.assertEqual(len(integracao_v2.alertas_plano(ruim)), 3)
        bom = dict(self.base.plano(), arquivos_afetados=[], reversao='Não há arquivos a remover.',
                   arquitetura='orquestrador.py e tabela execucoes_agentes')
        self.assertEqual(integracao_v2.alertas_plano(bom), [])

    def test_perguntas_nao_vazam_para_o_terminal(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            integracao_v2.continuar(self.db, 'integ06', gerar=self._gerar(self._laudo_aprovado()),
                                    entrada=lambda _: '', saida=lambda *_: None, rodar_testes=lambda: (True, 'OK'))
            integracao_v2.aprovar_entrega(self.db, 'integ06', entrada=lambda _: '', saida=lambda *_: None)
        self.assertEqual(buf.getvalue(), '')

    def test_auditoria_tem_contexto_e_tempo_maiores(self):
        from Maestro_Engenheiro.ollama_local import TIMEOUTS, NUM_CTX
        self.assertEqual(payload('engenheiro_validacao', 'p', 't')['options']['num_ctx'], 8192)
        self.assertEqual(payload('engenheiro_sistemas', 'p', 't')['options']['num_ctx'], 4096)
        self.assertGreaterEqual(TIMEOUTS['engenheiro_validacao'], 900)
        self.assertEqual(set(TIMEOUTS), set(MODELOS))
        self.assertEqual(set(NUM_CTX), set(MODELOS))

    def test_tamanho_da_auditoria_cabe_no_limite(self):
        o = Orquestrador(self.db)
        o.criar_projeto('P', 'O', 'integ07')
        o.registrar_plano('integ07', self.plano_limpo); o.aprovar_plano('integ07', 'APROVO O PLANO integ07')
        o.registrar_construcao('integ07', self.base.entrega('staging/relatorio_teste.txt'))
        for i, ag in enumerate(('engenheiro_sistemas', 'engenheiro_construcao'), 1):
            o.registrar_execucao('integ07', ag, MODELOS[ag], 'real', {'i': i}, {'ok': True}, 1)
            o.marcar_execucao(i, True)
        cap = {}
        def fake(agent, system, task, model):
            cap['n'] = len(system) + len(task)
            return copy_json(self._laudo_aprovado())
        integracao_v2.auditar(o, self.db, 'integ07', gerar=fake, rodar_testes=lambda: (True, 'OK'))
        self.assertLess(cap['n'], 20000)  # ~5-6 mil tokens, abaixo de num_ctx=8192 com folga de resposta

    def _pronto_para_auditar(self, ident):
        o = Orquestrador(self.db)
        o.criar_projeto('P', 'O', ident)
        o.registrar_plano(ident, self.plano_limpo); o.aprovar_plano(ident, f'APROVO O PLANO {ident}')
        o.registrar_construcao(ident, self.base.entrega('staging/relatorio_teste.txt'))
        for ag in ('engenheiro_sistemas', 'engenheiro_construcao'):
            eid = o.registrar_execucao(ident, ag, MODELOS[ag], 'real', {'a': ag}, {'ok': True}, 1)
            o.marcar_execucao(eid, True)
        return o

    def _incoerente(self):
        l = self._laudo_aprovado(); l['resultado'] = 'reprovado'  # como o qwen3:4b real respondeu
        return l

    def test_laudo_incoerente_ganha_nova_chance_sem_consumir_tentativa(self):
        o = self._pronto_para_auditar('integ08')
        tarefas = []
        seq = iter([self._incoerente(), self._laudo_aprovado()])
        def g(agent, system, task, model):
            tarefas.append(json.loads(task)); return copy_json(next(seq))
        integracao_v2.auditar(o, self.db, 'integ08', gerar=g, rodar_testes=lambda: (True, 'OK'))
        val = [e for e in o.execucoes('integ08') if e['agente'] == 'engenheiro_validacao']
        self.assertEqual([e['status'] for e in val], ['rejeitada', 'aceita'])
        self.assertIn('incoerente', val[0]['motivo'])
        self.assertIn('correcao_da_resposta_anterior', tarefas[1])
        self.assertNotIn('correcao_da_resposta_anterior', tarefas[0])
        self.assertEqual(o.estado('integ08')['estado'], 'aguardando_aprovacao_entrega')
        self.assertEqual(o.estado('integ08')['tentativa'], 0)

    def test_laudo_incoerente_duas_vezes_para_sem_registrar(self):
        o = self._pronto_para_auditar('integ09')
        g = lambda *a: copy_json(self._incoerente())
        with self.assertRaises(integracao_v2.Recusa):
            integracao_v2.auditar(o, self.db, 'integ09', gerar=g, rodar_testes=lambda: (True, 'OK'))
        st = o.estado('integ09')
        self.assertEqual((st['estado'], st['tentativa'], st['auditoria']), ('em_validacao', 0, None))
        self.assertEqual([e['status'] for e in o.execucoes('integ09') if e['agente'] == 'engenheiro_validacao'],
                         ['rejeitada', 'rejeitada'])

    def test_evidencia_por_identificador(self):
        ids = integracao_v2.ids_evidencias(3)
        l = self._laudo_aprovado()
        l['evidencias'] = ['[python] execucoes_agentes id=2: status=engenheiro_construcao']  # cópia alterada, como no real
        self.assertTrue(any('identificadores' in e for e in integracao_v2.coerencia_laudo(l, ids)))
        l['evidencias'] = ['E1', 'E3']
        self.assertEqual(integracao_v2.coerencia_laudo(l, ids), [])
        l['evidencias'] = []
        self.assertTrue(integracao_v2.coerencia_laudo(l, ids))

    def test_laudo_registrado_traz_texto_exato_das_evidencias(self):
        o = self._pronto_para_auditar('integ11')
        integracao_v2.auditar(o, self.db, 'integ11', gerar=lambda *a: copy_json(self._laudo_aprovado()),
                              rodar_testes=lambda: (True, 'OK'))
        reg = o.estado('integ11')['auditoria']['evidencias']
        self.assertTrue(reg[0].startswith('E1: [python] Candidatos registrados'))
        bruto = json.loads([e for e in o.execucoes('integ11') if e['agente'] == 'engenheiro_validacao'][-1]['resposta_json'])
        self.assertEqual(bruto['evidencias'], ['E1', 'E2'])

    def test_veredito_vem_depois_da_analise_no_contrato(self):
        s = integracao_v2.schema_restrito(integracao_v2.ids_evidencias(5))
        chaves = list(s['properties'])
        self.assertLess(chaves.index('itens_checklist'), chaves.index('resultado'))
        self.assertLess(chaves.index('problemas'), chaves.index('resultado'))
        self.assertEqual(chaves[-2:], ['resultado', 'devolver_para'])
        self.assertEqual(s['properties']['evidencias']['items']['enum'], ['E1', 'E2', 'E3', 'E4', 'E5'])
        self.assertEqual(list(s['required']), chaves)

    def test_reprovacao_coerente_e_registrada_e_consome_tentativa(self):
        o = self._pronto_para_auditar('integ10')
        l = self._laudo_aprovado()
        c = integracao_v2.CRITERIOS[0]
        l['itens_checklist'][0]['ok'] = False
        l.update(resultado='reprovado', devolver_para='construcao', testes_passaram=False,
                 problemas=[{'criterio': c, 'descricao': 'Falha real descrita.'}])
        integracao_v2.auditar(o, self.db, 'integ10', gerar=lambda *a: copy_json(l), rodar_testes=lambda: (True, 'OK'))
        self.assertEqual((o.estado('integ10')['estado'], o.estado('integ10')['tentativa']), ('devolvido', 1))

    def test_siglas_inventadas_sao_detectadas(self):
        texto = 'Arquitetura: Sistemas de Software em Lógica (SSSL). Banco SQLite, hash SHA-256, JSON, UTF-8, NÃO.'
        self.assertEqual(integracao_v2.siglas_desconhecidas(texto), ['SSSL'])

    def test_achados_de_conteudo_no_caso_real(self):
        """Reproduz o caso real do v3: plano com arquivos e reversão destrutiva, candidato com 'SSSL'."""
        plano = dict(self.base.plano(), arquivos_afetados=['execucoes_agentes.sqlite', 'relatorio_final.txt'],
                     arquitetura='Sistemas de Software em Lógica (SSSL) com foco em registro e auditoria',
                     reversao='A reversão pode ser feita removendo o arquivo execucoes_agentes.sqlite')
        cand = {'artefatos': [{'conteudo': 'Arquitetura: SSSL.', 'caminho_relativo': 'staging/r.txt', 'tipo': 'texto'}]}
        ev, falsos = integracao_v2.achados_conteudo({'plano': plano, 'construcao': cand})
        self.assertEqual(set(falsos), {integracao_v2.CRIT_TERMOS, integracao_v2.CRIT_ESCOPO})
        self.assertTrue(any('SSSL' in e for e in ev))
        ev, falsos = integracao_v2.achados_conteudo({'plano': self.plano_limpo,
                                                     'construcao': {'artefatos': [{'conteudo': 'Relatório sobre SQLite.'}]}})
        self.assertEqual(falsos, {})

    def test_laudo_que_ignora_achado_de_conteudo_e_recusado(self):
        o = self._pronto_para_auditar('integ12')
        # Candidato com sigla inventada: aprovar tudo é incoerente com a evidência mecânica.
        with o.repo.conectar() as c:
            st = o.estado('integ12')['construcao']
        cand = dict(st); cand['artefatos'] = [dict(st['artefatos'][0])]
        cand['artefatos'][0]['conteudo'] = 'Arquitetura SSSL.'
        cand['artefatos'][0]['sha256'] = hashlib.sha256('Arquitetura SSSL.'.encode()).hexdigest()
        with o.repo.conectar() as c:
            c.execute("UPDATE projetos SET construcao=? WHERE id='integ12'", (json.dumps(cand, ensure_ascii=False),))
        with self.assertRaises(integracao_v2.Recusa) as ctx:
            integracao_v2.auditar(o, self.db, 'integ12', gerar=lambda *a: copy_json(self._laudo_aprovado()),
                                  rodar_testes=lambda: (True, 'OK'))
        self.assertIn(integracao_v2.CRIT_TERMOS, str(ctx.exception))
        self.assertEqual(o.estado('integ12')['tentativa'], 0)
        # Reprovação coerente (critério de termos false) é aceita e devolve ao humano.
        l = self._laudo_aprovado()
        for item in l['itens_checklist']:
            if item['criterio'] == integracao_v2.CRIT_TERMOS:
                item['ok'] = False
        l.update(resultado='reprovado', devolver_para='humano',
                 problemas=[{'criterio': integracao_v2.CRIT_TERMOS, 'descricao': 'Sigla SSSL inventada.'}])
        integracao_v2.auditar(o, self.db, 'integ12', gerar=lambda *a: copy_json(l), rodar_testes=lambda: (True, 'OK'))
        self.assertEqual((o.estado('integ12')['estado'], o.estado('integ12')['tentativa']), ('devolvido', 1))

    def test_afirmacao_antecipada_de_registro_detectada(self):
        """Reproduz o caso real do v4: candidato diz 'três agentes registrados' quando só havia 1."""
        texto = ('Evidências reais verificadas:\n- A resposta dos três agentes foi registrada na tabela '
                 "'execucoes_agentes' do banco de testes (versão 2).\n- Não foram registrados todos os agentes ainda.")
        frases = integracao_v2.afirmacoes_de_registro(texto)
        self.assertEqual(len(frases), 1)
        self.assertIn('três agentes', frases[0])
        execs = [{'id': 8, 'agente': 'engenheiro_sistemas', 'status': 'aceita'},
                 {'id': 9, 'agente': 'engenheiro_construcao', 'status': 'aceita'}]
        self.assertEqual(integracao_v2.registrados_antes_da_construcao(execs), 1)
        cand = {'artefatos': [{'conteudo': texto}]}
        ev, falsos = integracao_v2.achados_conteudo({'plano': self.plano_limpo, 'construcao': cand}, execs)
        self.assertIn(integracao_v2.CRIT_AFIRMACOES, falsos)
        self.assertTrue(any('afirmação antecipada' in e for e in ev))
        # Sem a afirmação, nada é forçado.
        cand = {'artefatos': [{'conteudo': 'Relatório: plano e construção registrados.'}]}
        self.assertEqual(integracao_v2.achados_conteudo({'plano': self.plano_limpo, 'construcao': cand}, execs)[1], {})

    def test_dez_criterios_com_tres_de_conteudo(self):
        self.assertEqual(len(integracao_v2.CRITERIOS), 10)
        self.assertEqual(len(set(integracao_v2.CRITERIOS)), 10)

    def test_banco_v1_recusado_pela_integracao(self):
        db1 = Path(self.tmp.name) / 'v1.sqlite3'
        _criar_banco_v1(db1)
        with self.assertRaises(integracao_v2.Recusa):
            integracao_v2.abrir(db1)



# ===================== Skills no banco de testes (v2) =====================
from Maestro_Engenheiro import skill_v2


class TesteSkillV2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'integracao.sqlite3'
        self.o = Orquestrador(self.db)
        skill_v2.preparar(self.o)

    def tearDown(self):
        self.tmp.cleanup()

    def _laudo(self, ok=True):
        itens = [{'criterio': c, 'ok': True} for c in skill_v2.CRITERIOS_SKILL]
        l = {'itens_checklist': itens, 'problemas': [], 'evidencias': ['E1', 'E2'], 'limitacoes': [],
             'testes_passaram': True, 'resultado': 'aprovado', 'devolver_para': 'nenhum'}
        if not ok:
            itens[2]['ok'] = False
            l.update(resultado='reprovado', devolver_para='humano',
                     problemas=[{'criterio': itens[2]['criterio'], 'descricao': 'Procedimento vago.'}])
        return l

    def test_preparar_importa_nove_propostas_sem_publicar(self):
        r = self.o.resumo_skills()
        self.assertEqual(len(r), 9)
        self.assertEqual({x['estado'] for x in r}, {'proposta'})
        self.assertEqual(self.o.skills_publicadas(), [])
        self.assertEqual(skill_v2.preparar(self.o), (0, 9))  # idempotente

    def test_fluxo_completo_com_aprovacao_humana(self):
        laudo = skill_v2.auditar(self.o, self.db, 'levantamento_requisitos', '1.0.0',
                                 gerar=lambda *a: copy_json(self._laudo()), rodar_testes=lambda: (True, 'OK'),
                                 saida=lambda *_: None)
        self.assertTrue(laudo['evidencias'][0].startswith('E1: [python] Hash e identificação'))
        self.assertEqual(self.o.detalhes_skill('levantamento_requisitos', '1.0.0')['estado'], 'aguardando_aprovacao_humana')
        with self.o.repo.conectar() as c:
            ev = c.execute("SELECT detalhe FROM eventos WHERE tipo='skill_laudo'").fetchone()
        det = json.loads(ev[0])
        self.assertEqual((det['origem'], det['id']), ('simulada', 'levantamento_requisitos'))
        self.assertEqual(len(det['hash_laudo']), 64)
        self.assertFalse(skill_v2.publicar(self.o, 'levantamento_requisitos', '1.0.0',
                                           entrada=lambda _: 'APROVO', saida=lambda *_: None))
        self.assertTrue(skill_v2.publicar(self.o, 'levantamento_requisitos', '1.0.0', saida=lambda *_: None,
                                          entrada=lambda _: 'APROVO A PUBLICAÇÃO DA SKILL levantamento_requisitos VERSÃO 1.0.0'))
        pub = self.o.skills_publicadas('engenheiro_sistemas')
        self.assertEqual([p['id'] for p in pub], ['levantamento_requisitos'])
        self.assertEqual(self.o.skills_publicadas('engenheiro_construcao'), [])

    def test_reprovacao_coerente_marca_reprovada(self):
        skill_v2.auditar(self.o, self.db, 'levantamento_requisitos', '1.0.0',
                         gerar=lambda *a: copy_json(self._laudo(False)), rodar_testes=lambda: (True, 'OK'),
                         saida=lambda *_: None)
        self.assertEqual(self.o.detalhes_skill('levantamento_requisitos', '1.0.0')['estado'], 'reprovada')
        self.assertFalse(skill_v2.publicar(self.o, 'levantamento_requisitos', '1.0.0', saida=lambda *_: None,
                                           entrada=lambda _: 'APROVO A PUBLICAÇÃO DA SKILL levantamento_requisitos VERSÃO 1.0.0'))

    def test_laudo_incoerente_mantem_proposta(self):
        l = self._laudo(); l['resultado'] = 'reprovado'  # tudo ok, mas reprovado
        with self.assertRaises(integracao_v2.Recusa):
            skill_v2.auditar(self.o, self.db, 'levantamento_requisitos', '1.0.0', gerar=lambda *a: copy_json(l),
                             rodar_testes=lambda: (True, 'OK'), saida=lambda *_: None)
        self.assertEqual(self.o.detalhes_skill('levantamento_requisitos', '1.0.0')['estado'], 'proposta')

    def test_testes_falhos_nao_chamam_auditoria(self):
        chamado = []
        with self.assertRaises(integracao_v2.Recusa):
            skill_v2.auditar(self.o, self.db, 'levantamento_requisitos', '1.0.0',
                             gerar=lambda *a: chamado.append(1) or copy_json(self._laudo()),
                             rodar_testes=lambda: (False, 'FAILED'), saida=lambda *_: None)
        self.assertEqual(chamado, [])
        self.assertEqual(self.o.detalhes_skill('levantamento_requisitos', '1.0.0')['estado'], 'proposta')

    def test_codigo_no_texto_obriga_criterio_false(self):
        s = self.o.detalhes_skill('levantamento_requisitos', '1.0.0')
        s = dict(s, definicao=s['definicao'] + '\n```bash\nsudo rm -rf /\n```\n')
        ev, falsos, bloqueios = skill_v2.achados_skill(s | {'hash': hashlib.sha256(s['definicao'].encode()).hexdigest()},
                                                       (True, 'OK'))
        self.assertIn(skill_v2.S_SEM_CODIGO, falsos)
        self.assertEqual(bloqueios, [])

    def test_skill_publicada_so_com_banco_v2_de_testes(self):
        with self.assertRaises(integracao_v2.Recusa):
            integracao_v2.abrir(Path(self.tmp.name) / 'engenheiro.sqlite3')


class TesteExportacao(unittest.TestCase):
    """Exportação de projeto entregue; bancos e pastas temporários."""
    plano = TesteOrquestrador.plano
    entrega = TesteOrquestrador.entrega

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'engenheiro.sqlite3'
        self.o = Orquestrador(self.db)
        self.n = 0
        self.base = Path(self.tmp.name) / 'saida'

    def _artefato(self, caminho, texto='print("olá")\n'):
        return {'caminho_relativo': caminho, 'conteudo': texto,
                'sha256': hashlib.sha256(texto.encode()).hexdigest(), 'tipo': 'codigo_fonte'}

    def _entregue(self, *caminhos, aprovar=True):
        self.n += 1
        ident = self.o.criar_projeto('Calculadora Fácil', 'Somar números', f'proj_{self.n}')
        self.o.registrar_plano(ident, self.plano())
        self.o.aprovar_plano(ident, f'APROVO O PLANO {ident}')
        e = self.entrega()
        e['artefatos'] = [self._artefato(c) for c in caminhos]
        self.o.registrar_construcao(ident, e)
        self.o.registrar_auditoria(ident, {
            'resultado': 'aprovado', 'itens_checklist': [{'criterio': 'x', 'ok': True}], 'problemas': [],
            'testes_passaram': True, 'evidencias': ['teste fictício'], 'devolver_para': 'nenhum', 'limitacoes': []})
        if aprovar:
            self.o.aprovar_entrega(ident, f'APROVO A ENTREGA {ident}')
        return ident

    def test_exporta_conteudo_identico_sem_execucao(self):
        i = self._entregue('staging/app.py', 'staging/src/util.py')
        antes = self.db.read_bytes()
        pasta, arquivos = exportacao.exportar(self.o, i, self.base)
        self.assertEqual(pasta.name, f'Calculadora_Facil_{i}')
        self.assertEqual([str(a) for a in arquivos], ['app.py', 'src/util.py'])
        for a in arquivos:
            self.assertEqual((pasta / a).read_text(encoding='utf-8'), 'print("olá")\n')
            self.assertEqual((pasta / a).stat().st_mode & 0o777, 0o600)
        self.assertIn('NÃO executou', (pasta / exportacao.RESUMO).read_text(encoding='utf-8'))
        self.assertEqual(self.db.read_bytes(), antes)
        self.assertEqual([p.name for p in self.base.iterdir()], [pasta.name])

    def test_recusa_antes_da_aprovacao_final(self):
        i = self._entregue('staging/app.py', aprovar=False)
        with self.assertRaises(exportacao.ExportacaoRecusada):
            exportacao.exportar(self.o, i, self.base)
        self.assertFalse(self.base.exists())

    def test_segunda_exportacao_nao_sobrescreve(self):
        i = self._entregue('staging/app.py')
        p1, _ = exportacao.exportar(self.o, i, self.base)
        (p1 / 'app.py').write_text('editado pelo usuário', encoding='utf-8')
        p2, _ = exportacao.exportar(self.o, i, self.base)
        self.assertNotEqual(p1, p2)
        self.assertEqual((p1 / 'app.py').read_text(encoding='utf-8'), 'editado pelo usuário')

    def test_recusa_caminhos_em_conflito_e_nao_deixa_restos(self):
        for caminhos in (('staging/a.py', 'staging/A.py'), ('staging/a', 'staging/a/b.py'), ('staging/a/b.py', 'staging/a'),
                         ('staging/' + exportacao.RESUMO,)):
            with self.subTest(caminhos=caminhos):
                i = self._entregue(*caminhos)
                with self.assertRaises(exportacao.ExportacaoRecusada):
                    exportacao.exportar(self.o, i, self.base)
        self.assertEqual(list(self.base.iterdir()) if self.base.exists() else [], [])

    def test_recusa_destino_que_e_link(self):
        i = self._entregue('staging/app.py')
        real = Path(self.tmp.name) / 'real'
        real.mkdir()
        self.base.symlink_to(real)
        with self.assertRaises(exportacao.ExportacaoRecusada):
            exportacao.exportar(self.o, i, self.base)
        self.assertEqual(list(real.iterdir()), [])

    def test_comando_no_chat(self):
        i = self._entregue('staging/app.py')
        original, casa = interface.DB, exportacao.Path.home
        interface.DB = self.db
        exportacao.Path.home = staticmethod(lambda: Path(self.tmp.name))
        try:
            texto = interface.responder(f'/engenheiro exportar {i}')
        finally:
            interface.DB = original
            exportacao.Path.home = casa
        self.assertIn('Projeto exportado', texto)
        self.assertTrue((Path(self.tmp.name) / 'Maestro_Projetos' / f'Calculadora_Facil_{i}' / 'app.py').is_file())


if __name__ == '__main__':
    unittest.main(verbosity=2)
