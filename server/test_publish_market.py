import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import publish_market as publish


class MarketPublishing(unittest.TestCase):
    def test_symbol_paths_do_not_collide_or_escape(self):
        names = ['BRK/B', 'BRK.B', 'ABC', 'abc', '../X', 'A B']
        paths = [publish.symbol_file(name) for name in names]
        self.assertEqual(len(set(paths)), len(names))
        self.assertTrue(all('/' not in path and '\\' not in path for path in paths))

    def test_directory_filters_other_exchanges_etfs_and_test_issues(self):
        body = 'ACT Symbol|Security Name|Exchange|ETF|Test Issue\nIBM|IBM|N|N|N\nSPY|SPY|P|Y|N\nTEST|Test|N|N|Y\nABC|Other|A|N|N\n'
        with patch.object(publish.market, 'get', return_value=body):
            self.assertEqual([row['t'] for row in publish.directory('nyse')], ['IBM'])

    def test_yahoo_chart_normalizes_days_and_skips_missing_closes(self):
        payload = {'chart': {'result': [{'timestamp': [86401, 172801, 259201], 'indicators': {'quote': [
            {'close': [10, None, 12], 'low': [9, None, 11], 'high': [11, None, 13]}]}}]}}
        with patch.object(publish.market, 'get', return_value=json.dumps(payload)) as fetch:
            self.assertEqual(publish.yahoo_history('BRK/B'), [[86400, 10, 9, 11], [259200, 12, 11, 13]])
            self.assertIn('BRK-B', fetch.call_args.args[0])

    def test_fresh_history_avoids_network(self):
        previous = {'ts': time.time(), 'points': [[1, 10, 9, 11]]}
        with patch.object(publish, 'yahoo_history') as fetch:
            self.assertEqual(publish.history('nasdaq', 'AAPL', previous), previous)
            fetch.assert_not_called()

    def test_outage_retains_history_timestamp_and_marks_stale(self):
        previous = {'ts': 1, 'points': [[1, 10, 9, 11]]}
        with patch.object(publish, 'yahoo_history', side_effect=OSError('offline')):
            result = publish.history('nasdaq', 'AAPL', previous)
        self.assertEqual(result['points'], previous['points'])
        self.assertEqual(result['ts'], 1)
        self.assertTrue(result['stale'])

    def test_no_history_is_explicitly_unavailable(self):
        with patch.object(publish, 'yahoo_history', side_effect=OSError('offline')):
            self.assertTrue(publish.history('nyse', 'IBM', None)['unavailable'])

    def test_quote_refresh_does_not_destroy_fallback_on_outage(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            for exchange in ('nasdaq', 'nyse'):
                publish.write(root / 'market' / (exchange + '.json'), {'ts': 123, 'rows': [{'t': 'IBM', 'p': 42}], 'source': 'Yahoo Finance'})
            with patch.object(publish.market, 'us_stocks', side_effect=OSError('403')):
                publish.refresh_quotes(root)
            result = publish.read(root / 'market/nyse.json')
            self.assertEqual(result['rows'][0]['p'], 42)
            self.assertEqual(result['ts'], 123)
            self.assertTrue(result['stale'])


if __name__ == '__main__':
    unittest.main()
