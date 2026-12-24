"""呼叫 Google Apps Script（總表、規則表共用）：純讀取遇到連線瞬斷重試一次；寫入絕不自動重送，結果不明時提醒先確認。"""
import http.client
import json
import re
import time
import urllib.error
import urllib.request

RETRY_WAIT = 1.5
UNCLEAR = '\n雲端可能已經寫入：請先重新讀取或開啟試算表確認，再決定要不要重做一次（程式不會自動重送）'


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Apps Script 執行完才轉址取結果：轉址之後才斷線，表示資料已經送到。"""
    reached = False

    def redirect_request(self, *args, **kwargs):
        self.reached = True
        return super().redirect_request(*args, **kwargs)


def call(url, payload, *, timeout, error_type, name, read_only):
    """送出一次 JSON 呼叫並回傳結果；失敗丟出 error_type（連線類錯誤的 network 屬性為 True）。name：錯誤訊息裡的表單名稱。"""
    if not url:
        raise error_type(f'尚未設定 {name} Apps Script 網址')
    if not re.match(r'^https?://', url, re.I):
        raise error_type(f'Apps Script 網址格式不正確：{url}')
    try:
        return _once(url, payload, timeout, error_type, name, read_only)
    except error_type as error:
        if not (read_only and getattr(error, 'network', False)):
            raise
    time.sleep(RETRY_WAIT)
    return _once(url, payload, timeout, error_type, name, read_only)


def _once(url, payload, timeout, error_type, name, read_only):
    def fail(text, cause, network=False, unclear=False):
        error = error_type(text + (UNCLEAR if unclear and not read_only else ''))
        error.network = network
        raise error from cause

    redirects = _Redirects()
    request = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'), method='POST',
        headers={'Content-Type': 'application/json; charset=utf-8', 'Accept': 'application/json'},
    )
    try:
        with urllib.request.build_opener(redirects).open(request, timeout=timeout) as response:
            raw = response.read().decode('utf-8', errors='replace')
    except urllib.error.HTTPError as error:
        try:
            detail = error.read().decode('utf-8', errors='replace')[:300]
        except (OSError, http.client.HTTPException):
            detail = ''
        busy = error.code >= 500 or error.code == 429
        fail(f'Google 試算表回應錯誤（HTTP {error.code}）：{detail or error.reason}', error, busy, error.code >= 500 or redirects.reached)
    except urllib.error.URLError as error:               # 連不上（轉址之前）：資料還沒送出
        fail(f'無法連線到 {name}：{error.reason}', error, True, redirects.reached)
    except TimeoutError as error:
        fail(f'連線 {name}逾時，請稍後再試', error, True, True)
    except (OSError, http.client.HTTPException) as error:
        fail(f'{name}連線中斷：{error or type(error).__name__}', error, True, True)
    try:
        data = json.loads(raw)
    except ValueError as error:
        snippet = raw.strip()[:160].replace('\n', ' ')
        fail(f'Google 試算表回傳格式異常（請確認 Web App 存取權限設為「所有人」）：{snippet}', error, unclear=True)
    if not isinstance(data, dict) or not data.get('ok'):
        raise error_type(data.get('error') if isinstance(data, dict) else 'Google 試算表回傳未知錯誤')
    return data
