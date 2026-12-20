import assert from 'node:assert/strict';
import test from 'node:test';
import {eventRetryDelay} from '../src/features/session/poll-retry.js';

test('кратковременный отказ сети при чтении событий допускает только три повтора',()=>{
  const network=new TypeError('Failed to fetch');
  assert.deepEqual([0,1,2,3,4].map(n=>eventRetryDelay(network,n)),[350,800,1500,null,null]);
});
test('отказ авторизации, ошибка протокола и устаревший запрос не повторяются',()=>{
  assert.equal(eventRetryDelay(new Error('Unauthorized'),0),null);
  assert.equal(eventRetryDelay(new SyntaxError('Invalid JSON'),0),null);
  assert.equal(eventRetryDelay(new TypeError(),-1),null);
});
