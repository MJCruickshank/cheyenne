'use strict';

const { execFileSync } = require('node:child_process');

module.exports = () => {
  const epoch = process.env.SOURCE_DATE_EPOCH ??
    execFileSync('git', ['log', '-1', '--format=%ct'], { cwd: __dirname, encoding: 'utf8' }).trim();
  if (!/^\d+$/.test(epoch) || Number(epoch) > 0xffffffff) {
    throw new Error('Set SOURCE_DATE_EPOCH to a valid SquashFS time in Unix seconds.');
  }
  process.env.SOURCE_DATE_EPOCH = epoch;
  return { releaseInfo: { releaseDate: new Date(Number(epoch) * 1000).toISOString() } };
};
