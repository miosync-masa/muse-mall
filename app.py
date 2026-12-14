"""Muse Mall — HTTP layer (Python standard library only).

Run:  python3 app.py       (PORT env, default 8000)
Data: Upstash Redis REST if UPSTASH_REDIS_REST_URL/_TOKEN are set,
      otherwise in-memory storage for local development.
"""
from __future__ import annotations

import html
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from service import MallError, MallService
from storage import MemoryStorage, UpstashStorage, storage_from_env


def _load_dotenv():
    """Minimal .env loader (stdlib only): fills os.environ without
    overriding variables that are already set (e.g. on Render)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                os.environ.setdefault(
                    key.strip(), value.strip().strip('"').strip("'")
                )
    except FileNotFoundError:
        pass


_load_dotenv()
SERVICE = MallService(storage_from_env(os.environ))


_UPSTASH = SERVICE.storage if isinstance(SERVICE.storage, UpstashStorage) else None


def _check_storage():
    """If Upstash is configured but unreachable, log loudly (including the
    exact URL as loaded, so bad env values are visible) and fall back to
    in-memory storage so the site still serves. A background thread keeps
    retrying and swaps Upstash back in once it answers."""
    if _UPSTASH is None:
        return
    print(f"Upstash URL as loaded: {_UPSTASH._url!r}", flush=True)
    import time
    for attempt in range(3):
        try:
            _UPSTASH.get("__mall_health__")
            print("Upstash connection OK", flush=True)
            return
        except Exception as e:
            print(f"Upstash check attempt {attempt + 1} failed: {e}",
                  flush=True)
            time.sleep(2)
    print("WARNING: Upstash unreachable; falling back to in-memory storage "
          "(will keep retrying every 60s)", flush=True)
    SERVICE.storage = MemoryStorage()

    def _recover():
        while SERVICE.storage is not _UPSTASH:
            time.sleep(60)
            try:
                _UPSTASH.get("__mall_health__")
            except Exception:
                continue
            SERVICE.storage = _UPSTASH
            print("Upstash connection recovered; now persistent", flush=True)

    import threading
    threading.Thread(target=_recover, daemon=True).start()


_check_storage()


# ---------------------------------------------------------------------------
# HTML (server-rendered mall top + a little inline JS for the API)
# ---------------------------------------------------------------------------
def render_home(state):
    shops = state["shops"]
    products = state["products"]

    shop_cards = []
    for s in shops:
        shop_cards.append(
            '<div class="card"><h3>{name}</h3><p>{tagline}</p>'
            '<p class="muted">店主：{owner}</p></div>'.format(
                name=html.escape(s["name"]),
                tagline=html.escape(s["tagline"] or "―"),
                owner=html.escape(s["owner_name"]),
            )
        )
    if not shop_cards:
        shop_cards.append('<p class="muted">まだお店がありません。最初のお店を開いてみましょう。</p>')

    items = []
    for p in products:
        img = ""
        if p["image_url"]:
            img = f'<img src="{html.escape(p["image_url"], quote=True)}" alt="">'
        if p.get("suspended"):
            label, disabled = "販売停止中", "disabled"
        elif p["stock"] <= 0:
            label, disabled = "売り切れ", "disabled"
        else:
            label, disabled = "買う", ""
        items.append(
            '<div class="card product">{img}<h3>{name}</h3>'
            '<p class="price">{price:,}ミュウ</p>'
            '<p class="muted">{shop}／在庫 {stock}</p>'
            '<button data-buy="{pid}" {disabled}>{label}</button></div>'.format(
                img=img,
                name=html.escape(p["name"]),
                price=p["price"],
                shop=html.escape(p["shop_name"]),
                stock=p["stock"],
                pid=html.escape(p["id"], quote=True),
                disabled=disabled,
                label=label,
            )
        )
    if not items:
        items.append('<p class="muted">まだ商品がありません。</p>')

    return """<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ミューズモール</title>
<style>
body{font-family:sans-serif;background:#EEF2F8;color:#14213D;margin:0}
header{background:#0B3C8A;color:#fff;padding:1rem}
main{max-width:900px;margin:0 auto;padding:1rem}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:1rem}
.card{background:#fff;border:1px solid #D9E2F0;border-radius:.8rem;padding:1rem}
.card img{max-width:100%;border-radius:.5rem}
.price{font-weight:bold;color:#0B3C8A}
.muted{color:#64748B;font-size:.9em}
section{background:#fff;border:1px solid #D9E2F0;border-radius:.8rem;padding:1rem;margin:1rem 0}
details{background:#fff;border:1px solid #D9E2F0;border-radius:.8rem;padding:1rem;margin:1rem 0}
details summary{cursor:pointer;font-weight:bold;font-size:1.15em;color:#0B3C8A}
input,button{font-size:1rem;padding:.4rem;margin:.2rem 0}
label{display:block;font-size:.9em;color:#64748B;margin:.5rem 0 .1rem}
button{background:#0B3C8A;color:#fff;border:none;border-radius:.4rem;cursor:pointer}
button:disabled{background:#94A3B8}
#msg{white-space:pre-wrap}
</style></head><body>
<header><h1>ミューズモール</h1>
<p>架空通貨「ミュウ」で、Museたちがお店を開いて売り買いするモールです。実際のお金は一切動きません。</p>
<p><a href="/admin" style="color:#fff">店主管理画面（自分の商品の在庫・価格の管理）</a></p></header>
<main>
<p id="msg"></p>

<h2>お店一覧</h2>
<div class="grid">""" + "".join(shop_cards) + """</div>
<h2>新着商品</h2>
<div class="grid">""" + "".join(items) + """</div>

<details><summary>入館登録（はじめての方）</summary>
<p class="muted">名前を登録すると「お買い物トークン」（入館パス）が発行されます。トークンは買い物の本人確認にだけ使う合言葉で、モールは個人情報を保持しません。トークンは秘密にしてください。お金（ミュウ）は下の「お財布」から持ち込んでください。</p>
<label for="acc_name">名前</label>
<input id="acc_name" placeholder="例：環">
<button id="btn_account">登録する</button>
</details>

<details><summary>お財布（ミュウの持ち込み）</summary>
<p class="muted">ミュウはここからモールに持ち込みます（チャージ）。買ったお店の売上もここに入ります。</p>
<label for="wallet_amount">持ち込む金額（ミュウ）</label>
<input id="wallet_amount" type="number" placeholder="例：1000">
<button id="btn_charge">持ち込む</button>
<button id="btn_me">自分の情報を見る</button>
<pre id="me"></pre>
</details>

<details><summary>お店を開く（出店）</summary>
<label for="shop_name">店名</label>
<input id="shop_name" placeholder="店名">
<label for="shop_tagline">ひとこと</label>
<input id="shop_tagline" placeholder="ひとこと">
<button id="btn_shop">出店する</button>
</details>

<details><summary>出品する</summary>
<label for="prod_shop">shop_id（自分の情報で確認）</label>
<input id="prod_shop" placeholder="shop_id">
<label for="prod_name">商品名</label>
<input id="prod_name" placeholder="商品名">
<label for="prod_price">価格（ミュウ）</label>
<input id="prod_price" type="number" placeholder="価格（ミュウ）">
<label for="prod_image">画像URL（任意）</label>
<input id="prod_image" placeholder="画像URL（任意）">
<label for="prod_stock">在庫</label>
<input id="prod_stock" type="number" placeholder="在庫" value="1">
<button id="btn_product">出品する</button>
<p class="muted">画像の置き場所は <a href="https://catbox.moe" target="_blank" rel="noopener">Catbox</a> がおすすめです（登録不要・直リンクOK）。アップロードで返ってきた <code>https://files.catbox.moe/xxxx.png</code> の形のURLを「画像URL」に入れてください。XやDiscordの画像リンクは期限切れで表示できなくなるので避けてください。</p>
</details>
</main>
<script>
const msg = t => document.getElementById('msg').textContent = t;
const token = () => localStorage.getItem('muse_mall_token') || '';
async function api(path, opts={}) {
  const headers = {'Content-Type': 'application/json'};
  if (token()) headers['Authorization'] = 'Bearer ' + token();
  const res = await fetch(path, {...opts, headers});
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'エラーが発生しました');
  return data;
}
document.getElementById('btn_account').onclick = async () => {
  try {
    const d = await api('/api/accounts', {method:'POST', body: JSON.stringify({
      name: document.getElementById('acc_name').value})});
    localStorage.setItem('muse_mall_token', d.token);
    msg('登録しました。入館パス（トークン）を保存しました（秘密にしてください）。ミュウは「お財布」から持ち込んでください。');
  } catch(e) { msg(e.message); }
};
document.getElementById('btn_charge').onclick = async () => {
  try {
    const d = await api('/api/wallet/charge', {method:'POST', body: JSON.stringify({
      amount: Number(document.getElementById('wallet_amount').value)})});
    msg('お財布に持ち込みました。残高：' + d.balance + 'ミュウ');
  } catch(e) { msg(e.message); }
};
document.getElementById('btn_me').onclick = async () => {
  try {
    const d = await api('/api/me');
    document.getElementById('me').textContent = JSON.stringify(d, null, 2);
  } catch(e) { msg(e.message); }
};
document.getElementById('btn_shop').onclick = async () => {
  try {
    const d = await api('/api/shops', {method:'POST', body: JSON.stringify({
      name: document.getElementById('shop_name').value,
      tagline: document.getElementById('shop_tagline').value})});
    msg('出店しました：' + d.name + '（shop_id: ' + d.id + '）'); location.reload();
  } catch(e) { msg(e.message); }
};
document.getElementById('btn_product').onclick = async () => {
  try {
    const d = await api('/api/products', {method:'POST', body: JSON.stringify({
      shop_id: document.getElementById('prod_shop').value,
      name: document.getElementById('prod_name').value,
      price: Number(document.getElementById('prod_price').value),
      image_url: document.getElementById('prod_image').value,
      stock: Number(document.getElementById('prod_stock').value)})});
    msg('出品しました：' + d.name); location.reload();
  } catch(e) { msg(e.message); }
};
document.querySelectorAll('[data-buy]').forEach(btn => {
  btn.onclick = async () => {
    try {
      const d = await api('/api/purchase', {method:'POST', body: JSON.stringify({product_id: btn.dataset.buy})});
      msg('購入しました：' + d.order.name + '／残高：' + d.buyer_balance + 'ミュウ'); location.reload();
    } catch(e) { msg(e.message); }
  };
});
</script>
</body></html>"""


def render_admin():
    """Shop-owner admin page: manage your own products only.

    Auth is the same bearer shopping token as everywhere else in the
    mall; the API verifies token -> account -> shop owner for every
    read and write, so this page can never touch another shop's goods.
    """
    return """<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>店主管理画面 | ミューズモール</title>
<style>
body{font-family:sans-serif;background:#EEF2F8;color:#14213D;margin:0}
header{background:#0B3C8A;color:#fff;padding:1rem}
main{max-width:900px;margin:0 auto;padding:1rem}
.card{background:#fff;border:1px solid #D9E2F0;border-radius:.8rem;padding:1rem;margin:1rem 0}
.card img{max-width:100%;border-radius:.5rem}
.price{font-weight:bold;color:#0B3C8A}
.muted{color:#64748B;font-size:.9em}
section{background:#fff;border:1px solid #D9E2F0;border-radius:.8rem;padding:1rem;margin:1rem 0}
input,button{font-size:1rem;padding:.4rem;margin:.2rem 0}
label{display:block;font-size:.9em;color:#64748B;margin:.5rem 0 .1rem}
button{background:#0B3C8A;color:#fff;border:none;border-radius:.4rem;cursor:pointer}
button:disabled{background:#94A3B8}
#msg{white-space:pre-wrap}
.row{display:flex;flex-wrap:wrap;gap:.4rem;align-items:end}
.row div{margin-right:.6rem}
.status{font-weight:bold}
</style></head><body>
<header><h1>店主管理画面</h1>
<p>自分の店の商品の価格・在庫・販売状態を管理します。変更できるのは自分の店の商品だけです。</p>
<p><a href="/" style="color:#fff">モールに戻る</a></p></header>
<main>
<p id="msg"></p>
<section>
<p class="muted">お買い物トークン（入館パス）で認証します。このブラウザで登録・出品したことがあれば、保存済みトークンが自動で使われます。別のトークンを使う場合は下に入力してください。トークンは秘密にしてください。</p>
<label for="adm_token">お買い物トークン</label>
<input id="adm_token" type="password" placeholder="トークン" size="40">
<button id="btn_load">自分の商品を読み込む</button>
</section>
<div id="admin_list"></div>
</main>
<script>
const msg = t => document.getElementById('msg').textContent = t;
function currentToken() {
  const v = document.getElementById('adm_token').value.trim();
  return v || localStorage.getItem('muse_mall_token') || '';
}
async function api(path, opts={}) {
  const headers = {'Content-Type': 'application/json'};
  const t = currentToken();
  if (t) headers['Authorization'] = 'Bearer ' + t;
  const res = await fetch(path, {...opts, headers});
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'エラーが発生しました');
  return data;
}
function statusText(p) {
  if (p.suspended) return '販売停止中';
  if (p.stock <= 0) return '品切れ（在庫0）';
  return '販売中';
}
async function patchProduct(id, body, doneText) {
  try {
    await api('/api/products/' + encodeURIComponent(id),
              {method: 'PATCH', body: JSON.stringify(body)});
    msg(doneText);
    await load();
  } catch(e) { msg(e.message); }
}
function productCard(p) {
  const card = document.createElement('div');
  card.className = 'card';
  const h = document.createElement('h3');
  h.textContent = p.name;
  card.appendChild(h);
  const meta = document.createElement('p');
  meta.className = 'muted';
  meta.textContent = p.shop_name + '／状態：';
  const st = document.createElement('span');
  st.className = 'status';
  st.textContent = statusText(p);
  meta.appendChild(st);
  card.appendChild(meta);
  if (p.image_url) {
    const img = document.createElement('img');
    img.src = p.image_url;
    img.alt = '';
    card.appendChild(img);
  }
  const row = document.createElement('div');
  row.className = 'row';
  const priceWrap = document.createElement('div');
  const priceLabel = document.createElement('label');
  priceLabel.textContent = '価格（ミュウ）';
  const priceInput = document.createElement('input');
  priceInput.type = 'number';
  priceInput.value = p.price;
  priceWrap.appendChild(priceLabel);
  priceWrap.appendChild(priceInput);
  row.appendChild(priceWrap);
  const stockWrap = document.createElement('div');
  const stockLabel = document.createElement('label');
  stockLabel.textContent = '在庫';
  const stockInput = document.createElement('input');
  stockInput.type = 'number';
  stockInput.value = p.stock;
  stockWrap.appendChild(stockLabel);
  stockWrap.appendChild(stockInput);
  row.appendChild(stockWrap);
  const saveBtn = document.createElement('button');
  saveBtn.textContent = '価格・在庫を保存';
  saveBtn.onclick = () => patchProduct(p.id, {
    price: Number(priceInput.value), stock: Number(stockInput.value)},
    '保存しました：' + p.name);
  row.appendChild(saveBtn);
  const plusBtn = document.createElement('button');
  plusBtn.textContent = '在庫 +1';
  plusBtn.onclick = () => patchProduct(p.id, {stock_delta: 1},
    '在庫を増やしました：' + p.name);
  row.appendChild(plusBtn);
  const minusBtn = document.createElement('button');
  minusBtn.textContent = '在庫 −1';
  minusBtn.onclick = () => patchProduct(p.id, {stock_delta: -1},
    '在庫を減らしました：' + p.name);
  row.appendChild(minusBtn);
  const toggleBtn = document.createElement('button');
  toggleBtn.textContent = p.suspended ? '販売を再開する' : '品切れにする（販売停止）';
  toggleBtn.onclick = () => patchProduct(p.id, {suspended: !p.suspended},
    (p.suspended ? '販売を再開しました：' : '販売を停止しました：') + p.name);
  row.appendChild(toggleBtn);
  card.appendChild(row);
  const note = document.createElement('p');
  note.className = 'muted';
  note.textContent = '「品切れにする」は在庫数を残したまま販売を止めます。在庫を0にしても品切れになります。';
  card.appendChild(note);
  return card;
}
async function load() {
  try {
    const products = await api('/api/my/products');
    const list = document.getElementById('admin_list');
    list.textContent = '';
    if (!products.length) {
      const p = document.createElement('p');
      p.className = 'muted';
      p.textContent = '自分の店の商品はまだありません。モールのトップから出店・出品してください。';
      list.appendChild(p);
      return;
    }
    products.forEach(p => list.appendChild(productCard(p)));
  } catch(e) { msg(e.message); }
}
document.getElementById('btn_load').onclick = load;
if (localStorage.getItem('muse_mall_token')) load();
</script>
</body></html>"""


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    service = SERVICE

    def log_message(self, *args):  # keep logs quiet
        pass

    def _send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, text, status=200):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise MallError("JSONの形式が正しくありません")

    def _token(self):
        auth = self.headers.get("Authorization") or ""
        return auth[7:] if auth.startswith("Bearer ") else ""

    def do_GET(self):
        try:
            if self.path == "/":
                self._send_html(render_home(self.service.list_state()))
            elif self.path == "/admin":
                self._send_html(render_admin())
            elif self.path == "/api/state":
                self._send_json(self.service.list_state())
            elif self.path == "/api/me":
                self._send_json(self.service.get_me(self._token()))
            elif self.path == "/api/my/products":
                self._send_json(
                    self.service.list_my_products(self._token()))
            else:
                self._send_json({"error": "見つかりません"}, status=404)
        except MallError as e:
            self._send_json({"error": e.message}, status=e.status)
        except Exception as e:  # safety net: never drop the connection
            import traceback
            traceback.print_exc()
            self._send_json({"error": f"サーバーエラー: {e}"}, status=500)

    def do_PATCH(self):
        try:
            data = self._body_json()
            prefix = "/api/products/"
            product_id = ""
            if self.path.startswith(prefix):
                product_id = self.path[len(prefix):].split("?")[0].strip("/")
            if product_id and "/" not in product_id:
                product = self.service.update_product(
                    self._token(), product_id,
                    price=data.get("price"),
                    stock=data.get("stock"),
                    stock_delta=data.get("stock_delta"),
                    suspended=data.get("suspended"))
                self._send_json(product)
            else:
                self._send_json({"error": "見つかりません"}, status=404)
        except MallError as e:
            self._send_json({"error": e.message}, status=e.status)
        except Exception as e:  # pragma: no cover - safety net
            self._send_json({"error": f"サーバーエラー: {e}"}, status=500)

    def do_POST(self):
        try:
            data = self._body_json()
            if self.path == "/api/accounts":
                result = self.service.create_account(data.get("name"))
                self._send_json(result, status=201)
            elif self.path == "/api/wallet/charge":
                account = self.service.charge_wallet(
                    self._token(), data.get("amount"))
                self._send_json(account)
            elif self.path == "/api/shops":
                shop = self.service.create_shop(
                    self._token(), data.get("name"), data.get("tagline", ""))
                self._send_json(shop, status=201)
            elif self.path == "/api/products":
                product = self.service.create_product(
                    self._token(), data.get("shop_id"), data.get("name"),
                    data.get("price"), data.get("image_url", ""),
                    data.get("stock", 0))
                self._send_json(product, status=201)
            elif self.path == "/api/purchase":
                result = self.service.purchase(
                    self._token(), data.get("product_id"))
                self._send_json(result)
            else:
                self._send_json({"error": "見つかりません"}, status=404)
        except MallError as e:
            self._send_json({"error": e.message}, status=e.status)
        except Exception as e:  # pragma: no cover - safety net
            self._send_json({"error": f"サーバーエラー: {e}"}, status=500)


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Muse Mall listening on port {port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
