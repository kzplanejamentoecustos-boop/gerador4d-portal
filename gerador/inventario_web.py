"""Inventário de DXF em JSON (para a tela "Gerar 3D" do portal): agrupa o que existe no desenho em GRUPOS que o usuário
classifica ("isto é estaca", "isto é viga"...). Cada grupo vira depois uma regra do arquivo de leitura do ler_dxf.py.

Grupos: blocos (por nome), círculos (por camada e diâmetro), polilinhas fechadas (por camada), hachuras (por camada),
linhas/polilinhas abertas (por camada). Também a unidade declarada ($INSUNITS) e o centro do desenho (para recentralizar).
Uso: python -E inventario_web.py saida.json [--todos] arq1.dxf [arq2.dxf ...]   (--todos: sem o corte de 80 grupos, para somar lotes)
"""
import sys, json, re, collections
import ezdxf

UNID = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}
saida, arqs = sys.argv[1], [a for a in sys.argv[2:] if a != "--todos"]
TODOS = "--todos" in sys.argv[2:]
res = {"arquivos": [], "grupos": []}
G = {}   # chave -> grupo (somado entre arquivos)

def g(chave, base):
    if chave not in G: G[chave] = {**base, "chave": chave, "n": 0, "arquivos": []}
    return G[chave]

for arq in arqs:
    try:
        try: doc = ezdxf.readfile(arq)
        except Exception:   # DXF com defeitos: tenta o modo de recuperação do ezdxf
            from ezdxf import recover
            doc, _ = recover.readfile(arq)
        msp = doc.modelspace()
        un = UNID.get(doc.units, "")
    except Exception as erro:   # um arquivo ruim não derruba o lote
        res["arquivos"].append({"arquivo": arq.split("/")[-1], "erro": f"{type(erro).__name__}: {erro}"[:200]}); continue
    nome_arq = arq.split("/")[-1]; xs, ys = [], []; n_ent = 0
    for e in msp:
      n_ent += 1
      try:
        t = e.dxftype(); cam = e.dxf.layer
        # extensão do desenho pelos pontos simples (rápido; o bbox do ezdxf explode cada bloco)
        if t in ("INSERT", "CIRCLE", "ARC"): p = e.dxf.insert if t == "INSERT" else e.dxf.center; xs.append(p.x); ys.append(p.y)
        elif t == "LINE": xs += [e.dxf.start.x, e.dxf.end.x]; ys += [e.dxf.start.y, e.dxf.end.y]
        elif t == "LWPOLYLINE":
            for v in e.get_points("xy"): xs.append(v[0]); ys.append(v[1])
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
      except Exception:   # entidade com defeito: pula
        continue
    if xs:
        xs.sort(); ys.sort(); k = len(xs) // 200   # corta 0,5% de cada ponta (pontos soltos longe do desenho)
        x0, x1, y0, y1 = xs[k], xs[-1 - k], ys[k], ys[-1 - k]
        centro, tam = [round((x0 + x1) / 2, 3), round((y0 + y1) / 2, 3)], [round(x1 - x0, 3), round(y1 - y0, 3)]
    else: centro, tam = [0, 0], [0, 0]
    res["arquivos"].append({"arquivo": nome_arq, "unidade": un, "insunits": doc.units, "centro": centro, "tamanho": tam, "entidades": n_ent})

for x in G.values():
    if "camadas" in x: x["camadas"] = [c for c, _ in x["camadas"].most_common(3)]
# os mais numerosos primeiro; círculos do mesmo diâmetro e blocos com atributo (prováveis peças com código) sobem
#   (blocos anônimos "*U.." — cotas, carimbos, blocos dinâmicos — vão para o fim)
ordem = sorted(G.values(), key=lambda x: (str(x.get("bloco", "")).startswith("*"), -(x["n"] + (1000 if x.get("comAtributo") else 0))))
res["grupos"] = ordem if TODOS else ordem[:80]
res["total_grupos"] = len(G)
open(saida, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False))
print(f"{len(arqs)} arquivo(s) · {len(G)} grupos no desenho")
