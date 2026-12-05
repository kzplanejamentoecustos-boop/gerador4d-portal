// Configuração do portal Gerador 4D.
// Preencha com os dados do seu projeto no Supabase (Project Settings → API): "Project URL" e a chave "anon public".
// A chave anon é pública por natureza (vai para o navegador); quem protege os dados são as regras do banco (configurar.sql).
// Com os dois campos vazios, o portal abre em MODO DEMONSTRAÇÃO (só neste computador, dados de exemplo).
window.G4D_CONFIG = {
  supabaseUrl: 'https://szmniqsurwdviuhfqchi.supabase.co',
  supabaseAnonKey: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InN6bW5pcXN1cndkdml1aGZxY2hpIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTY0NTA0NTQsImV4cCI6MjExMjAyNjQ1NH0.bo3CPAkfebjiHGkZszRESPZJJvPSwzWQ1B8SW9VGVlY',
  marca: 'Gerador 4D',
  // modo demonstração: obras de exemplo lidas das pastas locais (servidor local na pasta do Gerador)
  demo: {
    usuarios: [{ email: 'admin@demo', senha: 'demo', papel: 'admin' }, { email: 'cliente@demo', senha: 'demo', papel: 'cliente' }],
    obras: [
      { id: 'tecon-salvador', nome: 'TECON Salvador · Expansão', cliente: 'Exemplo (dados do TECON)', arquivo: '../obras/tecon-salvador/obra.json' },
      { id: 'schependomlaan', nome: 'Schependomlaan', cliente: 'Exemplo público (buildingSMART)', arquivo: '../obras/schependomlaan/obra.json' },
      { id: 'exemplo-predio', nome: 'Prédio de exemplo', cliente: 'Exemplo público (buildingSMART)', arquivo: '../obras/exemplo-predio/obra.json' },
    ],
    acessos: [{ obra_id: 'exemplo-predio', email: 'cliente@demo', ativo: true, validade: null }, { obra_id: 'schependomlaan', email: 'cliente@demo', ativo: true, validade: '2026-01-31' }],
  },
};
