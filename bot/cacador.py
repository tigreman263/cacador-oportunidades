"""Uma verificação completa: lê config e regras, percorre as fontes, atualiza o mercado,
classifica os anúncios, grava docs/dados.json e estado/estado.json e devolve os alertas novos."""
import json
import logging
import time
from pathlib import Path

from . import analise as A
from .zonas import Localidades, dentro_da_zona

log = logging.getLogger(__name__)
RAIZ = Path(__file__).resolve().parent.parent


def ler_json(caminho: Path, defeito):
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defeito


def gravar_json(caminho: Path, dados, compacto=False):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(dados, ensure_ascii=False, separators=(",", ":")) if compacto \
        else json.dumps(dados, ensure_ascii=False, indent=1)
    caminho.write_text(texto + "\n", encoding="utf-8")


def buscar_anuncios(sessao, p: dict, fontes: dict, pausa: float = 2.0) -> list:
    vistos, res = set(), []
    for nome in p.get("fontes") or ["custojusto"]:
        f = fontes.get(nome)
        if not f:
            continue
        try:
            if nome == "autouncle" and (p.get("tipo") or "outro") not in ("carro", "outro"):
                continue  # o AutoUncle só tem carros
            extra = ({"categoria": p.get("categoria") or ""} if nome == "custojusto"
                     else {"tipo_carro": p.get("categoria_autouncle") or "", "preco_max": p.get("preco_max")} if nome == "autouncle"
                     else {"familias": p.get("familias_drive") or []} if nome == "drive"
                     else {})
            for a in f(sessao, p["pesquisa"], **extra):
                if a["id"] not in vistos:
                    vistos.add(a["id"])
                    res.append(a)
        except Exception as e:
            log.warning("%s falhou em '%s': %s", nome, p.get("nome"), e)
        if nome != "drive":  # o Drive não é um site: não precisa de pausa
            time.sleep(pausa)
    return res


def processar(config, regras, dados, estado, loc, anuncios_por_procura: dict, agora: float):
    """Parte "pura" (sem rede), fácil de testar. Altera dados/estado e devolve (boas, rever) novas para alertar."""
    geral, sinais = A.regras_efetivas(regras, config)
    procuras = [p for p in config.get("procuras") or [] if p.get("ativa") is not False and p.get("pesquisa")]
    chaves_ativas = {A.chave_procura(p) for p in procuras}
    anuncios = dados.setdefault("anuncios", {})
    # Botão "Limpar a lista" da página: apaga as descobertas antigas (uma vez por pedido).
    # Não mexe nos alertas já enviados, por isso o Telegram não repete os mesmos anúncios.
    pedido = config.get("limpar_descobertas") or 0
    if pedido > (dados.get("limpo_em") or 0):
        for i in [i for i, r in anuncios.items() if (r.get("ultimo") or 0) <= pedido]:
            del anuncios[i]
        dados["limpo_em"] = pedido
    mercado_out, amostras_out = {}, {}
    amostras_todas = estado.setdefault("amostras", {})
    alertados = estado.setdefault("alertados", {})
    boas, rever = [], []

    for p in procuras:
        chave, unidade = A.chave_procura(p), A.unidade_de(p)
        amostras = amostras_todas.setdefault(chave, {})
        zona = p.get("zona") or {"modo": "pais"}
        zk = A.chave_zona(zona)
        candidatos = []
        for a in anuncios_por_procura.get(chave, []):
            info = A.avaliar_texto(a, p, sinais)
            valor = A.valor_comparavel(a, p) if info else None
            if valor is None:
                continue
            local = loc.resolver(a.get("cidade"), a.get("distrito"), a.get("lat"), a.get("lon")) if loc else None
            na_zona, km = dentro_da_zona(zona, local)
            anterior = amostras.get(a["id"]) or {}
            amostras[a["id"]] = {"v": round(valor, 2), "g": info["grupo"], "t": agora, "u": unidade,
                                 "p": bool(info["problemas"]), "preco": a["preco"],
                                 "max": max(a["preco"], anterior.get("max") or 0),
                                 "z": zk if na_zona else None,
                                 "titulo": (a.get("titulo") or "")[:120], "fonte": a.get("fonte"),
                                 "url": a.get("url")}
            if na_zona and (not p.get("preco_max") or a["preco"] <= p["preco_max"]):
                candidatos.append((a, info, valor, local, km))

        A.podar_amostras(amostras, agora)
        # Para o preço normal só contam anúncios que a procura podia mostrar: da zona escolhida
        # e até ao preço máximo (com folga, para não perder pechinchas de coisas que valem mais).
        validas = A.amostras_da_procura(amostras, zk, p.get("preco_max"), geral.get("folga_preco_max"))
        conj, fora = A.limpar_fora_do_normal(A.conjuntos_mercado(validas, unidade), geral.get("fora_do_normal"))
        nome = p.get("nome") or "Sem nome"
        mercado_out[nome] = A.resumo_mercado(conj, unidade, fora)
        amostras_out[nome] = lista_amostras(validas, unidade, fora)

        for a, info, valor, local, km in candidatos:
            mediana, n = A.referencia(conj, info["grupo"], a["id"], geral["minimo_amostras"])
            categoria, desconto = A.classificar(info, valor, mediana, geral, p) if mediana else (None, 0)
            antigo = anuncios.get(a["id"])
            if not categoria:
                anuncios.pop(a["id"], None)  # deixou de ser oportunidade
                continue
            maximo = amostras[a["id"]]["max"]
            reg = {
                "procura": p.get("nome"), "procura_id": chave, "tipo": p.get("tipo") or "outro",
                "categoria": categoria, "titulo": a["titulo"], "preco": a["preco"],
                "preco_antes": maximo if maximo > a["preco"] else None,
                "desconto": round(desconto, 3), "mediana": round(mediana, 2), "unidade": unidade,
                "valor": round(valor, 2), "area": a.get("area"), "amostras": n, "grupo": info["grupo"],
                "sinais": info["sinais"], "problemas": info["problemas"], "fonte": a["fonte"],
                "local": (local or {}).get("nome") or a.get("cidade"), "url": a.get("url"),
                "primeiro": (antigo or {}).get("primeiro", agora), "ultimo": agora, "km": km,
                "publicado": a.get("publicado"),
            }
            anuncios[a["id"]] = reg
            ja = alertados.get(a["id"])
            if ja is None or a["preco"] < ja["preco"]:
                if categoria == "boa":
                    boas.append(reg)
                elif geral["alertar_com_problemas"]:
                    rever.append(reg)
                alertados[a["id"]] = {"preco": a["preco"], "t": agora}

    # Limpeza: procuras apagadas/pausadas e anúncios antigos (provavelmente vendidos).
    limite = float(geral["dias_na_listagem"]) * A.DIA
    for i in list(anuncios):
        r = anuncios[i]
        if r.get("procura_id") not in chaves_ativas or agora - r.get("primeiro", agora) > limite:
            del anuncios[i]
    for k in list(amostras_todas):
        if k not in chaves_ativas and not any(agora - s["t"] <= A.DIAS_MERCADO * A.DIA for s in amostras_todas[k].values()):
            del amostras_todas[k]
    for i in list(alertados):
        if agora - alertados[i]["t"] > A.DIAS_MERCADO * A.DIA:
            del alertados[i]

    dados["mercado"] = mercado_out
    dados["amostras_mercado"] = amostras_out
    dados["atualizado"] = agora
    return boas, rever


def lista_amostras(amostras: dict, unidade: str, fora: dict) -> list:
    """Os anúncios que o bot usa para o preço normal, para a página mostrar de onde vem o número."""
    fora_ids = set().union(*fora.values()) if fora else set()
    lista = []
    for i, s in amostras.items():
        if s.get("u") != unidade:
            continue
        motivo = "com problemas" if s.get("p") else "fora do normal" if i in fora_ids else None
        lista.append({"titulo": s.get("titulo"), "preco": s.get("preco"), "valor": s["v"], "grupo": s.get("g"),
                      "fonte": s.get("fonte"), "url": s.get("url"), "t": s["t"], "nao_conta": motivo})
    return sorted(lista, key=lambda x: x["valor"])


CONTAGEM = {}  # anúncios recebidos por procura na última execução (para o resumo do Telegram)
FOLGA_SEGUNDOS = 120  # o despertador pode tocar uns minutos antes ou depois da hora certa


def e_altura(geral: dict, estado: dict, agora: float) -> bool:
    """Nas execuções agendadas, só procura quando já passou o intervalo escolhido nas regras."""
    ultima = estado.get("ultima_verificacao")
    if ultima is None:
        return True
    intervalo = max(15, float(geral.get("intervalo_minutos") or 15)) * 60
    return agora - ultima >= intervalo - FOLGA_SEGUNDOS


def correr(sessao, fontes: dict, raiz: Path = RAIZ, agora: float = None, agendada: bool = False):
    """Devolve (boas, rever), ou None se for uma execução agendada e ainda não for altura."""
    agora = agora or time.time()
    config = ler_json(raiz / "config.json", {"procuras": []})
    regras = ler_json(raiz / "docs" / "regras.json", None)
    if not regras:
        raise SystemExit("Falta docs/regras.json")
    dados = ler_json(raiz / "docs" / "dados.json", {"anuncios": {}, "mercado": {}})
    estado = ler_json(raiz / "estado" / "estado.json", {"amostras": {}, "alertados": {}})
    if agendada:
        geral, _ = A.regras_efetivas(regras, config)
        if not e_altura(geral, estado, agora):
            falta = (estado["ultima_verificacao"] + float(geral.get("intervalo_minutos") or 15) * 60 - agora) / 60
            log.info("Ainda não é altura (intervalo de %s min; faltam cerca de %d min).", geral.get("intervalo_minutos"), max(1, round(falta)))
            return None

    loc_json = ler_json(raiz / "docs" / "localidades.json", None)
    loc = Localidades(loc_json) if loc_json else None
    if not loc:
        log.warning("Sem docs/localidades.json: só as procuras com 'Todo o país' vão encontrar anúncios.")

    por_procura = {}
    for p in config.get("procuras") or []:
        if p.get("ativa") is False or not p.get("pesquisa"):
            continue
        lista = buscar_anuncios(sessao, p, fontes)
        log.info("%s: %d anúncios recebidos", p.get("nome"), len(lista))
        CONTAGEM[p.get("nome") or "Sem nome"] = len(lista)
        por_procura[A.chave_procura(p)] = lista

    boas, rever = processar(config, regras, dados, estado, loc, por_procura, agora)
    estado["ultima_verificacao"] = agora
    gravar_json(raiz / "docs" / "dados.json", dados)
    gravar_json(raiz / "estado" / "estado.json", estado, compacto=True)
    log.info("Novas: %d boas, %d a rever. Na lista: %d.", len(boas), len(rever), len(dados["anuncios"]))
    return boas, rever
