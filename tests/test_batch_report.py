"""批次作業結果：全表掃描幾百座時，訊息仍在一個畫面內（資料皆為虛構）。"""
import unittest

from bridgefill.core import batch_report as br


class BatchReportTests(unittest.TestCase):
    def test_success_is_only_counted(self):
        results = {f'範例{n}橋': '已掃描' for n in range(300)}
        self.assertEqual(br.body(results), '已掃描 300 座')
        self.assertEqual(br.brief(results), '已掃描 300 座')

    def test_many_failures_are_limited(self):
        results = {'好橋': '已掃描', **{f'範例{n}橋': f'失敗：連線逾時\n第 {n} 次' for n in range(40)}}
        text = br.body(results)
        self.assertTrue(text.startswith('已掃描 1 座、失敗 40 座'))
        self.assertLessEqual(len(text.splitlines()), 18)
        self.assertIn('另 25 座', text)
        self.assertEqual(sum('範例' in line for line in br.log_text(results).splitlines()), 40)   # 紀錄保留全部
        self.assertIn('等 40 座', br.brief(results))

    def test_same_name_bridges_are_kept_apart(self):
        self.assertEqual(br.unique_labels(['甲橋', '乙橋', '甲橋', '丙橋', '丙橋'], ['A鄉', 'A鄉', 'B鎮', 'A鄉', 'A鄉']),
                         ['甲橋（A鄉）', '乙橋', '甲橋（B鎮）', '丙橋（A鄉）', '丙橋（A鄉）-2'])


if __name__ == '__main__':
    unittest.main()
