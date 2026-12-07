// Gerador 4D no navegador: roda os leitores Python do Gerador (os mesmos do programa do computador) com o Pyodide,
// em segundo plano (Web Worker), sem enviar os projetos para nenhum servidor. Só o obra.json pronto volta para a página.
// Mensagens recebidas:
//   {tipo:'gerar', arquivos:[{nome, dados, disciplina}], nome, subtitulo, cliente, propriedades}   -> modelo IFC (ler_ifc.py)
//   {tipo:'inventario', arquivos:[{nome, dados}]}                                                  -> grupos do DXF (inventario_web.py)
//   {tipo:'gerarDxf', arquivos:[{nome, dados}], leitura}                                           -> desenho DXF (ler_dxf.py)
// Mensagens enviadas: {tipo:'log', texto} · {tipo:'etapa', texto} · {tipo:'pronto', json} · {tipo:'inventario', json} · {tipo:'erro', texto}
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.28.3/full/';
const IFC_WHEEL = 'https://ifcopenshell.github.io/wasm-wheels/ifcopenshell-0.8.5-cp313-cp313-pyodide_2025_0_wasm32.whl';
const PERFIS = ['portuaria', 'infra_linear'];
importScripts(PYODIDE + 'pyodide.js');

const enviar = (tipo, texto) => postMessage({ tipo, texto });
const ruido = s => /No SQL support|no default font found|no fonts available/.test(s);
let base = null, ifc = null, dxf = null;   // carregados uma vez por sessão
const prepararBase = () => base ||= (async () => {
  enviar('etapa', 'Carregando o gerador no navegador (só na primeira vez)…');
  const py = await loadPyodide({ indexURL: PYODIDE });
  await py.loadPackage(['micropip', 'numpy']);
  py.setStdout({ batched: s => { if (!ruido(s)) enviar('log', s); } });
  py.setStderr({ batched: s => { if (!ruido(s)) enviar('log', s); } });
  py.FS.mkdirTree('/c/perfis');
  return py;
})();
const texto = async u => (await fetch(u, { cache: 'no-cache' })).text();
const prepararIfc = () => ifc ||= (async () => {
  const py = await prepararBase(); enviar('etapa', 'Carregando o leitor de IFC (só na primeira vez, ~15 MB)…');
  await py.pyimport('micropip').install(IFC_WHEEL);
  py.FS.writeFile('/c/ler_ifc.py', await texto('ler_ifc.py'));
  return py;
})();
const prepararDxf = () => dxf ||= (async () => {
  const py = await prepararBase(); enviar('etapa', 'Carregando o leitor de DXF (só na primeira vez)…');
  await py.pyimport('micropip').install('ezdxf');
  py.FS.writeFile('/c/ler_dxf.py', await texto('ler_dxf.py'));
  py.FS.writeFile('/c/inventario_web.py', await texto('inventario_web.py'));
  for (const p of PERFIS) py.FS.writeFile(`/c/perfis/${p}.json`, await texto(`perfis/${p}.json`));
  return py;
})();

function gravar(py, arquivos) {
  py.runPython("import shutil\nshutil.rmtree('/obra', ignore_errors=True)"); py.FS.mkdirTree('/obra');
  // uma pasta por arquivo: o nome do desenho fica intacto (vai para os documentos do elemento)
  return arquivos.map((a, i) => { py.FS.mkdirTree(`/obra/${i}`); const n = `/obra/${i}/${a.nome.replace(/[^\w.\- ]+/g, '_')}`; py.FS.writeFile(n, new Uint8Array(a.dados)); return n; });
}
async function rodar(py, script, args) {
  py.globals.set('ARGV', py.toPy([script, ...args]));
  await py.runPythonAsync(`import sys, runpy\nsys.argv = list(ARGV)\nrunpy.run_path('/c/${script}', run_name='__main__')`);
}
const ler = (py, f) => py.FS.readFile(f, { encoding: 'utf8' });

onmessage = async ev => {
  const m = ev.data;
  try {
    if (m.tipo === 'gerar') {
      const py = await prepararIfc(); enviar('etapa', 'Lendo os modelos e montando o 3D…');
      const nomes = gravar(py, m.arquivos);
      const args = ['--nome', m.nome || 'Obra', '--subtitulo', m.subtitulo || '', '--cliente', m.cliente || '', '--saida', '/obra/obra.json'];
      if (m.propriedades) args.push('--propriedades', m.propriedades);
      nomes.forEach((n, i) => args.push(m.arquivos[i].disciplina ? `${n}=${m.arquivos[i].disciplina}` : n));
      await rodar(py, 'ler_ifc.py', args);
      postMessage({ tipo: 'pronto', json: ler(py, '/obra/obra.json') });
    } else if (m.tipo === 'inventario') {
      const py = await prepararDxf(); enviar('etapa', 'Lendo o desenho…');
      const nomes = gravar(py, m.arquivos);
      await rodar(py, 'inventario_web.py', ['/obra/inventario.json', '--todos', ...nomes]);
      postMessage({ tipo: 'inventario', json: ler(py, '/obra/inventario.json'), nomes: nomes.map(n => n.slice('/obra/'.length)) });
    } else if (m.tipo === 'gerarDxf') {
      const py = await prepararDxf(); enviar('etapa', 'Montando o 3D a partir do desenho…');
      gravar(py, m.arquivos);
      py.FS.writeFile('/obra/leitura.json', JSON.stringify(m.leitura));
      await rodar(py, 'ler_dxf.py', ['/obra/leitura.json', '--saida', '/obra/obra.json', '--relatorio', '/obra/relatorio.json']);
      postMessage({ tipo: 'pronto', json: ler(py, '/obra/obra.json'), relatorio: ler(py, '/obra/relatorio.json') });
    }
  } catch (e) {
    const t = String(e && e.message || e), linhas = t.trim().split('\n').filter(Boolean), ult = linhas.pop() || t;
    enviar('erro', /SystemExit/.test(ult) ? (linhas.reverse().find(l => /ERRO/.test(l)) || ult).replace(/^.*?ERRO:?\s*/, '') : ult);
  }
};
