"""夜間模式：QLabel 富文字內寫死的深色字也會轉成高對比色，切回日間還原原稿。"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QDialog, QLabel, QVBoxLayout

from bridgefill.ui import theme


def test_rich_text_colors_follow_theme():
    app = QApplication.instance() or QApplication([])
    original = '<span style="color:#0f3a66; font-weight:bold;">標題</span>'
    dlg = QDialog()
    label = QLabel(original)
    QVBoxLayout(dlg).addWidget(label)
    try:
        theme.apply(app, 'dark')
        theme.retheme_tree(dlg)
        assert '#0f3a66' not in label.text()
        dark_text = label.text()
        theme.retheme_tree(dlg)                        # 重複套用不會再轉一次
        assert label.text() == dark_text
        theme.apply(app, 'light')
        theme.retheme_tree(dlg)
        assert label.text() == original
        label.setText('<b style="color:#1b5e20">新文字</b>')   # 程式改過文字：以新文字為原稿
        theme.apply(app, 'dark')
        theme.retheme_tree(dlg)
        assert '#1b5e20' not in label.text() and '新文字' in label.text()
    finally:
        theme.apply(app, 'light')
        dlg.deleteLater()


def test_qt_standard_buttons_translated():
    app = QApplication.instance() or QApplication([])
    theme.apply(app, 'light')
    from PySide6.QtWidgets import QDialogButtonBox
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    assert box.button(QDialogButtonBox.StandardButton.Close).text() != 'Close'
