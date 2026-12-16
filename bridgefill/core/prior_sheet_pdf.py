"""前期資料 Word 轉 PDF（Word 自動化／LibreOffice，可批次）。

（由 prior_sheet_docx.py 拆出；舊的 from .prior_sheet_docx import … 寫法照常可用。）
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from .prior_sheet import PriorSheetPlan
from .prior_sheet_docx import (  # noqa: F401（原模組的共用函式與常數）
    PdfConvertError,
    export_prior_docx,
    export_prior_photo_docx,
)


def export_prior_photo_pdf(plans: PriorSheetPlan | list[PriorSheetPlan], path: str | Path, photo_u,
                           photo_files: dict | None = None, include_mark: bool = True) -> Path | None:
    """前期缺失照片獨立 PDF（先產生同版面的 Word 暫存檔再轉檔）。"""
    out = Path(path)
    with tempfile.TemporaryDirectory() as folder:
        docx = export_prior_photo_docx(plans, Path(folder) / (out.stem + '.docx'), photo_u, photo_files, include_mark)
        return convert_docx_to_pdf(docx, out) if docx else None


def _word_to_pdf(docx: Path, pdf: Path, timeout: int) -> bool:
    """Windows：以 Microsoft Word 另存 PDF（格式代碼 17），關閉警示對話框並完整釋放 COM。沒有 Word 回傳 False。"""
    if sys.platform != 'win32':
        return False
    script = (
        "$ErrorActionPreference='Stop';"
        "$w=New-Object -ComObject Word.Application;"
        "$w.Visible=$false;"
        "$w.DisplayAlerts=0;"
        "try{$w.Options.ConfirmConversions=$false}catch{};"
        "$d=$null;"
        "try{"
        "$d=$w.Documents.Open($env:BF_DOCX,$false,$true,$false,'','', $false,'','',0);"
        "$d.SaveAs([ref]$env:BF_PDF,[ref]17);"
        "}finally{"
        "if($d -ne $null){try{$d.Close(0)}catch{};try{[void][Runtime.InteropServices.Marshal]::ReleaseComObject($d)}catch{}}"
        "try{$w.Quit(0)}catch{};"
        "try{[void][Runtime.InteropServices.Marshal]::ReleaseComObject($w)}catch{}"
        "}"
    )
    env = dict(__import__('os').environ, BF_DOCX=str(docx), BF_PDF=str(pdf))
    try:
        done = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script], env=env,
                              capture_output=True, timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and pdf.is_file()


def _word_batch_to_pdf(pairs: list[tuple[Path, Path]], timeout: int) -> bool:
    """Windows：只開啟單一 Word COM 實例批次轉換多份 .docx → .pdf，避免每座橋反覆起停 Word。"""
    if sys.platform != 'win32' or not pairs:
        return False
    import json as _json
    script = (
        "$ErrorActionPreference='Stop';"
        "$jobs=Get-Content -LiteralPath $env:BF_JOBS -Encoding UTF8 -Raw | ConvertFrom-Json;"
        "$w=New-Object -ComObject Word.Application;"
        "$w.Visible=$false;"
        "$w.DisplayAlerts=0;"
        "try{$w.Options.ConfirmConversions=$false}catch{};"
        "try{"
        "foreach($job in $jobs){"
        "$d=$null;"
        "try{"
        "$d=$w.Documents.Open($job.docx,$false,$true,$false,'','',$false,'','',0);"
        "$d.SaveAs([ref]$job.pdf,[ref]17);"
        "}finally{"
        "if($d -ne $null){try{$d.Close(0)}catch{};try{[void][Runtime.InteropServices.Marshal]::ReleaseComObject($d)}catch{}}"
        "}"
        "}"
        "}finally{"
        "try{$w.Quit(0)}catch{};"
        "try{[void][Runtime.InteropServices.Marshal]::ReleaseComObject($w)}catch{}"
        "}"
    )
    with tempfile.TemporaryDirectory() as td:
        jobs_file = Path(td) / 'jobs.json'
        jobs_file.write_text(
            _json.dumps([{'docx': str(d), 'pdf': str(p)} for d, p in pairs], ensure_ascii=False),
            encoding='utf-8',
        )
        env = dict(__import__('os').environ, BF_JOBS=str(jobs_file))
        try:
            done = subprocess.run(
                ['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
                env=env, capture_output=True, timeout=max(timeout, 30 * len(pairs)),
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
    return done.returncode == 0 and all(p.is_file() for _, p in pairs)


def _libreoffice_to_pdf(docx: Path, pdf: Path, timeout: int) -> bool:
    office = shutil.which('soffice') or shutil.which('libreoffice')
    if not office:
        return False
    try:
        subprocess.run([office, '--headless', '--convert-to', 'pdf', '--outdir', str(pdf.parent), str(docx)],
                       capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return False
    made = pdf.parent / (docx.stem + '.pdf')
    if made.is_file() and made != pdf:
        made.replace(pdf)
    return pdf.is_file()


_DEFAULT_CONVERTERS = (_word_to_pdf, _libreoffice_to_pdf)


CONVERTERS = [_word_to_pdf, _libreoffice_to_pdf]   # 依序嘗試；測試可替換


def convert_docx_to_pdf(docx: str | Path, pdf: str | Path, timeout: int = 180) -> Path:
    docx, pdf = Path(docx), Path(pdf)
    pdf.parent.mkdir(parents=True, exist_ok=True)
    for convert in CONVERTERS:
        if convert(docx, pdf, timeout):
            return pdf
    raise PdfConvertError('無法轉成 PDF：這台電腦沒有 Microsoft Word 或 LibreOffice（請改輸出 Word 檔，再用 Word 另存 PDF）')


def convert_many_docx_to_pdf(pairs: list[tuple[str | Path, str | Path]], timeout: int = 180) -> list[Path]:
    """批次轉換多組 (docx, pdf)：Windows 原生環境共用單一 Word 實例加速；若測試替換了 CONVERTERS 則逐筆呼叫。"""
    norm = [(Path(d), Path(p)) for d, p in pairs]
    for _, p in norm:
        p.parent.mkdir(parents=True, exist_ok=True)
    if len(norm) > 1 and tuple(CONVERTERS) == _DEFAULT_CONVERTERS:
        if _word_batch_to_pdf(norm, timeout):
            return [p for _, p in norm]
    return [convert_docx_to_pdf(d, p, timeout=timeout) for d, p in norm]


def export_prior_pdf(plans: PriorSheetPlan | list[PriorSheetPlan], path: str | Path,
                     include_check_col: bool = False, **photo_opts) -> Path:
    """輸出前期資料 PDF：先產生同版面的 Word 檔（暫存），再轉成 PDF。"""
    out = Path(path)
    with tempfile.TemporaryDirectory() as folder:
        docx = export_prior_docx(plans, Path(folder) / (out.stem + '.docx'), include_check_col=include_check_col, **photo_opts)
        return convert_docx_to_pdf(docx, out)


def export_prior_pdfs(items: list[tuple[PriorSheetPlan | list[PriorSheetPlan], str | Path]],
                      include_check_col: bool = False, **photo_opts) -> list[Path]:
    """批次輸出多份前期資料 PDF（共用單一 Word COM 實例大幅減少起停耗時）。"""
    if not items:
        return []
    with tempfile.TemporaryDirectory() as folder:
        pairs: list[tuple[Path, Path]] = []
        for idx, (plans, target) in enumerate(items):
            out = Path(target)
            tmp_docx = Path(folder) / f'{idx:03d}-{out.stem}.docx'
            export_prior_docx(plans, tmp_docx, include_check_col=include_check_col, **photo_opts)
            pairs.append((tmp_docx, out))
        return convert_many_docx_to_pdf(pairs)

