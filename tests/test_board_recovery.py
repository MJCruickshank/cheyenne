import pytest

from test_board import browser as board_browser, dismiss_intel_prompt, open_board

browser = board_browser


@pytest.mark.browser
def test_board_resumes_after_context_loss(browser, board):
    context, page, errors = open_board(browser, board)
    try:
        dismiss_intel_prompt(page)
        supported = page.evaluate("""async () => {
          const {map} = await import('/js/globe.js');
          const gl = map.getCanvas().getContext('webgl2') || map.getCanvas().getContext('webgl');
          const extension = gl?.getExtension('WEBGL_lose_context');
          if (!extension) return false;
          const {on} = await import('/js/state.js');
          window.ticks = 0;
          on('tick', () => window.ticks++);
          window.resume = () => extension.restoreContext();
          window.boardMap = map;
          extension.loseContext();
          return true;
        }""")
        if not supported:
            pytest.skip('WebGL context control is unavailable.')
        page.wait_for_function('!window.boardMap.style')
        page.evaluate("""async () => {
          const {setData} = await import('/js/globe.js');
          setData('cy-target', []);
          const {invalidate} = await import('/js/board.js');
          invalidate();
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          window.resume();
        }""")
        page.wait_for_function("window.boardMap.style && window.boardMap.getSource('cy-sats')")
        page.evaluate('window.ticks = 0')
        page.wait_for_function('window.ticks > 1', timeout=15000)
        assert not errors
    finally:
        context.close()
