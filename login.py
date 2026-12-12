"""キャラアニ ログイン処理(第1段階)
- 認証情報は環境変数 CARAANI_ID / CARAANI_PASSWORD から読む。
  なければ実行時に入力を求める(ローカル実行用)。
- HEADED=1 を付けて実行すると、ブラウザを表示して動きを目で見られる(ローカル用)。
- ログイン後の状態は auth_state.json に保存(次の段階で再利用)。
"""
import os
import sys
import getpass
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

LOGIN_URL = "https://not-equal-me.chara-ani.com/login"
ERROR_WORDS = ["正しくありません", "一致しません", "エラー", "失敗", "incorrect", "invalid"]


def get_credentials():
    login_id = os.environ.get("CARAANI_ID")
    password = os.environ.get("CARAANI_PASSWORD")
    if not login_id:
        login_id = input("メールアドレスを入力してください: ").strip()
    if not password:
        password = getpass.getpass("パスワードを入力してください(表示されません): ")
    return login_id, password


def is_human_check(page) -> bool:
    for frame in page.frames:
        u = frame.url.lower()
        if "recaptcha" in u or "hcaptcha" in u or "turnstile" in u:
            return True
    return False


def shot(page, name):
    page.screenshot(path=name, full_page=True)


def login(page, login_id: str, password: str) -> bool:
    page.goto(LOGIN_URL, wait_until="domcontentloaded")
    page.fill("#loginId", login_id)
    page.fill("#password", password)
    shot(page, "login_1_before_click.png")

    if is_human_check(page):
        print("[停止] 人間確認(CAPTCHA)が表示されています。自動処理は中止します。")
        return False

    print("ログインボタンを押します...")
    page.click("button.p-login-form__login-btn[type=submit]")

    # 画面の切り替わり・通信の完了を待つ
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except PWTimeout:
        pass
    page.wait_for_timeout(2000)
    shot(page, "login_2_after_click.png")

    url = page.url
    title = page.title()
    body = page.inner_text("body")
    on_login_page = "/login" in url
    has_logout = "ログアウト" in body
    errors = [w for w in ERROR_WORDS if w in body]
    login_form_still_there = page.locator("#loginId").count() > 0

    print("---- ログイン後の状態 ----")
    print(f"URL            : {url}")
    print(f"ページタイトル : {title}")
    print(f"ログインページのままか : {on_login_page}")
    print(f"ログイン入力欄が残っているか : {login_form_still_there}")
    print(f"「ログアウト」の文字があるか : {has_logout}")
    print(f"エラーらしい文言 : {errors if errors else 'なし'}")
    print("--------------------------")

    if is_human_check(page):
        print("[停止] ログイン後に人間確認が表示されました。中止します。")
        return False

    if has_logout or (not on_login_page and not login_form_still_there):
        print("[成功] ログインできたと判断しました。")
        return True

    print("[失敗] ログインできていないようです。login_2_after_click.png を確認してください。")
    return False


def main() -> int:
    login_id, password = get_credentials()
    headed = bool(os.environ.get("HEADED"))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headed, slow_mo=500 if headed else 0)
        context = browser.new_context(locale="ja-JP")
        page = context.new_page()
        ok = login(page, login_id, password)
        if ok:
            context.storage_state(path="auth_state.json")
        if headed:
            page.wait_for_timeout(5000)  # 目で確認できるよう少し待つ
        browser.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
