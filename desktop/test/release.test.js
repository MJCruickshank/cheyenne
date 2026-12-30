'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const release = require('../scripts/release');

test('use the source time for the update date', () => {
  process.env.SOURCE_DATE_EPOCH = '1700000000';
  assert.equal(release().releaseInfo.releaseDate, '2023-11-14T22:13:20.000Z');
  for (const invalid of ['', '-1', '1.5', '4294967296']) {
    process.env.SOURCE_DATE_EPOCH = invalid;
    assert.throws(release, /SOURCE_DATE_EPOCH/);
  }
});
