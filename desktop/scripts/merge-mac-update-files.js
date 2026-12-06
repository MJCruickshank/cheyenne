'use strict';
/*
 * The two Mac builds (Apple silicon and Intel) each write a latest-mac.yml naming only their own
 * files. The updater reads one latest-mac.yml and picks the file for the processor it runs on, so
 * a release needs the two merged:  node scripts/merge-mac-update-files.js a.yml b.yml out.yml
 */

const fs = require('fs');
const yaml = require('js-yaml');

const [a, b, out] = process.argv.slice(2);
if (!a || !b || !out) {
  console.error('usage: merge-mac-update-files.js <latest-mac.yml> <latest-mac.yml> <output>');
  process.exit(2);
}
const first = yaml.load(fs.readFileSync(a, 'utf8'));
const second = yaml.load(fs.readFileSync(b, 'utf8'));
if (first.version !== second.version) {
  console.error(`The two builds are different versions: ${first.version} and ${second.version}`);
  process.exit(1);
}
const seen = new Set();
const files = [...first.files, ...second.files].filter((f) => !seen.has(f.url) && seen.add(f.url));
fs.writeFileSync(out, yaml.dump({ ...first, files }, { lineWidth: -1 }));
console.log(`${out}: ${files.map((f) => f.url).join(', ')}`);
