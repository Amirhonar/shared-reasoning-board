from pathlib import Path
import runpy
import sys

BOARD_HOOK = Path('C:\\path\\to\\shared-reasoning-board\\board_hook.py')
sys.argv = [str(BOARD_HOOK), '--runtime', 'antigravity']
runpy.run_path(str(BOARD_HOOK), run_name='__main__')
