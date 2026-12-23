#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Quando o chat consulta o histórico (21/12/2026). Sem Ollama e sem bancos reais.
Medido antes da correção: 7 de 40 perguntas gerais foram respondidas com trechos antigos."""
import os
import unittest
import urllib.request  # noqa: F401 — carregado antes dos patch.dict de sys.modules
from unittest.mock import patch

import testes_rag_maestro as _base

GERAIS = [
    "Quantos minutos há em duas horas e meia?",
    "Em que continente fica o Egito?",
    "Em que ano o Brasil declarou a independência?",
    "Em Python, qual função mostra um texto na tela?",
    "Um trem sai às 14h e a viagem dura 3 horas e 45 minutos. A que horas ele chega?",
    "Se tenho 5 maçãs e dou 2, com quantas fico?",
    "Qual é o maior planeta do sistema solar?",
    "Quem escreveu Dom Casmurro?",
    "Liste 3 frutas tropicais.",
    "Maestro, qual é a capital da Austrália?",
]
HISTORICO = [
    "O que decidimos sobre o Maestro Memory?",
    "Registros sobre turbina eólica",
    "Quais são os meus projetos?",
    "O que conversamos ontem sobre Python?",
    "Você lembra do que falamos sobre a rádio online?",
    "Segundo o documento, qual é o prazo?",
    "Procure na biblioteca o manual do Ollama",
    "Como ficou o projeto do bloco do pregador?",
]


class TesteQuandoConsultaHistorico(_base.TesteIntegraçãoEsther):
    def setUp(self):
        self.esther = self._carregar_esther()

    def test_perguntas_gerais_nao_pedem_fontes(self):
        for q in GERAIS:
            self.assertFalse(self.esther._pede_fontes_21d(q), q)

    def test_perguntas_de_historico_pedem_fontes(self):
        for q in HISTORICO:
            self.assertTrue(self.esther._pede_fontes_21d(q), q)

    def test_texto_longo_mantem_comportamento_anterior(self):
        self.assertTrue(self.esther._pede_fontes_21d("a" * 241))
        self.assertTrue(self.esther._pede_fontes_21d("linha 1\nlinha 2"))

    def test_chat_nao_busca_historico_em_pergunta_geral(self):
        chamado = []
        with patch.dict(os.environ, {"MAESTRO_RAG_ATIVO": "1"}), patch(
            "ponte_memoria_maestro.recuperar_contexto", side_effect=lambda q, **k: chamado.append(q) or ""
        ), patch("ponte_memoria_maestro.rota_historica_57a", return_value=False):
            resposta, requisicao = self._perguntar(self.esther, "Quantos minutos há em duas horas e meia?")
        self.assertEqual(chamado, [])
        self.assertEqual(requisicao["messages"][-1]["content"], "Quantos minutos há em duas horas e meia?")

    def test_chat_busca_historico_quando_pedido(self):
        chamado = []
        with patch.dict(os.environ, {"MAESTRO_RAG_ATIVO": "1"}), patch(
            "ponte_memoria_maestro.recuperar_contexto", side_effect=lambda q, **k: chamado.append(q) or ""
        ):
            self._perguntar(self.esther, "Registros sobre turbina eólica")
        self.assertEqual(chamado, ["Registros sobre turbina eólica"])


# Os testes herdados de TesteIntegraçãoEsther já rodam na própria suíte; não repetir aqui.
for _nome in [n for n in dir(_base.TesteIntegraçãoEsther) if n.startswith("test_")]:
    setattr(TesteQuandoConsultaHistorico, _nome, None)

if __name__ == "__main__":
    unittest.main(verbosity=2)
