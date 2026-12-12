"""キャラアニ ログイン処理(第1段階)
- 認証情報は環境変数 CARAANI_ID / CARAANI_PASSWORD から読む。
  なければ実行時に入力を求める(ローカル実行用)。
- ログイン後の状態は auth_state.json に保存(次の段階で再利用)。
"""
import os
import sys
import getpass
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

LOGIN_URL = "https://not-equal-me.chara-ani.com/login"


def get_credentials():
    login_id = os.environ.get("CARAANI_ID")
    password = os.environ.get("CARAANI_PASSWORD")
    if not login_id:
        login_id = input("メールアドレスを入力してください: ").strip()
    if not password:
        password = getpass.getpass("パスワードを入力してください(表示されません): ")
    return login_id, password


def is_human_check(page) -> bool:
    """CAPTCHAなどの人間確認が出ていたら True"""
    for frame in page.frames:
        u = frame.url.lower()
        if "recaptcha" in u or "hcaptcha" in u or "turnstile" in u:
            return True
    return False


def login(page, login_id: str, password: str) -> bool:
    page.goto(LOGIN_URL, wait_until="domcontentloaded")
    page.fill("#loginId", login_id)
    page.fill("#password", password)

    if is_human_check(page):
        print("[停止] 人間確認(CAPTCHA)が表示されています。自動処理は中止します。")
        return False

    page.click("button.p-login-form__login-btn[type=submit]")
    try:
        # ログインページから遷移するのを待つ
        page.wait_for_url(lambda url: "/login" not in url, timeout=15000)
    except PWTimeout:
        page.screenshot(path="login_result.png", full_page=True)
        print("[失敗] ログインできませんでした(ID/パスワード違い、または追加確認の可能性)。")
        print("       login_result.png を確認してください。")
        return False

    if is_human_check(page):
        print("[停止] ログイン後に人間確認が表示されました。中止します。")
        return False

    page.screenshot(path="login_result.png", full_page=True)
    print(f"[成功] ログインしました: {page.url}")
    return True


def main() -> int:
    login_id, password = get_credentials()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not os.environ.get("HEADED"), slow_mo=500)
        context = browser.new_context(locale="ja-JP")
        page = context.new_page()
        ok = login(page, login_id, password)
        if ok:
            context.storage_state(path="auth_state.json")
        browser.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
