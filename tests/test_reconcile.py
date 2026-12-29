import tempfile
from pathlib import Path
import unittest
from docx import Document
from bridgefill.core.config import FIELD_IDS
from bridgefill.core.data import History, read_history
from bridgefill.core.policy import automatic_plan
from bridgefill.core.reconcile import scoped_history


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.old=History('橋台',dict(deterioration='混凝土剝落、破碎、鋼筋外露、銹蝕',
            d_location='A1-L',method='舊工法',amount='1.5',unit='平方公尺',price='100',
            remark='A1-L 混凝土剝落鋼筋外露。(0.5m*3m)'),3,{'位置':'橋頭','編號':'A1'})
        self.rules=[dict(deterioration=self.old.fields['deterioration'],pattern='混凝土剝落鋼筋外露',
            components=['橋台'],method='新工法',unit='平方公尺',price='200')]
        self.context={'橋台位置':'橋頭','編號':'A1','DERU':'D:2 E:2 R:1 U:1'}

    def current(self, **values):
        fields={key:'' for key in FIELD_IDS}
        fields['deterioration']=self.old.fields['deterioration']
        fields.update(values)
        return fields

    def test_summary_variants_restore_complete_formula_and_wrong_unit(self):
        for remark in ('','A1-L 混凝土剝落鋼筋外露','A1-L 1.5m','A1-L 數量填1.5m','1.5','1.5 平方公尺'):
            with self.subTest(remark=remark):
                result=automatic_plan(self.current(amount='1.5m',unit='公尺',remark=remark), '橋台',[self.old],self.rules,self.context)
                self.assertFalse(result.review,result.reason)
                self.assertEqual(result.fields['remark'],self.old.fields['remark'])
                self.assertEqual(result.fields['d_location'],'A1-L')
                self.assertEqual(result.fields['amount'],'1.5')
                self.assertEqual(result.fields['unit'],'平方公尺')
                self.assertEqual(result.fields['price'],'200')

    def test_new_expanded_extent_preserved_and_excel_applied(self):
        remark='A1-L,R 混凝土剝落鋼筋外露。(0.5m*3m)*2'
        result=automatic_plan(self.current(amount='3',remark=remark), '橋台',[self.old],self.rules,self.context)
        self.assertFalse(result.review)
        self.assertEqual(result.fields['remark'],remark)
        self.assertEqual(result.fields['d_location'],'A1-L,R')
        self.assertEqual(result.fields['amount'],'3')
        self.assertEqual(result.fields['method'],'新工法')

    def test_ambiguous_same_style_or_different_incomplete_amount_needs_review(self):
        second=History('橋台',dict(self.old.fields,d_location='A1-R',remark=self.old.fields['remark'].replace('A1-L','A1-R')),4,self.old.context)
        self.assertTrue(automatic_plan(self.current(amount='1.5',unit='公尺'), '橋台',[self.old,second],self.rules,self.context).review)
        self.assertTrue(automatic_plan(self.current(amount='2'), '橋台',[self.old],self.rules,self.context).review)

    def test_number_type_and_specific_style_scope(self):
        wrong=History('橋台',dict(self.old.fields),4,{'位置':'橋尾','編號':'A2'})
        unrelated=History('橋台',dict(self.old.fields,deterioration='混凝土結構裂縫'),5,self.old.context)
        self.assertEqual(scoped_history([self.old,wrong,unrelated],'橋台',self.context,self.old.fields['deterioration']),[self.old])
        self.assertEqual(scoped_history([self.old],'橋台',{'編號':'A2'},self.old.fields['deterioration']),[])

    def test_unique_same_style_within_broad_type_can_restore(self):
        other=History('橋台',dict(self.old.fields,remark='A1-L 混凝土破損。(1m*2m)'),4,self.old.context)
        result=automatic_plan(self.current(amount='1.5',remark='A1-L 混凝土剝落鋼筋外露'), '橋台',[other,self.old],self.rules,self.context)
        self.assertFalse(result.review)
        self.assertEqual(result.fields['remark'],self.old.fields['remark'])

    def test_without_excel_restores_all_old_fields(self):
        result=automatic_plan(self.current(amount='1.5',unit='公尺'), '橋台',[self.old],[],self.context,False)
        self.assertFalse(result.review)
        self.assertEqual(result.fields,self.old.fields)

    def test_different_type_never_uses_other_type_excel_rule(self):
        current=self.current(deterioration='混凝土結構裂縫',remark=self.old.fields['remark'])
        result=automatic_plan(current,'橋台',[self.old],self.rules,self.context)
        self.assertTrue(result.review)
        self.assertEqual(result.fields['deterioration'],'混凝土結構裂縫')

    def test_word_keeps_identity_separate_from_damage_location(self):
        with tempfile.TemporaryDirectory() as directory:
            document=Document()
            table=document.add_table(rows=3,cols=6)
            for row,values in zip(table.rows,[['檢測項目','橋台','','','',''],
                ['位置','編號','劣化類型','數量','單位','備註'],
                ['橋頭','A1',self.old.fields['deterioration'],'1.5','平方公尺',self.old.fields['remark']]]):
                for cell,value in zip(row.cells,values):cell.text=value
            path=Path(directory)/'history.docx'
            document.save(path)
            record=read_history(path)[0]
            self.assertEqual(record.context,{'位置':'橋頭','編號':'A1'})
            self.assertEqual(record.fields['d_location'],'A1-L')
