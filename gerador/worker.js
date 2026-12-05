// Gerador 4D no navegador: roda os leitores Python do Gerador (os mesmos do programa do computador) com o Pyodide,
// em segundo plano (Web Worker), sem enviar os projetos para nenhum servidor. Só o obra.json pronto volta para a página.
// Mensagens recebidas: {tipo:'gerar', arquivos:[{nome, dados:ArrayBuffer, disciplina}], nome, subtitulo, cliente, propriedades}
// Mensagens enviadas:  {tipo:'log', texto} · {tipo:'etapa', texto} · {tipo:'pronto', json} · {tipo:'erro', texto}
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.28.3/full/';
const IFC_WHEEL = 'https://ifcopenshell.github.io/wasm-wheels/ifcopenshell-0.8.5-cp313-cp313-pyodide_2025_0_wasm32.whl';
importScripts(PYODIDE + 'pyodide.js');

const enviar = (tipo, texto) => postMessage({ tipo, texto });
let pronto = null;   // Pyodide + ifcopenshell carregados uma vez por sessão
function preparar() {
  return pronto ||= (async () => {
    enviar('etapa', 'Carregando o gerador no navegador (só na primeira vez, ~15 MB)…');
    const py = await loadPyodide({ indexURL: PYODIDE });
    await py.loadPackage(['micropip', 'numpy']);
    await py.pyimport('micropip').install(IFC_WHEEL);
    py.FS.writeFile('/ler_ifc.py', await (await fetch('ler_ifc.py', { cache: 'no-cache' })).text());
    py.setStdout({ batched: s => { if (!/No SQL support/.test(s)) enviar('log', s); } });
    py.setStderr({ batched: s => { if (!/No SQL support/.test(s)) enviar('log', s); } });
    return py;
  })();
}

onmessage = async ev => {
  const m = ev.data; if (m.tipo !== 'gerar') return;
  try {
    const py = await preparar();
    enviar('etapa', 'Lendo os modelos e montando o 3D…');
    py.runPython("import shutil\nshutil.rmtree('/obra', ignore_errors=True)");
    py.FS.mkdirTree('/obra');
    const args = ['ler_ifc.py', '--nome', m.nome || 'Obra', '--subtitulo', m.subtitulo || '', '--cliente', m.cliente || '', '--saida', '/obra/obra.json'];
    if (m.propriedades) args.push('--propriedades', m.propriedades);
    m.arquivos.forEach((a, i) => {
      const nome = `/obra/${i}_${a.nome.replace(/[^\w.\- ]+/g, '_')}`;
      py.FS.writeFile(nome, new Uint8Array(a.dados));
      args.push(a.disciplina ? `${nome}=${a.disciplina}` : nome);
    });
    py.globals.set('ARGV', py.toPy(args));
    await py.runPythonAsync("import sys, runpy\nsys.argv = list(ARGV)\nrunpy.run_path('/ler_ifc.py', run_name='__main__')");
    const json = py.FS.readFile('/obra/obra.json', { encoding: 'utf8' });
    py.runPython("import shutil\nshutil.rmtree('/obra', ignore_errors=True)");
    postMessage({ tipo: 'pronto', json });
  } catch (e) {
    const t = String(e && e.message || e), ult = t.trim().split('\n').filter(Boolean).pop() || t;
    enviar('erro', /SystemExit|argparse/.test(t) ? 'Parâmetros inválidos para o leitor.' : ult);
  }
};
