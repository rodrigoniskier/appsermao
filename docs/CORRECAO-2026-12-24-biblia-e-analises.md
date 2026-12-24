# Correção de 24/12/2026: texto bíblico ausente e análises recusadas

Dois erros vistos em produção depois da segunda auditoria.

## Texto bíblico

**Causa.** A API A Bíblia Digital foi desligada em 01/08/2026, conforme o README do próprio projeto. Toda
referência caía na mensagem "Texto bíblico não recuperado", mesmo escrita corretamente.

**Correção.** O texto passou a acompanhar o aplicativo. Foi escolhida a Bíblia Livre porque a licença
(Creative Commons Atribuição 3.0 Brasil) permite reprodução com crédito; a NVI é protegida e não pode ser
copiada. A tela mostra o nome da tradução, os autores e a licença. Foram conferidos 66 livros, 1.189
capítulos e 31.102 versículos, com a mesma numeração por capítulo das Bíblias protestantes em português.

## Análises

**Causa no código.** A conferência era tudo ou nada: um parágrafo de introdução, conclusão ou lacuna sem
`[F1]`, um item de lista, uma bibliografia escrita pelo modelo, `(F1)`, `[F1-F3]` ou mais de 16.000 caracteres
descartavam a análise inteira. As próprias instruções pediam que o modelo declarasse lacunas. Doze formatos
usuais de resposta foram reproduzidos em teste; a versão anterior recusava os doze.

**Correção.** A forma é normalizada e a conferência passou a ser por parágrafo:

- fica na tela só parágrafo que cita trecho realmente recuperado;
- parágrafo sem fonte ou com fonte inexistente é retirado, com aviso de quantos saíram;
- lacuna declarada pela IA sem marcador aparece identificada como tal;
- links e bibliografia escritos pelo modelo são retirados; as referências continuam sendo do servidor;
- se só uma das categorias (clássica ou contemporânea) foi citada, o aviso diz qual falta;
- se nada puder ser aproveitado, há uma única nova tentativa, informando o motivo ao modelo, e só se couber
  no tempo do PythonAnywhere; depois disso a análise é recusada e o motivo aparece na tela.

O registro do servidor passou a trazer o motivo e as contagens, sem texto, consulta ou chaves.
`python -m scripts.diagnostico` faz o mesmo sob demanda.

## O que não foi verificado

Os testes usam respostas simuladas. Gemini, Groq, Tavily e o servidor de produção não foram chamados.
