'use strict';
// Getting the elements of the page and the session token
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="csrf-token"]').content;
let examples = [];
let selected = null;
let currentSummary = null;
let currentJob = null;
let lastState = null;
let lastRevision = null;
let pollBusy = false;
// Functions for communicating with the server
async function api(path, body) {
    const options = { credentials: 'same-origin', cache: 'no-store' };
    if (body !== undefined) {
        options.method = 'POST';
        options.headers = { 'Content-Type': 'application/json', 'X-BugFixer-Token': token };
        options.body = JSON.stringify(body);
    }
    const response = await fetch(path, options);
    if (!response.ok) {
        let message = await response.text();
        try {
            const parsed = JSON.parse(message);
            message = typeof parsed.detail === 'string' ? parsed.detail : JSON.stringify(parsed.detail);
        }
        catch (_) { }
        throw Error(message || response.statusText);
    }
    return response.json();
}
function text(id, value) {
    $(id).textContent = value;
}
// Setting the options according to the language
function syncLanguage() {
    const language = $('language').value;
    const fullSuiteOnly = language === 'java' || language === 'custom' || language === 'adaptive';
    $('test').disabled = fullSuiteOnly;
    if (fullSuiteOnly)
        $('test').value = '';
    $('profilePanel').hidden = language !== 'custom';
    let note = 'Automatic mode uses existing tests when available, otherwise a generated standalone probe or static analysis.';
    if (language === 'java') {
        note = 'Java uses the full JUnit 5 suite.';
    } else if (language === 'adaptive') {
        note = 'Standalone probes or static analysis, without an existing testing framework.';
    } else if (language === 'custom') {
        note = 'Custom execution uses a developer-approved full-suite profile.';
    }
    text('languageNote', note);
}
$('detect').onclick = async () => {
    try {
        const detectedProject = await api('/api/detect', { repo: $('repo').value });
        text('detected', JSON.stringify(detectedProject, null, 2));
        $('language').value = 'auto';
        syncLanguage();
    }
    catch (e) {
        text('detected', e.message);
    }
};
// Checking if the local services are running
async function health() {
    text('health', 'Checking connections…');
    try {
        const serviceStatus = await api('/api/health');
        text('health', `Ollama: ${serviceStatus.ollama ? 'connected' : 'not reachable'}  ·  Docker: ${serviceStatus.docker ? 'running' : 'not reachable'}  ·  Python image: ${serviceStatus.images.python ? 'ready' : 'not built'}  ·  Java image: ${serviceStatus.images.java ? 'ready' : 'not built'}  ·  CNN: ${serviceStatus.images.cnn ? 'ready' : 'not built'}  ·  Scheduler: ${serviceStatus.images.scheduler ? 'ready' : 'not built'}`);
        $('models').replaceChildren();
        for (const modelEntry of serviceStatus.models) {
            const option = document.createElement('option');
            option.value = modelEntry;
            $('models').append(option);
        }
    }
    catch (e) {
        text('health', e.message);
    }
}
// Loading previous investigations
async function history() {
    try {
        const rows = await api('/api/runs');
        $('historyList').replaceChildren();
        if (!rows.length) {
            const emptyMessage = document.createElement('p');
            emptyMessage.className = 'muted';
            emptyMessage.textContent = 'No completed runs yet.';
            $('historyList').append(emptyMessage);
        }
        for (const runSummary of rows) {
            const runButton = document.createElement('button');
            runButton.type = 'button';
            runButton.className = 'run' + (selected === runSummary.id ? ' active' : '');
            runButton.textContent = runSummary.bug || runSummary.id;
            const runDetails = document.createElement('small');
            runDetails.textContent = `${runSummary.id} · ${runSummary.language} · ${runSummary.result}`;
            runButton.append(runDetails);
            runButton.onclick = () => show(runSummary.id, true).catch(e => text('jobError', e.message));
            $('historyList').append(runButton);
        }
    }
    catch (e) {
        text('jobError', e.message);
    }
}
function loadFrame(id) {
    const url = '/api/runs/' + encodeURIComponent(id) + '/inspector';
    $('inspectorFrame').src = url + '?t=' + Date.now();
    $('inspectorFrame').hidden = false;
    $('empty').hidden = true;
    $('openInspector').href = url;
    $('openInspector').hidden = false;
}
// Showing the results and the proposed changes
function showSummary(runSummary) {
    currentSummary = runSummary;
    text('runDescription', `${runSummary.bug || 'Investigation in progress'}${runSummary.language ? ' · ' + runSummary.language : ''}${runSummary.model ? ' · ' + (runSummary.provider || 'ollama') + ': ' + runSummary.model : ''}`);
    $('reviewPanel').hidden = runSummary.result === 'RUNNING';
    text('reviewStatus', `${runSummary.result} / ${runSummary.decision}`);
    const evaluation = runSummary.independent_evaluation;
    const scores = [];
    if (evaluation) {
        scores.push(`Independent benchmark check: ${evaluation.independent_status} (${evaluation.scenario})`);
        for (const [label, score] of [['Visible checks', evaluation.visible_score], ['Held-out checks', evaluation.independent_score]]) {
            if (score) scores.push(`${label}: ${score.passed}/${score.total}`);
        }
        if (evaluation.candidate_kind === 'partial') scores.push('Best partial candidate (not applied)');
    }
    text('independentResult', scores.join(' · '));
    $('reviewButtons').hidden = !(runSummary.patch && ['TESTS_PASSED_REVIEW_REQUIRED', 'UNVERIFIED_REVIEW_REQUIRED'].includes(runSummary.result) && runSummary.decision !== 'APPLIED_TO_ORIGINAL');
    $('patchPreview').hidden = !runSummary.patch_text;
    text('patchLabel', runSummary.patch_label || 'Proposed patch');
    $('patchDiff').replaceChildren();
    for (const line of (runSummary.patch_text || '').split('\n')) {
        const span = document.createElement('span');
        span.className = line.startsWith('+') ? 'added' : line.startsWith('-') ? 'removed' : '';
        span.textContent = line + '\n';
        $('patchDiff').append(span);
    }
    let reviewHelp = 'Old or unverified run: no automatic application is available.';
    if (runSummary.decision === 'APPLIED_TO_ORIGINAL') {
        reviewHelp = 'Applied to original files. Backup: ' + (runSummary.application?.backup || 'saved in run folder');
    } else if (runSummary.application_available) {
        reviewHelp = '';
        if (runSummary.verification?.method === 'generated_probe') {
            reviewHelp = 'Only a generated reproduction probe verified this repair; independent tests may be absent. Review the evidence before accepting. ';
        }
        if (runSummary.benchmark_fresh_copy) {
            reviewHelp += 'Accept & apply changes only this run’s fresh benchmark copy and saves a backup. Future runs start from the defective seed. ';
        } else {
            reviewHelp += 'Accept & apply writes the tested changes to the original repository and saves a backup. ';
        }
        reviewHelp += 'If files changed since testing, application is refused.';
    }
    text('reviewHelp', reviewHelp);
    document.querySelector('[data-decision=a]').textContent = runSummary.application_available ? 'Accept & apply' : 'Accept for manual use';
    $('downloads').replaceChildren();
    for (const [kind, label, yes] of [['bundle', 'Download run bundle', runSummary.bundle], ['patch', 'Download patch', runSummary.patch], ['report', 'Report JSON', runSummary.result !== 'RUNNING'], ['trace', 'Trace JSONL', runSummary.result !== 'RUNNING']]) {
        if (!yes)
            continue;
        const downloadLink = document.createElement('a');
        downloadLink.href = `/api/runs/${encodeURIComponent(runSummary.id)}/download/${kind}`;
        downloadLink.textContent = label;
        $('downloads').append(downloadLink);
    }
}
async function show(id, reload = false) {
    const runSummary = await api('/api/runs/' + encodeURIComponent(id));
    if (selected !== id || reload)
        loadFrame(id);
    selected = id;
    showSummary(runSummary);
    await history();
}
async function poll() {
    if (pollBusy)
        return;
    pollBusy = true;
    try {
        const jobStatus = await api('/api/status');
        jobRunning = jobStatus.state === 'running';
        if (lastProvider !== $('provider').value)
            syncProvider();
        else
            renderProvider();
        const statusLabels = {
            running: 'Investigation running',
            finished: 'Investigation completed',
            error: 'Error'
        };
        text('jobStatus', statusLabels[jobStatus.state] || 'Idle');
        text('jobError', jobStatus.error || '');
        const changed = currentJob !== jobStatus.job_id;
        const finished = lastState === 'running' && jobStatus.state !== 'running';
        if (changed) {
            currentJob = jobStatus.job_id;
            if (jobStatus.state === 'running') {
                selected = null;
                lastRevision = null;
            }
        }
        if (jobStatus.run_id && (changed || finished || !selected)) {
            await show(jobStatus.run_id, true);
            lastRevision = jobStatus.revision;
        }
        else if (jobStatus.run_id === selected && jobStatus.state === 'running' && lastRevision !== jobStatus.revision) {
            loadFrame(selected);
            lastRevision = jobStatus.revision;
        }
        lastState = jobStatus.state;
    }
    catch (e) {
        text('jobError', e.message);
    }
    finally {
        pollBusy = false;
    }
}
$('launch').onsubmit = async (e) => {
    e.preventDefault();
    renderProvider();
    const cloud = $('provider').value === 'chatgpt';
    if (cloud && !cloudReady()) {
        text('formMessage', 'Connect ChatGPT, refresh the model list, select a model, and authorize project data first.');
        return;
    }
    text('formMessage', 'Starting…');
    launchBusy = true;
    updateStart();
    try {
        const jobStatus = await api('/api/runs', {
            repo: $('repo').value,
            bug: $('bug').value,
            language: $('language').value,
            test: $('test').value || null,
            provider: $('provider').value,
            cloud_consent: $('cloudConsent').checked,
            model: cloud ? $('cloudModel').value : $('model').value.trim(),
            context: Number($('context').value),
            thinking: $('thinking').checked,
            max_attempts: Number($('maxAttempts').value),
            diagnosis_actions: Number($('diagnosisActions').value),
            repair_actions: Number($('repairActions').value),
            max_minutes: Number($('maxMinutes').value),
            retain_partial: $('retainPartial').checked,
            rediagnose: $('rediagnose').checked,
            failure_coverage: $('failureCoverage').checked,
            profile: !$('profilePanel').hidden && $('profile').value.trim() ? JSON.parse($('profile').value) : null
        });
        selected = null;
        currentJob = jobStatus.job_id;
        lastState = 'running';
        $('reviewPanel').hidden = true;
        $('inspectorFrame').hidden = true;
        $('empty').hidden = false;
        $('openInspector').hidden = true;
        text('formMessage', 'Investigation started. You can follow progress here.');
        await poll();
    }
    catch (err) {
        text('formMessage', err.message);
    }
    finally {
        launchBusy = false;
        updateStart();
    }
};
$('example').onchange = () => {
    const example = examples[Number($('example').value)];
    if ($('example').value === '' || !example)
        return;
    $('repo').value = example.repo;
    $('bug').value = example.bug;
    $('language').value = example.language;
    $('test').value = '';
    syncLanguage();
};
$('language').onchange = syncLanguage;
$('healthButton').onclick = health;
$('refreshHistory').onclick = history;
for (const b of document.querySelectorAll('[data-decision]'))
    b.onclick = async () => {
        if (!selected)
            return;
        const id = selected;
        if (b.dataset.decision === 'a' && currentSummary?.application_available && !window.confirm(currentSummary.benchmark_fresh_copy ? 'Apply the verified patch to this run’s disposable benchmark copy?' : 'Apply the verified patch to the original repository? A backup will be saved.'))
            return;
        const buttons = document.querySelectorAll('[data-decision]');
        buttons.forEach(x => x.disabled = true);
        try {
            const reviewResult = await api(`/api/runs/${encodeURIComponent(id)}/review`, { decision: b.dataset.decision });
            if (id === selected) {
                await show(id, true);
                text('reviewMessage', reviewResult.decision === 'APPLIED_TO_ORIGINAL' ? 'Patch applied to original files. Backup saved. Run bundle updated.' : 'Decision recorded. Original files unchanged.');
            }
            await history();
        }
        catch (e) {
            text('reviewMessage', e.message);
        }
        finally {
            buttons.forEach(x => x.disabled = false);
        }
    };
(async () => {
    try {
        const configuration = await api('/api/config');
        examples = configuration.examples;
        text('root', configuration.runs_root);
        examples.forEach((example, i) => {
            const option = document.createElement('option');
            option.value = i;
            option.textContent = example.name;
            $('example').append(option);
        });
        syncLanguage();
        await history();
        await poll();
        setInterval(poll, 2000);
        health();
    }
    catch (e) {
        text('jobError', e.message);
    }
})();
// Settings for the ChatGPT connection
let jobRunning = false;
let launchBusy = false;
let cloudBusy = false;
let connected = false;
let catalog = [];
let syncId = 0;
let lastProvider = null;
function cloudReady() {
    return connected && !cloudBusy && catalog.includes($('cloudModel').value) && $('cloudConsent').checked;
}
function updateStart() {
    $('start').disabled = jobRunning || launchBusy || ($('provider').value === 'chatgpt' && !cloudReady());
}
// Showing the fields for the selected AI provider
function renderProvider() {
    const cloud = $('provider').value === 'chatgpt';
    $('chatgptPanel').hidden = !cloud;
    $('model').hidden = cloud;
    $('model').disabled = cloud;
    $('model').required = !cloud;
    $('localModelLabel').hidden = cloud;
    $('context').disabled = cloud;
    $('thinking').disabled = cloud;
    $('cloudConsent').disabled = !cloud;
    $('cloudConsent').required = cloud;
    $('cloudModel').disabled = !cloud || cloudBusy || !catalog.length;
    $('cloudModel').required = cloud;
    $('connectChatGPT').hidden = connected;
    $('disconnectChatGPT').hidden = !connected;
    $('refreshCloudModels').disabled = cloudBusy;
    $('testCloud').disabled = jobRunning || cloudBusy || !connected || !catalog.includes($('cloudModel').value);
    updateStart();
}
// Getting the connection status and available models
async function syncProvider() {
    lastProvider = $('provider').value;
    const serial = ++syncId;
    const previous = $('cloudModel').value;
    cloudBusy = false;
    connected = false;
    catalog = [];
    $('cloudModel').replaceChildren();
    if ($('provider').value !== 'chatgpt') {
        renderProvider();
        return;
    }
    cloudBusy = true;
    renderProvider();
    text('chatgptStatus', 'Checking ChatGPT sign-in…');
    try {
        const connectionStatus = await api('/api/chatgpt/status');
        if (serial !== syncId)
            return;
        connected = connectionStatus.connected;
        if (!connected) {
            text('chatgptStatus', connectionStatus.signin_error ? 'Sign-in failed [' + connectionStatus.signin_error.stage + ']: ' + connectionStatus.signin_error.message : 'Not connected. Continue with ChatGPT first.');
            return;
        }
        text('chatgptStatus', 'Signed in. Loading available models…');
        const models = await api('/api/chatgpt/models');
        if (serial !== syncId)
            return;
        for (const modelEntry of models) {
            if (typeof modelEntry.id !== 'string' || !modelEntry.id.trim())
                continue;
            const option = document.createElement('option');
            option.value = modelEntry.id;
            option.textContent = modelEntry.name || modelEntry.id;
            $('cloudModel').append(option);
            catalog.push(modelEntry.id);
        }
        if (catalog.includes(previous))
            $('cloudModel').value = previous;
        else if (catalog.length)
            $('cloudModel').value = catalog[0];
        text('chatgptStatus', catalog.length ? 'Signed in · Using ChatGPT plan · Select a model and authorize project data.' : 'Signed in, but no eligible models were returned. Refresh models or reconnect.');
    }
    catch (e) {
        if (serial === syncId)
            text('chatgptStatus', e.message);
    }
    finally {
        if (serial === syncId) {
            cloudBusy = false;
            renderProvider();
        }
    }
}
// Adding the event listeners for the provider settings
$('provider').addEventListener('change', () => {
    text('formMessage', '');
    $('cloudConsent').checked = false;
    syncProvider();
});
$('provider').addEventListener('input', renderProvider);
$('cloudModel').addEventListener('change', () => {
    text('cloudTestResult', '');
    renderProvider();
});
$('cloudConsent').addEventListener('change', updateStart);
$('refreshCloudModels').onclick = syncProvider;
$('testCloud').onclick = async () => {
    const model = $('cloudModel').value;
    if (!connected || !catalog.includes(model) || cloudBusy)
        return;
    cloudBusy = true;
    renderProvider();
    text('cloudTestResult', 'Sending a small test request (no repository data)…');
    try {
        const testResult = await api('/api/chatgpt/test', { model });
        text('cloudTestResult', testResult.message);
    }
    catch (e) {
        text('cloudTestResult', e.message);
    }
    finally {
        cloudBusy = false;
        renderProvider();
    }
};
$('connectChatGPT').onclick = async () => {
    try {
        const connection = await api('/api/chatgpt/connect', {});
        window.location.assign(connection.url);
    }
    catch (e) {
        text('chatgptStatus', e.message);
    }
};
$('disconnectChatGPT').onclick = async () => {
    try {
        const disconnectResult = await api('/api/chatgpt/disconnect', {});
        $('cloudConsent').checked = false;
        text('cloudTestResult', '');
        await syncProvider();
        if (!disconnectResult.revoked)
            text('chatgptStatus', 'Disconnected locally. Remote revocation not confirmed; disconnect BugFixer in ChatGPT Settings.');
    }
    catch (e) {
        text('chatgptStatus', e.message);
    }
};
async function initChatGPT() {
    const result = new URLSearchParams(window.location.search).get('chatgpt');
    if (result) {
        $('provider').value = 'chatgpt';
        window.history.replaceState({}, '', window.location.pathname);
    }
    $('cloudConsent').checked = false;
    await syncProvider();
}
// Checking the ChatGPT connection when the page opens
initChatGPT();
window.addEventListener('pageshow', e => {
    if (e.persisted)
        syncProvider();
    else
        renderProvider();
});
