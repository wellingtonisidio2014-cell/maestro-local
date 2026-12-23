"""
MAESTRO - FASE 5
Testes da consulta unificada.

Utiliza apenas dados ficticios.
Nao acessa bancos de dados reais.
"""

import json
import unittest

from consulta_unificada_fase5 import Fonte, unificar_resultados


class TestesConsultaFase5(unittest.TestCase):

    def setUp(self):
        """Prepara informacoes ficticias para cada teste."""

        self.memorias = [
            Fonte(
                identificador="m1",
                origem="memoria_pessoal",
                titulo="Preferencia ficticia",
                texto="O usuario ficticio gosta de Python.",
                pontuacao=0.90
            ),
            Fonte(
                identificador="m2",
                origem="conversa_importada",
                titulo="Conversa ficticia",
                texto="Uma conversa sobre variaveis.",
                pontuacao=0.70
            )
        ]

        self.documentos = [
            Fonte(
                identificador="d1",
                origem="documento",
                titulo="Apostila ficticia",
                texto="Uma variavel armazena um valor.",
                pontuacao=0.95,
                pagina=4
            ),
            Fonte(
                identificador="d2",
                origem="documento",
                titulo="Glossario ficticio",
                texto="Python possui diferentes tipos de dados.",
                pontuacao=0.60,
                pagina=8
            )
        ]

    def test_01_unifica_memoria_e_documentos(self):
        resultado = unificar_resultados(
            "O que sao variaveis?",
            self.memorias,
            self.documentos
        )

        self.assertEqual(
            resultado["total_fontes"],
            4
        )

        origens = [
            fonte["origem"]
            for fonte in resultado["fontes"]
        ]

        # Nova ordem: tres fontes independentes.
        self.assertEqual(
            origens,
            [
                "memoria_pessoal",
                "conversa_importada",
                "documento",
                "documento"
            ]
        )

    def test_02_identifica_pagina_do_documento(self):
        resultado = unificar_resultados(
            "Onde encontrar a explicacao?",
            self.memorias,
            self.documentos
        )

        # Localiza o documento pelo identificador,
        # independentemente da posicao na lista.
        documento = next(
            fonte
            for fonte in resultado["fontes"]
            if fonte["origem"] == "documento"
            and fonte["identificador"] == "d1"
        )

        self.assertEqual(
            documento["pagina"],
            4
        )

        self.assertIn(
            "página 4",
            documento["citacao"]
        )

    def test_03_respeita_limite(self):
        resultado = unificar_resultados(
            "Pergunta ficticia",
            self.memorias,
            self.documentos,
            limite=2
        )

        self.assertEqual(
            resultado["total_fontes"],
            2
        )

    def test_04_aceita_fontes_vazias(self):
        resultado = unificar_resultados(
            "Pergunta sem resultados",
            [],
            []
        )

        self.assertEqual(
            resultado["total_fontes"],
            0
        )

        self.assertEqual(
            resultado["fontes"],
            []
        )

    def test_05_rejeita_origem_invalida(self):
        fonte = Fonte(
            identificador="x1",
            origem="origem_desconhecida",
            titulo="Fonte invalida",
            texto="Texto ficticio.",
            pontuacao=0.50
        )

        with self.assertRaises(ValueError):
            unificar_resultados(
                "Pergunta ficticia",
                [fonte],
                []
            )

    def test_06_rejeita_fonte_duplicada(self):
        with self.assertRaises(ValueError):
            unificar_resultados(
                "Pergunta ficticia",
                [
                    self.memorias[0],
                    self.memorias[0]
                ],
                []
            )

    def test_07_rejeita_pontuacao_invalida(self):
        fonte = Fonte(
            identificador="x2",
            origem="memoria_pessoal",
            titulo="Pontuacao invalida",
            texto="Texto ficticio.",
            pontuacao=-1
        )

        with self.assertRaises(ValueError):
            unificar_resultados(
                "Pergunta ficticia",
                [fonte],
                []
            )

    def test_08_rejeita_pergunta_vazia(self):
        with self.assertRaises(ValueError):
            unificar_resultados(
                "",
                self.memorias,
                self.documentos
            )

    def test_09_contexto_json_valido(self):
        resultado = unificar_resultados(
            "Pergunta ficticia",
            self.memorias,
            self.documentos
        )

        contexto = json.loads(
            resultado["contexto"]
        )

        self.assertEqual(
            len(contexto["fontes"]),
            4
        )

        self.assertIn(
            "aviso",
            contexto
        )

    def test_10_nao_modifica_listas_originais(self):
        memorias_antes = list(self.memorias)
        documentos_antes = list(self.documentos)

        unificar_resultados(
            "Pergunta ficticia",
            self.memorias,
            self.documentos
        )

        self.assertEqual(
            self.memorias,
            memorias_antes
        )

        self.assertEqual(
            self.documentos,
            documentos_antes
        )

    def test_11_equilibra_tres_origens(self):
        """
        Verifica a alternancia entre as tres fontes.

        Com dois resultados em cada grupo,
        esperamos seis fontes distribuidas
        de maneira equilibrada.
        """

        pessoais = [
            Fonte(
                identificador=f"p{numero}",
                origem="memoria_pessoal",
                titulo="Memoria ficticia",
                texto="Texto de teste",
                pontuacao=0.5
            )
            for numero in range(2)
        ]

        importadas = [
            Fonte(
                identificador=f"i{numero}",
                origem="conversa_importada",
                titulo="Conversa ficticia",
                texto="Texto de teste",
                pontuacao=0.5
            )
            for numero in range(2)
        ]

        documentos = [
            Fonte(
                identificador=f"d{numero}",
                origem="documento",
                titulo="Documento ficticio",
                texto="Texto de teste",
                pontuacao=0.5
            )
            for numero in range(2)
        ]

        resultado = unificar_resultados(
            pergunta="Pergunta ficticia",
            memorias=pessoais + importadas,
            documentos=documentos,
            limite=6
        )

        origens = [
            fonte["origem"]
            for fonte in resultado["fontes"]
        ]

        self.assertEqual(
            origens,
            [
                "memoria_pessoal",
                "conversa_importada",
                "documento",
                "memoria_pessoal",
                "conversa_importada",
                "documento"
            ]
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)