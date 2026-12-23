"""Testes independentes do Maestro Memory 0.5.1 (dados 100% ficticios).
Comando: python testes_maestro_memory_v051.py
Nao le/edita nenhum banco real do Maestro. Para Windows: fechamento SQLite explicito.
"""
from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import sys

# Cópia OFICIAL do módulo: a mesma que o Maestro carrega (ponte_memoria_maestro.py).
PASTA_OFICIAL = Path(__file__).resolve().parent / "Maestro_Memory_v058_Integrado"
sys.path.insert(0, str(PASTA_OFICIAL))
import maestro_memory_v051 as mm
if Path(mm.__file__).resolve().parent != PASTA_OFICIAL:
    raise ImportError("Testes devem usar a cópia oficial em Maestro_Memory_v058_Integrado.")

# Proteção dos dados reais: os caminhos padrão apontam para Maestro_Dados.
# Durante os testes eles são redirecionados para uma pasta temporária.
CAMINHO_OFICIAL_BANCO = mm.CAMINHO_BANCO
CAMINHO_OFICIAL_INDICE = mm.CAMINHO_INDICE
_PASTA_TEMP_TESTES = tempfile.TemporaryDirectory(prefix="maestro_regressao_")
mm.CAMINHO_BANCO = Path(_PASTA_TEMP_TESTES.name) / "conversas_importadas.sqlite3"
mm.CAMINHO_INDICE = Path(_PASTA_TEMP_TESTES.name) / "indice_semantico.sqlite3"


def chatgpt(*, ident="cg1", titulo="Aprendendo Python", mensagem="Como estudar Python?", sem_id=False):
    dados = {
        "id": ident, "title": titulo, "create_time": 1794225600,
        "current_node": "final",
        "mapping": {
            "inicio": {"parent": None, "message": None},
            "pergunta": {"parent": "inicio", "message": {
                "id": None if sem_id else "cgm1", "author": {"role": "user"},
                "content": {"parts": [mensagem]}, "create_time": 1794225601}},
            "final": {"parent": "pergunta", "message": {
                "id": "cgm2", "author": {"role": "assistant"},
                "content": {"parts": ["Pratique exercícios de Python."]}, "create_time": 1794225602}},
        },
    }
    return [dados]


def claude(*, ident="cl1", titulo="Preferências", mensagem="Evitar emojis nas respostas"):
    return [{
        "uuid": ident, "name": titulo, "created_at": "2026-11-09T10:00:00Z",
        "chat_messages": [
            {"uuid": "clm1", "sender": "human", "created_at": "2026-11-09T10:00:01Z",
             "content": [{"type": "text", "text": "Tenho uma preferência"}]},
            {"uuid": "clm2", "sender": "assistant", "created_at": "2026-11-09T10:00:02Z",
             "content": [{"type": "text", "text": mensagem}]},
        ],
    }]


def salvar_json(p: Path, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def salvar_zip(p: Path, arquivos: dict[str, object]):
    with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as ar:
        for nome, objeto in arquivos.items():
            ar.writestr(nome, json.dumps(objeto, ensure_ascii=False).encode("utf-8"))


class TestesNormalizacao(unittest.TestCase):
    def test_01_identifica_chatgpt(self): self.assertEqual(mm.identificar_formato(chatgpt()), "ChatGPT")
    def test_02_identifica_claude(self): self.assertEqual(mm.identificar_formato(claude()), "Claude")
    def test_03_rejeita_objeto(self):
        with self.assertRaises(ValueError): mm.identificar_formato({})
    def test_04_rejeita_lista_vazia(self):
        with self.assertRaises(ValueError): mm.identificar_formato([])
    def test_05_rejeita_misto(self):
        with self.assertRaises(ValueError): mm.identificar_formato(chatgpt() + claude())
    def test_06_chagpt_2_msgs(self): self.assertEqual(len(mm.normalizar_chatgpt(chatgpt())), 2)
    def test_07_claude_2_msgs(self): self.assertEqual(len(mm.normalizar_claude(claude())), 2)
    def test_08_origens_preservadas(self):
        self.assertEqual({m.origem for m in mm.normalizar_chatgpt(chatgpt())}, {"ChatGPT"})
    def test_09_papeis_preservados(self):
        self.assertEqual([m.papel for m in mm.normalizar_claude(claude())], ["user", "assistant"])
    def test_10_titulo_preservado(self):
        self.assertTrue(all(m.titulo == "Aprendendo Python" for m in mm.normalizar_chatgpt(chatgpt())))
    def test_11_ignora_imagens_chatgpt(self):
        self.assertEqual(mm.texto_chatgpt({"parts": [{"content_type": "image_asset_pointer", "text": "sigilo"}]}), "")
    def test_12_ignora_imagens_claude(self):
        self.assertEqual(mm.texto_claude({"content": [{"type": "image", "text": "sigilo"}]}), "")
    def test_13_id_deterministico(self):
        self.assertEqual(mm.normalizar_chatgpt(chatgpt(sem_id=True))[0].chave,
                         mm.normalizar_chatgpt(chatgpt(sem_id=True))[0].chave)
    def test_14_preferencia_aceita_sem_emojis(self):
        self.assertIn("emojis", mm.normalizar_claude(claude())[1].texto)
    def test_15_data_timestamp(self):
        self.assertTrue(mm.normalizar_data(1794225600).endswith("+00:00"))
    def test_16_data_iso_z(self):
        self.assertTrue(mm.normalizar_data("2026-11-09T10:00:02Z").endswith("+00:00"))
    def test_17_nao_inventa_fuso(self): self.assertEqual(mm.normalizar_data("2026-11-09"), "")
    def test_18_ignora_nos_tool(self):
        dados = chatgpt()
        dados[0]["mapping"]["pergunta"]["message"]["author"]["role"] = "tool"
        self.assertEqual(len(mm.normalizar_chatgpt(dados)), 1)
    def test_19_nao_dedup_mesmo_texto_diferente_origem(self):
        a = mm.normalizar_chatgpt(chatgpt()); b = mm.normalizar_claude(claude())
        self.assertEqual(len(mm.reunir_sem_duplicatas(a, b)), 4)
    def test_20_dedup_mesma_chave(self):
        a = mm.normalizar_chatgpt(chatgpt())
        self.assertEqual(len(mm.reunir_sem_duplicatas(a, a)), 2)
    def test_21_prepara_2_conversas(self):
        self.assertEqual(len(mm.preparar_conversas([chatgpt(), claude()])), 2)
    def test_22_prepara_4_msgs(self):
        self.assertEqual(sum(len(c.mensagens) for c in mm.preparar_conversas([chatgpt(), claude()])), 4)
    def test_23_junta_fragamentos_repetidos(self):
        self.assertEqual(len(mm.preparar_conversas([chatgpt(), chatgpt()])), 1)
    def test_24_nao_duplica_msgs_fragmentadas(self):
        self.assertEqual(len(mm.preparar_conversas([chatgpt(), chatgpt()])[0].mensagens), 2)
    def test_25_fallback_conversa_id_estavel(self):
        raw = chatgpt()[0]; raw.pop("id")
        a = mm.preparar_conversas([[raw]])[0].chave
        b = mm.preparar_conversas([[raw]])[0].chave
        self.assertEqual(a, b)
    def test_26_trilha_ativa_nao_inclui_ramo_alternativo(self):
        dados = chatgpt()
        dados[0]["mapping"]["outro"] = {"parent": "pergunta", "message": {
            "id": "extra", "author": {"role": "assistant"}, "content": {"parts": ["outro ramo"]}}}
        self.assertEqual(len(mm.normalizar_chatgpt(dados)), 2)


class TestesArquivos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="maestro_v03_arquivos_")
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name)

    def test_27_le_json_chatgpt(self):
        p=self.p / "c.json"; salvar_json(p, chatgpt())
        self.assertEqual(len(mm.preparar_conversas(mm.carregar_documentos(p))), 1)
    def test_28_le_json_claude(self):
        p=self.p / "c.json"; salvar_json(p, claude())
        self.assertEqual(mm.preparar_conversas(mm.carregar_documentos(p))[0].origem, "Claude")
    def test_29_le_zip_chatgpt(self):
        p=self.p / "export.zip"; salvar_zip(p, {"conversations.json": chatgpt()})
        self.assertEqual(len(mm.preparar_conversas(mm.carregar_documentos(p))), 1)
    def test_30_le_zip_claude(self):
        p=self.p / "export.zip"; salvar_zip(p, {"conversations.json": claude()})
        self.assertEqual(mm.preparar_conversas(mm.carregar_documentos(p))[0].origem, "Claude")
    def test_31_zip_ambos(self):
        p=self.p / "export.zip"; salvar_zip(p, {"gpt/conversations-000.json": chatgpt(),
                                                  "claude/conversations.json": claude()})
        self.assertEqual(len(mm.preparar_conversas(mm.carregar_documentos(p))), 2)
    def test_32_zip_nao_extrai_arquivo(self):
        p=self.p / "export.zip"; salvar_zip(p, {"pasta/conversations.json": chatgpt()})
        mm.carregar_documentos(p)
        self.assertFalse((self.p / "pasta").exists())
    def test_33_zip_caminho_perigoso_ignorado(self):
        p=self.p / "export.zip"; salvar_zip(p, {"../conversations.json": chatgpt()})
        with self.assertRaises(ValueError): mm.carregar_documentos(p)
    def test_34_zip_arq_muito_aleatorio_recusado(self):
        p=self.p / "export.zip"; salvar_zip(p, {"conta.json": chatgpt()})
        with self.assertRaises(ValueError): mm.carregar_documentos(p)
    def test_35_json_invalido(self):
        p=self.p / "conversations.json"; p.write_text("{" , encoding="utf-8")
        with self.assertRaises(ValueError): mm.carregar_documentos(p)
    def test_36_zip_invalido(self):
        p=self.p / "export.zip"; p.write_bytes(b"sem zip")
        with self.assertRaises(ValueError): mm.carregar_documentos(p)
    def test_37_extensao_recusada(self):
        p=self.p / "c.txt"; p.write_text("text")
        with self.assertRaises(ValueError): mm.carregar_documentos(p)
    def test_38_arquivo_ausente(self):
        with self.assertRaises(ValueError): mm.carregar_documentos(self.p/"nada.json")
    def test_39_completa_arquivo_nao_cria_banco(self):
        p=self.p / "c.json"; salvar_json(p, chatgpt())
        preview=mm.preparar_conversas(mm.carregar_documentos(p))
        self.assertEqual(len(preview), 1)
        self.assertFalse((self.p/"banco.sqlite3").exists())
    def test_40_nao_interpreta_json_de_metadados_como_conversa(self):
        p=self.p/"export.zip"; salvar_zip(p, {"conversations.json": [], "gpt/conversations-000.json": chatgpt()})
        self.assertEqual(len(mm.preparar_conversas(mm.carregar_documentos(p))), 1)
    def test_41_limite_arquivos_zip(self):
        p=self.p/"export.zip"
        with zipfile.ZipFile(p,"w") as z:
            for i in range(5001): z.writestr(f"inutil{i}.txt", "nada")
        with self.assertRaisesRegex(ValueError,"quantidade excessiva"): mm.carregar_documentos(p)
    def test_42_zip_extensao_pdf_ignorada(self):
        p=self.p/"export.zip"
        with zipfile.ZipFile(p,"w") as z:
            z.writestr("conversations.json",json.dumps(chatgpt()))
            z.writestr("arquivo.pdf",b"PDF simulado")
        self.assertEqual(len(mm.carregar_documentos(p)),1)


class TestesBanco(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="maestro_v03_banco_")
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name) / "lab.sqlite3"
        self.cs = mm.preparar_conversas([chatgpt(), claude()])

    def test_43_so_leitura_nao_cria_banco(self):
        self.assertEqual(mm.pesquisar_com_detalhes(self.p,"Python"), [])
        self.assertFalse(self.p.exists())
    def test_44_importa_4_msgs(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            self.assertEqual(mm.importar_selecionadas(con,self.cs), (4,4))
    def test_45_reimporta_sem_duplicar(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
            self.assertEqual(mm.importar_selecionadas(con,self.cs), (0,4))
    def test_46_apenas_escolhida(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            self.assertEqual(mm.importar_selecionadas(con,self.cs[:1]), (2,2))
    def test_47_sqlite_pesquisa_python(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        r=mm.pesquisar_com_detalhes(self.p,"Python")
        self.assertEqual({x["origem"] for x in r}, {"ChatGPT"})
    def test_48_sqlite_pesquisa_emojis(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        r=mm.pesquisar_com_detalhes(self.p,"emojis")
        self.assertEqual({x["origem"] for x in r}, {"Claude"})
    def test_49_resultado_preserva_texto(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        self.assertTrue(any("Pratique exercícios" in x["texto"] for x in mm.pesquisar_com_detalhes(self.p,"exercícios")))
    def test_50_resultado_preserva_data(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        self.assertTrue(any(x["data"].endswith("+00:00") for x in mm.pesquisar_com_detalhes(self.p,"Python")))
    def test_51_pesquisa_caracteres_especiais(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        self.assertIsInstance(mm.pesquisar_com_detalhes(self.p, "' -- OR \" Python"), list)
    def test_52_pesquisa_vazia(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        self.assertEqual(mm.pesquisar_com_detalhes(self.p,"!?"), [])
    def test_53_pesquisa_teto_resultados(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        self.assertLessEqual(len(mm.pesquisar_com_detalhes(self.p, "Python", limite=1)),1)
    def test_54_banco_fecha_e_apaga_no_windows(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        self.p.unlink()
        self.assertFalse(self.p.exists())
    def test_55_nao_cria_banco_com_conversas_vazias(self):
        self.assertFalse(self.p.exists())
        self.assertEqual(mm.pesquisar_com_detalhes(self.p,"teste"), [])
        self.assertFalse(self.p.exists())
    def test_56_segunda_conexao_consegue_ler(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        self.assertEqual(len(mm.pesquisar_com_detalhes(self.p, "emojis")), 1)
    def test_57_schema_fts5(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            rows=con.execute("select name from sqlite_master where name='pesquisa'").fetchall()
            self.assertEqual(rows, [("pesquisa",)])
    def test_58_nao_escreve_sem_chamar_importar(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            self.assertEqual(mm.contar_registros(con),0)
    def test_59_sql_parametrizado_seguro(self):
        with closing(mm.abrir_banco_laboratorio(self.p)) as con:
            mm.importar_selecionadas(con,self.cs)
        # Consulta nao tem acesso a instrucoes SQL; termos viram FTS quoted
        mm.pesquisar_com_detalhes(self.p, "Python'); DROP TABLE mensagens;--")
        with closing(sqlite3.connect(self.p)) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM mensagens").fetchone()[0],4)


class TestesInterface(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
            self.raiz=tk.Tk()
            self.raiz.withdraw()
        except Exception as exc:
            self.skipTest(f"Sem ambiente grafico para Tkinter: {exc}")
        self.gui = mm.JanelaMaestroMemory(self.raiz)
        self.addCleanup(self.gui._fechar)

    def test_60_inicia_sem_abrir_banco(self):
        self.assertEqual(self.gui.conversas,[])
        self.assertEqual(self.gui.marcadas,set())
    def test_61_sem_escolha_nao_importa(self):
        from unittest.mock import patch
        with patch.object(mm.messagebox,"showwarning") as warn:
            self.gui._confirmar_importacao()
            warn.assert_called_once()
    def test_62_filtro_por_origem(self):
        self.gui.conversas=mm.preparar_conversas([chatgpt(),claude()])
        self.gui.filtro_var.set("claude")
        self.gui._atualizar_lista()
        self.assertEqual(len(self.gui.visiveis),1)
    def test_63_marca_pagina(self):
        self.gui.conversas=mm.preparar_conversas([chatgpt(),claude()])
        self.gui._atualizar_lista()
        self.gui._marcar_pagina()
        self.assertEqual(len(self.gui.marcadas),2)
    def test_64_desmarca_todas(self):
        self.gui.conversas=mm.preparar_conversas([chatgpt(),claude()])
        self.gui._atualizar_lista(); self.gui._marcar_pagina(); self.gui._desmarcar()
        self.assertFalse(self.gui.marcadas)
    def test_65_cancelar_antes_da_gravacao(self):
        self.gui.conversas=mm.preparar_conversas([chatgpt()])
        self.gui.marcadas={self.gui.conversas[0].chave}
        with patch.object(mm.messagebox,"askyesno",return_value=False), \
             patch.object(self.gui,"_trabalho") as t:
            self.gui._confirmar_importacao()
            t.assert_not_called()
    def test_66_cancela_senha_incorreta(self):
        self.gui.conversas=mm.preparar_conversas([chatgpt()])
        self.gui.marcadas={self.gui.conversas[0].chave}
        with patch.object(mm.messagebox,"askyesno",return_value=True), \
             patch.object(mm.simpledialog,"askstring",return_value="NAO"), \
             patch.object(self.gui,"_trabalho") as t:
            self.gui._confirmar_importacao()
            t.assert_not_called()
    def test_67_confirmacao_exata_importar(self):
        self.gui.conversas=mm.preparar_conversas([chatgpt()])
        self.gui.marcadas={self.gui.conversas[0].chave}
        with patch.object(mm.messagebox,"askyesno",return_value=True), \
             patch.object(mm.simpledialog,"askstring",return_value="IMPORTAR"), \
             patch.object(self.gui,"_trabalho") as t:
            self.gui._confirmar_importacao()
            t.assert_called_once()
    def test_68_paginacao_100_por_pagina(self):
        self.assertEqual(self.gui.PAGINA,100)
    def test_69_botoes_sem_importacao_desativados(self):
        self.gui._atualizar_botoes()
        self.assertEqual(str(self.gui.botao_importar.cget("state")), "disabled")

    def test_70_gui_flujo_completo_com_zip_ficticio(self):
        import time
        with tempfile.TemporaryDirectory(prefix="maestro_v03_gui_integrado_") as d:
            arq=Path(d)/"ficticio.zip"
            banco=Path(d)/"banco_teste.sqlite3"
            salvar_zip(arq,{"chatgpt/conversations.json": chatgpt(),
                             "claude/conversations.json": claude()})
            def finalizar():
                for _ in range(150):
                    self.raiz.update()
                    if not self.gui.ocupado:
                        self.raiz.update()
                        return
                    time.sleep(0.025)
                self.fail("Operacao da interface nao terminou")
            with patch.object(mm, "CAMINHO_BANCO", banco), \
                 patch.object(mm.filedialog, "askopenfilename", return_value=str(arq)), \
                 patch.object(mm.messagebox, "showinfo"), \
                 patch.object(mm.messagebox, "showerror") as erro, \
                 patch.object(mm.messagebox, "askyesno", return_value=True), \
                 patch.object(mm.simpledialog, "askstring", return_value="IMPORTAR"):
                self.gui._abrir_arquivo()
                finalizar()
                self.assertEqual(len(self.gui.conversas), 2)
                self.assertFalse(banco.exists(), "A visualizacao nao pode gravar dados")
                self.gui._marcar_pagina()
                self.assertEqual(len(self.gui.marcadas), 2)
                self.gui._confirmar_importacao()
                finalizar()
                self.assertTrue(banco.exists())
                self.gui.busca_var.set("Python")
                self.gui._pesquisar()
                finalizar()
                self.assertGreaterEqual(len(self.gui.resultados),1)
                erro.assert_not_called()



class TestesNovaInterface(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
            self.raiz = tk.Tk()
            self.raiz.withdraw()
        except Exception as exc:
            self.skipTest(f"Sem ambiente grafico para Tkinter: {exc}")
        self.gui = mm.JanelaMaestroMemory(self.raiz)
        self.addCleanup(self.gui._fechar)

    def test_71_existem_tres_abas(self):
        self.assertEqual(len(self.gui.abas.tabs()), 3)

    def test_72_titulos_das_abas(self):
        nomes = [self.gui.abas.tab(i, 'text').strip() for i in range(3)]
        self.assertEqual(nomes, ['Importar','Biblioteca','Pesquisar'])

    def test_73_pesquisa_em_aba_separada(self):
        self.assertTrue(self.gui.aba_pesquisar.winfo_exists())
        self.assertFalse(str(self.gui.tabela_resultados).startswith(str(self.gui.aba_importar) + '.'))

    def test_74_busca_resultados_e_detalhe_na_mesma_aba(self):
        self.assertTrue(str(self.gui.detalhe_busca).startswith(str(self.gui.aba_pesquisar)))
        self.assertTrue(str(self.gui.tabela_resultados).startswith(str(self.gui.aba_pesquisar)))

    def test_75_selecao_de_aba_funciona(self):
        for aba in (self.gui.aba_importar, self.gui.aba_biblioteca, self.gui.aba_pesquisar):
            self.gui.abas.select(aba)
            self.assertEqual(self.gui.abas.select(), str(aba))

    def test_76_lista_biblioteca_nao_cria_banco(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v031_naocria_") as tmp:
            p = Path(tmp)/'inexistente.sqlite3'
            self.assertEqual(mm.listar_conversas_importadas(p), [])
            self.assertEqual(mm.obter_mensagens_importadas(p,'ChatGPT','x'), [])
            self.assertFalse(p.exists())

    def test_77_biblioteca_reusa_banco_e_mensagens(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v031_biblioteca_") as tmp:
            p=Path(tmp)/'memoria.sqlite3'
            conv=mm.preparar_conversas([chatgpt(),claude()])
            with closing(mm.abrir_banco_laboratorio(p)) as con:
                mm.importar_selecionadas(con,conv)
            grupos=mm.listar_conversas_importadas(p)
            self.assertEqual(len(grupos),2)
            self.assertEqual(sum(int(c['mensagens']) for c in grupos),4)
            msgs=mm.obter_mensagens_importadas(p, 'ChatGPT', 'cg1')
            self.assertEqual(len(msgs),2)
            self.assertIn('Python', ' '.join(m['texto'] for m in msgs))

    def test_78_selecao_resultado_exibe_texto(self):
        item={'origem':'ChatGPT','titulo':'Aprendendo Python','papel':'user',
              'data':'2026-11-09','texto':'Como estudar Python todos os dias?','conversa_id':'cg1'}
        self.gui._mostrar_resultados([item])
        self.assertEqual(len(self.gui.resultados),1)
        self.assertIn('Python', self.gui.detalhe_busca.get('1.0','end'))
        self.assertIn('1 mensagem', self.gui.achados_var.get())

    def test_79_sem_resultados_mensagem_e_clara(self):
        self.gui._mostrar_resultados([])
        self.assertEqual(len(self.gui.resultados),0)
        self.assertIn('Nenhum resultado', self.gui.achados_var.get())

    def test_80_importar_permanece_desativado_sem_selecao(self):
        self.gui.abas.select(self.gui.aba_importar)
        self.gui._atualizar_botoes()
        self.assertEqual(str(self.gui.botao_importar.cget('state')),'disabled')

    def test_81_biblioteca_lista_e_exibe_mensagens(self):
        item={'origem':'ChatGPT','titulo':'Aprendendo Python','conversa_id':'cg1',
              'data':'2026-11-09','mensagens':2}
        self.gui._mostrar_biblioteca([item])
        self.assertEqual(len(self.gui.tabela_biblioteca.get_children()),1)
        self.gui._mostrar_mensagens_biblioteca((item,[{'papel':'user','data':'','texto':'Python!'}]))
        self.assertIn('Python!', self.gui.texto_biblioteca.get('1.0','end'))

    def test_82_limites_de_janela(self):
        self.assertEqual(self.raiz.minsize(), (820,540))

    def test_83_busca_pode_usar_banco_ja_importado_da_v03(self):
        self.assertEqual(CAMINHO_OFICIAL_BANCO.name, 'conversas_importadas.sqlite3')
        self.assertEqual(CAMINHO_OFICIAL_BANCO.parent.name, 'Maestro_Dados')



# ---------- Testes novos da versao 0.4: indexacao e busca hibrida ----------

def vetores_ficticios(textos, modelo):
    """Provedor deterministico de vetores artificiais. Nao chama Ollama real."""
    resultados = []
    for texto in textos:
        baixo = texto.casefold()
        if "emojis" in baixo or "carinhas" in baixo or "carinha" in baixo:
            resultados.append([1.0, 0.0, 0.0])
        elif "python" in baixo:
            resultados.append([0.0, 1.0, 0.0])
        else:
            resultados.append([0.0, 0.0, 1.0])
    return resultados


class TestesBuscaSemantica(unittest.TestCase):
    def criar_banco(self, pasta):
        banco = Path(pasta) / "mensagens.sqlite3"
        conversas = mm.preparar_conversas([
            chatgpt(mensagem="Como estudar Python todos os dias?"),
            claude(mensagem="Prefiro respostas sem emojis.")])
        with closing(mm.abrir_banco_laboratorio(banco)) as con:
            mm.importar_selecionadas(con, conversas)
        return banco

    def test_84_blocos_vazio(self):
        self.assertEqual(mm.blocos_texto(" \n "), [])

    def test_85_blocos_curto(self):
        self.assertEqual(mm.blocos_texto("ola"), ["ola"])

    def test_86_blocos_sobrepostos(self):
        blocos = mm.blocos_texto("a"*850 + "b"*20)
        self.assertEqual(len(blocos), 2)
        self.assertEqual(blocos[0][-100:], blocos[1][:100])

    def test_87_blocos_limite(self):
        self.assertEqual(len(mm.blocos_texto("x" * 50000)), mm.MAX_BLOCOS_MENSAGEM)

    def test_88_vetor_roundtrip(self):
        dados = mm.serializar_vetor([1.0, 0.0, -0.5])
        self.assertEqual(mm.desserializar_vetor(dados), [1.0, 0.0, -0.5])

    def test_89_vetor_corrompido_rejeitado(self):
        with self.assertRaises(ValueError): mm.desserializar_vetor(b"abc")

    def test_90_vetor_nan_rejeitado(self):
        with self.assertRaises(ValueError): mm.serializar_vetor([float("nan")])

    def test_91_cosseno_igual(self):
        self.assertAlmostEqual(mm.similaridade_cosseno([1.,0.], [1.,0.]), 1)

    def test_92_cosseno_ortogonal(self):
        self.assertEqual(mm.similaridade_cosseno([1.,0.], [0.,1.]), 0)

    def test_93_cosseno_dimensoes_diferentes(self):
        self.assertEqual(mm.similaridade_cosseno([1.], [1.,2.]), 0)

    def test_94_sem_banco_nao_indexa(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_sem_banco_") as pasta:
            banco=Path(pasta)/"nada.sqlite3"; indice=Path(pasta)/"vetores.sqlite3"
            with self.assertRaises(FileNotFoundError):
                mm.indexar_semantica(banco, indice, gerador=vetores_ficticios)
            self.assertFalse(indice.exists())

    def test_95_indexacao_cria_indice_separado(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_criacao_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"vetores.sqlite3"
            resultado=mm.indexar_semantica(banco, indice, gerador=vetores_ficticios)
            self.assertEqual(resultado["mensagens"], 4)
            self.assertTrue(indice.is_file())
            with closing(mm._abrir_somente_leitura(indice)) as con:
                self.assertEqual(con.execute('SELECT COUNT(*) FROM vetores').fetchone()[0],4)

    def test_96_indexacao_repetida_nao_duplica(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_repetir_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"vetores.sqlite3"
            primeiro=mm.indexar_semantica(banco, indice, gerador=vetores_ficticios)
            segundo=mm.indexar_semantica(banco, indice, gerador=lambda t,m: self.fail('Nao regenerar'))
            self.assertEqual(primeiro['novos'],4)
            self.assertEqual(segundo['novos'],0)

    def test_97_banco_origem_preservado(self):
        from hashlib import sha256
        with tempfile.TemporaryDirectory(prefix="maestro_v04_preserva_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"vetores.sqlite3"
            antes=sha256(banco.read_bytes()).hexdigest()
            mm.indexar_semantica(banco, indice, gerador=vetores_ficticios)
            depois=sha256(banco.read_bytes()).hexdigest()
            self.assertEqual(antes,depois)

    def test_98_modo_palavras_encontra(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_palavras_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"inexistente.sqlite3"
            resp=mm.pesquisar_hibrido(banco,indice,"Python",modo="palavras",
                                      gerador=lambda t,m:self.fail('Nao gerar vetor'))
            self.assertEqual(len(resp['resultados']),2)
            self.assertTrue(all(x['tipo_busca']=='Palavras' for x in resp['resultados']))
            self.assertFalse(indice.exists())

    def test_99_modo_semantico_carinha_emojis(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_semantico_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"vetores.sqlite3"
            mm.indexar_semantica(banco, indice, gerador=vetores_ficticios)
            resp=mm.pesquisar_hibrido(banco,indice,"Como evitar carinhas nas respostas?",
                                      modo="semantica",gerador=vetores_ficticios)
            self.assertGreaterEqual(len(resp['resultados']),1)
            self.assertIn('emojis',resp['resultados'][0]['texto'])
            self.assertEqual(resp['resultados'][0]['tipo_busca'],'Significado')

    def test_100_hibrida_carinha_emojis(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_hibrido_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"vetores.sqlite3"
            mm.indexar_semantica(banco, indice, gerador=vetores_ficticios)
            resp=mm.pesquisar_hibrido(banco,indice,"carinhas",modo="hibrida",
                                      gerador=vetores_ficticios)
            self.assertIn('emojis',resp['resultados'][0]['texto'])
            self.assertIsNotNone(resp['resultados'][0]['semelhanca'])

    def test_101_hibrida_sem_indice_avisa(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_semindice_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"nada.sqlite3"
            resp=mm.pesquisar_hibrido(banco,indice,"Python",modo="hibrida",
                                      gerador=lambda t,m:self.fail('Nao chamar Ollama'))
            self.assertEqual(len(resp['resultados']),2)
            self.assertIn('somente busca por palavras',resp['aviso'])
            self.assertFalse(indice.exists())

    def test_102_semantica_sem_indice_erro_claro(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_semindice_erro_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"nada.sqlite3"
            with self.assertRaisesRegex(ValueError,"Indice nao existe"):
                mm.pesquisar_hibrido(banco,indice,"carinhas",modo="semantica",
                                     gerador=vetores_ficticios)
            self.assertFalse(indice.exists())

    def test_103_indexacao_erro_nao_cria_indice(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_erroindex_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"indice.sqlite3"
            def falha(_textos,_modelo): raise RuntimeError('ollama indisponivel')
            with self.assertRaises(RuntimeError):
                mm.indexar_semantica(banco,indice,gerador=falha)
            self.assertFalse(indice.exists())

    def test_104_nunca_indexar_no_mesmo_banco(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_mesmobanco_") as pasta:
            banco=self.criar_banco(pasta)
            with self.assertRaises(ValueError): mm.indexar_semantica(banco,banco,gerador=vetores_ficticios)

    def test_105_provedores_mock_validacao(self):
        import io
        resposta = io.BytesIO(b'{"embeddings": [[1.0,0.0],[0.0,1.0]]}')
        with patch.object(mm.urllib.request,'urlopen',return_value=resposta) as req:
            vetores=mm.requisitar_embeddings(['a','b'])
        self.assertEqual(len(vetores),2)
        args=req.call_args[0][0]
        self.assertEqual(args.full_url,"http://127.0.0.1:11434/api/embed")
        self.assertIn('embeddinggemma',args.data.decode())

    def test_106_provedor_rejeita_dimensao_diferente(self):
        import io
        resposta=io.BytesIO(b'{"embeddings": [[1,0],[1]]}')
        with patch.object(mm.urllib.request,'urlopen',return_value=resposta):
            with self.assertRaises(ValueError): mm.requisitar_embeddings(['a','b'])

    def test_107_provedor_nao_faz_chamada_se_vazio(self):
        with patch.object(mm.urllib.request,'urlopen') as req:
            self.assertEqual(mm.requisitar_embeddings([]),[])
            req.assert_not_called()

    def test_108_modelos_nao_misturados(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_modelos_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/"vetores.sqlite3"
            mm.indexar_semantica(banco,indice,gerador=vetores_ficticios,modelo='modeloA')
            with self.assertRaisesRegex(ValueError,'Indice vazio'):
                mm.pesquisar_hibrido(banco,indice,'carinhas',modo='semantica',modelo='modeloB',
                                     gerador=vetores_ficticios)

    def test_109_nao_importa_historico_da_v031_automaticamente(self):
        self.assertEqual(CAMINHO_OFICIAL_BANCO.parent.name,'Maestro_Dados')
        self.assertEqual(CAMINHO_OFICIAL_INDICE.parent,CAMINHO_OFICIAL_BANCO.parent)
        self.assertNotEqual(CAMINHO_OFICIAL_BANCO.parent.name,'maestro_memory_v03')

    def test_110_gui_seletor_modos(self):
        try:
            import tkinter as tk
            raiz = tk.Tk(); raiz.withdraw()
        except Exception as exc:
            self.skipTest(f'Tk indisponivel: {exc}')
        try:
            gui=mm.JanelaMaestroMemory(raiz)
            self.assertIn('Por significado',gui.modo_busca_combo.cget('values'))
            self.assertEqual(gui.modo_busca_var.get(),'Híbrida (recomendada)')
            self.assertTrue(gui.botao_indexar.winfo_exists())
        finally:
            gui._fechar()

    def test_111_gui_indexacao_sem_confirmacao_nao_grava(self):
        try:
            import tkinter as tk
            raiz=tk.Tk(); raiz.withdraw()
        except Exception as exc: self.skipTest(f'Tk indisponivel: {exc}')
        gui=mm.JanelaMaestroMemory(raiz)
        try:
            with tempfile.TemporaryDirectory(prefix="maestro_v04_tela_") as pasta:
                banco=self.criar_banco(pasta)
                with patch.object(mm,'CAMINHO_BANCO',banco), \
                     patch.object(mm.messagebox,'askyesno',return_value=False), \
                     patch.object(gui,'_trabalho') as executar:
                    gui._confirmar_indexacao()
                    executar.assert_not_called()
        finally: gui._fechar()

    def test_112_gui_indexacao_exige_palavra_indexar(self):
        try:
            import tkinter as tk
            raiz=tk.Tk(); raiz.withdraw()
        except Exception as exc: self.skipTest(f'Tk indisponivel: {exc}')
        gui=mm.JanelaMaestroMemory(raiz)
        try:
            with tempfile.TemporaryDirectory(prefix="maestro_v04_tela2_") as pasta:
                banco=self.criar_banco(pasta)
                with patch.object(mm,'CAMINHO_BANCO',banco), \
                     patch.object(mm.messagebox,'askyesno',return_value=True), \
                     patch.object(mm.simpledialog,'askstring',return_value='nao'), \
                     patch.object(gui,'_trabalho') as executar:
                    gui._confirmar_indexacao()
                    executar.assert_not_called()
        finally: gui._fechar()

    def test_113_uma_busca_sem_indexar_nao_cria_arquivos(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_leitura_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/'indice.sqlite3'
            antes={x.name for x in Path(pasta).iterdir()}
            mm.pesquisar_hibrido(banco,indice,'Python',modo='hibrida',gerador=vetores_ficticios)
            self.assertEqual(antes,{x.name for x in Path(pasta).iterdir()})

    def test_114_atualizacao_mensagem_regenera_bloco(self):
        with tempfile.TemporaryDirectory(prefix="maestro_v04_atualiza_") as pasta:
            banco=self.criar_banco(pasta); indice=Path(pasta)/'indice.sqlite3'
            mm.indexar_semantica(banco,indice,gerador=vetores_ficticios)
            with closing(sqlite3.connect(banco)) as con:
                con.execute("UPDATE mensagens SET texto = ? WHERE texto = ?",
                            ('Prefiro respostas sem emojis sempre.', 'Prefiro respostas sem emojis.'))
                con.commit()
            r=mm.indexar_semantica(banco,indice,gerador=vetores_ficticios)
            self.assertEqual(r['novos'],1)



    def test_115_gui_pesquisa_semantica_end_to_end(self):
        """Fluxo completo usando respostas de embeddings simuladas, sem Ollama real."""
        import time
        try:
            import tkinter as tk
            raiz = tk.Tk()
            raiz.withdraw()
        except Exception as exc:
            self.skipTest(f'Tk indisponivel: {exc}')
        gui = mm.JanelaMaestroMemory(raiz)
        try:
            with tempfile.TemporaryDirectory(prefix='maestro_v04_integrado_') as pasta:
                banco=self.criar_banco(pasta)
                indice=Path(pasta)/'indice.sqlite3'
                def finalizar():
                    for _ in range(180):
                        raiz.update()
                        if not gui.ocupado:
                            raiz.update()
                            return
                        time.sleep(.02)
                    self.fail('Operacao de janela nao concluiu')
                with patch.object(mm,'CAMINHO_BANCO',banco), \
                     patch.object(mm,'CAMINHO_INDICE',indice), \
                     patch.object(mm,'requisitar_embeddings',side_effect=vetores_ficticios), \
                     patch.object(mm.messagebox,'askyesno',return_value=True), \
                     patch.object(mm.simpledialog,'askstring',return_value='INDEXAR'), \
                     patch.object(mm.messagebox,'showinfo'), \
                     patch.object(mm.messagebox,'showerror') as falhou:
                    gui._confirmar_indexacao()
                    finalizar()
                    self.assertTrue(indice.exists())
                    gui.modo_busca_var.set('Por significado')
                    gui.busca_var.set('Como evitar carinhas?')
                    gui._pesquisar()
                    finalizar()
                    self.assertIn('emojis',gui.detalhe_busca.get('1.0','end'))
                    self.assertTrue(any(x['tipo_busca']=='Significado' for x in gui.resultados.values()))
                    falhou.assert_not_called()
        finally:
            gui._fechar()

    def test_116_gui_indexacao_recusada_nao_cria_indice(self):
        import tkinter as tk
        try:
            raiz=tk.Tk(); raiz.withdraw()
        except Exception as exc:
            self.skipTest(f'Tk indisponivel: {exc}')
        gui=mm.JanelaMaestroMemory(raiz)
        try:
            with tempfile.TemporaryDirectory(prefix='maestro_v04_gui_recusa_') as pasta:
                banco=self.criar_banco(pasta)
                indice=Path(pasta)/'nunca.sqlite3'
                with patch.object(mm,'CAMINHO_BANCO',banco), \
                     patch.object(mm,'CAMINHO_INDICE',indice), \
                     patch.object(mm.messagebox,'askyesno',return_value=True), \
                     patch.object(mm.simpledialog,'askstring',return_value='INDEXXX'), \
                     patch.object(gui,'_trabalho') as executar:
                    gui._confirmar_indexacao()
                    executar.assert_not_called()
                    self.assertFalse(indice.exists())
        finally: gui._fechar()



# ---------- Relevancia em portugues (vetores artificiais, 100% offline) ----------

def vetores_relevancia_pt(textos, modelo):
    """Simulacao DETERMINISTICA. NAO mede a qualidade do EmbeddingGemma real."""
    resultados = []
    for texto in textos:
        t = mm._sem_acentos(texto)
        if any(x in t for x in ("emoji", "carinha", "figurinha", "emoticon", "rostinho")):
            resultados.append([1.0, 0.0, 0.0, 0.0])
        elif any(x in t for x in ("python", "programacao", "codigo", "exercicios", "linguagem de programacao")):
            resultados.append([0.0, 1.0, 0.0, 0.0])
        elif any(x in t for x in ("carteira", "investimento", "bolsa", "acoes", "b3", "rendimentos", "saldo")):
            resultados.append([0.0, 0.0, 1.0, 0.0])
        elif any(x in t for x in ("musica", "musical", "voz", "vocais", "instrumento", "remix", "canto")):
            resultados.append([0.0, 0.0, 0.0, 1.0])
        else:
            resultados.append([0.0, 0.0, 0.0, 0.0])
    return resultados


class TestesRelevanciaPortugues(unittest.TestCase):
    """Consultas ficticias de 4 temas; nunca toca no projeto Maestro real."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="maestro_v051_aval_")
        self.addCleanup(self.tmp.cleanup)
        self.banco = Path(self.tmp.name) / "mensagens.sqlite3"
        self.indice = Path(self.tmp.name) / "indice.sqlite3"
        self.mensagens = [
            ("p1", "ChatGPT", "Python", "Como praticar Python todos os dias?"),
            ("p2", "ChatGPT", "Python", "Faça exercícios curtos com Python."),
            ("e1", "Claude", "Preferências", "Prefiro respostas sem emojis."),
            ("e2", "Claude", "Preferências", "Vou evitar emojis nas respostas."),
            ("f1", "ChatGPT", "Finanças", "Minha carteira B3 tem investimentos e ações."),
            ("f2", "ChatGPT", "Finanças", "Quero acompanhar rendimentos da bolsa."),
            ("m1", "Claude", "Música", "Como separar voz e instrumentos de uma música?"),
            ("m2", "Claude", "Música", "Quero testar um remix musical."),
            ("w1", "ChatGPT", "Rede Wi-Fi", "Meu sinal Wi-Fi cai quando estou longe do roteador."),
            ("w2", "ChatGPT", "Rede wifi", "Quero melhorar o sinal wifi da minha rede."),
        ]
        grupos = []
        for chave, origem, titulo, texto in self.mensagens:
            msg = mm.MensagemUnificada(origem, chave, titulo, chave, "user",
                                       "2026-11-11T00:00:00+00:00", texto, chave)
            grupos.append(mm.ConversaPrevia(origem, chave, titulo, msg.data_utc, (msg,)))
        with closing(mm.abrir_banco_laboratorio(self.banco)) as con:
            mm.importar_selecionadas(con, grupos)
        mm.indexar_semantica(self.banco, self.indice, gerador=vetores_relevancia_pt)

    def consultar(self, pergunta, modo="hibrida", indice=None):
        return mm.pesquisar_hibrido(self.banco, self.indice if indice is None else indice,
                                  pergunta, modo=modo, gerador=vetores_relevancia_pt)

    def chaves(self, pergunta, modo="hibrida", indice=None):
        return [r["chave"] for r in self.consultar(pergunta, modo, indice)["resultados"]]

    def test_117_stopwords_nao_trazem_como(self):
        self.assertEqual(mm.extrair_termos_busca("Como evitar carinhas nas respostas?"),
                         ["evitar", "carinhas", "respostas"])

    def test_118_stopwords_sem_acentos(self):
        self.assertEqual(mm.extrair_termos_busca("Você gostaria de saber como?"), ["saber"])

    def test_119_preserva_negacao(self):
        self.assertEqual(mm.extrair_termos_busca("Não quero emojis, sem figurinhas"),
                         ["Não", "emojis", "sem", "figurinhas"])

    def test_120_dedup_termos(self):
        self.assertEqual(mm.extrair_termos_busca("Python python PYTHON"), ["Python"])

    def test_121_limita_quantidade_tokens(self):
        self.assertEqual(len(mm.extrair_termos_busca(" ".join("termo"+str(x) for x in range(40)))),12)

    def test_122_apenas_conectivos_nao_busca_fts(self):
        self.assertEqual(mm.extrair_termos_busca("Como de para o no?"), [])

    def test_123_como_fts_nao_traz_python(self):
        self.assertEqual(self.chaves("Como", "palavras"), [])

    def test_124_python_fts_preservado(self):
        self.assertEqual(set(self.chaves("Python", "palavras")), {"p1", "p2"})

    def test_125_semantica_necessaria_para_carinha(self):
        self.assertEqual(self.chaves("carinhas", "palavras"), [])

    def test_126_semantica_carinha_emojis(self):
        self.assertEqual(set(self.chaves("Como evitar carinhas nas respostas?", "semantica")),
                         {"e1", "e2"})

    def test_127_hibrida_carinha_emojis(self):
        self.assertEqual(set(self.chaves("Como evitar carinhas nas respostas?")), {"e1", "e2"})

    def test_128_nao_aparece_python_por_como(self):
        self.assertNotIn("p1", self.chaves("Como evitar carinhas nas respostas?"))

    def test_129_hibrida_retornos_somente_2(self):
        self.assertEqual(len(self.chaves("Como evitar carinhas nas respostas?")), 2)

    def test_130_termo_unico_preserva_exato(self):
        self.assertEqual(set(self.chaves("Python", "hibrida")), {"p1", "p2"})

    def test_131_conectivos_sozinhos_nao_retornam_fts(self):
        self.assertEqual(self.chaves("Como para do?", "palavras"), [])

    def test_132_hibrida_investimentos(self):
        self.assertEqual(set(self.chaves("Quero acompanhar meus investimentos da B3")), {"f1", "f2"})

    def test_133_hibrida_remix(self):
        self.assertEqual(set(self.chaves("Como gerar remix musical")), {"m1", "m2"})

    def test_134_semelhanca_numero_nao_probabilidade(self):
        self.assertTrue(all(r["semelhanca"] is None or -1 <= r["semelhanca"] <= 1
                            for r in self.consultar("carinhas")["resultados"]))

    def test_135_banco_nao_mudou_apos_pesquisa(self):
        import hashlib
        antes = hashlib.sha256(self.banco.read_bytes()).hexdigest()
        self.consultar("Como evitar carinhas nas respostas?")
        self.assertEqual(antes, hashlib.sha256(self.banco.read_bytes()).hexdigest())

    def test_136_busca_sem_indice_nao_cria_arquivo(self):
        ausente = Path(self.tmp.name) / "nao_existe.sqlite3"
        self.consultar("Python", indice=ausente)
        self.assertFalse(ausente.exists())

    def test_137_reindexar_nao_duplica(self):
        resultado = mm.indexar_semantica(self.banco, self.indice,
                                         gerador=lambda a,b: self.fail("Nao recalcular"))
        self.assertEqual(resultado["novos"],0)

    def test_138_destino_oficial_maestro_dados(self):
        # A cópia oficial usa o banco do Maestro (Maestro_Dados), não as pastas experimentais antigas.
        self.assertEqual(CAMINHO_OFICIAL_BANCO.parent.name,"Maestro_Dados")
        self.assertNotIn(CAMINHO_OFICIAL_BANCO.parent.name,("maestro_memory_v04","maestro_memory_v051"))

    def test_154_testes_nao_usam_os_bancos_reais(self):
        temp = Path(_PASTA_TEMP_TESTES.name).resolve()
        self.assertEqual(mm.CAMINHO_BANCO.resolve().parent, temp)
        self.assertEqual(mm.CAMINHO_INDICE.resolve().parent, temp)
        self.assertNotEqual(mm.CAMINHO_BANCO, CAMINHO_OFICIAL_BANCO)

    def test_139_mensagens_originais_preservadas(self):
        with closing(mm._abrir_somente_leitura(self.banco)) as con:
            self.assertEqual(con.execute("SELECT texto FROM mensagens WHERE chave='e1'").fetchone()[0],
                             "Prefiro respostas sem emojis.")

    def test_140_fts_trata_caracteres_especiais(self):
        self.assertIsInstance(self.chaves('Python" OR (carinhas)',"palavras"), list)

    def test_141_acentos_fts(self):
        self.assertEqual(set(self.chaves("música", "palavras")), {"m1","m2"})

    def test_142_espacos_e_virgulas(self):
        self.assertEqual(set(self.chaves("  Python, Python! ", "palavras")), {"p1","p2"})

    def test_143_primeiro_resultado_relacionado(self):
        self.assertIn(self.chaves("Quero evitar carinhas")[0], {"e1","e2"})

    @staticmethod
    def casos_relevancia():
        return [
            ("Como evitar carinhas nas respostas?", {"e1","e2"}),
            ("Meu bot deve parar de usar figurinhas?", {"e1","e2"}),
            ("Como praticar Python diariamente?", {"p1","p2"}),
            ("Quero estudar a linguagem Python", {"p1","p2"}),
            ("Meu saldo das ações na bolsa", {"f1","f2"}),
            ("Como acompanhar investimentos da B3?", {"f1","f2"}),
            ("Separar vocais do instrumental", {"m1","m2"}),
            ("Como gerar remix musical?", {"m1","m2"}),
        ]

    def metricas(self, k=3):
        p_at_k, r_at_k, rr = [], [], []
        for consulta, relevantes in self.casos_relevancia():
            achados = self.chaves(consulta)[:k]
            acertos = len(relevantes.intersection(achados))
            p_at_k.append(acertos / max(1, len(achados)))  # precisao dos exibidos, ate k
            r_at_k.append(acertos / len(relevantes))
            rr.append(next((1/i for i, chave in enumerate(achados,1) if chave in relevantes),0))
        return sum(p_at_k)/len(p_at_k), sum(r_at_k)/len(r_at_k), sum(rr)/len(rr)

    def test_144_precisao_media_em_casos_ficticios(self):
        self.assertGreaterEqual(self.metricas()[0], 0.90)

    def test_145_cobertura_media_em_casos_ficticios(self):
        self.assertGreaterEqual(self.metricas()[1], 0.90)

    def test_146_primeiro_resultado_relevante_simulado(self):
        self.assertGreaterEqual(self.metricas()[2], 0.95)

    def test_147_sem_chamadas_reais_ollama(self):
        with patch.object(mm,"requisitar_embeddings",side_effect=AssertionError("Rede nao permitida")):
            self.consultar("carinhas")

    def test_148_fallback_de_semantica_com_indice_ausente(self):
        ausente = Path(self.tmp.name) / "faltando.sqlite3"
        res = self.consultar("Python", indice=ausente)
        self.assertEqual(set(r["chave"] for r in res["resultados"]), {"p1","p2"})
        self.assertIn("somente busca por palavras",res["aviso"])

    def test_149_indice_nao_mudou_apos_pesquisa(self):
        import hashlib
        antes = hashlib.sha256(self.indice.read_bytes()).hexdigest()
        self.consultar("remix musical")
        self.assertEqual(antes, hashlib.sha256(self.indice.read_bytes()).hexdigest())

    def test_150_consulta_com_maiusculas(self):
        self.assertEqual(set(self.chaves("EMOJIS", "palavras")), {"e1","e2"})

    def test_151_wifi_encontra_as_duas_grafias(self):
        self.assertEqual(set(self.chaves("wifi", "palavras")), {"w1", "w2"})

    def test_152_wi_fi_encontra_as_duas_grafias(self):
        self.assertEqual(set(self.chaves("wi-fi", "palavras")), {"w1", "w2"})

    def test_153_wi_espaco_fi_encontra_as_duas_grafias(self):
        self.assertEqual(set(self.chaves("wi fi", "palavras")), {"w1", "w2"})


if __name__ == "__main__":
    print("MAESTRO MEMORY 0.5.1 | TESTES COM DADOS FICTICIOS | SEM ALTERAR MAESTRO")
    unittest.main(verbosity=1)
