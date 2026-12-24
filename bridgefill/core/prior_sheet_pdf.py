"""前期資料 Word 轉 PDF（Word 自動化／LibreOffice，可批次）。

（由 prior_sheet_docx.py 拆出。）
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from .prior_sheet import PriorSheetPlan
from .prior_sheet_docx import PdfConvertError, export_prior_docx, export_prior_photo_docx


def export_prior_photo_pdf(plans: PriorSheetPlan | list[PriorSheetPlan], path: str | Path, photo_u,
                           photo_files: dict | None = None, include_mark: bool = True) -> Path | None:
    """前期缺失照片獨立 PDF（先產生同版面的 Word 暫存檔再轉檔）。"""
    out = Path(path)
    with tempfile.TemporaryDirectory() as folder:
        docx = export_prior_photo_docx(plans, Path(folder) / (out.stem + '.docx'), photo_u, photo_files, include_mark)
        return convert_docx_to_pdf(docx, out) if docx else None


FILE_LIMIT = 90                 # 單檔最多等幾秒（另加每 MB 2 秒，最多 MAX_LIMIT）；啟動、結束 Word 也各自計時
MAX_LIMIT = 300
QUIT_LIMIT = 20
GIVE_UP = 2                     # 連續幾次沒有回應就不再用 Word（多半是授權／安全檢視視窗卡住）
NO_CONVERTER = '無法轉成 PDF：這台電腦沒有 Microsoft Word 或 LibreOffice（請改輸出 Word 檔，再用 Word 另存 PDF）'
TIMED_OUT = 'Word 太久沒有回應，已略過'
_POWERSHELL = ['powershell', '-NoProfile', '-NonInteractive', '-EncodedCommand']
_NEW_WORD = 'New-Object -ComObject Word.Application'
_hung = {'count': 0}            # 連續沒有回應的次數；整批作業共用，start_batch() 歸零

# 進度逐行寫進 BF_LOG：程式據此判斷卡在哪一份；PDF 先存到暫存檔，完成後才放到正式位置
_WORD_SCRIPT = r"""
$ErrorActionPreference='Stop'
function Note($t){[IO.File]::AppendAllText($env:BF_LOG,($t -replace '[\r\n]+',' ')+"`n",(New-Object Text.UTF8Encoding $false))}
Note ('before '+(@(Get-Process WINWORD -ErrorAction SilentlyContinue|ForEach-Object{$_.Id}) -join ','))
$jobs=Get-Content -LiteralPath $env:BF_JOBS -Encoding UTF8 -Raw|ConvertFrom-Json
try{$w=@NEW_WORD@}catch{Note 'noword';exit 3}
try{
  $w.Visible=$false
  $w.DisplayAlerts=0
  try{$w.Options.ConfirmConversions=$false}catch{}
  foreach($job in $jobs){
    $d=$null
    Note ('start '+$job.n)
    try{
      $d=$w.Documents.Open($job.docx,$false,$true,$false,'','',$false,'','',0)
      $d.SaveAs([ref]$job.pdf,[ref]17)
      Note ('ok '+$job.n)
    }catch{Note ('fail '+$job.n+' '+$_.Exception.Message)}
    finally{
      if($d -ne $null){try{$d.Close(0)}catch{};try{[void][Runtime.InteropServices.Marshal]::ReleaseComObject($d)}catch{}}
    }
  }
  Note 'end'
}finally{
  try{$w.Quit(0)}catch{}
  try{[void][Runtime.InteropServices.Marshal]::ReleaseComObject($w)}catch{}
}
"""
# 只結束這次由程式在背景開的 Word（-Embedding、開始前不存在、只有一個），不動使用者自己開的
_KILL_SCRIPT = r"""
$before=@($env:BF_BEFORE -split ','|Where-Object{$_}|ForEach-Object{[int]$_})
$new=@(Get-CimInstance Win32_Process -Filter "Name='WINWORD.EXE'"|Where-Object{$before -notcontains [int]$_.ProcessId -and $_.CommandLine -like '*-Embedding*'})
if($new.Count -eq 1){Stop-Process -Id $new[0].ProcessId -Force}
"""


def _encoded(script: str) -> str:
    return base64.b64encode(script.encode('utf-16-le')).decode('ascii')


def start_batch():
    """使用者重新開始一次輸出：先前判定 Word 沒有回應的紀錄歸零。"""
    _hung['count'] = 0


def _limit(docx: Path) -> float:
    return min(FILE_LIMIT + docx.stat().st_size / 1_000_000 * 2, MAX_LIMIT)


def _word_session(pairs: list[tuple[Path, Path]]) -> tuple[dict, str]:
    """開一次 Word 依序轉檔。回傳 ({序號: 'ok'／錯誤說明}, 狀態)；狀態：''、'noword'、'hung'（卡住，已結束 Word）。"""
    results: dict[int, str] = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        log, jobs = Path(td) / 'log.txt', Path(td) / 'jobs.json'
        temp_pdf = [Path(td) / f'{n:03d}.pdf' for n in range(len(pairs))]
        jobs.write_text(json.dumps([{'n': n, 'docx': str(d), 'pdf': str(temp_pdf[n])} for n, (d, _) in enumerate(pairs)],
                                   ensure_ascii=False), encoding='utf-8')
        try:
            process = subprocess.Popen(
                [*_POWERSHELL, _encoded(_WORD_SCRIPT.replace('@NEW_WORD@', _NEW_WORD))],
                env=dict(os.environ, BF_LOG=str(log), BF_JOBS=str(jobs)), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError:
            return {}, 'noword'
        lines: list[str] = []
        state, current, limit, since = '', None, FILE_LIMIT, time.monotonic()
        while True:
            running = process.poll() is None             # 先看行程、再讀紀錄：不會漏掉最後幾行
            text = log.read_text(encoding='utf-8', errors='replace') if log.is_file() else ''
            fresh = text.split('\n')[len(lines):-1]        # 最後一段可能還沒寫完
            for line in fresh:
                lines.append(line)
                since = time.monotonic()
                word, _, rest = line.partition(' ')
                if word == 'start':
                    current, limit = int(rest), _limit(pairs[int(rest)][0])
                elif word in ('ok', 'fail'):
                    number, _, reason = rest.partition(' ')
                    results[int(number)] = 'ok' if word == 'ok' else reason or '轉檔失敗'
                    current, limit = None, FILE_LIMIT
                elif word == 'end':
                    limit = QUIT_LIMIT
                elif word == 'noword':
                    state = 'noword'
            if not running:
                break
            if time.monotonic() - since > limit:
                process.kill()
                process.wait()
                before = next((x.partition(' ')[2] for x in lines if x.startswith('before')), None)
                if before is not None:
                    _kill_hidden_word(before)
                if 'end' not in lines:                   # 全部轉完、只是 Word 關不掉：不算失敗
                    state = 'hung'
                    if current is not None:
                        results[current] = TIMED_OUT
                break
            time.sleep(0.2)
        for n, result in list(results.items()):
            if result == 'ok':
                try:
                    shutil.move(temp_pdf[n], pairs[n][1])
                except PermissionError:
                    results[n] = 'PDF 正在其他程式中開啟'
                except OSError as error:
                    results[n] = f'無法存檔：{error}'
    return results, state


def _kill_hidden_word(before: str):
    try:
        subprocess.run([*_POWERSHELL, _encoded(_KILL_SCRIPT)], env=dict(os.environ, BF_BEFORE=before), stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=QUIT_LIMIT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired):
        pass


def _word_convert(pairs: list[tuple[Path, Path]]) -> dict | None:
    """以 Word 轉檔，回傳 {pdf: 沒成功的原因}（空的表示全部成功）；沒有 Word 回傳 None。
    卡住的那一份略過，重開 Word 接著轉；連續 GIVE_UP 次沒有回應，其餘不再等。一般失敗的重開 Word 再試一次。"""
    if sys.platform != 'win32' and _POWERSHELL[0] == 'powershell':
        return None
    failed: dict[Path, str] = {}
    todo, tried = list(pairs), {}
    while todo and _hung['count'] < GIVE_UP:
        results, state = _word_session(todo)
        if state == 'noword':
            return None
        left = []
        for n, (docx, pdf) in enumerate(todo):
            result = results.get(n)
            if result == 'ok':
                _hung['count'] = 0
                failed.pop(pdf, None)
            elif result is None and state == 'hung':
                left.append((docx, pdf))                 # 還沒輪到
            elif result == TIMED_OUT:
                failed[pdf] = result
            else:
                failed[pdf] = result or 'Word 意外結束'
                tried[pdf] = tried.get(pdf, 0) + 1
                if tried[pdf] < 2 and '開啟' not in failed[pdf]:
                    left.append((docx, pdf))
        if state == 'hung':
            # 連檔案都還沒開始就沒有回應：Word 本身開不起來，直接放棄
            _hung['count'] = _hung['count'] + 1 if TIMED_OUT in results.values() else GIVE_UP
        todo = left
    failed.update({pdf: 'Word 沒有回應，沒有再嘗試' for _, pdf in todo if pdf not in failed})
    return failed


def _libreoffice_to_pdf(docx: Path, pdf: Path, timeout: float) -> bool:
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


CONVERTERS = [_libreoffice_to_pdf]      # Word 之後依序嘗試；測試可替換（替換後不使用 Word）
_DEFAULT_CONVERTERS = tuple(CONVERTERS)


def convert_docx_to_pdf(docx: str | Path, pdf: str | Path) -> Path:
    return convert_many_docx_to_pdf([(docx, pdf)])[0]


def convert_many_docx_to_pdf(pairs: list[tuple[str | Path, str | Path]]) -> list[Path]:
    """批次轉換多組 (docx, pdf)，共用同一個 Word；Word 沒轉成的改用 LibreOffice。
    有任何一份沒成功時丟出 PdfConvertError：說明哪幾份、為什麼，成功的放在 error.created。"""
    norm = [(Path(d), Path(p)) for d, p in pairs]
    for _, p in norm:
        p.parent.mkdir(parents=True, exist_ok=True)
    failed = _word_convert(norm) if tuple(CONVERTERS) == _DEFAULT_CONVERTERS else None
    no_word = failed is None
    if no_word:
        failed = {p: '' for _, p in norm}
    for docx, pdf in norm:
        if pdf in failed and any(convert(docx, pdf, _limit(docx)) for convert in CONVERTERS):
            failed.pop(pdf)
    created = [p for _, p in norm if p not in failed]
    if not failed:
        return created
    if no_word and not created:
        raise PdfConvertError(NO_CONVERTER)
    shown = '；'.join(f'{p.name}（{reason or "轉檔失敗"}）' for p, reason in list(failed.items())[:5])
    more = f'…等共 {len(failed)} 份' if len(failed) > 5 else ''
    hint = '。請先手動開啟一次 Word，處理授權或安全性視窗後再試' if any('沒有回應' in r for r in failed.values()) else ''
    raise PdfConvertError(f'{len(failed)} 份 PDF 沒有轉成：{shown}{more}{hint}', created)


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
