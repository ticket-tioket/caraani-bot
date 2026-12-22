"""キャラアニ 申し込み処理(第2段階)
流れ: ログイン → トップ → 3次受付ボタン → 同意チェック → 抽選申込ページへ
      → 対象メンバーの完売していない枠を全て指定枚数に → 確認画面へ → 申込む → 完了確認

環境変数:
  CARAANI_ID / CARAANI_PASSWORD : ログイン情報(なければ実行時に入力)
  EVENT_TITLE : イベント名 (既定: 13th個別お話し会)
  RECEPTION_LABEL : 受付ボタンの文字 (既定: 3次受付)
  SLOTS       : 申込枠。専用ページ(申込枠セレクター)で作った文字列。
                形式) 2/21|尾木波菜|1|幕張|5,3/22|鈴木瞳美|4|幕張|3
                (日付|メンバー|部|会場|枚数 を , で区切る)。指定があれば ORDERS / DATES より優先。
  ORDERS      : 申込内容。メンバーごとに「名前:部:枚数」を , で区切って複数指定
                例) 尾木波菜:3+4:5,鈴木瞳美:4:3,櫻井もも
                  部は 3+4 のように + でつなぐ。省略または「全部」なら全ての部。
                  枚数を省略すると QUANTITY を使う。
  QUANTITY    : 枚数の既定値 (既定: 5)
  DATES       : 日程の絞り込み 例) 2/21,3/22 (空欄なら全日程)
  TARGET_NAME : (旧) 対象メンバー名。ORDERS が空のときだけ使う
  DRY_RUN     : "1" なら確認画面まで進んで止まる(申込は確定しない)
  ROUNDS      : 何周繰り返すか (既定: 1)。ログインは1回だけ。
  INTERVAL    : 周と周の間の待ち時間・秒 (既定: 2)
  HEADED      : "1" でブラウザを表示(ローカル用)

スクリーンショットは apply_01_... apply_02_... と番号順に保存される。
失敗した場合は、その時点の画面 apply_XX_ERROR.png とエラー内容がログに残る。
"""
import os
import re
import sys
import time
import traceback
import unicodedata
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
from login import login, get_credentials, is_human_check

TOP_URL = "https://not-equal-me.chara-ani.com/"
EVENT_TITLE = os.environ.get("EVENT_TITLE", "13th個別お話し会")       # トップページのイベント名
RECEPTION_LABEL = os.environ.get("RECEPTION_LABEL", "第2販売 3次受付")         # 押す受付ボタンの文字
TARGET_NAME = os.environ.get("TARGET_NAME", "尾木波菜")
QUANTITY = os.environ.get("QUANTITY", "5") or "5"
ORDERS_SPEC = os.environ.get("ORDERS", "").strip() or TARGET_NAME
DATES_SPEC = os.environ.get("DATES", "").strip()
SLOTS_SPEC = os.environ.get("SLOTS", "").strip()
DRY_RUN = os.environ.get("DRY_RUN", "1") == "1"
ROUNDS = max(1, int(os.environ.get("ROUNDS", "1") or "1"))      # 何周するか
INTERVAL = float(os.environ.get("INTERVAL", "2") or "2")         # 周と周の間の待ち時間(秒)
DONE_WORDS = ["申込が完了", "申し込みが完了", "受け付けました", "受付が完了", "完了しました", "ありがとうございました"]

def norm(t: str) -> str:
    """全角/半角のゆれをそろえる(例: 全角数字、全角括弧)"""
    return unicodedata.normalize("NFKC", t)


def parse_orders(spec: str, default_qty: str):
    """「名前:部:枚数」を , で区切った文字列を [(名前, 部のリスト or None, 枚数)] にする"""
    orders = []
    for chunk in re.split(r"[,、，\n]", spec):
        chunk = chunk.strip()
        if not chunk:
            continue
        fields = [f.strip() for f in re.split(r"[:：]", chunk)]
        name = norm(fields[0])
        parts = None
        if len(fields) >= 2 and fields[1] and norm(fields[1]).lower() not in ("全部", "全て", "all"):
            ps = []
            for p in re.split(r"[+＋/・]", fields[1]):
                p = norm(p).replace("第", "").replace("部", "").strip()
                if p:
                    ps.append(p)
            parts = ps or None
        qty = norm(fields[2]) if len(fields) >= 3 and fields[2] else norm(default_qty)
        orders.append((name, parts, qty))
    return orders


def parse_dates(spec: str):
    return [norm(d).strip() for d in re.split(r"[,、，\n]", spec) if d.strip()]


def parse_slots(spec: str):
    """「日付|メンバー|部|会場|枚数」を , で区切った文字列を [(日付, 名前, [部], 会場, 枚数)] にする"""
    out = []
    for chunk in re.split(r"[,、，\n]", spec):
        chunk = chunk.strip()
        if not chunk:
            continue
        f = [norm(x).strip() for x in chunk.split("|")]
        if len(f) < 5:
            raise ValueError(f"申込枠の書き方が違います: {chunk}(日付|メンバー|部|会場|枚数)")
        date, name, part, venue, qty = f[:5]
        p_ = part.replace("第", "").replace("部", "").strip()   # 部がない選択肢(スプリングパーティー等)は空
        out.append((date, name, [p_] if p_ else [], venue, qty))
    return out


ORDERS = parse_orders(ORDERS_SPEC, QUANTITY)
DATES = parse_dates(DATES_SPEC)
if SLOTS_SPEC:
    SPECS = parse_slots(SLOTS_SPEC)
    DATES = []  # 申込枠を使うときは日程の絞り込みは使わない
else:
    SPECS = [(None, n, p, None, qv) for n, p, qv in ORDERS]

_counter = 0
_round = 1


_t0 = time.time()


def start_round(r):
    global _counter, _round, _t0
    _round = r
    _counter = 0
    _t0 = time.time()


def lap():
    return f"+{time.time() - _t0:.1f}秒"


def snap(page, label):
    """画面を番号付きで保存し、URLをログに出す"""
    global _counter
    _counter += 1
    name = f"apply_r{_round}_{_counter:02d}_{label}.png"
    important = label.startswith(("ERROR", "STOP")) or label == "after_submit"
    if _round == 1 or important:   # 1周目はすべて撮る。2周目以降は速さのため、失敗時と申込後だけ撮る
        try:
            page.screenshot(path=name, full_page=(_round == 1 or label.startswith(("ERROR", "STOP"))))
        except Exception as e:  # 撮影失敗でも処理は止めない
            print(f"(スクリーンショット失敗: {e})")
    print(f"[{_round}周目 画面{_counter:02d} {lap()}] {label} | {page.url}")


def settle(page, ms=300):
    # 通信が落ち着くのを待つ。ずっと通信している画面でも、長く待たない
    try:
        page.wait_for_load_state("networkidle", timeout=3000)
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
    try:  # イベントの受付ボタンが描画されるまで待つ
        page.wait_for_selector(".m-events__card a.m-pill", timeout=10000)
    except PWTimeout:
        pass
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
    try:
        page.wait_for_selector("label.p-lottery-form__agree-label", timeout=10000)
    except PWTimeout:
        pass
    snap(page, "after_3rd_button")
    if check_human(page, "受付ページ"):
        return False

    # 3. 同意チェック → 抽選申込ページへ
    print("同意にチェックを入れます...")
    # 見た目用の span で作られたチェック欄の可能性があるので、ラベル全体を押す
    cb = page.locator("input.p-lottery-form__agree-checkbox")
    page.locator("label.p-lottery-form__agree-label").click()
    page.wait_for_timeout(200)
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

    def moved():  # 申込ページ(枠の一覧)に切り替わったか(出るまで最大6秒待つ)
        try:
            page.wait_for_selector(".p-lottery-form__result-item", state="visible", timeout=6000)
            return True
        except PWTimeout:
            return False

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

    # 4. メンバー・部・枚数の選択(完売していない=selectがある枠のみ)
    page.wait_for_selector(".p-lottery-form__result-item", timeout=15000)
    print("申込内容の指定:" + ("(申込枠セレクターの指定)" if SLOTS_SPEC else ""))
    for date, name, parts, venue, qty in SPECS:
        print(f"  {(date + ' ') if date else ''}{name} / 部: {'+'.join(parts) if parts else '全部'}"
              f"{(' / ' + venue) if venue else ''} / {qty}枚")
    if DATES:
        print(f"  日程: {', '.join(DATES)}")
    all_items = page.locator(".p-lottery-form__result-item")
    # 一覧のタイトルと「選べるか(selectがあるか)」を、1回の読み取りでまとめて取る(速くするため)
    rows = page.eval_on_selector_all(
        ".p-lottery-form__result-item",
        "els => els.map(e => [(e.querySelector('.p-lottery-form__result-title') || {}).innerText || '', !!e.querySelector('select')])",
    )
    selected = []      # (タイトル, 枚数)
    soldout = []       # 指定に合うが完売の枠
    matched_orders = set()
    for i, (title, has_select) in enumerate(rows):
        title = title.strip()
        t = norm(title)
        if DATES and not any(t.startswith(d + "(") or t.startswith(d + "（") for d in DATES):
            continue
        for idx, (date, name, parts, venue, qty) in enumerate(SPECS):
            if name not in t:
                continue
            if date and not (t.startswith(date + "(") or t.startswith(date + "（")):
                continue
            if parts and not any(f"第{p}部" in t for p in parts):
                continue
            if venue and venue not in t:   # 会場(@幕張 など)や種別(【2S写真会】 など)
                continue
            matched_orders.add(idx)
            if not has_select:
                soldout.append(title)
            else:
                try:
                    all_items.nth(i).locator("select").select_option(qty)
                    selected.append((title, qty))
                    print(f"  選択: {title} → {qty}枚")
                except Exception as e:
                    print(f"  [選択失敗] {title} → {qty}枚 ({str(e).splitlines()[0]})")
            break  # 1つの枠には最初に合致した指定だけを使う
    if soldout:
        print(f"完売で選べなかった枠: {len(soldout)}件")
        for t_ in soldout:
            print(f"    完売: {t_}")
    for idx, (date, name, parts, venue, qty) in enumerate(SPECS):
        if idx not in matched_orders:
            print(f"[注意] 指定「{(date + ' ') if date else ''}{name} / 部: {'+'.join(parts) if parts else '全部'}"
                  f"{(' / ' + venue) if venue else ''}」に合う枠がページにありません。")
    if not selected:
        snap(page, "ERROR_no_target_items")
        dump_state(page)
        print("[失敗] 申し込み可能な枠を1つも選べませんでした(全て完売、または指定の書き方の違い)。")
        return False
    total = sum(int(q) for _, q in selected)
    print(f"選択した枠: {len(selected)}件 / 合計 {total} 枚")
    snap(page, "quantity_selected")

    # 5. 確認画面へ
    print("「確認画面へ」を押します...")
    page.locator("a.p-lottery-form__entry-btn--confirm").filter(has_text="確認画面へ").click()
    try:  # 確認画面の「この内容で申込む」が見えるまで待つ
        page.wait_for_selector("a.p-lottery-form__entry-btn:has-text('この内容で申込む')", state="visible", timeout=10000)
    except PWTimeout:
        pass
    snap(page, "confirm_page")
    body = page.inner_text("body")
    missing = [t_ for t_, _ in selected if norm(t_) not in norm(body)]
    if missing:
        dump_state(page)
        print(f"[失敗] 確認画面に表示されていない枠があります({len(missing)}件):")
        for t_ in missing[:10]:
            print(f"    {t_}")
        return False
    print(f"確認画面で {len(selected)} 件の枠を確認しました。")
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
        for _ in range(30):   # 申込が進むまで最大6秒、0.2秒おきに確認
            if submitted():
                break
            page.wait_for_timeout(200)
        if submitted():
            print(f"  → {name} で申込が進みました(これ以上は押しません)")
            break
        print(f"  → {name} では画面が切り替わりませんでした")
    # 7. 申込完了の確認(完了の文言が出るまで最大8秒待つ)
    text, hit = "", []
    for _ in range(40):
        text = page.inner_text("body")
        hit = [w for w in DONE_WORDS if w in text]
        if hit:
            break
        page.wait_for_timeout(200)
    snap(page, "after_submit")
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
                        print(f"★ {r}周目 完了(ここまでの成功: {success}周 / この周の所要 {lap()})")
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
