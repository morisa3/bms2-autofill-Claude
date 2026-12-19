"""8.4：其他自訂項目的「橋梁特殊情況」清單：寫在其他檢測特殊情形最前面，用字與免檢判斷一致。"""
import unittest

from bridgefill.core.scheduler import (
    SPECIAL_STATUSES, find_exempt_reason, special_status_of, with_special_status,
)


class SpecialStatusTests(unittest.TestCase):
    def test_every_choice_is_exempt(self):
        for status in SPECIAL_STATUSES:
            self.assertEqual(find_exempt_reason(with_special_status('水深無法檢測', status)), status)

    def test_replace_and_keep_other_note(self):
        self.assertEqual(with_special_status('', '重複建檔'), '重複建檔')
        self.assertEqual(with_special_status('水深無法檢測', '待移交'), '待移交；水深無法檢測')
        self.assertEqual(with_special_status('待移交；水深無法檢測', '已拆除'), '已拆除；水深無法檢測')
        self.assertEqual(with_special_status('已拆除；水深無法檢測', ''), '水深無法檢測')
        self.assertEqual(special_status_of('重複建檔；上下游有爬梯'), '重複建檔')
        self.assertEqual(special_status_of('資料標示已拆除'), '')            # 不在開頭：不當成選項

if __name__ == '__main__':
    unittest.main()
