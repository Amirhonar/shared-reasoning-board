from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from shared_reasoning_board.storage import BoardStore
from shared_reasoning_board.mcp_server import BoardMcpServer


class RecentContextTests(unittest.TestCase):
    def test_recent_window_and_coordination_survive_runtime_noise(self):
        with tempfile.TemporaryDirectory() as directory:
            store = BoardStore(Path(directory) / '.board/board.db')
            store.init()
            task = store.create_task(title='Context test', description='Isolated fixture')
            foreign = store.create_task(title='Unrelated', description='Other task')
            def post(kind, task_id=task['id']):
                return store.post_event(task_id=task_id, agent_id='codex', event_type=kind,
                                        summary='Fixture event', payload={})
            old = post('public_plan')
            for _ in range(110):
                post('tool_call_observed')
            review = post('public_summary')
            noise = [post('tool_result_observed') for _ in range(6)]
            foreign_review = post('public_summary', foreign['id'])
            context = BoardMcpServer(store).get_task_context({'task_id':task['id'], 'event_limit':3})
            self.assertEqual([e['id'] for e in context['events']], [e['id'] for e in noise[-3:]])
            self.assertEqual([e['id'] for e in context['recent_coordination']], [old['id'],review['id']])
            self.assertNotIn(foreign_review['id'], str(context))
            # Existing history-list callers retain their original ordering.
            self.assertEqual(store.list_events(task_id=task['id'],limit=1)[0]['id'], old['id'])


if __name__ == '__main__':
    unittest.main()
