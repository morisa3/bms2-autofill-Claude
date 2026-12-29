import tempfile
from pathlib import Path
import unittest
from docx import Document
from bridgefill.core.data import History,read_history,repair_components
from bridgefill.core.remarks import prepare_fields
from bridgefill.core.reconcile import scoped_history
from bridgefill.core.policy import automatic_plan


class Requirements05Tests(unittest.TestCase):
    def setUp(self):
        self.fields=dict(deterioration='混凝土結構裂縫',d_location='S1-L,R',method='舊工法',amount='2.4',unit='平方公尺',price='100',remark='S1-L,R 鋼筋外露鏽蝕(0.2m*6m)*2')

    def test_glued_description_keeps_all_location_suffixes(self):
        for location in ('4G1梁底','P1正','P1-正背','P1正背面','S1-6-4','S1-L,R,中間','1D1-1,1-4,1-6','P1上下游','4G1-All','4G1-頂部-0~5'):
            with self.subTest(location=location):
                result=prepare_fields(dict(self.fields,remark=location+'混凝土剝落鋼筋外露(1處)'))
                expected={'4G1梁底':'4G1-梁底','P1正':'P1-正','P1正背面':'P1-正背面','P1上下游':'P1-上下游'}.get(location,location)
                self.assertEqual(result['d_location'],expected)
                self.assertEqual(result['remark'],expected+' 混凝土剝落鋼筋外露。(1處)')

    def test_girder_alias_preserves_extent_and_position_words(self):
        for suffix in ('-0~35','-L,R','-All','-頂部-0~5','梁底'):
            for prefix in ('S4G1','S4-G1'):
                fields=prepare_fields(dict(self.fields,remark=prefix+suffix+' 混凝土剝落(1處)'),component='主梁')
                self.assertEqual(fields['d_location'],'4G1'+('-梁底' if suffix=='梁底' else suffix))

    def test_crossbeam_prefix_uses_span_without_removing_list_or_suffix(self):
        for old,new in [('S1-1-1','1D1-1'),('S2-2-3','2D2-3'),('1-3,1-4,2-1,3-1','4D1-3,1-4,2-1,3-1')]:
            fields=prepare_fields(dict(self.fields,remark=old+' 混凝土剝落(1處)'),component='橫隔梁',context={'橋孔編號':'S4'})
            self.assertEqual(fields['d_location'],new)

    def test_span_zero_padding_matches_only_same_span(self):
        history=[History('橋面板',dict(self.fields),3,{'位置':'S001'}),History('橋面板',dict(self.fields),4,{'位置':'S002'}),History('橋面板',dict(self.fields,d_location='A1',remark='A1 混凝土剝落(1處)'),5)]
        result=scoped_history(history,'橋面板',{'橋孔編號':'S1'},self.fields['deterioration'])
        self.assertEqual(result,[history[0]])

    def test_cm_crack_width_converts_to_mm_and_calculates_length(self):
        fields=dict(self.fields,unit='公尺',remark='S1 混凝土裂縫（0.02cm＊5m＊4）')
        result=prepare_fields(fields)
        self.assertEqual(result['remark'],'S1 混凝土裂縫。(0.2mm*5m)*4')
        self.assertEqual(result['amount'],'20')
        rule=dict(deterioration=fields['deterioration'],pattern='混凝土裂縫',unit='公尺',method='修復',price='200',note='裂縫寬度小於[0.3mm]使用')
        plan=automatic_plan(fields,'橋面板',[],[rule],{'橋孔編號':'S1'})
        self.assertFalse(plan.review,plan.reason)

    def test_shared_future_cable_sheets_map_to_both_components(self):
        self.assertEqual(repair_components('鋼纜錨碇裝置'),['鋼纜錨碇裝置(橋塔端)','鋼纜錨碇裝置(主梁端)','鋼纜錨定裝置(吊材)'])
        self.assertEqual(repair_components('鋼纜錨碇裝置（橋塔端）'),['鋼纜錨碇裝置(橋塔端)'])
        self.assertEqual(repair_components('斜張鋼纜'),['鋼纜(吊索)-斜張鋼纜','鋼纜保護套管-斜張鋼纜','鋼纜(吊索)-吊材','鋼纜保護套管-吊材'])

    def test_previous_good_and_uninspectable_rows_are_not_auto_imported(self):
        with tempfile.TemporaryDirectory() as folder:
            d=Document();t=d.add_table(rows=4,cols=6)
            for row,values in zip(t.rows,[['檢測項目','橋面板','','','',''],['位置','D','E','劣化類型','數量','備註'],['S001','1','','','',''],['S002','','0','','','']]):
                for c,v in zip(row.cells,values):c.text=v
            p=Path(folder)/'prior.docx';d.save(p);history=read_history(p)
            self.assertEqual(len(history),2)
            self.assertEqual(scoped_history(history,'橋面板',{'橋孔編號':'S1'}),[])
            self.assertEqual(scoped_history(history,'橋面板',{'橋孔編號':'S1'},include_status=True)[0].context['_inspection_status'],'前期檢測良好（D＝1）')
            self.assertEqual(history[1].context['_inspection_status'],'前期無法檢測（E＝0）')
