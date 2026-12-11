"""6.10.002：同一筆缺失本期 U 升欄（U=2→U=3）時，同步總表也寫入「本期新增劣化(U≧3)」並括號註明 (U=2->U=3)。"""
import unittest

from bridgefill.core.list_fields import defect_lines, u_upgrade_note
from bridgefill.core.opinion import Entry
from bridgefill.core.storage import sources_from_completed


def entry(u, remark='S1G1-6,8,10 混凝土剝落鋼筋外露', comp='主梁'):
    return Entry('k', comp, {'deterioration': '混凝土剝落、鋼筋外露、銹蝕', 'remark': remark}, 2, 4, u, {}, {})


class UUpgradeTests(unittest.TestCase):
    def test_note(self):
        self.assertEqual(u_upgrade_note(2, 3), '(U=2->U=3)')
        self.assertEqual(u_upgrade_note(1, 2), '(U=1->U=2)')
        self.assertEqual(u_upgrade_note(2, 4), '(U=2->U=4)')
        self.assertEqual(u_upgrade_note(3, 4), '')                 # 同在 U≧3 欄：不算升欄
        self.assertEqual(u_upgrade_note(3, 2), '')                 # 降級不寫
        self.assertEqual(u_upgrade_note(2, 2), '')

    def test_lines_keep_note_and_do_not_merge(self):
        lines = defect_lines([(entry(3), 115, '(U=2->U=3)'), (entry(3, 'S1G2-3 混凝土剝落鋼筋外露'), 115)])
        text = lines[3]
        self.assertIn('(115年)(U=2->U=3)', text)
        self.assertEqual(text.count('\n'), 1)                      # 有附註的那筆不與一般新增合併
        self.assertEqual(lines[2], '無')

    def test_completed_output_sync(self):
        payload = {'bridge': '馬西橋', 'current_date': '2026-02-05', 'prior_date': '2024-07-09',
                   'comparison': [{'component': '主梁', 'key': 'a',
                                   'prior': {'deru': '2 4 2 2', 'deterioration': '混凝土剝落', 'remark': 'S1G1 混凝土剝落'},
                                   'current': {'deru': '3 1 3 3', 'deterioration': '混凝土剝落', 'remark': 'S1G1 混凝土剝落'}},
                                  {'component': '橋面板', 'key': 'b',
                                   'prior': {'deru': '2 2 2 2', 'remark': 'S1 剝落'},
                                   'current': {'deru': '2 2 2 2', 'remark': 'S1 剝落'}}]}
        sources = sources_from_completed(payload)
        self.assertEqual([(i[0].component, i[2]) for i in sources.new_items if len(i) > 2], [('主梁', '(U=2->U=3)')])
        self.assertEqual(len(sources.prior_items), 2)              # 前期觀測劣化照舊保留


if __name__ == '__main__':
    unittest.main()
