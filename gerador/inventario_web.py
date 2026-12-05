"""Inventário de DXF em JSON (para a tela "Gerar 3D" do portal): agrupa o que existe no desenho em GRUPOS que o usuário
classifica ("isto é estaca", "isto é viga"...). Cada grupo vira depois uma regra do arquivo de leitura do ler_dxf.py.

Grupos: blocos (por nome), círculos (por camada e diâmetro), polilinhas fechadas (por camada), hachuras (por camada),
linhas/polilinhas abertas (por camada). Também a unidade declarada ($INSUNITS) e o centro do desenho (para recentralizar).
Uso: python -E inventario_web.py saida.json arq1.dxf [arq2.dxf ...]
"""
import sys, json, re, collections
import ezdxf
from ezdxf import bbox

UNID = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}
saida, arqs = sys.argv[1], sys.argv[2:]
res = {"arquivos": [], "grupos": []}
G = {}   # chave -> grupo (somado entre arquivos)

def g(chave, base):
    if chave not in G: G[chave] = {**base, "chave": chave, "n": 0, "arquivos": []}
    return G[chave]

for arq in arqs:
    doc = ezdxf.readfile(arq); msp = doc.modelspace()
    un = UNID.get(doc.units, "")
    ext = bbox.extents(msp, fast=True)
    centro = [round((ext.extmin.x + ext.extmax.x) / 2, 3), round((ext.extmin.y + ext.extmax.y) / 2, 3)] if ext.has_data else [0, 0]
    tam = [round(ext.size.x, 3), round(ext.size.y, 3)] if ext.has_data else [0, 0]
    res["arquivos"].append({"arquivo": arq.split("/")[-1], "unidade": un, "insunits": doc.units, "centro": centro, "tamanho": tam, "entidades": len(msp)})
    nome_arq = arq.split("/")[-1]
    for e in msp:
        t = e.dxftype(); cam = e.dxf.layer
        if t == "INSERT":
            x = g("bloco|" + e.dxf.name, {"tipoGrupo": "bloco", "bloco": e.dxf.name, "camadas": collections.Counter(), "comAtributo": 0, "exemplos": []})
            x["camadas"][cam] += 1
            if e.attribs:
                x["comAtributo"] += 1
                if len(x["exemplos"]) < 6:
                    v = e.attribs[0].dxf.text.strip()
                    if v and v not in x["exemplos"]: x["exemplos"].append(v)
        elif t == "CIRCLE":
            d = round(2 * e.dxf.radius, 4)
            x = g(f"circulo|{cam}|{d}", {"tipoGrupo": "circulo", "camada": cam, "diametro": d})
        elif t in ("LWPOLYLINE", "POLYLINE") and (e.closed if t == "LWPOLYLINE" else e.is_closed):
            x = g("fechada|" + cam, {"tipoGrupo": "fechada", "camada": cam})
        elif t == "HATCH":
            x = g("hachura|" + cam, {"tipoGrupo": "hachura", "camada": cam})
        elif t in ("LINE", "LWPOLYLINE", "POLYLINE", "ARC"):
            x = g("linha|" + cam, {"tipoGrupo": "linha", "camada": cam})
        else:
            continue
        x["n"] += 1
        if nome_arq not in x["arquivos"]: x["arquivos"].append(nome_arq)

for x in G.values():
    if "camadas" in x: x["camadas"] = [c for c, _ in x["camadas"].most_common(3)]
# os mais numerosos primeiro; círculos do mesmo diâmetro e blocos com atributo (prováveis peças com código) sobem
#   (blocos anônimos "*U.." — cotas, carimbos, blocos dinâmicos — vão para o fim)
ordem = sorted(G.values(), key=lambda x: (str(x.get("bloco", "")).startswith("*"), -(x["n"] + (1000 if x.get("comAtributo") else 0))))
res["grupos"] = ordem[:80]
res["total_grupos"] = len(G)
open(saida, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False))
print(f"{len(arqs)} arquivo(s) · {len(G)} grupos no desenho")
