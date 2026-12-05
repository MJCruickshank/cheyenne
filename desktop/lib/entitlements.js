'use strict';
/*
 * Which features this copy of the app may use.
 *
 * Today every feature is free, so everything in features.json is on. This module is the one place
 * that answers "is feature X on?", for the shell, the board (through preload-board.js, as
 * window.cheyenneDesktop.features) and the server (CHEYENNE_FEATURES in its environment).
 *
 * Paid content later: add the feature to features.json with "free": false, and make
 * verifyLicense() return the ids a valid licence unlocks. Nothing else has to change shape.
 */

const fs = require('fs');
const path = require('path');

const CATALOGUE = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'features.json'), 'utf8'));

/**
 * The feature ids a stored licence unlocks. There are no paid features yet, so there is nothing
 * to verify and no licence is ever accepted: a licence check must be a real signature check, and
 * belongs here when there is something to sell.
 */
function verifyLicense(_userDataDir) {
  return [];
}

function load(userDataDir) {
  const unlocked = new Set(verifyLicense(userDataDir));
  const features = {};
  for (const [id, f] of Object.entries(CATALOGUE.features)) features[id] = Boolean(f.free) || unlocked.has(id);
  return Object.freeze({ edition: CATALOGUE.edition, features: Object.freeze(features) });
}

/** The ids that are on, as the comma-separated list handed to the server. */
function enabledList(entitlements) {
  return Object.keys(entitlements.features).filter((id) => entitlements.features[id]).join(',');
}

module.exports = { load, enabledList };
