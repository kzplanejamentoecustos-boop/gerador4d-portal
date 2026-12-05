// Conversor DWG -> DXF no navegador, com o LibreDWG (licença GPL) compilado para WebAssembly — @mlightcad/libredwg-web.
// Fica neste módulo separado (Web Worker próprio), isolado do restante do portal: recebe o DWG, devolve o DXF.
// Mensagem recebida: {nome, dados:ArrayBuffer}  ·  enviada: {ok:true, nome, dxf:ArrayBuffer} | {ok:false, nome, erro}
const LIB = 'https://cdn.jsdelivr.net/npm/@mlightcad/libredwg-web@0.9.10/wasm/';
let modulo = null;
const carregar = () => modulo ||= import(LIB + 'libredwg-web.js').then(m => m.default({ locateFile: f => LIB + f }));

onmessage = async ev => {
  const { nome, dados } = ev.data;
  try {
    const lw = await carregar();
    lw.FS.writeFile('/in.dwg', new Uint8Array(dados));
    const rc = lw.dwg_write_dxf('/in.dwg', '/out.dxf');
    let dxf = null; try { dxf = lw.FS.readFile('/out.dxf'); } catch (e) {}
    try { lw.FS.unlink('/in.dwg'); lw.FS.unlink('/out.dxf'); } catch (e) {}
    if (!dxf || !dxf.length) throw new Error(`não foi possível converter (código ${rc}). Versões muito novas do DWG podem não ser lidas: salve como DXF no CAD.`);
    const buf = dxf.buffer.slice(dxf.byteOffset, dxf.byteOffset + dxf.byteLength);
    postMessage({ ok: true, nome, dxf: buf }, [buf]);
  } catch (e) { postMessage({ ok: false, nome, erro: String(e && e.message || e) }); }
};
