"""Leitor DXF/DWG -> PACOTE DA OBRA, guiado por um ARQUIVO DE LEITURA (JSON) com perfis de regras.

O desenho em CAD não diz o que cada entidade é (camadas "1", "252", blocos sem padrão...). O arquivo de leitura diz:
- quais arquivos ler, em que unidade e como amarrar ao sistema local da obra (pontos conhecidos -> similaridade por mínimos quadrados);
- REGRAS: que entidade (bloco, círculo, polilinha fechada, hachura, linha) em que camada/bloco vira que tipo de elemento,
  de onde sai o código (atributo do bloco, texto próximo, sequência), que forma 3D ganha (cilindro, extrusão, faixa) e com que cotas.
Regras comuns por mercado ficam em conversores/dxf/perfis/*.json e são reaproveitadas por obra ("perfis": [...]).

DWG: convertido para DXF pelo ODA File Converter (gratuito), se instalado; sem ele, use DXF.

Uso: python -E ler_dxf.py <leitura.json> [--saida obra.json] [--relatorio relatorio.json]
"""
import sys, json, re, math, argparse, pathlib, datetime, collections, csv
import ezdxf
from ezdxf import path as zpath

ap = argparse.ArgumentParser(); ap.add_argument("leitura"); ap.add_argument("--saida"); ap.add_argument("--relatorio")
a = ap.parse_args()
f_leit = pathlib.Path(a.leitura); base = f_leit.parent
L = json.loads(f_leit.read_text(encoding="utf-8"))
aqui = pathlib.Path(__file__).resolve().parent

# ---------- perfis (regras reaproveitáveis) ----------
regras, tipos = [], {}
for nome in L.get("perfis", []):
    P = json.loads((aqui / "perfis" / f"{nome}.json").read_text(encoding="utf-8"))
    regras += P.get("regras", []); tipos.update(P.get("tipos", {}))
regras += L.get("regras", []); tipos.update(L.get("tipos", {}))
REGRA = {r["id"]: r for r in regras}

UNID = {"mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0}

def abrir(arq):
    if arq.suffix.lower() == ".dwg":
        from ezdxf.addons import odafc
        if not odafc.is_installed():
            sys.exit(f"ERRO: {arq.name} é DWG e o ODA File Converter não está instalado. Instale-o (gratuito, opendesign.com) ou salve o arquivo como DXF.")
        return odafc.readfile(str(arq))
    try: return ezdxf.readfile(str(arq))
    except Exception:   # DXF com defeitos: modo de recuperação do ezdxf
        from ezdxf import recover
        return recover.readfile(str(arq))[0]

def texto(e):
    return (e.plain_text() if e.dxftype() == "MTEXT" else e.dxf.text).strip()

# ---------- amarração: desenho (unidade do arquivo) -> sistema local da obra (m) ----------
def ajuste(pares, esc=1.0):
    """Similaridade (escala+giro+translação) por mínimos quadrados: [(x_des, y_des), (x_loc, y_loc)] -> f, resíduos."""
    S = [p[0] for p in pares]; D = [p[1] for p in pares]
    sx, sy = sum(p[0] for p in S) / len(S), sum(p[1] for p in S) / len(S)
    dx, dy = sum(p[0] for p in D) / len(D), sum(p[1] for p in D) / len(D)
    if len(pares) == 1: A, B = esc, 0.0
    else:
        den = sum((s[0] - sx) ** 2 + (s[1] - sy) ** 2 for s in S)
        A = sum((s[0] - sx) * (d[0] - dx) + (s[1] - sy) * (d[1] - dy) for s, d in zip(S, D)) / den
        B = sum((s[0] - sx) * (d[1] - dy) - (s[1] - sy) * (d[0] - dx) for s, d in zip(S, D)) / den
    f = lambda x, y: (A * (x - sx) - B * (y - sy) + dx, B * (x - sx) + A * (y - sy) + dy)
    res = [math.hypot(f(*s)[0] - d[0], f(*s)[1] - d[1]) for s, d in zip(S, D)]
    return f, {"escala": round(math.hypot(A, B), 6), "giro_graus": round(math.degrees(math.atan2(B, A)), 4), "residuo_max_m": round(max(res), 3) if res else None, "n": len(pares)}

# ---------- código do elemento ----------
CACHE_COD = {}
def codigo_de(e, regra, textos):
    k = (id(e), regra["id"])
    if k not in CACHE_COD: CACHE_COD[k] = _codigo_de(e, regra, textos)
    return CACHE_COD[k]
def _codigo_de(e, regra, textos):
    c = regra.get("codigo", {"de": "sequencia"}); de = c.get("de")
    if de == "atributo" and e.dxftype() == "INSERT":
        ats = list(e.attribs)
        if "tag" in c: ats = [t for t in ats if t.dxf.tag.upper() == c["tag"].upper()]
        else: ats = ats[c.get("indice", 0):c.get("indice", 0) + 1]
        return ats[0].dxf.text.strip() if ats and ats[0].dxf.text.strip() else None
    if de == "texto":   # texto que casa com a regex: o mais próximo (raio em unidades do desenho) ou na mesma faixa horizontal do polígono
        x, y = ponto(e); rx = re.compile(c.get("regex", r".+")); raio = c.get("raio", 2.0)
        if c.get("modo") == "mesmaAltura":
            pts = contorno(e) or [(x, y)]; y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
            cand = [(abs(tx - x), s) for s, tx, ty in textos if rx.fullmatch(s) and y0 <= ty <= y1]
        else:
            cand = [k for k in ((math.hypot(tx - x, ty - y), s) for s, tx, ty in textos if rx.fullmatch(s)) if k[0] <= raio]
        return min(cand)[1] if cand else None
    return None

def ponto(e):
    t = e.dxftype()
    if t == "INSERT": return e.dxf.insert.x, e.dxf.insert.y
    if t == "CIRCLE": return e.dxf.center.x, e.dxf.center.y
    pts = contorno(e)
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else (0, 0)

def contorno(e, tol=0.05):
    try:
        if e.dxftype() == "HATCH":
            ps = list(zpath.from_hatch(e)); ps = max(ps, key=lambda p: len(list(p.flattening(tol)))) if ps else None
            return [(v.x, v.y) for v in ps.flattening(tol)] if ps else []
        return [(v.x, v.y) for v in zpath.make_path(e).flattening(tol)]
    except Exception:
        return []

def casa(e, r):
    if r.get("entidade") and e.dxftype() not in (r["entidade"] if isinstance(r["entidade"], list) else [r["entidade"]]): return False
    if r.get("camada") and not re.fullmatch(r["camada"], e.dxf.layer, re.I): return False
    if r.get("bloco") and not (e.dxftype() == "INSERT" and re.fullmatch(r["bloco"], e.dxf.name, re.I)): return False
    if r.get("exigeAtributo") and not (e.dxftype() == "INSERT" and e.attribs): return False
    if r.get("diametro") and e.dxftype() == "CIRCLE":
        d = 2 * e.dxf.radius * ESC; lo, hi = r["diametro"]
        if not lo <= d <= hi: return False
    if r.get("fechada") and ((e.dxftype() == "LWPOLYLINE" and not e.closed) or (e.dxftype() == "POLYLINE" and not e.is_closed)): return False
    if any(k in r for k in ("largura", "altura", "vertices")):   # filtros de tamanho (m) e nº de vértices
        pts = contorno(e)
        if not pts: return False
        if "vertices" in r and ((e.dxftype() == "LWPOLYLINE" and len(e) != r["vertices"]) or (e.dxftype() == "POLYLINE" and len(e.vertices) != r["vertices"])): return False
        w = (max(p[0] for p in pts) - min(p[0] for p in pts)) * ESC; h = (max(p[1] for p in pts) - min(p[1] for p in pts)) * ESC
        if "largura" in r and not r["largura"][0] <= w <= r["largura"][1]: return False
        if "altura" in r and not r["altura"][0] <= h <= r["altura"][1]: return False
    return True

# ---------- cotas por tabela (opcional): codigo;z0;z1[;...] ----------
TAB = {}
for t in L.get("tabelasCotas", []):
    with open(base / t["arquivo"], encoding="utf-8-sig") as fh:
        for lin in csv.DictReader(fh, delimiter=t.get("separador", ";")):
            vals = {}
            for k, v in lin.items():
                if k == t.get("colunaCodigo", "codigo") or v in (None, ""): continue
                try: vals[k] = float(str(v).strip().replace(".", "").replace(",", ".") if "," in str(v) else str(v).strip())
                except ValueError: pass   # coluna de texto (ex.: observação)
            TAB[(t.get("prefixo", "") + lin[t.get("colunaCodigo", "codigo")]).strip()] = vals

elementos, camadas, rel = [], {}, {"arquivos": []}
ids = set()
# numeração das peças sem código: contínua entre os arquivos (e entre lotes, pelo "sequenciaInicio" da leitura)
SEQ = collections.Counter(L.get("sequenciaInicio", {}))
for arqc in L["arquivos"]:
    arq = base / arqc["arquivo"]; doc = abrir(arq); msp = doc.modelspace()
    ESC = UNID[arqc.get("unidade", "m")]
    textos = [(texto(t), t.dxf.insert.x, t.dxf.insert.y) for t in msp.query("TEXT MTEXT")]
    rs = [REGRA[i] for i in arqc["regras"]]
    achados = collections.defaultdict(list)
    for e in msp:
        for r in rs:
            if casa(e, r): achados[r["id"]].append(e); break
    # amarração: pontos conhecidos por código de elemento e/ou por coordenada do desenho
    am = arqc.get("amarracao", {}); pares = []
    pos_cod = {}
    for rid, es in achados.items():
        for e in es:
            c = codigo_de(e, REGRA[rid], textos)
            if c: pos_cod[REGRA[rid].get("idPrefixo", "") + c] = ponto(e)
    for p in am.get("pontos", []):
        des = tuple(p["desenho"]) if "desenho" in p else pos_cod.get(p["codigo"])
        if des is None: sys.exit(f"ERRO: ponto de amarração {p.get('codigo')} não encontrado em {arq.name}")
        pares.append((des, tuple(p["local"])))
    if pares: tr, inf_am = ajuste(pares, ESC)
    else:
        dx, dy = am.get("deslocamento", [0, 0]); tr = lambda x, y: (x * ESC + dx, y * ESC + dy); inf_am = {"escala": ESC, "deslocamento": [dx, dy], "n": 0}
    r_arq = {"arquivo": arq.name, "amarracao": inf_am, "regras": {}}
    for rid, es in achados.items():
        r = REGRA[rid]; n_ok = 0; sem_cod = 0
        for e in es:
            c = codigo_de(e, r, textos)
            if c is None:
                if r.get("codigo", {}).get("de", "sequencia") != "sequencia": sem_cod += 1; continue
                SEQ[rid] += 1; c = f"{r.get('sequenciaPrefixo', rid)}-{SEQ[rid]:03d}"
            eid = r.get("idPrefixo", "") + c
            if eid in ids: r_arq.setdefault("repetidos", []).append(eid); continue
            ids.add(eid)
            fm = r["forma"]; cot = {**{k: fm[k] for k in ("z0", "z1") if k in fm}, **TAB.get(eid, {})}
            fonte_cota = "extraido" if eid in TAB else fm.get("fonteCotas", "decisao")
            geo = []
            if fm["f"] == "cil":
                x, y = tr(*ponto(e)); d = fm.get("diametro") or (2 * e.dxf.radius * ESC if e.dxftype() == "CIRCLE" else 1.0)
                val = lambda k: (cot.get(k, fm.get(k)) if isinstance(k, str) else k)   # cota da tabela; senão o padrão do perfil
                for trecho in fm.get("trechos", [{"z0": "z0", "z1": "z1", "diametro": d}]):
                    z0, z1 = val(trecho["z0"]), val(trecho["z1"])
                    if z0 is None or z1 is None: continue
                    g = {"f": "cil", "c": [round(x, 3), round(y, 3)], "r": round(trecho.get("diametro", d) / 2, 3), "z0": z0, "z1": z1}
                    if trecho.get("cor"): g["cor"] = trecho["cor"]
                    geo.append(g)
            elif fm["f"] in ("ext", "faixa") and not ("z0" in cot and "z1" in cot):
                r_arq.setdefault("semCota", []).append(eid); continue
            elif fm["f"] == "ext":
                pts = [tr(*p) for p in contorno(e)]
                if len(pts) >= 3: geo.append({"f": "ext", "pts": [[round(x, 3), round(y, 3)] for x, y in pts], "z0": cot["z0"], "z1": cot["z1"]})
            elif fm["f"] == "faixa":   # linha/polilinha com largura (viga, via, tubo em planta): um retângulo por segmento
                pts = [tr(*p) for p in contorno(e)]; w = fm["largura"] / 2
                for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                    l = math.hypot(x2 - x1, y2 - y1)
                    if l < 1e-6: continue
                    nx, ny = -(y2 - y1) / l * w, (x2 - x1) / l * w
                    geo.append({"f": "ext", "pts": [[round(x1 + nx, 3), round(y1 + ny, 3)], [round(x2 + nx, 3), round(y2 + ny, 3)], [round(x2 - nx, 3), round(y2 - ny, 3)], [round(x1 - nx, 3), round(y1 - ny, 3)]], "z0": cot["z0"], "z1": cot["z1"]})
            if not geo: continue
            x0, y0 = ponto(e)
            info = [["Código no projeto", c, "extraido"], [r.get("rotuloTipo", "Tipo"), tipos.get(r["tipo"], {}).get("nome", r["tipo"]), "extraido"]]
            if "z1" in cot: info.append(["Topo", f"EL {cot['z1']:+.2f} m".replace(".", ","), fonte_cota])
            if "z0" in cot: info.append(["Base / pé", f"EL {cot['z0']:+.2f} m".replace(".", ","), fonte_cota])
            info += [[k, v, f] for k, v, f in r.get("info", [])]
            info += [["Origem no desenho", f"{e.dxftype()}{' «' + e.dxf.name + '»' if e.dxftype() == 'INSERT' else ''} na camada «{e.dxf.layer}»", "extraido"],
                     ["Documento", arq.stem, "extraido"]]
            cam = r.get("camada3d") or tipos.get(r["tipo"], {}).get("camada") or r["tipo"]
            camadas.setdefault(cam, {"id": cam, "nome": cam, "chave": r.get("chave", arqc.get("disciplina", "Projeto")), "visivel": True})
            el = {"id": eid, "nome": f"{r.get('nomeElemento', tipos.get(r['tipo'], {}).get('nome', r['tipo']))} {c}", "tipo": r["tipo"], "camada": cam, "geo": geo, "info": info,
                  "docs": [arq.stem] + [d for d in r.get("docs", []) + arqc.get("docs", []) if d != arq.stem]}
            if r.get("grupoDe") == "linha": el["grupo"] = re.sub(r"^\d+-", "", c)
            elif r.get("grupoDe") == "prefixo": el["grupo"] = c.split("-")[0]
            elementos.append(el); n_ok += 1
        r_arq["regras"][rid] = {"encontrados": len(es), "elementos": n_ok, "semCodigo": sem_cod}
    rel["arquivos"].append(r_arq)

usados = {e["tipo"] for e in elementos}
pac = {"formato": "pacote-obra-4d", "versao": 1,
       "obra": {**L.get("obra", {}), "geradoEm": datetime.datetime.now().isoformat(timespec="seconds"),
                "fonte": "Leitor DXF/DWG do Gerador 4D — " + ", ".join(x["arquivo"] for x in rel["arquivos"])},
       "referencia": L.get("referencia", {}), "camadas": list(camadas.values()),
       "tipos": {k: v for k, v in tipos.items() if k in usados}, "elementos": elementos}
saida = pathlib.Path(a.saida) if a.saida else base / "obra.json"
saida.write_text(json.dumps(pac, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
rel["sequenciaFim"] = dict(SEQ)
if a.relatorio: pathlib.Path(a.relatorio).write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{saida}: {len(elementos)} elementos")
for r in rel["arquivos"]:
    print(f"  {r['arquivo']}: amarração {r['amarracao']}")
    for k, v in r["regras"].items(): print(f"    {k}: {v}")
    if r.get("repetidos"): print(f"    repetidos (ignorados): {len(r['repetidos'])}")
