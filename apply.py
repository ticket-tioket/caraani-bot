"""キャラアニ 申し込み処理(第2段階)
流れ: ログイン → トップ → 3次受付ボタン → 同意チェック → 抽選申込ページへ
      → 対象メンバーの完売していない枠を全て指定枚数に → 確認画面へ → 申込む → 完了確認

環境変数:
  CARAANI_ID / CARAANI_PASSWORD : ログイン情報(なければ実行時に入力)
  TARGET_NAME : 対象メンバー名 (既定: 尾木波菜)
  QUANTITY    : 枚数 (既定: 5)
  DRY_RUN     : "1" なら確認画面まで進んで止まる(申込は確定しない)
  HEADED      : "1" でブラウザを表示(ローカル用)
"""
import os
import sys
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
from login import login, get_credentials, is_human_check

TOP_URL = "https://not-equal-me.chara-ani.com/"
TERM_ID = "NEM-kobetu-13th-1-3"  # 13th個別お話し会 3次受付
TARGET_NAME = os.environ.get("TARGET_NAME", "尾木波菜")
QUANTITY = os.environ.get("QUANTITY", "5")
DRY_RUN = os.environ.get("DRY_RUN", "1") == "1"
DONE_WORDS = ["申込が完了", "申し込みが完了", "受け付けました", "受付が完了", "完了しました", "ありがとうございました"]


def shot(page, name):
    page.screenshot(path=name, full_page=True)


def settle(page, ms=1500):
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except PWTimeout:
        pass
    page.wait_for_timeout(ms)


def check_human(page, where):
    if is_human_check(page):
        shot(page, "apply_stop_human_check.png")
        print(f"[停止] {where}で人間確認(CAPTCHA)が表示されました。中止します。")
        return True
    return False


def run(page) -> bool:
    # 1. トップ → 3次受付ボタン
    page.goto(TOP_URL, wait_until="domcontentloaded")
    settle(page)
    btn = page.locator(f'a[href*="receptionTermId={TERM_ID}"]')
    if btn.count() == 0:
        shot(page, "apply_top.png")
        print("[失敗] 3次受付のボタンが見つかりません(受付期間外の可能性)。apply_top.png を確認してください。")
        return False
    print("3次受付ボタンを押します...")
    btn.first.click()
    settle(page)
    if check_human(page, "受付ページ"):
        return False

    # 2. 同意チェック → 抽選申込ページへ
    page.locator("input.p-lottery-form__agree-checkbox").check()
    shot(page, "apply_1_agree.png")
    page.locator("a.p-lottery-form__entry-btn--arrow").click()
    settle(page)

    # 3. 対象メンバーの枚数選択(完売していない=selectがある枠のみ)
    page.wait_for_selector(".p-lottery-form__result-item", timeout=15000)
    items = page.locator(".p-lottery-form__result-item").filter(has_text=TARGET_NAME).filter(
        has=page.locator("select")
    )
    n = items.count()
    if n == 0:
        shot(page, "apply_2_list.png")
        print(f"[失敗] {TARGET_NAME} の申し込み可能な枠が見つかりません(全て完売の可能性)。")
        return False
    print(f"{TARGET_NAME} の申込可能枠: {n}件 → 各 {QUANTITY} 枚を選択します")
    for i in range(n):
        item = items.nth(i)
        title = item.locator(".p-lottery-form__result-title").inner_text()
        item.locator("select").select_option(QUANTITY)
        print(f"  選択: {title} → {QUANTITY}枚")
    shot(page, "apply_2_list.png")

    # 4. 確認画面へ
    page.locator("a.p-lottery-form__entry-btn--confirm").click()
    settle(page)
    shot(page, "apply_3_confirm.png")
    body = page.inner_text("body")
    if TARGET_NAME not in body:
        print("[失敗] 確認画面に対象メンバーが表示されていません。apply_3_confirm.png を確認してください。")
        return False
    print("確認画面に到達しました。")

    if DRY_RUN:
        print("[テスト実行] DRY_RUN=1 のため、確認画面で停止しました。申込は確定していません。")
        return True

    # 5. この内容で申込む
    if check_human(page, "確認画面"):
        return False
    print("「この内容で申込む」を押します...")
    page.get_by_text("この内容で申込む").first.click()
    settle(page, 2500)
    shot(page, "apply_4_done.png")

    # 6. 申込完了の確認
    text = page.inner_text("body")
    hit = [w for w in DONE_WORDS if w in text]
    print("---- 申込後の状態 ----")
    print(f"URL : {page.url}")
    print(f"タイトル : {page.title()}")
    print(f"完了を示す文言 : {hit if hit else 'なし'}")
    print("----------------------")
    if hit:
        print("[成功] 申し込みが完了したと判断しました。")
        return True
    print("[要確認] 完了の文言を確認できません。apply_4_done.png を確認してください。")
    return False


def main() -> int:
    login_id, password = get_credentials()
    headed = bool(os.environ.get("HEADED"))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headed, slow_mo=300 if headed else 0)
        context = browser.new_context(locale="ja-JP", viewport={"width": 1280, "height": 900})
        page = context.new_page()
        ok = login(page, login_id, password) and run(page)
        if headed:
            page.wait_for_timeout(5000)
        browser.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
