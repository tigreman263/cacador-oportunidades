import json
import unittest
from pathlib import Path

from bot import analise as A
from bot import avisos, cacador
from bot.fontes import autouncle, custojusto, drive
from bot.texto import area_do_texto, encontrar, normalizar, numero
from bot.zonas import Localidades, dentro_da_zona

RAIZ = Path(__file__).resolve().parent.parent
REGRAS = json.loads((RAIZ / "docs" / "regras.json").read_text(encoding="utf-8"))
LOC = Localidades({
    "distritos": ["Castelo Branco", "Santarém"],
    "concelhos": [["Penela", 0], ["Alvaiázere", 1]],
    "lugares": [["Penela", 39.801, -8.1, 0, 5000, 3], ["Ansião", 39.79, -8.188, 0, 3000, 1],
                ["Alvaiázere", 39.694, -8.29, 1, 2500, 3]],
})


class Texto(unittest.TestCase):
    def test_acentos_e_prefixo(self):
        t = normalizar("Moto4 AVARIADA, emigração!")
        self.assertEqual(encontrar(t, ["avariad", "emigracao", "urgente"]), ["avariad", "emigracao"])

    def test_grupo_palavra_inteira(self):
        t = normalizar("Suzuki 2500 km")
        self.assertEqual(encontrar(t, ["250"], inteira=True), [])
        self.assertEqual(encontrar(normalizar("Suzuki LT-F 250"), ["250"], inteira=True), ["250"])

    def test_numeros_e_areas(self):
        self.assertEqual(numero("2.450 €"), 2450)
        self.assertEqual(numero("1.234,50"), 1234.5)
        self.assertEqual(area_do_texto("Moradia T3, 190 m²"), 190)
        self.assertEqual(area_do_texto("Terreno com 2 ha"), 20000)


class Zonas(unittest.TestCase):
    def test_raio(self):
        local = LOC.resolver("Ansião")
        ok, km = dentro_da_zona({"modo": "raio", "km": 25, "centro": {"lat": 39.801, "lon": -8.1}}, local)
        self.assertTrue(ok)
        self.assertLess(km, 10)
        ok, _ = dentro_da_zona({"modo": "raio", "km": 5, "centro": {"lat": 39.801, "lon": -8.1}}, LOC.resolver("Alvaiázere"))
        self.assertFalse(ok)

    def test_lista_e_desconhecido(self):
        z = {"modo": "lista", "locais": [{"tipo": "concelho", "nome": "Penela", "distrito": "Castelo Branco"}]}
        self.assertTrue(dentro_da_zona(z, LOC.resolver("Ansião"))[0])
        self.assertFalse(dentro_da_zona(z, LOC.resolver("Alvaiazere"))[0])
        self.assertFalse(dentro_da_zona(z, LOC.resolver("Lugar Inventado"))[0])
        self.assertTrue(dentro_da_zona({"modo": "pais"}, None)[0])


def anuncio(i, titulo, preco, cidade="Penela", desc=""):
    return {"id": f"t-{i}", "fonte": "CustoJusto", "titulo": titulo, "descricao": desc, "preco": preco,
            "area": None, "url": f"https://exemplo.pt/{i}", "cidade": cidade, "distrito": None, "lat": None, "lon": None}


class Fluxo(unittest.TestCase):
    def setUp(self):
        self.p = {"id": "p1", "nome": "Quad", "tipo": "mota", "pesquisa": "quad", "incluir": ["suzuki"],
                  "excluir": ["capacete"], "grupos": ["250", "700"], "comparar_por": "preco",
                  "zona": {"modo": "pais"}, "preco_max": 6000}
        self.config = {"geral": {}, "sinais": {}, "procuras": [self.p]}

    def correr(self, lista, dados=None, estado=None, agora=1_800_000_000):
        dados = dados if dados is not None else {}
        estado = estado if estado is not None else {}
        boas, rever = cacador.processar(self.config, REGRAS, dados, estado, LOC, {"p1": lista}, agora)
        return dados, estado, boas, rever

    def test_classificacao(self):
        mercado = [anuncio(i, f"Suzuki 250 quad {i}", 3000 + i * 10) for i in range(8)]
        extra = [
            anuncio("boa", "Suzuki 250 baratinha", 2400),                               # −20%
            anuncio("pressa", "Suzuki 250 urgente", 2650),                              # −12%, com folga de 5
            anuncio("fraca", "Suzuki 250 ok", 2900),                                    # −4%
            anuncio("burla", "Suzuki 250 quase oferta", 1000),                          # < 50% do mercado
            anuncio("rever", "Suzuki 250 não pega", 1700),                              # problema, −44%
            anuncio("grave", "Suzuki 250 penhora", 1500),                               # descartado
            anuncio("excl", "Capacete Suzuki", 50),                                     # excluído
            anuncio("caro", "Suzuki 250 nova", 7000),                                   # acima do orçamento
            anuncio("700", "Suzuki 700 barata", 2000),                                  # grupo sem amostras
        ]
        dados, estado, boas, rever = self.correr(mercado + extra)
        cat = {i: a["categoria"] for i, a in dados["anuncios"].items()}
        self.assertEqual(cat, {"t-boa": "boa", "t-pressa": "boa", "t-rever": "rever"})
        self.assertEqual({a["titulo"] for a in boas}, {"Suzuki 250 baratinha", "Suzuki 250 urgente"})
        self.assertEqual(len(rever), 1)
        self.assertIn("250", dados["mercado"]["Quad"])
        self.assertNotIn("t-caro", dados["anuncios"])

        # Segunda verificação: não repete alertas; baixa de preço volta a avisar.
        lista2 = mercado + [anuncio("boa", "Suzuki 250 baratinha", 2400), anuncio("pressa", "Suzuki 250 urgente", 2500)]
        dados, estado, boas, rever = self.correr(lista2, dados, estado, 1_800_000_900)
        self.assertEqual([a["titulo"] for a in boas], ["Suzuki 250 urgente"])
        self.assertEqual(dados["anuncios"]["t-pressa"]["preco_antes"], 2650)

        # Procura pausada: os anúncios saem da página.
        self.p["ativa"] = False
        dados, *_ = self.correr([], dados, estado, 1_800_001_800)
        self.assertEqual(dados["anuncios"], {})

    def test_preco_fora_do_normal_nao_conta(self):
        # Os 12 valores reais da Moto4: o 26 500 € é posto de lado e a mediana desce.
        precos = [3300, 3500, 3900, 3990, 4000, 4750, 5390, 5950, 6750, 6950, 7550, 26500]
        lista = [anuncio(i, f"Suzuki quad {i}", v) for i, v in enumerate(precos)]
        self.config["geral"] = {"folga_preco_max": 0}  # sem teto, para testar só esta regra
        dados, *_ = self.correr(lista)
        todos = dados["mercado"]["Quad"]["todos"]
        self.assertEqual((todos["mediana"], todos["amostras"], todos["fora"]), (4750, 11, 1))
        amostras = dados["amostras_mercado"]["Quad"]
        self.assertEqual(len(amostras), 12)
        self.assertEqual(amostras[-1]["titulo"], "Suzuki quad 11")
        self.assertEqual(amostras[-1]["nao_conta"], "fora do normal")
        self.assertIsNone(amostras[0]["nao_conta"])

        # Com a regra desligada (0), volta a contar tudo.
        self.config["geral"] = {"fora_do_normal": 0, "folga_preco_max": 0}
        dados, *_ = self.correr(lista)
        self.assertEqual(dados["mercado"]["Quad"]["todos"]["mediana"], 5070)

    def test_preco_normal_so_com_anuncios_da_procura(self):
        # Zona: raio de 10 km à volta de Penela. Preço máximo 6 000 € × folga 1,5 = até 9 000 €.
        self.p["zona"] = {"modo": "raio", "km": 10, "centro": {"lat": 39.801, "lon": -8.1}}
        perto = [anuncio(i, f"Suzuki quad {i}", 3000 + i * 100) for i in range(6)]
        longe = [anuncio(f"l{i}", f"Suzuki quad longe {i}", 8000, cidade="Alvaiázere") for i in range(6)]
        caros = [anuncio(f"c{i}", f"Suzuki quad caro {i}", 9500) for i in range(6)]
        dados, estado, *_ = self.correr(perto + longe + caros)
        todos = dados["mercado"]["Quad"]["todos"]
        self.assertEqual((todos["amostras"], todos["mediana"]), (6, 3250))
        self.assertEqual(len(dados["amostras_mercado"]["Quad"]), 6)

        # Mudar a zona para o país todo: os de longe passam a contar (os caros continuam fora).
        self.p["zona"] = {"modo": "pais"}
        dados, *_ = self.correr(perto + longe + caros, dados, estado)
        self.assertEqual(dados["mercado"]["Quad"]["todos"]["amostras"], 12)

        # Amostras antigas sem zona guardada não contam.
        self.assertEqual(A.amostras_da_procura({"x": {"preco": 100}}, "abc", None, 0), {})

    def test_limpar_lista(self):
        mercado = [anuncio(i, f"Suzuki 250 quad {i}", 3000 + i * 10) for i in range(8)]
        boa, velha = anuncio("boa", "Suzuki 250 baratinha", 2400), anuncio("velha", "Suzuki 250 vendida", 2300)
        dados, estado, boas, _ = self.correr(mercado + [boa, velha])
        self.assertEqual(set(dados["anuncios"]), {"t-boa", "t-velha"})

        # Carregou em "Limpar a lista". Na verificação seguinte só a "boa" volta (a "velha" já não aparece).
        self.config["limpar_descobertas"] = 1_800_000_100
        dados, estado, boas, _ = self.correr(mercado + [boa], dados, estado, 1_800_000_900)
        self.assertEqual(set(dados["anuncios"]), {"t-boa"})
        self.assertEqual(dados["anuncios"]["t-boa"]["primeiro"], 1_800_000_900)
        self.assertEqual(boas, [])  # não repete o alerta no Telegram

        # O mesmo pedido não volta a limpar.
        dados, *_ = self.correr(mercado + [boa, velha], dados, estado, 1_800_001_800)
        self.assertEqual(set(dados["anuncios"]), {"t-boa", "t-velha"})

    def test_poucos_anuncios_nao_limpa(self):
        conj = {"todos": {"a": 100, "b": 110, "c": 120, "d": 5000}}
        limpo, fora = A.limpar_fora_do_normal(conj, 3)
        self.assertEqual(len(limpo["todos"]), 4)
        self.assertEqual(fora, {})

    def test_mensagem(self):
        a = {"tipo": "mota", "procura": "Quad", "titulo": "Suzuki <LT-F> & guincho", "preco": 2450, "desconto": 0.216,
             "mediana": 3125, "unidade": "€", "preco_antes": None, "problemas": [], "sinais": ["urgente"],
             "local": "Penela", "km": 4, "fonte": "CustoJusto", "url": "https://x/?a=1&b=2"}
        m = avisos.montar_mensagens([a], [], "whatsapp")
        self.assertEqual(len(m), 1)
        self.assertIn("2 450 €", m[0])
        self.assertIn("−22%", m[0])
        t = avisos.montar_mensagens([a], [], "telegram")[0]
        self.assertIn("<b>Suzuki &lt;LT-F&gt; &amp; guincho</b>", t)  # HTML do Telegram escapado
        self.assertIn('<a href="https://x/?a=1&amp;b=2">', t)

    def test_mensagens_divididas(self):
        a = {"tipo": "mota", "procura": "Q", "titulo": "x" * 300, "preco": 1, "desconto": 0.5, "mediana": 2,
             "unidade": "€", "problemas": [], "sinais": [], "local": "", "km": None, "fonte": "CustoJusto", "url": ""}
        m = avisos.montar_mensagens([a] * 20, [], "telegram", limite=3800)
        self.assertGreater(len(m), 1)
        self.assertTrue(all(len(x) <= 3800 for x in m))


class CustoJustoEndereco(unittest.TestCase):
    def test_endereco(self):
        self.assertEqual(custojusto.endereco("moto4 suzuki"), "https://www.custojusto.pt/portugal/q/moto4%20suzuki")
        self.assertEqual(custojusto.endereco("suzuki", "veiculos/motos/moto-4-quad", 2),
                         "https://www.custojusto.pt/portugal/veiculos/motos/moto-4-quad/q/suzuki?o=2")


class CustoJustoCategoria(unittest.TestCase):
    def test_destaques_de_outras_categorias_ficam_de_fora(self):
        cat = "veiculos/motos/moto-4-quad"
        self.assertTrue(custojusto.da_categoria({"categoria": "veiculos motos moto 4 quad"}, cat))
        self.assertFalse(custojusto.da_categoria({"categoria": "veiculos carros usados sedan"}, cat))
        self.assertFalse(custojusto.da_categoria({"categoria": "veiculos motos scooter"}, cat))
        self.assertTrue(custojusto.da_categoria({"categoria": "veiculos carros usados"}, ""))


class Fontes(unittest.TestCase):
    def test_custojusto(self):
        nd = {"props": {"pageProps": {"listItems": [
            {"listID": 1, "title": "Clio 1.5 dCi", "price": "6.900 €", "url": "/tomar/carros/clio-1", "municipality": "Tomar"},
            {"listID": 2, "title": "Clio 0.9", "price": 5500, "url": "https://www.custojusto.pt/x", "location": {"region": "Santarém"}},
            # Formato real observado em 2026-11:
            {"listID": "3", "title": "Moradia", "price": 125000, "params": {"size": "1.260m²"},
             "url": "https://www.custojusto.pt/castelo-branco/imobiliario/moradias/x-3",
             "locationNames": {"county": "Penela", "parish": "Ansião"}},
        ]}}}
        html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script></html>'
        r = custojusto.extrair(html)
        self.assertEqual([a["preco"] for a in r], [6900, 5500, 125000])
        self.assertTrue(r[0]["url"].startswith("https://www.custojusto.pt/tomar"))
        self.assertEqual(r[1]["distrito"], "Santarém")
        self.assertEqual((r[2]["cidade"], r[2]["distrito"], r[2]["area"]), ("Penela", "castelo branco", 1260))
        local = LOC.resolver(r[2]["cidade"], r[2]["distrito"])
        self.assertEqual(local["concelho"], "Penela")


CSV_DRIVE = ("\ufeff" "origem;especialidade;subcategoria;titulo;preco;preco\\_num;negociavel;distrito;concelho;localidade;"
             "marca;modelo;ano;km;combustivel;estado;tipologia;area\\_m2;detalhes;profissional;publicado;atualizado;link;descarregado\\_em\n"
             "OLX;Carros;Nissan;Marta Ferreira Ferreira;1.500 €;1500,00;;Braga;Penela;Rio Caldo;;Primera;;;Diesel;Usado;;;"
             "Cilindrada: 2.200;não;2026-10-20;2026-10-20;https://www.olx.pt/d/anuncio/marta-ferreira-ferreira-IDJENfU.html;2026-11-07 12:40\n"
             "OLX;Motociclos - Scooters;KTM;Ktm exc 450 , ano 2007;3.300 €;3300,00;sim;Braga;Penela;Cabeceiras;;EXC;2007;;Gasolina;Usado;;;"
             "Cilindrada: 126 - 500 cc;não;2026-10-11;2026-10-11;https://www.olx.pt/d/anuncio/ktm-exc-450-ano-2007-IDJDP4m.html;2026-11-07 12:40\n"
             "OLX;Animais De Quinta;Ovelhas;Sufollk malatas e malato;Troca;0,00;;Évora;Redondo;Redondo;;;;;;;;;;não;2026-10-18;2026-10-18;"
             "https://www.olx.pt/d/anuncio/sufollk-malatas-e-malato-IDJEvpB.html;2026-11-07 18:25\n")


class Drive(unittest.TestCase):
    def test_ler_csv(self):
        a, b = drive.ler_csv(CSV_DRIVE)  # o anúncio "Troca" (sem preço) fica de fora
        self.assertEqual(a["id"], "drive-IDJENfU")
        self.assertEqual(a["preco"], 1500)
        self.assertEqual(a["titulo"], "Marta Ferreira Ferreira (Nissan Primera)")  # marca/modelo que faltavam
        self.assertEqual((a["cidade"], a["distrito"], a["publicado"]), ("Penela", "Braga", "2026-10-20"))
        self.assertEqual(b["titulo"], "Ktm exc 450 , ano 2007")  # já tinha marca e modelo
        self.assertIn("negociavel", b["descricao"])
        self.assertEqual(b["url"], "https://www.olx.pt/d/anuncio/ktm-exc-450-ano-2007-IDJDP4m.html")

    def test_pesquisa(self):
        a, b = drive.ler_csv(CSV_DRIVE)
        p = drive.palavras_pesquisa("moradia venda")
        self.assertEqual(p, ["moradia"])
        self.assertTrue(drive.corresponde(a, drive.palavras_pesquisa("nissan")))
        self.assertFalse(drive.corresponde(b, drive.palavras_pesquisa("nissan")))
        self.assertTrue(drive.corresponde(b, []))

    def test_procurar_sem_familias_ou_sem_chave(self):
        self.assertEqual(list(drive.procurar(None, "ktm", familias=[])), [])
        import os
        antes = os.environ.pop("GOOGLE_DRIVE_CHAVE", None)
        try:
            self.assertEqual(list(drive.procurar(None, "ktm", familias=["carros"])), [])
        finally:
            if antes is not None:
                os.environ["GOOGLE_DRIVE_CHAVE"] = antes

    def test_procurar_usa_familias(self):
        import os
        drive._linhas.clear()
        drive._linhas["carros"] = drive.ler_csv(CSV_DRIVE)
        os.environ["GOOGLE_DRIVE_CHAVE"] = "{}"
        try:
            r = list(drive.procurar(None, "nissan", familias=["carros"]))
        finally:
            del os.environ["GOOGLE_DRIVE_CHAVE"]
            drive._linhas.clear()
        self.assertEqual([x["id"] for x in r], ["drive-IDJENfU"])

    def test_fonte_ligada_no_ciclo(self):
        chamado = {}
        def falsa(sessao, pesquisa, familias=None):
            chamado["familias"] = familias
            return iter(drive.ler_csv(CSV_DRIVE)[:1])
        p = {"nome": "Carro", "pesquisa": "nissan", "fontes": ["drive"], "familias_drive": ["carros"]}
        r = cacador.buscar_anuncios(None, p, {"drive": falsa}, pausa=0)
        self.assertEqual(chamado["familias"], ["carros"])
        self.assertEqual(r[0]["fonte"], "OLX (Drive)")

    def test_regras_tem_familias(self):
        r = next(x for x in REGRAS["procura"] if x["chave"] == "familias_drive")
        valores = {o["valor"] for o in r["opcoes"]}
        for m in REGRAS["modelos"].values():
            self.assertIn("drive", m["fontes"])
            self.assertTrue(set(m["familias_drive"]) <= valores)


if __name__ == "__main__":
    unittest.main()


class TestDriveOrigem(unittest.TestCase):
    def test_origem_dá_o_nome_da_fonte(self):
        from bot.fontes import drive
        base = {"titulo": "Lenovo M920q", "preco_num": "120,00", "especialidade": "Computadores"}
        sv = drive.converter({**base, "origem": "Standvirtual", "link": "https://www.standvirtual.com/carros/anuncio/x-ID8Q1wmc.html"})
        mp = drive.converter({**base, "origem": "Marketplace", "link": "https://www.facebook.com/marketplace/item/954178567388568"})
        olx = drive.converter({**base, "origem": "OLX", "link": "https://www.olx.pt/d/anuncio/x-IDJHZFn.html"})
        self.assertEqual(sv["fonte"], "Standvirtual (Drive)")
        self.assertEqual(mp["fonte"], "Marketplace (Drive)")
        self.assertEqual(olx["fonte"], "OLX (Drive)")
        self.assertEqual(olx["id"], "drive-IDJHZFn")
        self.assertTrue(mp["id"].startswith("drive-marketplace-"))
