"""Leitor IFC -> PACOTE DA OBRA (pacote-obra-4d v1).

Lê um ou mais arquivos IFC (IFC2x3, IFC4, IFC4x3) — por exemplo arquitetura + estrutura da mesma obra — e grava obra.json:
- cada elemento físico vira um elemento do pacote, com a geometria triangulada (malha, em metros) e a cor do próprio IFC;
- informações: classe, nome, tipo, marca (Tag), pavimento, materiais, quantitativos (Qto_*) e propriedades principais (Pset_*Common) — tudo [Extraído];
- camadas por disciplina (um arquivo = uma disciplina) e classe; grupo = pavimento;
- georreferência: IfcMapConversion (se houver) -> referencia.utm do pacote;
- cronograma: tarefas 4D do próprio IFC (IfcTask + IfcTaskTime + IfcRelAssignsToProcess), se o modelo tiver.
  O vínculo com um .xer do P6 por regras fica para a etapa 4 do Gerador.

Uso:
  python -E ler_ifc.py --nome "Nome da obra" --saida obras/x/obra.json [--propriedades "Código P6"]  arq.ifc[=Disciplina]  [arq2.ifc[=Disciplina] ...]
  (--propriedades: além das informações padrão, leva para o pacote estas propriedades — ex.: o código da atividade do P6 gravado no modelo,
   usado pela regra "propriedade" do vínculo)
  (sem "=Disciplina", a disciplina é deduzida do nome do arquivo: ARQ/Architecture, EST/Structural, HID, ELE, HVAC...)
"""
import sys, json, re, argparse, pathlib, datetime, collections
import ifcopenshell, ifcopenshell.geom, ifcopenshell.util.element as ue, ifcopenshell.util.unit as uu, ifcopenshell.util.placement as up

ap = argparse.ArgumentParser()
ap.add_argument("--nome", required=True); ap.add_argument("--subtitulo", default=""); ap.add_argument("--saida", required=True)
ap.add_argument("--cliente", default=""); ap.add_argument("--local", default="")
ap.add_argument("--propriedades", default="", help='propriedades/conjuntos do IFC a levar para o pacote, separados por vírgula (ex.: "Código P6,Etapa")')
ap.add_argument("arquivos", nargs="+")
a = ap.parse_args()
PROPS = {x.strip().lower() for x in a.propriedades.split(",") if x.strip()}

CLASSE = {  # nome em português, família (para o cronograma e os filtros) e cor padrão quando o IFC não tem estilo
    "IfcPile": ("Estacas", "fundacao", "#6b7a8f"), "IfcFooting": ("Fundações (sapatas/blocos)", "fundacao", "#92400e"),
    "IfcColumn": ("Pilares", "estrutura", "#7d8794"), "IfcBeam": ("Vigas", "estrutura", "#7fa6c9"), "IfcSlab": ("Lajes", "estrutura", "#c2b8a3"),
    "IfcWall": ("Paredes", "vedacao", "#d6d3d1"), "IfcWallStandardCase": ("Paredes", "vedacao", "#d6d3d1"), "IfcCurtainWall": ("Fachadas-cortina", "vedacao", "#9fc3dd"),
    "IfcRoof": ("Coberturas", "cobertura", "#a16a4a"), "IfcStair": ("Escadas", "estrutura", "#a8a29e"), "IfcStairFlight": ("Escadas", "estrutura", "#a8a29e"),
    "IfcRamp": ("Rampas", "estrutura", "#a8a29e"), "IfcRailing": ("Guarda-corpos", "acabamento", "#5b6168"), "IfcDoor": ("Portas", "esquadria", "#8b5e3c"),
    "IfcWindow": ("Janelas", "esquadria", "#7fb3d5"), "IfcPlate": ("Chapas", "estrutura", "#9aa4ae"), "IfcMember": ("Perfis / barras", "estrutura", "#6f7f90"),
    "IfcCovering": ("Revestimentos / forros", "acabamento", "#e8e2d6"), "IfcChimney": ("Chaminés", "vedacao", "#8a8f95"),
    "IfcDiscreteAccessory": ("Acessórios", "estrutura", "#5f7f99"), "IfcFastener": ("Fixações", "estrutura", "#5f7f99"),
    "IfcReinforcingBar": ("Armaduras", "estrutura", "#b45309"), "IfcTendon": ("Cordoalhas", "estrutura", "#b45309"),
    "IfcFurniture": ("Mobiliário", "mobiliario", "#c9b79c"), "IfcFurnishingElement": ("Mobiliário", "mobiliario", "#c9b79c"),
    "IfcBuildingElementProxy": ("Outros elementos", "outros", "#b8b2a7"), "IfcBuildingElementPart": ("Partes de elementos", "outros", "#c4b9a8"), "IfcGeographicElement": ("Paisagismo / terreno", "terreno", "#8fae6b"),
    "IfcEarthworksFill": ("Aterro", "terraplenagem", "#9c8a5c"), "IfcEarthworksCut": ("Corte", "terraplenagem", "#9c8a5c"),
    "IfcCourse": ("Camadas de pavimento", "pavimento", "#5b6168"), "IfcPavement": ("Pavimento", "pavimento", "#5b6168"),
    "IfcPipeSegment": ("Tubulações", "instalacoes", "#2f80c4"), "IfcPipeFitting": ("Conexões de tubulação", "instalacoes", "#2f80c4"),
    "IfcDuctSegment": ("Dutos", "instalacoes", "#7fb07f"), "IfcDuctFitting": ("Conexões de duto", "instalacoes", "#7fb07f"),
    "IfcCableCarrierSegment": ("Eletrocalhas", "instalacoes", "#e8a317"), "IfcFlowTerminal": ("Terminais de instalações", "instalacoes", "#4f9bd6"),
    "IfcDistributionElement": ("Instalações", "instalacoes", "#4f9bd6"), "IfcBearing": ("Aparelhos de apoio", "estrutura", "#5b6168"),
}
IGNORAR = ("IfcOpeningElement", "IfcSpace", "IfcSpatialZone", "IfcSpatialStructureElement", "IfcAnnotation", "IfcGrid", "IfcVirtualElement", "IfcPort", "IfcAlignment")
DISC = [(r"ARQ|ARCH", "Arquitetura"), (r"EST|STRU", "Estrutura"), (r"FUND|FOUND", "Fundações"), (r"HID|PLUMB|SANIT", "Hidrossanitário"),
        (r"ELE|ELEC", "Elétrica"), (r"HVAC|AVAC|CLIM|MEC", "Climatização"), (r"LAND|PAIS|TERR", "Paisagismo / terreno"), (r"INC|FIRE", "Incêndio")]

SING = {"Estacas": "Estaca", "Pilares": "Pilar", "Vigas": "Viga", "Lajes": "Laje", "Paredes": "Parede", "Coberturas": "Cobertura", "Escadas": "Escada",
        "Rampas": "Rampa", "Portas": "Porta", "Janelas": "Janela", "Chapas": "Chapa", "Chaminés": "Chaminé", "Acessórios": "Acessório", "Fixações": "Fixação",
        "Armaduras": "Armadura", "Cordoalhas": "Cordoalha", "Tubulações": "Tubulação", "Dutos": "Duto", "Eletrocalhas": "Eletrocalha", "Instalações": "Instalação",
        "Guarda-corpos": "Guarda-corpo", "Fundações (sapatas/blocos)": "Fundação", "Outros elementos": "Elemento", "Partes de elementos": "Parte de elemento",
        "Perfis / barras": "Perfil", "Revestimentos / forros": "Revestimento", "Fachadas-cortina": "Fachada-cortina", "Camadas de pavimento": "Camada de pavimento",
        "Aparelhos de apoio": "Aparelho de apoio", "Terminais de instalações": "Terminal de instalações"}
singular = lambda n: SING.get(n, n)

def por_tipo(m, nome):   # by_type que não quebra quando a entidade não existe no esquema do arquivo (IFC2x3 × IFC4 × IFC4x3)
    try: return m.by_type(nome)
    except RuntimeError: return []

def classe_de(p):
    for k in (p.is_a(),) + tuple(c for c in CLASSE if p.is_a(c)):
        if k in CLASSE: return k
    return "IfcBuildingElementProxy"

def disciplina(arq, rotulo):
    if rotulo: return rotulo
    for rx, nome in DISC:
        if re.search(rx, arq.stem, re.I): return nome
    return arq.stem

def num(v, casas=2):
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".") if isinstance(v, (int, float)) else str(v)

NOME_Q = {"Length": "Comprimento", "Width": "Largura", "Height": "Altura", "Depth": "Profundidade", "Perimeter": "Perímetro", "Area": "Área",
          "NetArea": "Área líquida", "GrossArea": "Área bruta", "NetSideArea": "Área lateral líquida", "GrossSideArea": "Área lateral bruta",
          "NetFootprintArea": "Área de projeção líquida", "GrossFootprintArea": "Área de projeção bruta", "CrossSectionArea": "Área da seção",
          "OuterSurfaceArea": "Área de superfície externa", "NetVolume": "Volume líquido", "GrossVolume": "Volume bruto", "Volume": "Volume",
          "NetWeight": "Peso líquido", "GrossWeight": "Peso bruto"}
UNID_Q = {"Length": "m", "Width": "m", "Height": "m", "Depth": "m", "Perimeter": "m", "Area": "m²", "NetArea": "m²", "GrossArea": "m²",
          "NetSideArea": "m²", "GrossSideArea": "m²", "NetFootprintArea": "m²", "GrossFootprintArea": "m²", "CrossSectionArea": "m²",
          "OuterSurfaceArea": "m²", "NetVolume": "m³", "GrossVolume": "m³", "Volume": "m³", "NetWeight": "kg", "GrossWeight": "kg"}

elementos, tipos, camadas, ids = [], {}, {}, set()
referencia, tarefas, etapas = None, {}, {}
fontes = []
cfg = ifcopenshell.geom.settings(); cfg.set(cfg.USE_WORLD_COORDS, True)
for item in a.arquivos:
    arq_s, _, rot = item.partition("="); arq = pathlib.Path(arq_s)
    m = ifcopenshell.open(str(arq)); disc = disciplina(arq, rot); esc = uu.calculate_unit_scale(m)
    # quantitativos vêm nas unidades do projeto (ex.: comprimento em mm): converte para m, m², m³ e kg
    FATOR = {"m": uu.calculate_unit_scale(m, "LENGTHUNIT"), "m²": uu.calculate_unit_scale(m, "AREAUNIT"), "m³": uu.calculate_unit_scale(m, "VOLUMEUNIT"),
             "kg": uu.calculate_unit_scale(m, "MASSUNIT") if any(u.UnitType == "MASSUNIT" for u in m.by_type("IfcNamedUnit")) else 1.0}
    fontes.append(f"{arq.name} ({m.schema}, {disc})")
    # georreferência (IFC4+): IfcMapConversion
    mc = por_tipo(m, "IfcMapConversion") if m.schema != "IFC2X3" else []
    if mc and not referencia:
        c = mc[0]; crs = c.TargetCRS; s = (c.Scale or 1.0) / esc   # escala do mapa por metro local
        ab, orr = (c.XAxisAbscissa if c.XAxisAbscissa is not None else 1.0), (c.XAxisOrdinate or 0.0)
        referencia = {"utm": {"zona": getattr(crs, "Name", "") or "", "A": ab * s, "B": orr * s, "ux": c.Eastings, "uy": c.Northings, "lx": 0, "ly": 0},
                      "cotaReferencia": f"IfcMapConversion: altitude ortométrica {num(c.OrthogonalHeight or 0, 3)} m no zero do modelo ({getattr(crs, 'Name', '')})",
                      "origem": "IfcMapConversion do arquivo " + arq.name}
    # tarefas 4D do próprio IFC: IFC4 (Identification + TaskTime) e IFC2x3 (TaskId + IfcRelAssignsTasks.TimeForTask)
    def dt4(v):
        if v is None: return ""
        if isinstance(v, str): return v.replace("T", " ")[:16]
        if v.is_a("IfcDateAndTime"):
            dc, tc = v.DateComponent, v.TimeComponent
            return f"{dc.YearComponent:04d}-{dc.MonthComponent:02d}-{dc.DayComponent:02d} {int(tc.HourComponent or 0):02d}:{int(tc.MinuteComponent or 0):02d}"
        if v.is_a("IfcCalendarDate"): return f"{v.YearComponent:04d}-{v.MonthComponent:02d}-{v.DayComponent:02d} 00:00"
        return ""
    cod = lambda t: getattr(t, "Identification", None) or getattr(t, "TaskId", None) or t.GlobalId
    tempo = {}
    for r in por_tipo(m, "IfcRelAssignsTasks"):
        for t in r.RelatedObjects or []:
            if r.TimeForTask: tempo[t.id()] = r.TimeForTask
    pai = {}
    for r in por_tipo(m, "IfcRelNests") + por_tipo(m, "IfcRelAggregates"):
        if r.RelatingObject.is_a("IfcTask"):
            for t in r.RelatedObjects: pai[t.id()] = r.RelatingObject
    def wbs(t):
        cad, x = [], pai.get(t.id())
        while x is not None and len(cad) < 12: cad.append(x.Name or cod(x)); x = pai.get(x.id())
        return " > ".join(reversed(cad))
    tem_filho = set(x.id() for x in pai.values())
    for t in por_tipo(m, "IfcTask"):
        tt = getattr(t, "TaskTime", None) or tempo.get(t.id())
        if t.id() in tem_filho: continue   # resumo (WBS): só as atividades de verdade entram
        ini = getattr(tt, "ScheduleStart", None) or getattr(tt, "EarlyStart", None)
        fim = getattr(tt, "ScheduleFinish", None) or getattr(tt, "EarlyFinish", None)
        comp = getattr(tt, "Completion", None)
        if comp is None: comp = getattr(tt, "Complete", None)
        tarefas[cod(t)] = {"c": cod(t), "n": t.Name or "", "w": wbs(t) or (t.Description or ""),
                           "es": dt4(ini), "ee": dt4(fim), "as": dt4(getattr(tt, "ActualStart", None)), "ae": dt4(getattr(tt, "ActualFinish", None)),
                           "p": round(100 * comp if comp is not None and comp <= 1 else (comp or 0), 1)}
    docs_ifc = collections.defaultdict(list)
    for r in por_tipo(m, "IfcRelAssociatesDocument"):
        d = r.RelatingDocument
        cod_doc = getattr(d, "Identification", None) or getattr(d, "ItemReference", None) or getattr(d, "DocumentId", None) or getattr(d, "Name", None)
        if cod_doc:
            for o in r.RelatedObjects: docs_ifc[o.id()].append(str(cod_doc))
    vinc = collections.defaultdict(list)
    for r in por_tipo(m, "IfcRelAssignsToProcess"):
        t = r.RelatingProcess
        if t.is_a("IfcTask"):
            for o in r.RelatedObjects:
                if [cod(t)] not in vinc[o.id()]: vinc[o.id()].append([cod(t)])

    prods = [p for p in m.by_type("IfcProduct") if p.Representation and not any(p.is_a(c) for c in IGNORAR)]
    por_id = {p.id(): p for p in prods}
    import os   # no navegador (Pyodide/emscripten) não há processos paralelos: 1 núcleo
    it = ifcopenshell.geom.iterator(cfg, m, 1 if sys.platform == "emscripten" else max(1, (os.cpu_count() or 2) - 1), include=prods)
    if not it.initialize(): continue
    while True:
        sh = it.get(); p = por_id.get(sh.id)
        if p is not None and p.GlobalId not in ids:
            ids.add(p.GlobalId)
            g = sh.geometry; v = g.verts; f = g.faces; mats = g.materials; mids = g.material_ids
            k = classe_de(p); nome_c, fam, cor_c = CLASSE[k]
            tipo = f"{k}"; tipos.setdefault(tipo, {"nome": nome_c, "cor": cor_c, "familia": fam})
            # uma malha por material (cor do IFC)
            por_mat = collections.defaultdict(list)
            for i in range(0, len(f), 3): por_mat[mids[i // 3] if mids else -1].extend(f[i:i + 3])
            geo = []
            for mi, fs in por_mat.items():   # malha indexada: vértices únicos (mm) + índices dos triângulos
                novo_ix, vv, ii = {}, [], []
                for ix in fs:
                    if ix not in novo_ix: novo_ix[ix] = len(novo_ix); vv += [round(v[3 * ix], 3), round(v[3 * ix + 1], 3), round(v[3 * ix + 2], 3)]
                    ii.append(novo_ix[ix])
                gg = {"f": "malha", "v": vv, "i": ii}
                if 0 <= mi < len(mats):
                    dc = mats[mi].diffuse; rgb = (dc.r(), dc.g(), dc.b()) if callable(getattr(dc, "r", None)) else tuple(dc)[:3]
                    gg["cor"] = "#%02x%02x%02x" % tuple(max(0, min(255, round(255 * c))) for c in rgb)
                    tr = getattr(mats[mi], "transparency", 0) or 0
                    if tr and tr > 0.01: gg["op"] = round(1 - tr, 2)
                geo.append(gg)
            if not geo:
                if not it.next(): break
                continue
            pav = ue.get_container(p); pav_n = pav.Name if pav is not None and pav.is_a("IfcBuildingStorey") else None
            tp = ue.get_type(p); mat = ue.get_materials(p)
            info = [["Classe IFC", k + (f" ({p.PredefinedType})" if getattr(p, "PredefinedType", None) not in (None, "NOTDEFINED", "USERDEFINED") else ""), "extraido"],
                    ["Nome no modelo", p.Name or "—", "extraido"]]
            if getattr(p, "ObjectType", None): info.append(["Tipo (ObjectType)", p.ObjectType, "extraido"])
            if tp is not None: info.append(["Tipo do catálogo", tp.Name or tp.is_a(), "extraido"])
            if getattr(p, "Tag", None): info.append(["Marca (Tag)", str(p.Tag), "extraido"])
            if pav_n: info.append(["Pavimento", pav_n, "extraido"])
            if mat: info.append(["Material", ", ".join(sorted({x.Name for x in mat if getattr(x, "Name", None)})) or "—", "extraido"])
            psets = ue.get_psets(p)
            for qn, q in psets.items():
                if not qn.startswith("Qto_"): continue
                for kq, vq in q.items():
                    if kq in UNID_Q and isinstance(vq, (int, float)) and vq: info.append([NOME_Q[kq], f"{num(vq * FATOR[UNID_Q[kq]], 3)} {UNID_Q[kq]}", "extraido"])
            for pn, ps in psets.items():
                if not (pn.startswith("Pset_") and pn.endswith("Common")): continue
                for kp in ("IsExternal", "LoadBearing", "FireRating", "Reference", "Status"):
                    if kp in ps and ps[kp] not in (None, ""): info.append([{"IsExternal": "Externo", "LoadBearing": "Estrutural (portante)", "FireRating": "Resistência ao fogo", "Reference": "Referência", "Status": "Situação"}[kp],
                                                                        ("sim" if ps[kp] is True else "não" if ps[kp] is False else str(ps[kp])), "extraido"])
            extras = 0
            for pn, ps in psets.items():   # propriedades pedidas em --propriedades (nome da propriedade ou do conjunto), ex.: "Código P6"
                if not PROPS: break
                for kp, vp in ps.items():
                    if kp == "id" or vp in (None, "") or isinstance(vp, (dict, list, tuple)) or not (kp.lower() in PROPS or pn.lower() in PROPS): continue
                    if extras >= 40: break
                    info.append([f"{pn} · {kp}", "sim" if vp is True else "não" if vp is False else str(vp), "extraido"]); extras += 1
            info += [["GlobalId", p.GlobalId, "extraido"], ["Disciplina / arquivo", f"{disc} · {arq.name}", "extraido"]]
            cam = f"{disc} · {nome_c}"; camadas.setdefault(cam, {"id": cam, "nome": nome_c, "chave": disc, "visivel": fam not in ("mobiliario", "terreno")})
            e = {"id": p.GlobalId, "nome": f"{singular(nome_c)} · {p.Name or p.GlobalId}",
                 "tipo": tipo, "camada": cam, "geo": geo, "info": info}
            if pav_n: e["grupo"] = pav_n
            e["docs"] = [arq.stem] + [d for d in docs_ifc.get(p.id(), []) if d != arq.stem]
            if vinc.get(p.id()): e["p6"] = vinc[p.id()]
            elementos.append(e)
        if not it.next(): break

mx = max((abs(v) for e in elementos for g in e["geo"] for v in (g["v"][0::3] + g["v"][1::3])[:6]), default=0)
if mx > 50000:
    xs = [v for e in elementos for g in e["geo"] for v in g["v"][0::3]]; ys = [v for e in elementos for g in e["geo"] for v in g["v"][1::3]]
    ox_, oy_ = round((min(xs) + max(xs)) / 2), round((min(ys) + max(ys)) / 2)
    for e in elementos:
        for g in e["geo"]:
            g["v"] = [round(v - (ox_ if i % 3 == 0 else oy_ if i % 3 == 1 else 0), 3) for i, v in enumerate(g["v"])]
    if referencia: referencia["utm"]["origemCena"] = [ox_, oy_]   # local + origem = coordenada do modelo IFC (fórmula do pacote)
    else: referencia = {"origemModelo": [ox_, oy_], "nota": "geometria recentralizada: somar origemModelo para voltar às coordenadas do IFC"}
    print(f"aviso: coordenadas grandes no IFC (até {mx:,.0f} m) — geometria recentralizada em ({ox_}, {oy_})")

pac = {"formato": "pacote-obra-4d", "versao": 1,
       "obra": {"nome": a.nome, "subtitulo": a.subtitulo, "cliente": a.cliente, "local": a.local, "geradoEm": datetime.datetime.now().isoformat(timespec="seconds"),
                "fonte": "Leitor IFC do Gerador 4D — " + "; ".join(fontes)},
       "referencia": referencia or {}, "camadas": list(camadas.values()), "tipos": tipos, "elementos": elementos}
if tarefas: pac["cronograma"] = {"arquivo": "tarefas 4D do IFC", "dataDados": "", "etapas": etapas, "tarefas": list(tarefas.values())}
out = pathlib.Path(a.saida); out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(pac, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
cont = collections.Counter(tipos[e["tipo"]]["nome"] for e in elementos)
print(f"{out}: {len(elementos)} elementos ({out.stat().st_size / 1e6:.2f} MB) · georref: {'sim' if referencia else 'não'} · tarefas 4D: {len(tarefas)}")
print("  " + ", ".join(f"{k} {v}" for k, v in cont.most_common()))
