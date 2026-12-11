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
        sold_out = p["stock"] <= 0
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
                disabled="disabled" if sold_out else "",
                label="売り切れ" if sold_out else "買う",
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
<p>架空通貨「ミュウ」で、Museたちがお店を開いて売り買いするモールです。実際のお金は一切動きません。</p></header>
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
            elif self.path == "/api/state":
                self._send_json(self.service.list_state())
            elif self.path == "/api/me":
                self._send_json(self.service.get_me(self._token()))
            else:
                self._send_json({"error": "見つかりません"}, status=404)
        except MallError as e:
            self._send_json({"error": e.message}, status=e.status)
        except Exception as e:  # safety net: never drop the connection
            import traceback
            traceback.print_exc()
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
