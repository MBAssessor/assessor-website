import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readAttachmentPanel } from '../src/attachmentPanelRead.js';

test('available plan appears before slow readiness completes', async () => {
  let finishReadiness;
  const events = [];
  const finished = readAttachmentPanel({
    plan: async () => ({ fingerprint: 'saved', references: [1, 2] }),
    readiness: () => new Promise(resolve => { finishReadiness = resolve; }),
    onPlan: value => events.push(value), onReadiness: () => events.push('readiness'),
    onPlanError: () => assert.fail('plan failed'), onReadinessError: () => assert.fail('readiness failed'),
  });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(events, [{ fingerprint: 'saved', references: [1, 2] }]);
  finishReadiness({ ready_for_submission: false });
  await finished;
  assert.equal(events[1], 'readiness');
});

for (const failed of ['plan', 'readiness']) {
  test(`${failed} failure reports error while preserving the successful view`, async () => {
    const events = [];
    await readAttachmentPanel({
      plan: async () => { if (failed === 'plan') throw Error('temporarily unavailable'); return 'saved plan'; },
      readiness: async () => { if (failed === 'readiness') throw Error('temporarily unavailable'); return 'not approved'; },
      onPlan: value => events.push(value), onReadiness: value => events.push(value),
      onPlanError: () => events.push('plan error'), onReadinessError: () => events.push('readiness error'),
    });
    assert.deepEqual(events.sort(), (failed === 'plan' ? ['plan error', 'not approved'] : ['saved plan', 'readiness error']).sort());
  });
}

test('an unresponsive request times out without hiding the available plan', async () => {
  const events = [];
  let signal;
  await readAttachmentPanel({
    plan: async () => 'saved plan', readiness: value => { signal = value; return new Promise(() => {}); },
    onPlan: value => events.push(value), onReadiness: () => assert.fail('unresponsive request completed'),
    onPlanError: () => assert.fail('plan failed'), onReadinessError: () => events.push('retry available'), timeoutMs: 5,
  });
  assert.deepEqual(events, ['saved plan', 'retry available']);
  assert.equal(signal.aborted, true);
});
