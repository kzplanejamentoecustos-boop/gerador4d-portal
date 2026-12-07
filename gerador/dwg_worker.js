// Preparo dos desenhos CAD no navegador (Web Worker de módulo; o portal abre vários em paralelo, um por núcleo):
//  1. DWG -> DXF com o LibreDWG (licença GPL) compilado para WebAssembly — @mlightcad/libredwg-web (DXF passa direto);
//  2. "enxuga" o DXF: tira o miolo das definições de bloco (carimbos, detalhes, xrefs — em geral ~70–90% do arquivo), que não
//     entra no 3D (o leitor usa só o nome e os atributos do bloco inserido);
//  3. modo 'inventario': conta os grupos do espaço do modelo aqui mesmo, em JavaScript (mesmo resultado do inventario_web.py,
//     em milissegundos em vez de segundos) e devolve só o resumo; modo 'dxf': devolve o DXF enxugado para o leitor Python.
// Mensagem recebida: {nome, dados:ArrayBuffer, modo:'inventario'|'dxf'}
// Enviada: {ok:true, nome, inv} | {ok:true, nome, dxf:ArrayBuffer} | {ok:false, nome, erro}
const LIB = 'https://cdn.jsdelivr.net/npm/@mlightcad/libredwg-web@0.9.10/wasm/';
let modulo = null;
const carregar = () => modulo ||= import(LIB + 'libredwg-web.js').then(m => m.default({ locateFile: f => LIB + f }));

async function paraDxf(nome, dados) {
  if (/\.dxf$/i.test(nome)) return new Uint8Array(dados);
  const lw = await carregar();
  lw.FS.writeFile('/in.dwg', new Uint8Array(dados));
  const rc = lw.dwg_write_dxf('/in.dwg', '/out.dxf');
  let dxf = null; try { dxf = lw.FS.readFile('/out.dxf'); } catch (e) {}
  try { lw.FS.unlink('/in.dwg'); lw.FS.unlink('/out.dxf'); } catch (e) {}
  if (!dxf || !dxf.length) throw new Error(`não foi possível converter (código ${rc}). Versões muito novas do DWG podem não ser lidas: salve como DXF no CAD.`);
  return dxf;
}

// percorre as linhas do DXF (bytes) em pares código/valor; chama f(codigo, ini, fim, iniDoCodigo) — valores são decodificados só quando pedidos
function pares(u8, f) {
  const n = u8.length; let i = 0, cod = null, codIni = 0;
  while (i < n) {
    let j = u8.indexOf(10, i); if (j < 0) j = n;
    let a = i, b = j; while (a < b && (u8[a] === 32 || u8[a] === 9)) a++; while (b > a && (u8[b - 1] === 13 || u8[b - 1] === 32 || u8[b - 1] === 9)) b--;
    if (cod === null) { cod = 0; for (let k = a; k < b; k++) cod = cod * 10 + (u8[k] - 48); codIni = i; if (b - a > 4 || b === a) cod = -999; }
    else { if (f(cod, a, b, codIni) === false) return; cod = null; }
    i = j + 1;
  }
}
const asc = (u8, a, b) => { if (b - a > 40) return ''; let s = ''; for (let k = a; k < b; k++) s += String.fromCharCode(u8[k]); return s; };

function enxugar(u8) {
  const partes = []; let ini = 0, emBlocks = false, esperaNome = false, estado = 0, inicioPulo = 0;   // estado: 0 fora, 1 cabeçalho do bloco, 2 pulando entidades
  pares(u8, (c, a, b, ci) => {
    if (esperaNome && c === 2) { esperaNome = false; emBlocks = asc(u8, a, b) === 'BLOCKS'; return; }
    if (c !== 0) return;
    const s = asc(u8, a, b);
    if (s === 'SECTION') { esperaNome = true; return; }
    if (!emBlocks) return;
    if (s === 'ENDBLK' || s === 'ENDSEC') { if (estado === 2) { partes.push([ini, inicioPulo]); ini = ci; } estado = 0; if (s === 'ENDSEC') emBlocks = false; }
    else if (s === 'BLOCK') estado = 1;
    else if (estado === 1) { estado = 2; inicioPulo = ci; }
  });
  if (!partes.length) return u8;
  partes.push([ini, u8.length]);
  const out = new Uint8Array(partes.reduce((s, [a, b]) => s + b - a, 0)); let p = 0;
  for (const [a, b] of partes) { out.set(u8.subarray(a, b), p); p += b - a; }
  return out;
}

// ---- inventário (equivalente ao conversores/dxf/inventario_web.py) ----
const UNID = { 1: 'in', 2: 'ft', 4: 'mm', 5: 'cm', 6: 'm' };
function codificacao(u8) {   // como o ezdxf: AC1021+ (2007+) é UTF-8; antes, a página de código do cabeçalho
  let ver = '', cp = '', alvo = null, unid = 0;
  pares(u8, (c, a, b) => {
    if (c === 9) { alvo = asc(u8, a, b); return; }
    if (alvo === '$ACADVER' && c === 1) ver = asc(u8, a, b);
    else if (alvo === '$DWGCODEPAGE' && c === 3) cp = asc(u8, a, b).toUpperCase();
    else if (alvo === '$INSUNITS' && c === 70) unid = +asc(u8, a, b);
    else if (c === 0 && asc(u8, a, b) === 'ENDSEC') return false;   // fim do HEADER
  });
  const enc = ver >= 'AC1021' ? 'utf-8' : ({ ANSI_1252: 'windows-1252', ANSI_1250: 'windows-1250', ANSI_1251: 'windows-1251', ANSI_1253: 'windows-1253', ANSI_1254: 'windows-1254', ANSI_932: 'shift_jis', ANSI_936: 'gbk' })[cp] || 'windows-1252';
  return { dec: new TextDecoder(enc), unid };
}
function inventario(u8, nome) {
  const { dec, unid } = codificacao(u8);
  const txt = (a, b) => dec.decode(u8.subarray(a, b)).replace(/\\U\+([0-9A-Fa-f]{4})/g, (_, h) => String.fromCharCode(parseInt(h, 16)));
  const G = new Map(), xs = [], ys = [];
  const g = (chave, base) => { let x = G.get(chave); if (!x) G.set(chave, x = { ...base, chave, n: 0, arquivos: [nome] }); return x; };
  let emEnt = false, esperaNome = false, e = null, modo = 0, nEnt = 0;   // modo: 1 entidade, 2 ATTRIB, 3 VERTEX/SEQEND
  const fecha = () => {
    if (!e) return; const t = e.t, cam = e.cam; const ent = e; e = null;
    if (ent.ps) return; nEnt++;
    if (t === 'INSERT' || t === 'CIRCLE' || t === 'ARC') { if (ent.p.length) { xs.push(ent.p[0]); ys.push(ent.p[1]); } }
    else if (t === 'LINE') { if (ent.p.length) { xs.push(ent.p[0]); ys.push(ent.p[1]); } if (ent.q) { xs.push(ent.q[0]); ys.push(ent.q[1]); } }
    else if (t === 'LWPOLYLINE') for (let k = 0; k + 1 < ent.p.length; k += 2) { xs.push(ent.p[k]); ys.push(ent.p[k + 1]); }
    let x;
    if (t === 'INSERT') {
      x = g('bloco|' + ent.nome, { tipoGrupo: 'bloco', bloco: ent.nome, camadasC: {}, comAtributo: 0, exemplos: [] });
      x.camadasC[cam] = (x.camadasC[cam] || 0) + 1;
      if (ent.atribs) { x.comAtributo++; if (x.exemplos.length < 6) { const v = (ent.at1 || '').trim(); if (v && !x.exemplos.includes(v)) x.exemplos.push(v); } }
    } else if (t === 'CIRCLE') { const d = Math.round(2 * ent.r * 1e4) / 1e4; x = g(`circulo|${cam}|${d}`, { tipoGrupo: 'circulo', camada: cam, diametro: d }); }
    else if ((t === 'LWPOLYLINE' || t === 'POLYLINE') && (ent.fl & 1)) x = g('fechada|' + cam, { tipoGrupo: 'fechada', camada: cam });
    else if (t === 'HATCH') x = g('hachura|' + cam, { tipoGrupo: 'hachura', camada: cam });
    else if (t === 'LINE' || t === 'LWPOLYLINE' || t === 'POLYLINE' || t === 'ARC') x = g('linha|' + cam, { tipoGrupo: 'linha', camada: cam });
    else return;
    x.n++;
  };
  pares(u8, (c, a, b) => {
    if (esperaNome && c === 2) { esperaNome = false; emEnt = asc(u8, a, b) === 'ENTITIES'; return; }
    if (c === 0) {
      const s = asc(u8, a, b);
      if (s === 'SECTION') { esperaNome = true; return; }
      if (!emEnt) return;
      if (s === 'ENDSEC') { fecha(); emEnt = false; return false; }
      if (s === 'ATTRIB' && e && e.t === 'INSERT') { e.atribs++; modo = 2; return; }
      if ((s === 'VERTEX' || s === 'SEQEND') && e && (e.t === 'POLYLINE' || e.t === 'INSERT')) { modo = 3; return; }
      fecha(); e = { t: s, cam: '0', p: [], q: null, ps: false, fl: 0, r: 0, nome: '', atribs: 0, at1: null }; modo = 1; return;
    }
    if (!emEnt || !e) return;
    if (modo === 2) { if (c === 1 && e.atribs === 1 && e.at1 === null) e.at1 = txt(a, b); return; }
    if (modo !== 1) return;
    switch (c) {
      case 8: e.cam = txt(a, b); break;
      case 2: if (e.t === 'INSERT') e.nome = txt(a, b); break;
      case 67: if (asc(u8, a, b) === '1') e.ps = true; break;
      case 40: if (e.t === 'CIRCLE' || e.t === 'ARC') e.r = +asc(u8, a, b); break;
      case 70: if (e.t === 'LWPOLYLINE' || e.t === 'POLYLINE') e.fl = +asc(u8, a, b) | 0; break;
      case 10: case 20: if (e.t === 'LWPOLYLINE' || !e.p.length || (e.p.length === 1 && c === 20)) e.p.push(+asc(u8, a, b)); break;
      case 11: case 21: if (e.t === 'LINE') { e.q ||= []; if (e.q.length < 2) e.q.push(+asc(u8, a, b)); } break;
    }
  });
  fecha();
  let centro = [0, 0], tamanho = [0, 0];
  if (xs.length) {
    const sx = Float64Array.from(xs).sort(), sy = Float64Array.from(ys).sort(), k = Math.floor(sx.length / 200), r3 = v => Math.round(v * 1e3) / 1e3;
    const x0 = sx[k], x1 = sx[sx.length - 1 - k], y0 = sy[k], y1 = sy[sy.length - 1 - k];
    centro = [r3((x0 + x1) / 2), r3((y0 + y1) / 2)]; tamanho = [r3(x1 - x0), r3(y1 - y0)];
  }
  const grupos = [...G.values()].map(x => { if (x.camadasC) { x.camadas = Object.entries(x.camadasC).sort((a, b) => b[1] - a[1]).slice(0, 3).map(c => c[0]); delete x.camadasC; } return x; });
  return { arquivo: { arquivo: nome, unidade: UNID[unid] || '', insunits: unid, centro, tamanho, entidades: nEnt }, grupos };
}

onmessage = async ev => {
  const { nome, dados, modo } = ev.data;
  try {
    const dxf = enxugar(await paraDxf(nome, dados));
    if (modo === 'inventario') postMessage({ ok: true, nome, inv: inventario(dxf, nome) });
    else { const buf = dxf.buffer.slice(dxf.byteOffset, dxf.byteOffset + dxf.byteLength); postMessage({ ok: true, nome, dxf: buf }, [buf]); }
  } catch (e) { postMessage({ ok: false, nome, erro: String(e && e.message || e) }); }
};
