'use strict';
/*
 * How much to enlarge the board for the window it is in.
 *
 * The board is drawn for about 1920 x 1080. On a display with much more room than that at its
 * normal scale (a 4K monitor or a television left at 100%), everything is enlarged to stay
 * readable. Small windows are not shrunk: the board has its own narrow layout for those.
 * Sizes are in the system's own units, so a display the system already scales needs nothing here.
 */

const DESIGN_WIDTH = 1920;
const DESIGN_HEIGHT = 1080;
const MAX_AUTOMATIC = 1.5;

/** The zoom factor for a window whose content area is `width` x `height`. Always between 1 and 1.5. */
function automaticZoom(width, height) {
  if (!(width > 0) || !(height > 0)) return 1;
  const z = Math.min(width / DESIGN_WIDTH, height / DESIGN_HEIGHT);
  return z < 1.1 ? 1 : Math.min(MAX_AUTOMATIC, Math.round(z * 20) / 20);
}

/** The zoom the user chose by hand, one step larger or smaller than `current`, kept within sensible limits. */
function steppedZoom(current, step) {
  return Math.max(0.6, Math.min(2.5, Math.round((current + step) * 10) / 10));
}

module.exports = { automaticZoom, steppedZoom };
