import { request } from './api';

const root = '/api/practice/adaptive/sessions';
async function call(path, body, method = 'POST') {
  const response = await request(root + path, {
    method,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    signal: AbortSignal.timeout(35000),
  });
  return response.data;
}
export const createAdaptiveSession = goal => call('', goal);
export const restoreAdaptiveSession = id => call('/' + encodeURIComponent(id), undefined, 'GET');
export const nextAdaptiveQuestion = (id, turn) => call(`/${encodeURIComponent(id)}/next?turn=${turn}`);
export const submitAdaptiveAnswer = (id, turn, answer) => call(`/${encodeURIComponent(id)}/submit?turn=${turn}`, answer);
export const completeAdaptiveSession = id => call(`/${encodeURIComponent(id)}/complete`);
