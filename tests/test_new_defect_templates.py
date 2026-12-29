import unittest
from bridgefill.core.config import FIELD_IDS
from bridgefill.core.locations import basic_location
from bridgefill.core.remarks import prepare_fields,template_incomplete


class NewDefectTemplateTests(unittest.TestCase):
    def setUp(self):
        self.rule=dict(deterioration='其他損傷',pattern='防衝鋼板表面生銹',method='防蝕塗裝',unit='平方公尺',price='200')

    def test_basic_seed_formats_defined_component_identifiers(self):
        self.assertEqual(basic_location('橋墩／橋基保護設施',{'編號':'P01｜P010'}),'')
        self.assertEqual(basic_location('橋面板',{'橋孔編號':'S004'}),'S4')
        self.assertEqual(basic_location('主梁',{'橋孔編號':'S004','編號':'S4G1'}),'4G1')
        self.assertEqual(basic_location('橫隔梁',{'橋孔編號':'S004','隔梁編號':'1-3'}),'4D1-3')
        self.assertEqual(basic_location('橋台',{'位置':'橋尾'}),'A2')
        self.assertEqual(basic_location('橋墩／橋基保護設施',{'編號':'P010｜P010N-2'}),'P10N-2')

    def test_templates_follow_units_without_inventing_numbers(self):
        for unit,template in [('平方公尺','(m*m)'),('公尺','(m)'),('立方公尺','(m*m*m)'),('處','(處)')]:
            rule=dict(self.rule,unit=unit)
            fields=prepare_fields({key:'' for key in FIELD_IDS},rule,True,component='橋墩／橋基保護設施',context={'編號':'P010'})
            self.assertEqual(fields['remark'],'P10 防衝鋼板表面生銹。'+template)
            self.assertTrue(template_incomplete(fields['remark']))
            self.assertFalse(fields['amount'])
        self.assertFalse(template_incomplete('P10 防衝鋼板表面生銹。(3m*8m)'))
