"""Business logic for Muse Mall (HTTP-independent).

Rules of the mall:
- Currency is the fictional ミュウ (Myuu). Actual money never moves.
- The mall stores NO personal information. An account is just a name
  plus a balance; access is by bearer shopping token (token reference
  only, the user's stated design principle).
- On purchase, Myuu CIRCULATES: buyer -= price, seller += price.
  It is not destroyed.
"""
from __future__ import annotations

import json
import secrets
import threading
import uuid
from datetime import datetime, timezone

MAX_BALANCE = 999_999_999


class MallError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _check_int(value, label, minimum, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise MallError(f"{label}は整数で入力してください")
    if value < minimum:
        raise MallError(f"{label}は{minimum}以上で入力してください")
    if maximum is not None and value > maximum:
        raise MallError(f"{label}は{maximum}以下で入力してください")
    return value


def _check_name(value, label, max_len=50):
    if not isinstance(value, str) or not value.strip():
        raise MallError(f"{label}を入力してください")
    value = value.strip()
    if len(value) > max_len:
        raise MallError(f"{label}は{max_len}文字以内で入力してください")
    return value


class MallService:
    def __init__(self, storage):
        self.storage = storage
        # MVP atomicity: one process-level lock serialises mutations.
        # (With multiple app instances this is not sufficient — see README.)
        self._lock = threading.Lock()

    # ---------- helpers -------------------------------------------------
    def _account_by_id(self, account_id):
        h = self.storage.hgetall(f"account:{account_id}")
        if not h:
            return None
        return {
            "id": account_id,
            "name": h["name"],
            "balance": int(h["balance"]),
            "created_at": h.get("created_at", ""),
        }

    def resolve_token(self, token):
        if not token:
            raise MallError("トークンがありません", status=401)
        account_id = self.storage.get(f"token:{token}")
        account = self._account_by_id(account_id) if account_id else None
        if account is None:
            raise MallError("トークンが無効です", status=401)
        return account

    def _shop_by_id(self, shop_id):
        h = self.storage.hgetall(f"shop:{shop_id}")
        if not h:
            return None
        return {
            "id": shop_id,
            "owner_id": h["owner_id"],
            "owner_name": h.get("owner_name", ""),
            "name": h["name"],
            "tagline": h.get("tagline", ""),
            "created_at": h.get("created_at", ""),
        }

    def _product_by_id(self, product_id):
        h = self.storage.hgetall(f"product:{product_id}")
        if not h:
            return None
        return {
            "id": product_id,
            "shop_id": h["shop_id"],
            "name": h["name"],
            "price": int(h["price"]),
            "image_url": h.get("image_url", ""),
            "stock": int(h["stock"]),
            "suspended": h.get("suspended", "0") == "1",
            "seq": int(h.get("seq", "0")),
            "created_at": h.get("created_at", ""),
        }

    # ---------- accounts ------------------------------------------------
    def create_account(self, name):
        """Mall-style registration: a name gets you an entry pass (token).

        No balance is declared here — this is a mall, not a bank.
        Myuu enters the mall only via charge_wallet (持ち込み).
        """
        name = _check_name(name, "名前")
        with self._lock:
            account_id = uuid.uuid4().hex
            token = secrets.token_urlsafe(32)
            self.storage.hset(f"account:{account_id}", {
                "name": name,
                "balance": 0,
                "created_at": _now_iso(),
            })
            self.storage.set(f"token:{token}", account_id)
            self.storage.sadd("accounts", account_id)
        account = self._account_by_id(account_id)
        return {"account": account, "token": token}

    def charge_wallet(self, token, amount):
        """Bring Myuu into the mall (お財布への持ち込み／チャージ)."""
        account = self.resolve_token(token)
        amount = _check_int(amount, "持ち込む金額", 1, MAX_BALANCE)
        with self._lock:
            if account["balance"] + amount > MAX_BALANCE:
                raise MallError("お財布の残高が上限を超えます")
            self.storage.hset(f"account:{account['id']}",
                              {"balance": account["balance"] + amount})
        return self._account_by_id(account["id"])

    def get_me(self, token):
        account = self.resolve_token(token)
        warehouse = [
            json.loads(x)
            for x in self.storage.lrange(f"warehouse:{account['id']}")
        ]
        shops = [
            s for s in self.list_shops()
            if s["owner_id"] == account["id"]
        ]
        return {"account": account, "warehouse": warehouse, "shops": shops}

    # ---------- shops ---------------------------------------------------
    def create_shop(self, token, name, tagline=""):
        account = self.resolve_token(token)
        name = _check_name(name, "店名")
        tagline = (tagline or "").strip()[:100]
        with self._lock:
            shop_id = uuid.uuid4().hex
            self.storage.hset(f"shop:{shop_id}", {
                "owner_id": account["id"],
                "owner_name": account["name"],
                "name": name,
                "tagline": tagline,
                "created_at": _now_iso(),
            })
            self.storage.sadd("shops", shop_id)
        return self._shop_by_id(shop_id)

    def list_shops(self):
        shops = []
        for shop_id in self.storage.smembers("shops"):
            shop = self._shop_by_id(shop_id)
            if shop:
                shops.append(shop)
        shops.sort(key=lambda s: s["created_at"])
        return shops

    # ---------- products --------------------------------------------------
    def create_product(self, token, shop_id, name, price,
                       image_url="", stock=0):
        account = self.resolve_token(token)
        shop = self._shop_by_id(shop_id or "")
        if shop is None:
            raise MallError("お店が見つかりません", status=404)
        if shop["owner_id"] != account["id"]:
            raise MallError("自分の店にだけ出品できます", status=403)
        name = _check_name(name, "商品名")
        price = _check_int(price, "価格", 1, MAX_BALANCE)
        stock = _check_int(stock, "在庫", 0, MAX_BALANCE)
        image_url = (image_url or "").strip()[:2000]
        with self._lock:
            product_id = uuid.uuid4().hex
            seq = self.storage.incr("seq:product")
            self.storage.hset(f"product:{product_id}", {
                "shop_id": shop_id,
                "name": name,
                "price": price,
                "image_url": image_url,
                "stock": stock,
                "seq": seq,
                "created_at": _now_iso(),
            })
            self.storage.sadd("products", product_id)
        return self._product_by_id(product_id)

    # ---------- product administration (店主管理) -------------------------
    def list_my_products(self, token):
        """Products in shops owned by the token's account (admin view)."""
        account = self.resolve_token(token)
        my_shop_ids = {
            s["id"] for s in self.list_shops()
            if s["owner_id"] == account["id"]
        }
        return [p for p in self.list_products()
                if p["shop_id"] in my_shop_ids]

    def update_product(self, token, product_id, price=None, stock=None,
                       stock_delta=None, suspended=None):
        """Edit one of your own products: price, stock, sale suspension.

        Ownership is verified through token -> account -> shop.owner_id,
        exactly like create_product: nobody can touch another shop's
        goods. ``stock`` sets an absolute value; ``stock_delta`` adjusts
        by a signed amount (the two are mutually exclusive).
        ``suspended`` stops/resumes sales without losing the stock
        count (a stock of 0 already renders and behaves as sold out,
        so suspension is the reversible "stop selling for now" switch).
        """
        account = self.resolve_token(token)
        if stock is not None and stock_delta is not None:
            raise MallError("在庫は「直接指定」と「増減」の両方では指定できません")
        if price is None and stock is None and stock_delta is None \
                and suspended is None:
            raise MallError("変更する項目がありません")
        if price is not None:
            price = _check_int(price, "価格", 1, MAX_BALANCE)
        if stock is not None:
            stock = _check_int(stock, "在庫", 0, MAX_BALANCE)
        if stock_delta is not None and (
                isinstance(stock_delta, bool)
                or not isinstance(stock_delta, int)):
            raise MallError("在庫の増減は整数で入力してください")
        if suspended is not None and not isinstance(suspended, bool):
            raise MallError("販売停止の指定が正しくありません")
        with self._lock:
            product = self._product_by_id(product_id or "")
            if product is None:
                raise MallError("商品が見つかりません", status=404)
            shop = self._shop_by_id(product["shop_id"])
            if shop is None or shop["owner_id"] != account["id"]:
                raise MallError("自分の店の商品だけ変更できます", status=403)
            updates = {}
            if price is not None:
                updates["price"] = price
            if stock is not None:
                updates["stock"] = stock
            if stock_delta is not None:
                new_stock = product["stock"] + stock_delta
                if new_stock < 0:
                    raise MallError("在庫は0未満にできません")
                if new_stock > MAX_BALANCE:
                    raise MallError(f"在庫は{MAX_BALANCE}以下で入力してください")
                updates["stock"] = new_stock
            if suspended is not None:
                updates["suspended"] = "1" if suspended else "0"
            self.storage.hset(f"product:{product['id']}", updates)
            updated = self._product_by_id(product["id"])
        updated["shop_name"] = shop["name"]
        return updated

    def list_products(self):
        products = []
        for product_id in self.storage.smembers("products"):
            p = self._product_by_id(product_id)
            if p:
                shop = self._shop_by_id(p["shop_id"])
                p["shop_name"] = shop["name"] if shop else ""
                products.append(p)
        products.sort(key=lambda p: p["seq"], reverse=True)  # newest first
        return products

    def list_state(self):
        return {"shops": self.list_shops(),
                "products": self.list_products()}

    # ---------- purchase --------------------------------------------------
    def purchase(self, token, product_id):
        buyer = self.resolve_token(token)
        with self._lock:
            product = self._product_by_id(product_id or "")
            if product is None:
                raise MallError("商品が見つかりません", status=404)
            shop = self._shop_by_id(product["shop_id"])
            seller = self._account_by_id(shop["owner_id"])
            if seller["id"] == buyer["id"]:
                raise MallError("自分の商品は購入できません")
            if product["suspended"]:
                raise MallError("この商品は現在販売を停止しています")
            if product["stock"] <= 0:
                raise MallError("売り切れです")
            if buyer["balance"] < product["price"]:
                raise MallError("残高が不足しています")
            if seller["balance"] + product["price"] > MAX_BALANCE:
                raise MallError("売り手の残高が上限を超えます")

            price = product["price"]
            # Myuu circulates: buyer -> seller. Stock and warehouse move too.
            self.storage.hset(f"account:{buyer['id']}",
                              {"balance": buyer["balance"] - price})
            self.storage.hset(f"account:{seller['id']}",
                              {"balance": seller["balance"] + price})
            self.storage.hset(f"product:{product_id}",
                              {"stock": product["stock"] - 1})
            item = {
                "product_id": product_id,
                "name": product["name"],
                "price": price,
                "image_url": product["image_url"],
                "shop_id": shop["id"],
                "shop_name": shop["name"],
                "seller_name": seller["name"],
                "purchased_at": _now_iso(),
            }
            self.storage.rpush(f"warehouse:{buyer['id']}",
                               json.dumps(item, ensure_ascii=False))
            order = dict(item)
            order.update({
                "order_id": uuid.uuid4().hex,
                "buyer_id": buyer["id"],
                "buyer_name": buyer["name"],
                "seller_id": seller["id"],
            })
            self.storage.rpush("orders", json.dumps(order, ensure_ascii=False))
            return {
                "order": order,
                "buyer_balance": buyer["balance"] - price,
                "seller_balance": seller["balance"] + price,
            }
