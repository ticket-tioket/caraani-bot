"""キャラアニ 申し込み処理(第2段階)
流れ: ログイン → トップ → 3次受付ボタン → 同意チェック → 抽選申込ページへ
      → 対象メンバーの完売していない枠を全て指定枚数に → 確認画面へ → 申込む → 完了確認

環境変数:
  CARAANI_ID / CARAANI_PASSWORD : ログイン情報(なければ実行時に入力)
  EVENT_TITLE : イベント名 (既定: 13th個別お話し会)
  RECEPTION_LABEL : 受付ボタンの文字 (既定: 3次受付)
  TARGET_NAME : 対象メンバー名 (既定: 尾木波菜)
  QUANTITY    : 枚数 (既定: 5)
  DRY_RUN     : "1" なら確認画面まで進んで止まる(申込は確定しない)
  ROUNDS      : 何周繰り返すか (既定: 1)。ログインは1回だけ。
  INTERVAL    : 周と周の間の待ち時間・秒 (既定: 2)
  HEADED      : "1" でブラウザを表示(ローカル用)

スクリーンショットは apply_01_... apply_02_... と番号順に保存される。
失敗した場合は、その時点の画面 apply_XX_ERROR.png とエラー内容がログに残る。
"""
import os
import sys
import traceback
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
from login import login, get_credentials, is_human_check

TOP_URL = "https://not-equal-me.chara-ani.com/"
EVENT_TITLE = os.environ.get("EVENT_TITLE", "13th個別お話し会")       # トップページのイベント名
RECEPTION_LABEL = os.environ.get("RECEPTION_LABEL", "3次受付")         # 押す受付ボタンの文字
TARGET_NAME = os.environ.get("TARGET_NAME", "尾木波菜")
QUANTITY = os.environ.get("QUANTITY", "5")
DRY_RUN = os.environ.get("DRY_RUN", "1") == "1"
ROUNDS = max(1, int(os.environ.get("ROUNDS", "1") or "1"))      # 何周するか
INTERVAL = float(os.environ.get("INTERVAL", "2") or "2")         # 周と周の間の待ち時間(秒)
DONE_WORDS = ["申込が完了", "申し込みが完了", "受け付けました", "受付が完了", "完了しました", "ありがとうございました"]

_counter = 0
_round = 1


def start_round(r):
    global _counter, _round
    _round = r
    _counter = 0


def snap(page, label):
    """画面を番号付きで保存し、URLをログに出す"""
    global _counter
    _counter += 1
    name = f"apply_r{_round}_{_counter:02d}_{label}.png"
    try:
        page.screenshot(path=name, full_page=True)
    except Exception as e:  # 撮影失敗でも処理は止めない
        print(f"(スクリーンショット失敗: {e})")
    print(f"[{_round}周目 画面{_counter:02d}] {label} | {page.url}")


def settle(page, ms=1500):
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except PWTimeout:
        pass
    page.wait_for_timeout(ms)


def dump_state(page):
    """失敗時: いまの画面の文字とボタンをログに出す"""
    try:
        print("---- 失敗時の画面の状態 ----")
        print(f"URL: {page.url}")
        print(f"タイトル: {page.title()}")
        body = page.inner_text("body")
        print("画面の文字(先頭1500字):")
        print(body[:1500])
        links = page.locator("a, button").all_inner_texts()
        print("画面上のボタン/リンク:", [t.strip() for t in links if t.strip()][:40])
        print("----------------------------")
    except Exception as e:
        print(f"(画面状態の取得に失敗: {e})")


def check_human(page, where):
    if is_human_check(page):
        snap(page, "STOP_human_check")
        print(f"[停止] {where}で人間確認(CAPTCHA)が表示されました。中止します。")
        return True
    return False


def run(page) -> bool:
    # 1. トップ
    print("トップページを開きます...")
    page.goto(TOP_URL, wait_until="domcontentloaded")
    settle(page)
    snap(page, "top")

    # 2. 3次受付ボタン
    print(f"対象イベント: {EVENT_TITLE} / 受付: {RECEPTION_LABEL}")
    card = page.locator(".m-events__card").filter(
        has=page.locator(".m-events__cardTitle", has_text=EVENT_TITLE)
    )
    btn = card.locator("a.m-pill").filter(has_text=RECEPTION_LABEL)
    if btn.count() == 0:
        snap(page, "ERROR_reception_button_not_found")
        dump_state(page)
        titles = page.locator(".m-events__cardTitle").all_inner_texts()
        print(f"トップページにあるイベント: {titles}")
        print(f"[失敗] 「{EVENT_TITLE}」の「{RECEPTION_LABEL}」ボタンが見つかりません(受付期間外、またはイベント名の違いの可能性)。")
        return False
    print(f"「{EVENT_TITLE}」の「{RECEPTION_LABEL}」ボタンを押します...")
    btn.first.click()
    settle(page)
    snap(page, "after_3rd_button")
    if check_human(page, "受付ページ"):
        return False

    # 3. 同意チェック → 抽選申込ページへ
    print("同意にチェックを入れます...")
    # 見た目用の span で作られたチェック欄の可能性があるので、ラベル全体を押す
    cb = page.locator("input.p-lottery-form__agree-checkbox")
    page.locator("label.p-lottery-form__agree-label").click()
    page.wait_for_timeout(500)
    if not cb.is_checked():
        cb.check(force=True)  # 直接押してみる
    if not cb.is_checked():
        # それでもだめなら、値を直接変えて画面側に通知する
        cb.evaluate(
            "el => { el.checked = true;"
            " el.dispatchEvent(new Event('input', {bubbles: true}));"
            " el.dispatchEvent(new Event('change', {bubbles: true})); }"
        )
    print(f"同意チェックの状態: {cb.is_checked()}")
    snap(page, "agree_checked")
    print("「抽選申込ページへ」を押します...")
    btn = page.locator("a.p-lottery-form__entry-btn--arrow").filter(has_text="抽選申込ページへ")
    print("ボタンの状態:", btn.evaluate("el => el.outerHTML.slice(0, 300)"))
    btn.scroll_into_view_if_needed()
    try:  # ボタンが押せる状態(pointer-events が無効でない)になるのを待つ
        page.wait_for_function(
            "() => { const e = [...document.querySelectorAll('a.p-lottery-form__entry-btn--arrow')]"
            ".find(a => a.textContent.includes('抽選申込ページへ'));"
            " return e && getComputedStyle(e).pointerEvents !== 'none'; }",
            timeout=5000,
        )
    except PWTimeout:
        print("(ボタンが有効にならないまま進みます。同意チェックが画面側に伝わっていない可能性)")

    def moved():  # 申込ページ(枠の一覧)に切り替わったか
        return page.locator(".p-lottery-form__result-item").count() > 0

    methods = [
        ("通常クリック", lambda: btn.click(timeout=5000)),
        ("強制クリック", lambda: btn.click(force=True, timeout=5000)),
        ("JSでクリック", lambda: btn.evaluate("el => el.click()")),
        ("クリックイベント送出", lambda: btn.dispatch_event("click")),
    ]
    advanced = False
    for name, fn in methods:
        try:
            fn()
            print(f"  {name}: 実行しました")
        except Exception as e:
            print(f"  {name}: 失敗 ({str(e).splitlines()[0]})")
            continue
        settle(page, 1500)
        if moved():
            print(f"  → {name} で次のページに進みました")
            advanced = True
            break
        print(f"  → {name} では画面が切り替わりませんでした")
    snap(page, "after_to_apply_page")
    if not advanced:
        snap(page, "ERROR_cannot_press_to_apply")
        dump_state(page)
        print("[失敗] 「抽選申込ページへ」を押しても次のページに進めません。")
        return False

    # 4. 対象メンバーの枚数選択(完売していない=selectがある枠のみ)
    page.wait_for_selector(".p-lottery-form__result-item", timeout=15000)
    items = page.locator(".p-lottery-form__result-item").filter(has_text=TARGET_NAME).filter(
        has=page.locator("select")
    )
    n = items.count()
    if n == 0:
        snap(page, "ERROR_no_target_items")
        dump_state(page)
        print(f"[失敗] {TARGET_NAME} の申し込み可能な枠が見つかりません(全て完売の可能性)。")
        return False
    print(f"{TARGET_NAME} の申込可能枠: {n}件 → 各 {QUANTITY} 枚を選択します")
    for i in range(n):
        item = items.nth(i)
        title = item.locator(".p-lottery-form__result-title").inner_text()
        item.locator("select").select_option(QUANTITY)
        print(f"  選択: {title} → {QUANTITY}枚")
    snap(page, "quantity_selected")

    # 5. 確認画面へ
    print("「確認画面へ」を押します...")
    page.locator("a.p-lottery-form__entry-btn--confirm").filter(has_text="確認画面へ").click()
    settle(page)
    snap(page, "confirm_page")
    body = page.inner_text("body")
    if TARGET_NAME not in body:
        dump_state(page)
        print("[失敗] 確認画面に対象メンバーが表示されていません。")
        return False
    print("確認画面に到達しました。")

    if DRY_RUN:
        print("[テスト実行] DRY_RUN=1 のため、確認画面で停止しました。申込は確定していません。")
        return True

    # 6. この内容で申込む
    if check_human(page, "確認画面"):
        return False
    print("「この内容で申込む」を押します...")
    submit = page.locator("a.p-lottery-form__entry-btn").filter(has_text="この内容で申込む")
    print(f"申込ボタンの数: {submit.count()}")
    if submit.count() == 0:
        snap(page, "ERROR_submit_button_not_found")
        dump_state(page)
        print("[失敗] 「この内容で申込む」のボタンが見つかりません。")
        return False
    print("ボタンの状態:", submit.first.evaluate("el => el.outerHTML.slice(0, 300)"))
    submit.first.scroll_into_view_if_needed()
    snap(page, "before_submit")
    url_before = page.url

    def submitted():  # ボタンが消えた/見えなくなった/URLが変わったら、申込が進んだとみなす
        try:
            return submit.count() == 0 or (not submit.first.is_visible()) or page.url != url_before
        except Exception:
            return True

    submit_methods = [
        ("通常クリック", lambda: submit.first.click(timeout=5000)),
        ("強制クリック", lambda: submit.first.click(force=True, timeout=5000)),
        ("JSでクリック", lambda: submit.first.evaluate("el => el.click()")),
    ]
    for name, fn in submit_methods:
        try:
            fn()
            print(f"  {name}: 実行しました")
        except Exception as e:
            print(f"  {name}: 失敗 ({str(e).splitlines()[0]})")
            continue
        settle(page, 3000)
        if submitted():
            print(f"  → {name} で申込が進みました(これ以上は押しません)")
            break
        print(f"  → {name} では画面が切り替わりませんでした")
    snap(page, "after_submit")

    # 7. 申込完了の確認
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
    dump_state(page)
    print("[要確認] 完了の文言を確認できません。最後の画像を確認してください。")
    return False


def main() -> int:
    login_id, password = get_credentials()
    headed = bool(os.environ.get("HEADED"))
    ok = False
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headed, slow_mo=300 if headed else 0)
        context = browser.new_context(locale="ja-JP", viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.set_default_timeout(15000)

        def on_dialog(d):  # 「申し込みますか?」などの確認ダイアログは「OK」にする
            print(f"[ダイアログ] {d.type}: {d.message}")
            d.accept()

        page.on("dialog", on_dialog)
        try:
            ok = False
            if login(page, login_id, password):
                success = 0
                for r in range(1, ROUNDS + 1):
                    start_round(r)
                    print(f"========== {r}周目 / 全{ROUNDS}周 ==========")
                    if run(page):
                        success += 1
                        print(f"★ {r}周目 完了(ここまでの成功: {success}周)")
                    else:
                        print(f"■ {r}周目で止まりました。二重申込を避けるため、ここで中止します。")
                        break
                    if r < ROUNDS:
                        page.wait_for_timeout(int(INTERVAL * 1000))
                print("==============================")
                print(f"結果: {success} / {ROUNDS} 周 成功")
                ok = success == ROUNDS
        except Exception:
            print("[例外] 途中でエラーが発生しました:")
            traceback.print_exc()
            snap(page, "ERROR")
            dump_state(page)
            ok = False
        if headed:
            page.wait_for_timeout(5000)
        browser.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
