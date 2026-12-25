(() => {
    'use strict';

    const app = document.getElementById('workspace-app');
    if (!app) return;

    const SERMON_ID = Number(app.dataset.sermonId);
    let csrfToken = app.dataset.csrfToken || '';
    const researchNotes = JSON.parse(document.getElementById('initial-research').textContent || '[]');
    const initialOutline = JSON.parse(document.getElementById('initial-outline').textContent || '{}');
    let lastAnalysis = null;
    let saveTimer = null;
    let passageTimer = null;
    let bibleCatalog = [];
    let savedVersion = app.dataset.updatedAt || '';
    let revision = 0;
    let savedRevision = 0;
    let savePromise = null;
    let saveConflict = false;
    let analysisController = null;
    let passageController = null;
    let chapterController = null;
    let pointId = 0;
    let lastEditAt = 0;
    let firstPendingAt = 0;
    let urgentSaves = 0;
    let retryDelay = 0;
    const SAVE_DEBOUNCE = 900;
    const SAVE_MAX_WAIT = 5000;
    const MAX_RESEARCH_ITEMS = 50;
    const MAX_NOTES_LENGTH = 50000;
    const MAX_POINTS = 8;
    const MAX_LENGTHS = {titulo: 500, texto_base: 500, explicacao: 12000, ilustracao: 8000, aplicacao: 8000, transicao: 2000};

    const $ = (id) => document.getElementById(id);

    function apiHeaders() {
        return {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken,
        };
    }

    // Depois de um novo login em outra aba, o token desta página deixa de valer.
    // Busca o token atual uma única vez e repete o pedido, sem perder a edição.
    async function apiFetch(url, options) {
        const response = await fetch(url, {...options, headers: apiHeaders()});
        if (![400, 401].includes(response.status)) return response;
        try {
            const session = await fetch('/api/session', {signal: options.signal});
            const token = session.ok ? (await session.json()).csrf_token : '';
            if (!token || token === csrfToken) return response;
            csrfToken = token;
        } catch (error) {
            if (error.name === 'AbortError') throw error;
            return response;
        }
        return fetch(url, {...options, headers: apiHeaders()});
    }

    // Texto colado de PDF ou Word pode trazer caracteres invisíveis que o servidor
    // recusa; um só deles impedia salvar o sermão inteiro.
    function cleanText(value) {
        return value
            .replace(/[\u000b\u000c]/g, '\n')
            .replace(/[\u0000-\u0008\u000e-\u001f\ufffe\uffff]/g, '')
            .replace(/[\ud800-\udbff](?![\udc00-\udfff])/g, '')
            .replace(/(^|[^\ud800-\udbff])[\udc00-\udfff]/g, '$1');
    }

    function cleanValues(value) {
        if (typeof value === 'string') return cleanText(value);
        if (Array.isArray(value)) return value.map(cleanValues);
        if (value && typeof value === 'object') {
            return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, cleanValues(item)]));
        }
        return value;
    }

    function showTab(tab, focus = false) {
        document.querySelectorAll('.tab-btn').forEach((button) => {
            const selected = button.dataset.tab === tab;
            button.classList.toggle('active', selected);
            button.setAttribute('aria-selected', String(selected));
            button.tabIndex = selected ? 0 : -1;
            if (focus && selected) button.focus();
        });
        for (const name of ['research', 'outline']) {
            const panel = $('tab-' + name);
            panel.classList.toggle('active', name === tab);
            panel.hidden = name !== tab;
        }
    }

    // Defence in depth: the server sanitizes HTML, but never insert its response
    // directly into the active DOM. Copy only the text-oriented Markdown subset.
    const safeTags = new Set(['A', 'BLOCKQUOTE', 'BR', 'CODE', 'EM', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'HR', 'LI', 'OL', 'P', 'PRE', 'STRONG', 'UL']);
    const droppedTags = new Set(['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'IMG', 'SVG', 'MATH', 'TEMPLATE', 'FORM', 'INPUT', 'BUTTON']);
    function safeHref(raw) {
        try {
            const url = new URL(raw || '');
            return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : '';
        } catch (_error) { return ''; }
    }
    function setSafeHtml(element, html) {
        const template = document.createElement('template');
        template.innerHTML = typeof html === 'string' ? html : '';
        const fragment = document.createDocumentFragment();
        function copy(node, target) {
            if (node.nodeType === Node.TEXT_NODE) {
                target.appendChild(document.createTextNode(node.textContent));
                return;
            }
            if (node.nodeType !== Node.ELEMENT_NODE || droppedTags.has(node.tagName)) return;
            if (!safeTags.has(node.tagName)) {
                [...node.childNodes].forEach((child) => copy(child, target));
                return;
            }
            const clean = document.createElement(node.tagName.toLowerCase());
            if (node.tagName === 'A') {
                const href = safeHref(node.getAttribute('href'));
                if (href) {
                    clean.href = href;
                    clean.target = '_blank';
                    clean.rel = 'noopener noreferrer nofollow';
                }
            }
            [...node.childNodes].forEach((child) => copy(child, clean));
            target.appendChild(clean);
        }
        [...template.content.childNodes].forEach((node) => copy(node, fragment));
        element.replaceChildren(fragment);
    }

    async function responseJson(response) {
        if (!(response.headers.get('Content-Type') || '').includes('json')) {
            return {};
        }
        try { return await response.json(); }
        catch (_error) { return {}; }
    }


    function makeField(labelText, field, value = '', rows = 0, placeholder = '') {
        const group = document.createElement('div');
        group.className = 'form-group';
        const label = document.createElement('label');
        label.textContent = labelText;
        group.appendChild(label);
        const control = rows > 0 ? document.createElement('textarea') : document.createElement('input');
        if (rows > 0) control.rows = rows;
        else control.type = 'text';
        control.dataset.field = field;
        control.id = `point-${++pointId}-${field}`;
        label.htmlFor = control.id;
        control.maxLength = MAX_LENGTHS[field];
        control.value = value || '';
        if (placeholder) control.placeholder = placeholder;
        control.addEventListener('input', scheduleSave);
        group.appendChild(control);
        return group;
    }

    function addPoint(data = {}) {
        if ($('points-container').children.length >= MAX_POINTS) return;
        const point = document.createElement('div');
        point.className = 'sermon-point';
        point.appendChild(makeField('Título do tópico', 'titulo', data.titulo, 0, 'Movimento do texto'));
        point.appendChild(makeField('Texto base', 'texto_base', data.texto_base, 0, 'Verso(s) que sustentam o ponto'));
        point.appendChild(makeField('Elucidação / Explicação', 'explicacao', data.explicacao, 5));
        point.appendChild(makeField('Ilustração', 'ilustracao', data.ilustracao, 3));
        point.appendChild(makeField('Aplicação', 'aplicacao', data.aplicacao, 4));
        point.appendChild(makeField('Transição', 'transicao', data.transicao, 2));

        const actions = document.createElement('div');
        actions.className = 'point-actions';
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'btn-link-danger';
        remove.textContent = 'Excluir tópico';
        remove.addEventListener('click', () => {
            point.remove();
            $('add-point').disabled = false;
            scheduleSave();
        });
        actions.appendChild(remove);
        point.appendChild(actions);
        $('points-container').appendChild(point);
        $('add-point').disabled = $('points-container').children.length >= MAX_POINTS;
    }

    function collectOutline() {
        const topicos = [...document.querySelectorAll('.sermon-point')].map((el) => ({
            titulo: el.querySelector('[data-field="titulo"]').value,
            texto_base: el.querySelector('[data-field="texto_base"]').value,
            explicacao: el.querySelector('[data-field="explicacao"]').value,
            ilustracao: el.querySelector('[data-field="ilustracao"]').value,
            aplicacao: el.querySelector('[data-field="aplicacao"]').value,
            transicao: el.querySelector('[data-field="transicao"]').value,
        }));
        return {
            ict: $('ict').value,
            tese: $('tese').value,
            fcd: $('fcd').value,
            proposito_redentivo: $('proposito-redentivo').value,
            proposito_basico: $('prop-basico').value,
            proposito_especifico: $('prop-especifico').value,
            intro: $('intro').value,
            topicos,
            conexao_cristocentrica: $('conexao-cristocentrica').value,
            conclusao: $('conclusao').value,
        };
    }

    function setSaveStatus(message, {error = false, conflict = false} = {}) {
        $('autosave-indicator').textContent = message;
        $('retry-save').hidden = !error || conflict;
        $('recover-draft').hidden = !error;
    }

    function snapshot() {
        return cleanValues({
            reference: $('bible-ref').value.trim(),
            research_notes: researchNotes,
            outline: collectOutline(),
        });
    }

    function scheduleSave() {
        revision += 1;
        lastEditAt = Date.now();
        if (!firstPendingAt) firstPendingAt = lastEditAt;
        if (saveConflict) {
            setSaveStatus('Conflito: outra aba salvou. Baixe seu rascunho.', {error: true, conflict: true});
            return;
        }
        setSaveStatus('Alterações pendentes…');
        clearTimeout(saveTimer);
        saveTimer = setTimeout(flushSave, remainingWait());
    }

    // Espera uma pausa na digitação, mas nunca deixa mais de 5 segundos sem gravar.
    function remainingWait() {
        const now = Date.now();
        return Math.max(0, Math.min(SAVE_DEBOUNCE - (now - lastEditAt), SAVE_MAX_WAIT - (now - firstPendingAt)));
    }

    // Falhas passageiras (rede, limite, servidor) se resolvem sozinhas: tenta de novo.
    function retryLater() {
        retryDelay = Math.min(60000, retryDelay ? retryDelay * 2 : 5000);
        clearTimeout(saveTimer);
        saveTimer = setTimeout(flushSave, retryDelay);
    }

    // Para sair da página ou exportar: só confirma quando tudo estiver gravado.
    async function saveAll() {
        urgentSaves += 1;
        try {
            while (await flushSave()) {
                if (savedRevision === revision) return true;
            }
            return false;
        } finally { urgentSaves -= 1; }
    }

    // Only one PATCH in flight. Each acknowledgement applies to the exact
    // revision sent; changes made meanwhile get a new PATCH in order.
    function flushSave() {
        clearTimeout(saveTimer);
        saveTimer = null;
        if (savePromise) return savePromise;
        if (saveConflict) return Promise.resolve(false);
        if (savedRevision === revision) return Promise.resolve(true);
        savePromise = (async () => {
            while (savedRevision < revision) {
                const sentRevision = revision;
                firstPendingAt = 0;
                const payload = snapshot();
                payload.expected_updated_at = savedVersion;
                setSaveStatus('Salvando…');
                try {
                    const response = await apiFetch(`/api/sermons/${SERMON_ID}`, {
                        method: 'PATCH',
                        body: JSON.stringify(payload),
                    });
                    const data = await responseJson(response);
                    if (response.status === 409) {
                        saveConflict = true;
                        setSaveStatus('Conflito: outra aba salvou. Baixe seu rascunho.', {error: true, conflict: true});
                        return false;
                    }
                    if (!response.ok || data.ok !== true) {
                        const message = response.status === 401 || response.redirected
                            ? 'Sessão expirada. Entre de novo em outra aba e clique em Tentar salvar.'
                            : (data.error || 'Não foi possível salvar; tente novamente.');
                        setSaveStatus(message, {error: true});
                        if (response.status === 429 || response.status >= 500) retryLater();
                        return false;
                    }
                    if (typeof data.updated_at === 'string') savedVersion = data.updated_at;
                    savedRevision = sentRevision;
                    retryDelay = 0;
                } catch (_error) {
                    setSaveStatus('Sem conexão. Alterações ainda nesta aba; nova tentativa automática.', {error: true});
                    retryLater();
                    return false;
                }
                if (savedRevision < revision && !urgentSaves && remainingWait() > 0) {
                    // Digitação em andamento: não dispara um pedido por tecla.
                    setSaveStatus('Alterações pendentes…');
                    clearTimeout(saveTimer);
                    saveTimer = setTimeout(flushSave, remainingWait());
                    return true;
                }
            }
            setSaveStatus(`Salvo às ${new Date().toLocaleTimeString('pt-BR')}`);
            return true;
        })().finally(() => { savePromise = null; });
        return savePromise;
    }

    function downloadDraft() {
        // Explicit user action only: never persist the draft in shared browser cache.
        const blob = new Blob([JSON.stringify(snapshot(), null, 2)], {type: 'application/json'});
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `exposibot-rascunho-local-${SERMON_ID}.json`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    function setAnalysisBusy(busy) {
        $('loading').hidden = !busy;
        $('ai-output').classList.toggle('is-loading', busy);
        $('ai-output').setAttribute('aria-busy', String(busy));
        document.querySelectorAll('[data-analysis-type]').forEach((button) => { button.disabled = busy; });
    }

    function invalidateAnalysis(message = 'Referência alterada. Selecione uma lente de análise novamente.') {
        if (analysisController) analysisController.abort();
        analysisController = null;
        lastAnalysis = null;
        $('incorporate-note').disabled = true;
        $('ai-output').textContent = message;
        setAnalysisBusy(false);
    }

    async function analyze(type) {
        const reference = $('bible-ref').value.trim();
        if (!reference) {
            window.alert('Digite a referência bíblica.');
            $('bible-ref').focus();
            return;
        }
        if (analysisController) return;
        invalidateAnalysis('Consultando as fontes disponíveis para esta referência…');
        const controller = new AbortController();
        analysisController = controller;
        setAnalysisBusy(true);
        try {
            const response = await apiFetch('/api/analyze', {
                method: 'POST',
                signal: controller.signal,
                body: JSON.stringify({texto: reference, tipo: type}),
            });
            const data = await responseJson(response);
            if (analysisController !== controller || reference !== $('bible-ref').value.trim()) return;
            if (!response.ok || data.error || typeof data.markdown !== 'string' || !data.markdown.trim()) {
                const message = response.status === 401 || response.redirected
                    ? 'Sessão expirada. Salve o rascunho e entre novamente.'
                    : (data.error || 'Não foi possível concluir a análise.');
                $('ai-output').textContent = message + (data.evidence_missing
                    ? ' A falta de evidências recuperadas nesta pesquisa não significa que não existam fontes sobre o assunto.' : '');
                return;
            }
            setSafeHtml($('ai-output'), data.html);
            if (!$('ai-output').textContent.trim()) $('ai-output').textContent = data.markdown;
            lastAnalysis = {reference, type, markdown: data.markdown, html: data.html};
            $('incorporate-note').disabled = false;
        } catch (error) {
            if (analysisController === controller && error.name !== 'AbortError') $('ai-output').textContent = 'Erro de conexão. Nenhuma nova análise foi incorporada.';
        } finally {
            if (analysisController === controller) {
                analysisController = null;
                setAnalysisBusy(false);
            }
        }
    }

    function incorporate() {
        if (!lastAnalysis || lastAnalysis.reference !== $('bible-ref').value.trim()) return;
        const captured = lastAnalysis;
        // Do not silently combine notes from different passages.
        const escapedReference = captured.reference.replace(/[\\`*_{}\[\]<>]/g, '\\$&');
        const markdown = `Referência analisada: ${escapedReference}\n\n${captured.markdown}`;
        const note = {tipo: captured.type, markdown};
        const length = [...researchNotes, note].reduce((total, item) => total + item.tipo.length + item.markdown.length, 0);
        if (researchNotes.length >= MAX_RESEARCH_ITEMS || length > MAX_NOTES_LENGTH) {
            window.alert('Limite de notas atingido. Exporte a pesquisa existente ou remova notas antes de incorporar.');
            return;
        }
        if (researchNotes.some((item) => item.tipo === note.tipo && item.markdown === note.markdown)) {
            $('incorporate-note').disabled = true;
            lastAnalysis = null;
            return;
        }
        researchNotes.push(note);
        const item = document.createElement('div');
        item.className = 'note-item';
        item.dataset.noteIndex = String(researchNotes.length - 1);
        const tag = document.createElement('span');
        tag.className = 'note-tag';
        tag.textContent = `[${captured.type}]`;
        const body = document.createElement('div');
        body.className = 'note-body';
        setSafeHtml(body, captured.html);
        if (!body.textContent.trim()) body.textContent = captured.markdown;
        const reference = document.createElement('p');
        reference.textContent = `Referência analisada: ${captured.reference}`;
        body.prepend(reference);
        const remove = document.createElement('button');
        remove.className = 'btn-link-danger remove-note';
        remove.type = 'button';
        remove.textContent = 'Remover nota';
        item.append(tag, body, remove);
        $('staged-content').appendChild(item);
        $('staged-content').scrollTop = $('staged-content').scrollHeight;
        lastAnalysis = null;
        $('incorporate-note').disabled = true;
        scheduleSave();
    }

    function removeNote(event) {
        const button = event.target.closest('.remove-note');
        if (!button) return;
        const item = button.closest('.note-item');
        const index = Number(item?.dataset.noteIndex);
        if (!Number.isInteger(index) || index < 0 || index >= researchNotes.length) return;
        if (!window.confirm('Remover esta nota do material coletado?')) return;
        researchNotes.splice(index, 1);
        item.remove();
        $('staged-content').querySelectorAll('.note-item').forEach((note, i) => { note.dataset.noteIndex = String(i); });
        scheduleSave();
    }

    function applySuggestion(data) {
        $('ict').value = data.ict || '';
        $('tese').value = data.tese || '';
        $('fcd').value = data.fcd || '';
        $('proposito-redentivo').value = data.proposito_redentivo || '';
        $('prop-basico').value = data.proposito_basico || '';
        $('prop-especifico').value = data.proposito_especifico || '';
        $('intro').value = data.intro || '';
        $('conexao-cristocentrica').value = data.conexao_cristocentrica || '';
        $('conclusao').value = data.conclusao || '';
        $('points-container').replaceChildren();
        const points = Array.isArray(data.topicos) ? data.topicos : [];
        $('add-point').disabled = false;
        points.forEach(addPoint);
        scheduleSave();
    }

    async function suggestSermon() {
        const notesText = researchNotes.map((note) => `[${note.tipo}]\n${note.markdown}`).join('\n\n');
        if (!notesText.trim()) {
            window.alert('Incorpore e confira as notas de pesquisa antes de solicitar o esboço.');
            return;
        }
        if (notesText.length > MAX_NOTES_LENGTH) {
            window.alert('As notas excedem o limite de uma única geração. Exporte e reduza o material antes de prosseguir.');
            return;
        }
        const startingRevision = revision;
        const reference = $('bible-ref').value.trim();
        const existingOutline = collectOutline();
        const outlineHasText = Object.entries(existingOutline).some(([key, value]) => key === 'topicos'
            ? value.some((point) => Object.values(point).some((text) => text.trim()))
            : value.trim());
        // Notes from older versions may lack a passage record. Never delete them
        // automatically; ask for confirmation before replacing a prior outline.
        const caution = [
            notesText.trim().length < 50 ? 'Há poucas notas de pesquisa.' : '',
            outlineHasText ? 'A sugestão substituirá o esboço atual.' : '',
            'Confira se todas as notas e fontes correspondem à passagem atual.',
            'Gerar um rascunho não validado do material coletado?',
        ].filter(Boolean).join(' ');
        if (!window.confirm(caution)) return;
        const button = $('suggest-sermon');
        const status = $('suggest-status');
        if (button.disabled) return;
        button.disabled = true;
        button.textContent = 'Estruturando sermão…';
        status.hidden = false;
        status.textContent = 'Gerando rascunho. Você pode continuar editando; a sugestão não sobrescreverá alterações feitas durante o processamento.';
        try {
            const response = await apiFetch('/api/suggest_sermon', {
                method: 'POST',
                body: JSON.stringify({notes: notesText, reference}),
            });
            const data = await responseJson(response);
            if (!response.ok || data.error || !Array.isArray(data.topicos)) {
                status.textContent = response.status === 401 || response.redirected
                    ? 'Sessão expirada. Salve o rascunho e entre novamente.'
                    : data.error || 'A IA não retornou uma estrutura válida.';
                return;
            }
            if (startingRevision !== revision) {
                status.textContent = 'O material foi alterado durante a geração. A sugestão não foi aplicada; solicite novamente se desejar.';
                return;
            }
            applySuggestion(data);
            const notices = Array.isArray(data._avisos) ? data._avisos.filter((item) => typeof item === 'string') : [];
            status.textContent = ['Rascunho incorporado; audite e revise o conteúdo antes de usar.', ...notices].join(' ');
        } catch (_error) {
            status.textContent = 'Erro de conexão ao gerar o esboço. As edições foram preservadas.';
        } finally {
            button.disabled = false;
            button.textContent = '✨ Sugestão da IA';
        }
    }

    function invalidatePassage() {
        if (passageController) passageController.abort();
        passageController = null;
        $('passage-panel').replaceChildren();
        $('passage-panel').hidden = true;
        $('passage-credit').hidden = true;
    }

    async function fetchPassage() {
        const reference = $('bible-ref').value.trim();
        const panel = $('passage-panel');
        invalidatePassage();
        if (!reference) return;
        const controller = new AbortController();
        passageController = controller;
        try {
            const query = new URLSearchParams({ref: reference, sermon_id: String(SERMON_ID)});
            const response = await fetch(`/api/passage?${query.toString()}`, {signal: controller.signal});
            const data = await responseJson(response);
            if (passageController !== controller || reference !== $('bible-ref').value.trim()) return;
            if (!response.ok || !data.text) {
                panel.textContent = data.error || 'Texto bíblico não recuperado. Confira a referência e consulte o texto original.';
                panel.hidden = false;
                return;
            }
            const version = document.createElement('span');
            version.className = 'version-tag';
            version.textContent = data.version || '';
            const text = document.createElement('div');
            text.className = 'passage-text';
            text.textContent = data.text;
            panel.replaceChildren(version, text);
            panel.hidden = false;
            $('passage-credit').hidden = false;
        } catch (error) {
            if (passageController === controller && error.name !== 'AbortError') {
                panel.textContent = 'Texto bíblico temporariamente indisponível.';
                panel.hidden = false;
            }
        } finally {
            if (passageController === controller) passageController = null;
        }
    }

    function resetSelect(select, placeholder) {
        select.replaceChildren();
        const option = document.createElement('option');
        option.value = '';
        option.textContent = placeholder;
        select.appendChild(option);
    }

    async function loadBibleCatalog() {
        const status = $('bible-picker-status');
        try {
            const response = await fetch('/api/bible/catalog');
            const data = await response.json();
            if (!response.ok || !Array.isArray(data.books)) throw new Error('catalog');
            bibleCatalog = data.books;
            resetSelect($('bible-book'), 'Selecione…');
            bibleCatalog.forEach((book) => {
                const option = document.createElement('option');
                option.value = book.abbr;
                option.textContent = book.name;
                option.dataset.chapters = String(book.chapters);
                $('bible-book').appendChild(option);
            });
            status.textContent = `Versão de consulta: ${data.version}`;
        } catch (_error) {
            status.textContent = 'A seleção guiada está temporariamente indisponível; o campo livre continua funcionando.';
        }
    }

    function populateChapters() {
        if (chapterController) chapterController.abort();
        chapterController = null;
        $('bible-picker-status').textContent = '';
        const book = bibleCatalog.find((item) => item.abbr === $('bible-book').value);
        resetSelect($('bible-chapter'), '—');
        resetSelect($('bible-verse-start'), 'Todos');
        resetSelect($('bible-verse-end'), '—');
        $('bible-verse-start').disabled = true;
        $('bible-verse-end').disabled = true;
        $('apply-bible-selection').disabled = true;
        if (!book) {
            $('bible-chapter').disabled = true;
            return;
        }
        for (let chapter = 1; chapter <= book.chapters; chapter += 1) {
            const option = document.createElement('option');
            option.value = String(chapter);
            option.textContent = String(chapter);
            $('bible-chapter').appendChild(option);
        }
        $('bible-chapter').disabled = false;
    }

    async function populateVerses() {
        if (chapterController) chapterController.abort();
        chapterController = null;
        const book = $('bible-book').value;
        const chapter = $('bible-chapter').value;
        resetSelect($('bible-verse-start'), 'Todos');
        resetSelect($('bible-verse-end'), '—');
        $('bible-verse-start').disabled = true;
        $('bible-verse-end').disabled = true;
        $('apply-bible-selection').disabled = !book || !chapter;
        if (!book || !chapter) return;
        $('bible-picker-status').textContent = 'Carregando versículos…';
        const controller = new AbortController();
        chapterController = controller;
        try {
            const query = new URLSearchParams({book, chapter});
            const response = await fetch(`/api/bible/chapter?${query.toString()}`, {signal: controller.signal});
            const data = await responseJson(response);
            if (chapterController !== controller || book !== $('bible-book').value || chapter !== $('bible-chapter').value) return;
            if (!response.ok || !Array.isArray(data.verses)) throw new Error('chapter');
            data.verses.forEach((verse) => {
                for (const select of [$('bible-verse-start'), $('bible-verse-end')]) {
                    const option = document.createElement('option');
                    option.value = String(verse.number);
                    option.textContent = String(verse.number);
                    select.appendChild(option);
                }
            });
            $('bible-verse-start').disabled = false;
            $('bible-verse-end').disabled = false;
            $('bible-picker-status').textContent = `Capítulo carregado · ${data.version}`;
        } catch (error) {
            if (chapterController === controller && error.name !== 'AbortError') $('bible-picker-status').textContent = 'Não foi possível carregar os versículos; ainda é possível selecionar o capítulo inteiro.';
        } finally {
            if (chapterController === controller) chapterController = null;
        }
    }

    function applyBibleSelection() {
        const book = bibleCatalog.find((item) => item.abbr === $('bible-book').value);
        const chapter = $('bible-chapter').value;
        if (!book || !chapter) return;
        const start = $('bible-verse-start').value;
        const end = $('bible-verse-end').value;
        let reference = `${book.name} ${chapter}`;
        if (start) {
            reference += `:${start}`;
            if (end && Number(end) >= Number(start) && end !== start) reference += `-${end}`;
        }
        $('bible-ref').value = reference;
        referenceChanged();
        clearTimeout(passageTimer);
        fetchPassage();
    }

    function referenceChanged() {
        invalidateAnalysis();
        invalidatePassage();
        scheduleSave();
        clearTimeout(passageTimer);
        passageTimer = setTimeout(fetchPassage, 700);
    }

    document.querySelectorAll('[data-show-tab]').forEach((button) => {
        button.addEventListener('click', () => showTab(button.dataset.showTab, button.getAttribute('role') !== 'tab'));
    });
    document.querySelectorAll('.tab-btn').forEach((button) => {
        button.addEventListener('keydown', (event) => {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
            event.preventDefault();
            const destination = event.key === 'Home' ? 'research' : event.key === 'End' ? 'outline' : (button.dataset.tab === 'research' ? 'outline' : 'research');
            showTab(destination, true);
        });
    });
    document.querySelectorAll('[data-save-before-nav]').forEach((link) => {
        link.addEventListener('click', async (event) => {
            // Open only after the server has acknowledged all edits. On
            // failure stay here, offering recovery instead of stale export.
            event.preventDefault();
            if (link.getAttribute('aria-disabled') === 'true') return;
            link.setAttribute('aria-disabled', 'true');
            const preview = link.target === '_blank' ? window.open('about:blank', '_blank') : null;
            if (preview) preview.opener = null;
            const saved = await saveAll();
            link.removeAttribute('aria-disabled');
            if (saved) {
                if (preview && !preview.closed) preview.location.replace(link.href);
                else window.location.assign(link.href);
            } else if (preview && !preview.closed) preview.close();
        });
    });
    // Do not lose pending edits on a refresh, browser close or external navigation.
    window.addEventListener('beforeunload', (event) => {
        if (savedRevision !== revision) {
            event.preventDefault();
            event.returnValue = '';
        }
    });
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden' && !saveConflict) void flushSave();
    });
    document.querySelectorAll('[data-analysis-type]').forEach((button) => {
        button.addEventListener('click', () => analyze(button.dataset.analysisType));
    });
    $('incorporate-note').addEventListener('click', incorporate);
    $('staged-content').addEventListener('click', removeNote);
    $('staged-content').querySelectorAll('.note-body a').forEach((link) => {
        const href = safeHref(link.getAttribute('href'));
        if (href) {
            link.href = href;
            link.target = '_blank';
            link.rel = 'noopener noreferrer nofollow';
        } else link.removeAttribute('href');
    });
    $('retry-save').addEventListener('click', () => { void saveAll(); });
    window.addEventListener('online', () => { if (savedRevision !== revision) void flushSave(); });
    $('recover-draft').addEventListener('click', downloadDraft);
    $('suggest-sermon').addEventListener('click', suggestSermon);
    $('add-point').addEventListener('click', () => {
        addPoint({});
        scheduleSave();
    });
    document.querySelectorAll('[data-save-field]').forEach((control) => {
        control.addEventListener(control.tagName === 'SELECT' ? 'change' : 'input', scheduleSave);
    });
    $('bible-ref').addEventListener('input', referenceChanged);
    $('bible-book').addEventListener('change', populateChapters);
    $('bible-chapter').addEventListener('change', populateVerses);
    $('bible-verse-start').addEventListener('change', () => {
        const start = Number($('bible-verse-start').value || 0);
        const endSelect = $('bible-verse-end');
        [...endSelect.options].forEach((option) => {
            option.disabled = Boolean(option.value) && Number(option.value) < start;
        });
        if (Number(endSelect.value || 0) < start) endSelect.value = '';
    });
    $('apply-bible-selection').addEventListener('click', applyBibleSelection);

    const initialPoints = Array.isArray(initialOutline.topicos) ? initialOutline.topicos : [{}];
    initialPoints.forEach(addPoint);
    loadBibleCatalog();
    if ($('bible-ref').value) fetchPassage();
})();
