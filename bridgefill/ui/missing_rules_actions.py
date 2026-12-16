"""未命中規則處置視窗的動作。

（由 rules_mixin.py 的 RulesMixin.resolve_missing_rules_dialog 拆出：內部函式搬成方法，原位置留同名轉接函式，行為不變。）
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QListWidgetItem, QTableWidgetItem


class MissingRulesActionsMixin:
    def _resolve_missing_rules_dialog_refresh_left_list(self, *, cur_idx, left_list, states):
        left_list.blockSignals(True)
        left_list.clear()
        tag_map = {'enrich': '🔗補詞', 'add': '＋新增', 'skip': '⏭略過'}
        for idx, st in enumerate(states):
            tag = tag_map[st['action']]
            it = QListWidgetItem(f"[{tag}] {st['form']['component']}\n  {st['form']['劣化樣態']}")
            left_list.addItem(it)
        if 0 <= cur_idx['i'] < len(states):
            left_list.setCurrentRow(cur_idx['i'])
        left_list.blockSignals(False)

    def _resolve_missing_rules_dialog_save_current(
        self,
        *,
        cur_idx,
        e_kw,
        f_any,
        f_comp,
        f_det,
        f_method,
        f_mode,
        f_note,
        f_pat,
        f_price,
        f_tpl,
        f_unit,
        rb_add,
        rb_enrich,
        refresh_left_list,
        sim_tbl,
        states,
    ):
        if cur_idx['loading'] or not 0 <= cur_idx['i'] < len(states):
            return
        st = states[cur_idx['i']]
        st['action'] = 'enrich' if rb_enrich.isChecked() else ('add' if rb_add.isChecked() else 'skip')
        st['enrich_kw'] = e_kw.text().strip()
        if sim_tbl.currentRow() >= 0:
            st['selected_sim_idx'] = sim_tbl.currentRow()
        st['form'].update({
            'component': f_comp.text().strip(),
            '劣化類型': f_det.text().strip(),
            '劣化樣態': f_pat.text().strip(),
            '維修工法': f_method.currentText().strip(),
            '維修單位': f_unit.currentText().strip(),
            '單價': f_price.text().strip(),
            '處理方式': f_mode.currentText().strip() or '自動',
            '任一關鍵字': f_any.text().strip(),
            '備註範本': f_tpl.text().strip(),
            '說明': f_note.text().strip(),
        })
        refresh_left_list()

    def _resolve_missing_rules_dialog_update_panels(self, *, add_box, enrich_box, rb_add, rb_enrich):
        enrich_box.setVisible(rb_enrich.isChecked())
        add_box.setVisible(rb_add.isChecked())

    def _resolve_missing_rules_dialog_load_index(
        self,
        idx,
        *,
        bold_font,
        ctx_lbl,
        cur_idx,
        e_kw,
        f_any,
        f_comp,
        f_det,
        f_method,
        f_mode,
        f_note,
        f_pat,
        f_price,
        f_tpl,
        f_unit,
        rb_add,
        rb_enrich,
        rb_skip,
        refresh_left_list,
        sim_tbl,
        states,
        update_panels,
    ):
        if not 0 <= idx < len(states):
            return
        cur_idx['loading'] = True
        cur_idx['i'] = idx
        st = states[idx]
        orig = st['orig']
        ctx_lbl.setText(
            f"<b>構件</b>：{orig.get('component', '')}　｜　<b>劣化類型</b>：{orig.get('劣化類型', '')}　｜　"
            f"<b>劣化樣態</b>：{orig.get('劣化樣態', '')}<br>"
            f"<span style='color:#475569;'>網站建議：{orig.get('維修工法', '')} ／ {orig.get('維修單位', '')} {orig.get('單價', '')}"
            f"　（來源：{str(orig.get('origin', '')).rstrip('；')}）</span>"
        )
        sims = st['sims']
        rb_enrich.setEnabled(bool(sims))
        rb_enrich.setText(
            f'🔗 補充關鍵字到既有相近規則（找到 {len(sims)} 條相近規則，不重複建規則）' if sims
            else '🔗 補充關鍵字到既有相近規則（此構件查無相近既有規則）'
        )
        if st['action'] == 'enrich' and not sims:
            st['action'] = 'add'
        rb_enrich.setChecked(st['action'] == 'enrich')
        rb_add.setChecked(st['action'] == 'add')
        rb_skip.setChecked(st['action'] == 'skip')

        sim_tbl.blockSignals(True)
        sim_tbl.setRowCount(len(sims))
        for r, s in enumerate(sims):
            c0 = QTableWidgetItem(s['rule_id'])
            c0.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            c0.setFont(bold_font)
            c1 = QTableWidgetItem(s['pattern'])
            c1.setFont(bold_font)
            c2 = QTableWidgetItem(f"{s['method']}（{s['units_text']}）")
            c3 = QTableWidgetItem('、'.join(s['reasons']))
            c3.setForeground(QColor('#1b5e20'))
            sim_tbl.setItem(r, 0, c0)
            sim_tbl.setItem(r, 1, c1)
            sim_tbl.setItem(r, 2, c2)
            sim_tbl.setItem(r, 3, c3)
        if sims and 0 <= st['selected_sim_idx'] < len(sims):
            sim_tbl.selectRow(st['selected_sim_idx'])
        sim_tbl.blockSignals(False)
        e_kw.setText(st['enrich_kw'])

        fm = st['form']
        f_comp.setText(fm['component'])
        f_det.setText(fm['劣化類型'])
        f_pat.setText(fm['劣化樣態'])
        f_method.setCurrentText(fm['維修工法'])
        f_unit.setCurrentText(fm['維修單位'])
        f_price.setText(fm['單價'])
        f_mode.setCurrentText(fm['處理方式'])
        f_any.setText(fm['任一關鍵字'])
        f_tpl.setText(fm['備註範本'])
        f_note.setText(fm['說明'])
        update_panels()
        cur_idx['loading'] = False
        refresh_left_list()

    def _resolve_missing_rules_dialog_on_left_row(self, row, *, cur_idx, load_index, save_current):
        if row >= 0 and row != cur_idx['i']:
            save_current()
            load_index(row)
