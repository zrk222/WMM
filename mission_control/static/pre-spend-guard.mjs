import { money } from './app-money.mjs';

const POLICY_SCHEMA = 'wmm.pre-spend.policy.v1';
const SOURCES = ['GOOGLE_ADS_SEARCH_TERMS'];
const ROUTES = ['inventories', 'scores', 'cards'];

export function preSpendBase(appId) {
  return `/api/apps/${encodeURIComponent(appId)}/pre-spend`;
}

export function preSpendRequest(appId, route) {
  if (!ROUTES.includes(route)) throw new Error('Unknown Pre-Spend Guard route');
  return `${preSpendBase(appId)}/${route}`;
}

export function preSpendInventoryBody(values) {
  const days = Number(values.minimum_window_days);
  if (!Number.isInteger(days) || days < 1 || days > 90)
    throw new Error('Use a minimum window from 1 to 90 days');
  if (!SOURCES.includes(values.source)) throw new Error('Choose a supported export source');
  if (!String(values.export_text || '').trim()) throw new Error('Paste the exported rows');
  if (!/^[A-Z]{3}$/.test(String(values.currency || '')))
    throw new Error('Use a three-letter currency code');
  return {
    export_text: values.export_text,
    source: values.source,
    currency: values.currency,
    minimum_window_days: days,
  };
}

export function preSpendScoreBody(values) {
  const scores = JSON.parse(String(values.scores_text || ''));
  if (!Array.isArray(scores) || !scores.length) throw new Error('Provide at least one score');
  if (!values.inventory_sha256) throw new Error('Choose the inventory these scores belong to');
  if (!String(values.model || '').trim()) throw new Error('Name the model that scored the terms');
  return {
    inventory_sha256: values.inventory_sha256,
    scores,
    model: values.model,
    scored_at: new Date(values.scored_at).toISOString(),
  };
}

export function preSpendCardBody(values) {
  const threshold = Number(values.threshold);
  if (!Number.isInteger(threshold) || threshold < 1 || threshold > 10)
    throw new Error('Use an intent threshold from 1 to 10');
  const destinations = {};
  for (const line of String(values.destinations || '').split('\n')) {
    const [campaign, ...rest] = line.split('=');
    const destination = rest.join('=').trim();
    if (campaign.trim() && destination) destinations[campaign.trim()] = destination;
  }
  if (!Object.keys(destinations).length)
    throw new Error('Name the destination each campaign sends its negatives to');
  return {
    inventory_sha256: values.inventory_sha256,
    scoring_sha256: values.scoring_sha256,
    policy: {
      schema: POLICY_SCHEMA,
      currency: values.currency,
      threshold,
      stop_patterns: String(values.stop_patterns || '')
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean),
      minimum_window_days: Number(values.minimum_window_days),
      minimum_spend_minor: Number(values.minimum_spend_minor),
    },
    destinations,
    expiry: new Date(values.expiry).toISOString(),
  };
}

export function preSpendOptions(rows, label, esc) {
  if (!rows?.length) return '<option value="">Nothing saved yet</option>';
  return rows
    .map(
      (row) =>
        `<option value="${esc(row.sha256)}">${esc(label)} ${esc(String(row.sha256).slice(0, 8))} · ${esc(row.created)}</option>`,
    )
    .join('');
}

export function preSpendSavedMarkup(saved, { esc }) {
  const inventories = saved?.inventories ?? [];
  const scores = saved?.scores ?? [];
  return `<div class="summary-grid">
    <div class="summary-card"><p class="metric-label">Saved inventories</p><div class="metric-value" id="pre-spend-inventory-count">${esc(inventories.length)}</div><p class="metric-note">Each one is the exact export that was parsed</p></div>
    <div class="summary-card"><p class="metric-label">Saved scorings</p><div class="metric-value" id="pre-spend-score-count">${esc(scores.length)}</div><p class="metric-note">Scores with their reasons and model</p></div>
  </div>`;
}

export function preSpendPanel(saved, { esc }) {
  const inventories = preSpendOptions(saved?.inventories, 'Inventory', esc);
  const scores = preSpendOptions(saved?.scores, 'Scoring', esc);
  return `<section class="panel" id="pre-spend" aria-labelledby="pre-spend-title">
    <p class="eyebrow">PRE-SPEND GUARD</p>
    <h2 id="pre-spend-title">Stop paying for searches that never fit</h2>
    <p>Paste a paid search-term export, save the operating agent's intent scores, then build the one card that names the terms to exclude and what they already cost. Nothing here pauses a campaign, calls a provider or spends. The card is a proposal you approve, and the sheet is Google Ads Editor's negative keyword column.</p>
    ${preSpendSavedMarkup(saved, { esc })}
    <details><summary>1. Save the export</summary>
      <form id="pre-spend-inventory-form" class="form-grid">
        <label class="field full">Exported rows<textarea name="export_text" rows="6" required aria-describedby="pre-spend-export-help"></textarea><small id="pre-spend-export-help">Paste the search-terms export as text. Unreadable money is rejected, never counted as zero.</small></label>
        <label class="field">Source<select name="source">${SOURCES.map((item) => `<option value="${esc(item)}">${esc(item.replaceAll('_', ' ').toLowerCase())}</option>`).join('')}</select></label>
        <label class="field">Currency<input name="currency" value="USD" maxlength="3" required></label>
        <label class="field">Minimum window days<input name="minimum_window_days" type="number" min="1" max="90" value="7" required></label>
        <div class="field full"><button class="button" type="submit">Save this inventory</button></div>
      </form>
    </details>
    <details><summary>2. Save the intent scores</summary>
      <form id="pre-spend-score-form" class="form-grid">
        <label class="field">Inventory<select name="inventory_sha256">${inventories}</select></label>
        <label class="field full">Scores<textarea name="scores_text" rows="6" required aria-describedby="pre-spend-score-help" placeholder='[{"term":"journal app","score":3,"reason":"Generic research intent"}]'></textarea><small id="pre-spend-score-help">One score per term, each with its reason, so a negative can be defended weeks later.</small></label>
        <label class="field">Model<input name="model" maxlength="120" required></label>
        <label class="field">Scored at<input name="scored_at" type="datetime-local" required></label>
        <div class="field full"><button class="button" type="submit">Save these scores</button></div>
      </form>
    </details>
    <details><summary>3. Build the waste card</summary>
      <form id="pre-spend-card-form" class="form-grid">
        <label class="field">Inventory<select name="inventory_sha256">${inventories}</select></label>
        <label class="field">Scoring<select name="scoring_sha256">${scores}</select></label>
        <label class="field">Currency<input name="currency" value="USD" maxlength="3" required></label>
        <label class="field">Intent threshold<input name="threshold" type="number" min="1" max="10" value="5" required></label>
        <label class="field">Stop patterns<input name="stop_patterns" placeholder="free, crack, torrent"></label>
        <label class="field">Minimum window days<input name="minimum_window_days" type="number" min="1" max="90" value="7" required></label>
        <label class="field">Minimum spend (minor units)<input name="minimum_spend_minor" type="number" min="0" value="0" required></label>
        <label class="field full">Campaign destinations<textarea name="destinations" rows="3" required aria-describedby="pre-spend-destination-help" placeholder="Brand Search=Negatives - Brand"></textarea><small id="pre-spend-destination-help">One line per campaign: campaign name, then the negative list it sends to, separated by an equals sign.</small></label>
        <label class="field">Card expiry<input name="expiry" type="date" required></label>
        <div class="field full"><button class="button" type="submit">Build the card</button></div>
      </form>
    </details>
    <div id="pre-spend-result" role="status" aria-live="polite"></div>
  </section>`;
}

export function preSpendResultMarkup(result, { esc }) {
  if (result?.card) {
    const card = result.card;
    const groups = (card.groups ?? [])
      .map(
        (group) =>
          `<li><strong>${esc(group.campaign)}</strong> → ${esc(group.destination)}<p>${esc(group.terms.map((item) => item.term).join(', '))}</p></li>`,
      )
      .join('');
    return `<h3>Card ready for your approval</h3>
      <p>${esc(card.term_count)} terms, ${esc(money(card.cost.spend_at_risk_minor, card.cost.currency))} already spent on them, expiring ${esc(card.expires_at)}.</p>
      <p>${esc(card.cost.note)}</p>
      <ul>${groups}</ul>
      <p>Nothing has been applied. Download the sheet, review it, then apply it yourself in Google Ads Editor.</p>
      <button class="button outline" type="button" data-pre-spend-download>Download the negative sheet</button>`;
  }
  if (result?.totals)
    return `<p>Inventory saved with ${esc(result.totals.rows)} rows and ${esc(result.totals.spend_minor)} minor units of observed spend. Fingerprint ${esc(String(result.sha256 || '').slice(0, 8))}.</p>`;
  if (result?.count !== undefined)
    return `<p>Scores saved for ${esc(result.count)} terms. Fingerprint ${esc(String(result.sha256 || '').slice(0, 8))}.</p>`;
  return '';
}

export function preSpendSheetName(card) {
  const day = String(card?.expires_at || '').slice(0, 10) || 'undated';
  return `pre-spend-negatives-${day}.csv`;
}

export async function preSpendLoadSaved(root, { api, appId, esc }) {
  const saved = await api(preSpendBase(appId));
  const fill = (name, rows, label) => {
    for (const select of root.querySelectorAll(`select[name="${name}"]`))
      select.innerHTML = preSpendOptions(rows, label, esc);
  };
  fill('inventory_sha256', saved?.inventories, 'Inventory');
  fill('scoring_sha256', saved?.scores, 'Scoring');
  const count = (id, value) => {
    const node = root.querySelector(id);
    if (node) node.textContent = String(value ?? 0);
  };
  count('#pre-spend-inventory-count', saved?.inventories?.length);
  count('#pre-spend-score-count', saved?.scores?.length);
  return saved;
}

export function preSpendMount(root, { api, appId, esc, read, loadSaved = true, saveFile }) {
  const result = () => root.querySelector('#pre-spend-result');
  const values = read || ((form) => Object.fromEntries(new FormData(form).entries()));
  let sheet = '';
  let name = 'pre-spend-negatives.csv';
  const save = async (form, route, body) => {
    const submit = form.querySelector('button[type="submit"]');
    submit.disabled = true;
    try {
      const saved = await api(preSpendRequest(appId, route), body);
      result().innerHTML = preSpendResultMarkup(saved, { esc });
      result().dataset.saved = route;
      if (saved?.sheet) {
        sheet = saved.sheet;
        name = preSpendSheetName(saved.card);
      }
      if (route !== 'cards') await preSpendLoadSaved(root, { api, appId, esc });
      return saved;
    } finally {
      submit.disabled = false;
    }
  };
  root.addEventListener('submit', async (event) => {
    const form = event.target;
    if (!form.id?.startsWith('pre-spend-')) return;
    event.preventDefault();
    event.stopPropagation();
    const input = values(form);
    try {
      if (form.id === 'pre-spend-inventory-form')
        await save(form, 'inventories', preSpendInventoryBody(input));
      else if (form.id === 'pre-spend-score-form')
        await save(form, 'scores', preSpendScoreBody(input));
      else if (form.id === 'pre-spend-card-form')
        await save(form, 'cards', preSpendCardBody(input));
    } catch (error) {
      result().textContent = error.message;
    }
  });
  root.addEventListener('click', (event) => {
    if (!event.target.closest('[data-pre-spend-download]')) return;
    event.preventDefault();
    event.stopPropagation();
    if (sheet && saveFile) saveFile(name, sheet);
  });
  if (loadSaved) preSpendLoadSaved(root, { api, appId, esc }).catch(() => undefined);
  return root;
}
