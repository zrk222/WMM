const test = require('node:test'),
  assert = require('node:assert/strict');
const fs = require('node:fs'),
  holder = { exports: {} };
new Function('module', fs.readFileSync('mission_control/static/growth-review.js', 'utf8'))(holder);
const growth = holder.exports;
function row(id, at, rank, phrase = 'hiking trails', hypothesis = null) {
  return {
    id,
    kind: 'MARKET_RESEARCH',
    readout: {
      analysis: {
        intent_opportunities: hypothesis ? [{ intent: 'trip planning', test: { hypothesis } }] : [],
      },
    },
    data: {
      snapshot: {
        platform: 'iOS',
        locale: 'en-US',
        territory: 'US',
        observed_at: at,
        phrases: [
          { phrase, metrics: { rank: rank === null ? null : { value: rank, source_id: 's' } } },
        ],
      },
    },
  };
}
test('rank change compares the two latest saved snapshots and labels the source', () => {
  const rows = [
    row('a', '2026-11-01T00:00:00+00:00', 9),
    row('b', '2026-11-08T00:00:00+00:00', 4),
    row('c', '2026-11-15T00:00:00+00:00', 6),
  ];
  const notes = growth.rankChangeNotes(rows[2], rows);
  assert.equal(notes.length, 1);
  assert.match(notes[0], /4 to 6 \(down 2\)/);
  assert.match(notes[0], /not in-app organic rank/);
  assert.match(notes[0], /not a measured effect/);
  assert.ok(notes[0].includes('snapshots b and c'));
});
test('unknown rank stays unknown and states no change', () => {
  const rows = [
    row('a', '2026-11-01T00:00:00+00:00', null),
    row('b', '2026-11-08T00:00:00+00:00', 3),
  ];
  const [n] = growth.rankChangeNotes(rows[1], rows);
  assert.match(n, /Unknown to 3, so no change can be stated/);
});
test('no prior snapshot, other scope or other kind gives no rank change', () => {
  const only = [row('a', '2026-11-01T00:00:00+00:00', 5)];
  assert.deepEqual(growth.rankChangeNotes(only[0], only), []);
  const other = row('b', '2026-11-08T00:00:00+00:00', 2);
  other.data.snapshot.territory = 'GB';
  assert.deepEqual(growth.rankChangeNotes(other, [only[0], other]), []);
});
test('experiment link matches identical hypothesis only and never claims results', () => {
  const r = row('a', '2026-11-01T00:00:00+00:00', 5, 'x', 'H1');
  const none = growth.experimentLinkNotes(r, { workspace: { experiments: [] } });
  assert.match(none[0], /no experiment is registered/);
  assert.match(none[0], /not the experiment metric/);
  const hit = growth.experimentLinkNotes(r, {
    workspace: {
      experiments: [
        { data: { name: 'T', hypothesis: 'H1' }, state: 'RUNNING', assessments: [] },
        { data: { name: 'U', hypothesis: 'other' }, state: 'RUNNING', assessments: [] },
      ],
    },
  });
  assert.equal(hit.length, 1);
  assert.match(hit[0], /registered experiment T/);
  assert.match(hit[0], /no assessment yet/);
});
test('rank metric note carries the search-position label', () => {
  const r = row('a', '2026-11-01T00:00:00+00:00', 5);
  Object.assign(r, { id: 'a', created: 'n', hash: 'h' });
  r.readout = {
    analysis: {
      next_action: 'x',
      coverage: { sourced_phrases: 1, phrases: 1 },
      scope: 's',
      candidates: [],
    },
  };
  const s = r.data.snapshot;
  Object.assign(s, { own_listing: { excerpt: 'e', source_id: 's' }, sources: [], competitors: [] });
  Object.assign(s.phrases[0], {
    source_ids: ['s'],
    observed: { demand_signal: null, competitor_position: null },
    inferred: { intent: null, relevance: null },
  });
  s.phrases[0].metrics.search_volume = null;
  const text = growth.researchNotes(r).join('\n');
  assert.match(
    text,
    /rank: 5 \(search result position, not in-app organic rank; operator assertion/i,
  );
  assert.match(text, /search volume: Unknown/i);
});
