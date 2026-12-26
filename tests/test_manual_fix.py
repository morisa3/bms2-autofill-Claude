"""人工填寫校正：同事的寫法與網站本期資料模糊匹配，產生標準寫法（資料皆為虛構）。"""
import unittest

from bridgefill.core import manual_fix as mf

_ids = iter(range(1, 10000))


def defect(remark, deru='3322', kind='混凝土劣化', **fields):
    n = str(next(_ids))
    return {'status': '缺失', 'deru': deru, 'deterioration': kind, 'der_id': n, 'method_id': 'm' + n,
            'fields': {'d': deru[0], 'e': deru[1], 'r': deru[2], 'u': deru[3], 'remark': remark, 'deterioration': kind, **fields}}


def scan(date, rows, opinion='1.橋梁現況尚可，建議持續追蹤。'):
    """rows：{(構件, 列ID, {欄: 值}): [缺失…]}"""
    return {'header': {'橋梁名稱': '範例橋', '檢測日期': date, '檢測員意見': opinion},
            'rows': [{'component': comp, 'label': label, 'columns': {'橋孔編號': label} if label.startswith('S') else {'位置': label},
                      'keys': {'component_form': comp, 'component_id': label}, 'defects': defects}
                     for (comp, label), defects in rows.items()]}


RAIL = ('橋護欄', 'S1')
ABUT = ('橋台', 'A1')
PRIOR = scan('2024-05-01', {ABUT: [defect('A1 混凝土裂縫。(1m)')], RAIL: []})


def old(u1='無', u2='無', u3='無'):
    return {'new1': u1, 'new2': u2, 'new3': u3}


def now(*rail, **kw):
    return scan('2026-05-01', {ABUT: [defect('A1 混凝土裂縫。(1m)')], RAIL: list(rail)}, **kw)


LOW = 'S1-L,R 高度不足。(12.2m)*2'


class ManualFixTests(unittest.TestCase):
    def test_same_defect_other_wording(self):
        fix = mf.compare(PRIOR, now(defect(LOW, kind='護欄損傷')), old(u2='S1-L,R 高度不足(12.2m)＊2'))
        self.assertEqual((fix.status, fix.notes), (mf.MATCHED, []))
        self.assertIn('護欄高度不足(115年)', fix.values['new2'])
        self.assertTrue(fix.values['new2'].startswith('1.S1'))
        self.assertEqual((fix.values['new1'], fix.values['new3']), ('本期無新增劣化',) * 2)

    def test_nothing_new_and_blank(self):
        self.assertEqual(mf.compare(PRIOR, now(), old()).status, mf.NOTHING)
        fix = mf.compare(PRIOR, now(defect(LOW)), old('', '', ''))
        self.assertEqual((fix.status, fix.ready), (mf.BLANK, True))
        done = mf.compare(PRIOR, now(), old(*['本期無新增劣化'] * 3))
        self.assertEqual((done.status, done.writable), (mf.SAME, False))

    def test_differences_are_not_preselected(self):
        missed = mf.compare(PRIOR, now(defect(LOW)), old())
        self.assertEqual((missed.status, missed.ready, missed.writable), (mf.MISSED, False, True))
        self.assertIn('網站有、總表沒寫', missed.notes[0])
        extra = mf.compare(PRIOR, now(), old(u2='1.P2 橋墩基礎裸露(2m)'))
        self.assertEqual(extra.status, mf.EXTRA)
        self.assertIn('找不到', extra.notes[0])
        prior = mf.compare(PRIOR, now(), old(u2='A1 裂縫(1m)'))
        self.assertEqual(prior.status, mf.EXTRA)
        self.assertIn('前期就有', prior.notes[0])

    def test_other_place_or_part_does_not_match(self):
        fix = mf.compare(PRIOR, now(defect(LOW)), old(u2='S3 高度不足(5m)'))
        self.assertEqual(fix.status, mf.EXTRA)
        self.assertEqual(len(fix.notes), 2)                       # 一筆對不上、一筆漏寫

    def test_wrong_column_is_reported(self):
        fix = mf.compare(PRIOR, now(defect(LOW)), old(u1='S1 護欄高度不足'))
        self.assertEqual(fix.status, mf.MATCHED)
        self.assertIn('寫在 U=1，網站是 U=2', fix.notes[0])

    def test_needs_opinion_and_prior(self):
        self.assertEqual(mf.compare(PRIOR, now(opinion=' '), old()).status, mf.SKIPPED)
        self.assertEqual(mf.compare(None, now(), old()).status, mf.SKIPPED)

    def test_reviewed_cells_wait_for_the_user(self):
        cell = mf.cell_state(['無', 'S1 高度不足', '無'], ['', '填報助手校正 2026-06-01', ''], ['', '#ffffff', ''])
        self.assertTrue(cell['reviewed'])
        fix = mf.compare(PRIOR, now(defect(LOW)), cell['values'], reviewed=True)
        self.assertEqual((fix.status, fix.ready), (mf.REVIEWED, False))
        self.assertTrue(mf.cell_state(['', '', ''], ['填報助手校正 x', '', ''], ['#FFF2CC', '', ''])['pending'])

    def test_split_items(self):
        rows = mf.split_items('1.A1上游下部 混凝土剝落鋼筋外露 (2m＊0.5m)\n2.S1-L,R 高度不足(15m)＊2', 'new2')
        self.assertEqual([(r.words, r.codes) for r in rows], [('混凝土剝落鋼筋外露', {'A1'}), ('高度不足', {'S1'})])
        self.assertEqual(len(mf.split_items('1.排水設施阻塞(115年) 2.A2防落設施混凝土剝落(115年)', 'new1')), 2)
        self.assertEqual(mf.split_items('A1 車轍 (5m*5m)', 'new1')[0].words, '車轍')
        self.assertEqual(mf.codes_of('S1~S3、2G5'), {'S1', 'S2', 'S3'})

    def test_candidates(self):
        base = {'sheet': '01.甲鄉', 'name': '甲橋', 'inspect_date': '2026-05-01', 'done_kind': ''}
        rows = [dict(base, inventory_id='1', access_path='A'), dict(base, inventory_id='2', done_kind='program'),
                dict(base, inventory_id='3'), dict(base, inventory_id='4', exempt=True), dict(base, inventory_id='5', inspect_date='')]
        blank = mf.cell_state(['', '', ''], ['', '', ''], ['', '', ''])
        found = mf.candidates(rows, {('01.甲鄉', str(n)): blank for n in range(1, 6)})
        self.assertEqual([b['inventory_id'] for b in found], ['1'])


if __name__ == '__main__':
    unittest.main()
