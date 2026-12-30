import test from 'node:test';
import assert from 'node:assert/strict';
import {
  preSpendCardBody,
  preSpendInventoryBody,
  preSpendMount,
  preSpendPanel,
  preSpendRequest,
  preSpendResultMarkup,
  preSpendScoreBody,
} from '../mission_control/static/pre-spend-guard.mjs';

const escape = (value) =>
  String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
const esc = escape;

const EXPORT = 'term,campaign,ad_group\njournal app,Brand Search,Core\n';

test('each body carries exactly the fields the server accepts', () => {
  assert.deepEqual(
    Object.keys(
      preSpendInventoryBody({
        export_text: EXPORT,
        source: 'GOOGLE_ADS_SEARCH_TERMS',
        currency: 'USD',
        minimum_window_days: '7',
      }),
    ).sort(),
    ['currency', 'export_text', 'minimum_window_days', 'source'],
  );
  assert.deepEqual(
    Object.keys(
      preSpendScoreBody({
        inventory_sha256: 'a'.repeat(64),
        scores_text: '[{"term":"journal app","score":3,"reason":"Research intent"}]',
        model: 'gpt-5-codex',
        scored_at: '2026-12-30T09:00',
      }),
    ).sort(),
    ['inventory_sha256', 'model', 'scored_at', 'scores'],
  );
  const card = preSpendCardBody({
    inventory_sha256: 'a'.repeat(64),
    scoring_sha256: 'b'.repeat(64),
    currency: 'USD',
    threshold: '5',
    stop_patterns: 'free, crack',
    minimum_window_days: '7',
    minimum_spend_minor: '0',
    destinations: 'Brand Search=Negatives - Brand',
    expiry: '2026-12-31',
  });
  assert.deepEqual(Object.keys(card).sort(), [
    'destinations',
    'expiry',
    'inventory_sha256',
    'policy',
    'scoring_sha256',
  ]);
  assert.deepEqual(Object.keys(card.policy).sort(), [
    'currency',
    'minimum_spend_minor',
    'minimum_window_days',
    'schema',
    'stop_patterns',
    'threshold',
  ]);
  assert.deepEqual(card.destinations, { 'Brand Search': 'Negatives - Brand' });
  assert.deepEqual(card.policy.stop_patterns, ['free', 'crack']);
  assert.equal(card.policy.threshold, 5);
  assert.match(card.expiry, /^2026-12-31T/);
});

test('a body is refused before it reaches the route when a field is unusable', () => {
  assert.throws(
    () =>
      preSpendInventoryBody({
        export_text: '   ',
        source: 'GOOGLE_ADS_SEARCH_TERMS',
        currency: 'USD',
        minimum_window_days: '7',
      }),
    /Paste the exported rows/,
  );
  assert.throws(
    () =>
      preSpendScoreBody({
        inventory_sha256: '',
        scores_text: '[]',
        model: 'm',
        scored_at: '2026-12-30T09:00',
      }),
    /at least one score/,
  );
  assert.throws(
    () =>
      preSpendCardBody({
        inventory_sha256: 'a'.repeat(64),
        scoring_sha256: 'b'.repeat(64),
        currency: 'USD',
        threshold: '11',
        stop_patterns: '',
        minimum_window_days: '7',
        minimum_spend_minor: '0',
        destinations: 'Brand Search=Negatives',
        expiry: '2026-12-31',
      }),
    /threshold from 1 to 10/,
  );
});

test('the four addresses are the ones the routes expose and nothing else', () => {
  assert.equal(
    preSpendRequest('sample-one', 'inventories'),
    '/api/apps/sample-one/pre-spend/inventories',
  );
  assert.equal(preSpendRequest('sample-one', 'scores'), '/api/apps/sample-one/pre-spend/scores');
  assert.equal(preSpendRequest('sample-one', 'cards'), '/api/apps/sample-one/pre-spend/cards');
  assert.throws(() => preSpendRequest('sample-one', 'pause'), /Unknown Pre-Spend Guard route/);
});

test('the panel escapes saved and campaign text and never claims an effect', () => {
  const markup = preSpendPanel(
    {
      inventories: [{ sha256: 'c'.repeat(64), created: '2026-12-30 09:00' }],
      scores: [],
    },
    { esc },
  );
  assert.match(markup, /Nothing here pauses a campaign, calls a provider or spends/);
  assert.match(markup, /Nothing saved yet/);
  const result = preSpendResultMarkup(
    {
      card: {
        term_count: 2,
        expires_at: '2026-12-31T00:00:00+00:00',
        cost: { currency: 'USD', spend_at_risk_minor: 1840, note: 'Observed window spend.' },
        groups: [
          {
            campaign: '<script>',
            destination: 'Negatives & Brand',
            terms: [{ term: 'free <app>' }],
          },
        ],
      },
    },
    { esc },
  );
  assert.doesNotMatch(result, /<script>/);
  assert.match(result, /&lt;script&gt;/);
  assert.match(result, /Negatives &amp; Brand/);
  assert.match(result, /Nothing has been applied/);
  assert.match(result, /\$18\.40|USD/);
});

test('saving posts to the matching route and reports a refusal in place', async () => {
  const sent = [];
  const handlers = {};
  const result = { innerHTML: '', textContent: '', dataset: {} };
  const root = {
    querySelector: () => result,
    querySelectorAll: () => [],
    addEventListener: (type, handler) => {
      handlers[type] = handler;
    },
  };
  const form = { id: 'pre-spend-inventory-form', querySelector: () => ({ disabled: false }) };
  preSpendMount(root, {
    appId: 'sample-one',
    esc,
    loadSaved: false,
    api: async (path, body) => {
      sent.push({ path, body });
      if (!body) return { inventories: [], scores: [] };
      return { id: 'inv-one', sha256: 'd'.repeat(64), totals: { rows: 1, spend_minor: 900 } };
    },
    read: () => ({
      export_text: EXPORT,
      source: 'GOOGLE_ADS_SEARCH_TERMS',
      currency: 'USD',
      minimum_window_days: '7',
    }),
  });
  await handlers.submit({ target: form, preventDefault() {}, stopPropagation() {} });
  assert.equal(sent[0].path, '/api/apps/sample-one/pre-spend/inventories');
  assert.equal(sent[0].body.minimum_window_days, 7);
  assert.equal(sent[1].path, '/api/apps/sample-one/pre-spend');
  assert.match(result.innerHTML, /Inventory saved with 1 rows/);
  assert.equal(result.dataset.saved, 'inventories');

  form.id = 'pre-spend-card-form';
  await handlers.submit({ target: form, preventDefault() {}, stopPropagation() {} });
  assert.match(result.textContent, /threshold from 1 to 10/);
  assert.equal(sent.length, 2);
});
