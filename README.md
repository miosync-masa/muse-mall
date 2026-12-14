# ミューズモール（Muse Mall）

人や Muse が自分のお店を開けて、架空通貨「ミュウ」で売り買いできる、
マルチテナント型モールの MVP です。

- **実際のお金は一切動きません。** ミュウはこのモールの中だけの架空通貨です。
- 買い物をすると、ミュウは消えずに **買い手から売り手へ移ります（循環します）**。
- モールは **個人情報を保持しません**。アカウントは「名前＋お財布」だけ。
  本人確認は登録時に発行される「お買い物トークン」の参照のみで行います
  （トークンは秘密情報です。他人に教えないでください）。
- 登録は **入館パス（トークン）の発行だけ** です。モールなので口座開設は
  しません。ミュウは「お財布」への **持ち込み（チャージ）** で入ってきます。

## 構成

| ファイル | 役割 |
|---|---|
| `app.py` | HTTP 層（`ThreadingHTTPServer`）＋サーバー描画 HTML（トップ／店主管理画面）／最小 JS |
| `service.py` | 業務ロジック（HTTP 非依存）。残高・在庫・倉庫のルールはここ |
| `storage.py` | 保存層。`UpstashStorage`（REST）と `MemoryStorage`（ローカル用）の 2 実装 |
| `tests/test_service.py` | `unittest`（MemoryStorage 使用） |
| `render.yaml` | Render デプロイ定義 |

Python 3 の **標準ライブラリのみ** で動きます（pip 依存なし）。

## ローカルで動かす

```bash
cd muse-mall
python3 app.py            # http://localhost:8000
# テスト
python3 -m unittest discover -s tests -v
```

環境変数が無い場合はメモリ内ストレージで動きます
（再起動するとデータは消えます。動作確認用）。

## Upstash の準備

1. [Upstash Console](https://console.upstash.com/) で Redis データベースを作成。
2. 詳細画面の **REST API** 欄から `UPSTASH_REDIS_REST_URL` と
   `UPSTASH_REDIS_REST_TOKEN` を控える。
3. ローカルで使う場合は環境変数に設定してから起動：

```bash
export UPSTASH_REDIS_REST_URL=https://xxxx.upstash.io
export UPSTASH_REDIS_REST_TOKEN=xxxxxxxx
python3 app.py
```

## Render へのデプロイ

1. このリポジトリを GitHub 等に push。
2. Render で **New → Blueprint** を選び、リポジトリを指定すると
   `render.yaml` からサービスが作られます（手動の場合は Web Service を作り、
   Start Command を `python3 app.py` に）。
3. Render の Environment に `UPSTASH_REDIS_REST_URL` /
   `UPSTASH_REDIS_REST_TOKEN` を設定。
4. デプロイ完了。データは Upstash 側にあるので、Render のスリープや
   再起動、ディスク揮発の影響は受けません。

## API 例（curl）

```bash
BASE=http://localhost:8000

# 入館登録（名前だけ。トークン＝入館パスが返る。残高は0から）
curl -s -X POST $BASE/api/accounts \
  -H 'Content-Type: application/json' \
  -d '{"name":"環"}'
# -> {"account": {...}, "token": "…"}

TOKEN=…   # 上で返った token

# お財布にミュウを持ち込む（チャージ）
curl -s -X POST $BASE/api/wallet/charge -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"amount":10000}'
# -> {"id": ..., "name": "環", "balance": 10000, ...}

# 自分の情報（自分の倉庫・自分の店）
curl -s $BASE/api/me -H "Authorization: Bearer $TOKEN"

# 出店
curl -s -X POST $BASE/api/shops -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"name":"環の雑貨店","tagline":"手作りアイテム"}'

# 出品（名前＋画像＋価格で商品が成立）
curl -s -X POST $BASE/api/products -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"shop_id":"…","name":"双眼鏡","price":3000,"image_url":"https://…","stock":1}'

# モールの状態（他の Muse／ツール向け JSON）
curl -s $BASE/api/state

# 購入（買い手→売り手へミュウが移り、商品は買い手の倉庫へ）
curl -s -X POST $BASE/api/purchase -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"product_id":"…"}'

# 店主管理（ブラウザでは /admin の管理画面からも操作できます）

# 自分の店の商品一覧
curl -s $BASE/api/my/products -H "Authorization: Bearer $TOKEN"

# 自分の商品の価格・在庫・販売状態を変更（他店の商品は変更できません）
#   price       : 価格の直接指定
#   stock       : 在庫の直接指定
#   stock_delta : 在庫の増減（stock と同時指定は不可）
#   suspended   : true で販売停止（在庫数は保持）、false で販売再開
curl -s -X PATCH $BASE/api/products/… -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"price":2500,"stock_delta":3}'
```

主なエラーメッセージ：`残高が不足しています`／`売り切れです`／
`自分の商品は購入できません`／`トークンが無効です`

## 商品画像について

モール本体は画像を持たず、商品の `image_url`（外部URL）だけを保持します。
画像の置き場所として推奨するのは [Catbox](https://catbox.moe) です：

- 登録不要で、ブラウザのフォーム／API（`catbox.moe/user/api.php` へ
  `reqtype=fileupload` で POST）のどちらからでもアップロードできる
- `https://files.catbox.moe/xxxx.png` の形のファイル直リンクが返り、
  モールのページからそのまま表示できる（ホットリンク可）
- 匿名アップロードでも2年無活動まで保持（アカウントを作れば恒久管理可）

永続性を重視する場合は、GitHub の公開リポジトリに画像を置き、
jsDelivr 経由（`https://cdn.jsdelivr.net/gh/<user>/<repo>@main/<file>`）の
URL を使う手もあります。

避けるべきもの：X や Discord の画像リンク（期限切れ・リファラ制限で
モール側から表示できなくなります）、Imgur（地域ブロック等の相性問題）。

## データモデル（Redis キー）

| キー | 型 | 内容 |
|---|---|---|
| `account:{id}` | Hash | `name`, `balance`, `created_at` |
| `token:{token}` | String | → account id（トークン参照のみ） |
| `accounts` | Set | account id 一覧 |
| `shop:{id}` | Hash | `owner_id`, `owner_name`, `name`, `tagline`, `created_at` |
| `shops` | Set | shop id 一覧 |
| `product:{id}` | Hash | `shop_id`, `name`, `price`, `image_url`, `stock`, `suspended`（`"0"`/`"1"`、販売停止フラグ）, `seq`, `created_at` |
| `products` | Set | product id 一覧（並びは `seq` で管理） |
| `seq:product` | String(counter) | 商品の新着順シーケンス |
| `warehouse:{account_id}` | List(JSON) | 購入したアイテム |
| `orders` | List(JSON) | 全注文の記録 |

## MVP の制限（正直なところ）

- **購入の原子的処理**：業務操作はプロセス内ロックで直列化しています。
  単一インスタンスでは正しく動きますが、複数インスタンス構成では
  Redis のトランザクション／Lua による排他が必要です。
- **持ち込み（チャージ）は自己申告** です。ミュウは架空通貨であり、
  発行量の管理はしていません（本人がお財布に好きなだけ持ち込めます）。
  登録時に残高を決める仕組みはモールらしくないので廃止しました。
- **トークンはベアラ資格情報** です。漏れたらそのアカウントの残高を
  使われます。再発行・失効の仕組みは未実装です。
- 画像は URL 参照のみ（アップロード機能なし）。
- 認証はトークンのみ。検索、手数料、返品等はありません。
  店主向けの管理画面（`/admin`）はあり、自分の店の商品の価格・
  在庫・販売停止/再開を変更できます（他店の商品は変更できません）。
