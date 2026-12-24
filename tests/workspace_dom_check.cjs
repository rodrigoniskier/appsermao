// Executado por tests/workspace_dom_check.py. Rede simulada; nenhum serviço real é chamado.
const assert = require('node:assert');
const fs = require('node:fs');
const {JSDOM} = require('jsdom');

const html = fs.readFileSync(process.argv[2], 'utf8');
const source = fs.readFileSync(process.argv[3], 'utf8');
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function open(handler) {
    const dom = new JSDOM(html, {url: 'https://exemplo.test/sermon/1', runScripts: 'outside-only', pretendToBeVisual: true});
    const calls = [];
    const reply = (status, body) => ({
        ok: status < 400, status, redirected: false,
        headers: {get: () => 'application/json'}, json: async () => body,
    });
    let version = 0;
    dom.window.fetch = async (url, options = {}) => {
        const method = options.method || 'GET';
        const body = options.body ? JSON.parse(options.body) : null;
        const token = options.headers ? options.headers['X-CSRFToken'] : '';
        const call = {url, method, body, token, at: Date.now()};
        calls.push(call);
        const custom = handler && await handler(call, calls);
        if (custom) return reply(custom[0], custom[1]);
        if (method === 'PATCH') return reply(200, {ok: true, updated_at: `v${++version}`});
        return reply(200, {books: [], version: 'TESTE'});
    };
    dom.window.eval(source);
    const $ = (id) => dom.window.document.getElementById(id);
    const type = (id, value) => {
        $(id).value = value;
        $(id).dispatchEvent(new dom.window.Event('input', {bubbles: true}));
    };
    const patches = () => calls.filter((call) => call.method === 'PATCH');
    return {dom, $, type, patches, calls};
}

const checks = {
    async 'digitação contínua não dispara um pedido por tecla e não passa de 5 s sem gravar'() {
        const page = open(async (call) => { if (call.method === 'PATCH') await sleep(250); });
        let text = '';
        for (let i = 0; i < 40; i += 1) { text += 'a'; page.type('intro', text); await sleep(200); }
        const during = page.patches().length;
        assert(during >= 1 && during <= 3, `pedidos durante 8 s de digitação: ${during}`);
        await sleep(1500);
        assert.equal(page.patches().at(-1).body.outline.intro, text);
        assert.match(page.$('autosave-indicator').textContent, /Salvo às/);
    },
    async 'aba antiga salva sozinha depois de novo login'() {
        const page = open((call) => {
            if (call.url === '/api/session') return [200, {csrf_token: 'novo'}];
            if (call.method === 'PATCH' && call.token !== 'novo') return [400, {error: 'Solicitação inválida.'}];
            return null;
        });
        page.type('tese', 'Edição preservada');
        await sleep(1200);
        assert.deepEqual(page.patches().map((call) => call.token), ['antigo', 'novo']);
        assert.match(page.$('autosave-indicator').textContent, /Salvo às/);
    },
    async 'sessão expirada mantém o texto e orienta a entrar de novo'() {
        const page = open((call) => (call.method === 'PATCH' || call.url === '/api/session' ? [401, {error: 'x'}] : null));
        page.type('tese', 'Edição preservada');
        await sleep(1200);
        assert.match(page.$('autosave-indicator').textContent, /Entre de novo em outra aba/);
        assert.equal(page.$('retry-save').hidden, false);
        assert.equal(page.$('tese').value, 'Edição preservada');
        assert.equal(page.patches().length, 1);
    },
    async 'falha passageira é repetida automaticamente'() {
        const page = open((call, calls) => (call.method === 'PATCH'
            && calls.filter((item) => item.method === 'PATCH').length === 1 ? [503, {error: 'Falha simulada'}] : null));
        page.type('tese', 'Edição preservada');
        await sleep(1200);
        assert.equal(page.$('autosave-indicator').textContent, 'Falha simulada');
        await sleep(5300);
        assert.equal(page.patches().length, 2);
        assert.match(page.$('autosave-indicator').textContent, /Salvo às/);
    },
    async 'recusa definitiva não fica repetindo'() {
        const page = open((call) => (call.method === 'PATCH' ? [413, {error: 'Grande demais'}] : null));
        page.type('tese', 'x');
        await sleep(6800);
        assert.equal(page.patches().length, 1);
    },
    async 'caracteres invisíveis colados não impedem salvar'() {
        const page = open();
        page.type('intro', 'linha 1\u000blinha 2\u0000\u0007 fim \ud83d\ude42 \ud800x');
        await sleep(1200);
        assert.equal(page.patches()[0].body.outline.intro, 'linha 1\nlinha 2 fim \ud83d\ude42 x');
    },
    async 'conflito entre abas nunca sobrescreve'() {
        const page = open((call) => (call.method === 'PATCH' ? [409, {error: 'x'}] : null));
        page.type('tese', 'a');
        await sleep(1200);
        page.type('tese', 'ab');
        await sleep(1200);
        assert.equal(page.patches().length, 1);
        assert.match(page.$('autosave-indicator').textContent, /Conflito/);
        assert.equal(page.$('recover-draft').hidden, false);
    },
    async 'texto bíblico aparece com o nome e o crédito da tradução'() {
        const page = open((call) => (call.url.startsWith('/api/passage')
            ? [200, {version: 'Bíblia Livre', text: '16. texto', cached: false}] : null));
        assert.equal(page.$('passage-credit').hidden, true);
        page.type('bible-ref', 'João 3.16');
        await sleep(1000);
        assert.equal(page.$('passage-panel').textContent, 'Bíblia Livre16. texto');
        assert.equal(page.$('passage-credit').hidden, false);
        assert.match(page.$('passage-credit').textContent, /Diego Santos, Mario Sérgio e Marco Teles/);
    },
    async 'referência errada explica o que corrigir'() {
        const page = open((call) => (call.url.startsWith('/api/passage') ? [200, {error: 'João 3 tem 36 versículos.'}] : null));
        page.type('bible-ref', 'João 3:40');
        await sleep(1000);
        assert.equal(page.$('passage-panel').textContent, 'João 3 tem 36 versículos.');
        assert.equal(page.$('passage-credit').hidden, true);
    },
    async 'aviso sobre falta de fontes só acompanha a falta de fontes'() {
        const errors = [{error: 'Recusada.'}, {error: 'Sem trechos.', evidence_missing: true}];
        const page = open((call) => (call.url === '/api/analyze' ? [503, errors.shift()] : null));
        page.type('bible-ref', 'João 3:16');
        const button = page.dom.window.document.querySelector('[data-analysis-type]');
        button.click();
        await sleep(300);
        assert.equal(page.$('ai-output').textContent, 'Recusada.');
        button.click();
        await sleep(300);
        assert.match(page.$('ai-output').textContent, /^Sem trechos\. A falta de evidências/);
    },
};

(async () => {
    const results = await Promise.all(Object.entries(checks).map(async ([name, run]) => {
        try { await run(); console.log(`ok    ${name}`); return true; }
        catch (error) { console.log(`FALHA ${name}\n      ${error.message}`); return false; }
    }));
    process.exit(results.every(Boolean) ? 0 : 1);
})();
