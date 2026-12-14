"""Unit tests for MallService using MemoryStorage."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from service import MallError, MallService  # noqa: E402
from storage import MemoryStorage  # noqa: E402


class TestMallService(unittest.TestCase):
    def setUp(self):
        self.svc = MallService(MemoryStorage())
        seller = self.svc.create_account("売り手ミューズ")
        buyer = self.svc.create_account("買い手ミューズ")
        self.seller, self.seller_token = seller["account"], seller["token"]
        self.buyer, self.buyer_token = buyer["account"], buyer["token"]
        # Myuu enters the mall only via the wallet (持ち込み).
        self.svc.charge_wallet(self.buyer_token, 5000)
        self.shop = self.svc.create_shop(
            self.seller_token, "環の雑貨店", "手作りアイテム")
        self.product = self.svc.create_product(
            self.seller_token, self.shop["id"], "双眼鏡", 3000,
            image_url="https://example.com/binoculars.png", stock=1)

    def test_registration_starts_empty(self):
        # Mall-style: registration issues a pass only, balance is 0.
        fresh = self.svc.create_account("新規ミューズ")
        self.assertEqual(fresh["account"]["balance"], 0)

    def test_charge_wallet(self):
        acc = self.svc.charge_wallet(self.seller_token, 700)
        self.assertEqual(acc["balance"], 700)
        acc = self.svc.charge_wallet(self.seller_token, 300)
        self.assertEqual(acc["balance"], 1000)

    def test_charge_wallet_validation(self):
        for bad in (0, -5, 1.5, True, "100", None):
            with self.assertRaises(MallError, msg=f"amount={bad!r}"):
                self.svc.charge_wallet(self.buyer_token, bad)
        with self.assertRaises(MallError):
            self.svc.charge_wallet("not-a-real-token", 100)

    def test_full_flow_money_circulates(self):
        result = self.svc.purchase(self.buyer_token, self.product["id"])
        # buyer 5000 - 3000 = 2000 ; seller 0 + 3000 = 3000 (not destroyed)
        self.assertEqual(result["buyer_balance"], 2000)
        self.assertEqual(result["seller_balance"], 3000)
        me = self.svc.get_me(self.buyer_token)
        self.assertEqual(me["account"]["balance"], 2000)
        self.assertEqual(len(me["warehouse"]), 1)
        self.assertEqual(me["warehouse"][0]["name"], "双眼鏡")
        self.assertEqual(me["warehouse"][0]["price"], 3000)
        seller_me = self.svc.get_me(self.seller_token)
        self.assertEqual(seller_me["account"]["balance"], 3000)
        state = self.svc.list_state()
        self.assertEqual(state["products"][0]["stock"], 0)

    def test_insufficient_balance(self):
        poor = self.svc.create_account("貧乏ミューズ")
        self.svc.charge_wallet(poor["token"], 100)
        with self.assertRaises(MallError) as ctx:
            self.svc.purchase(poor["token"], self.product["id"])
        self.assertIn("残高が不足しています", str(ctx.exception))

    def test_sold_out(self):
        self.svc.purchase(self.buyer_token, self.product["id"])
        other = self.svc.create_account("別のミューズ")
        self.svc.charge_wallet(other["token"], 9000)
        with self.assertRaises(MallError) as ctx:
            self.svc.purchase(other["token"], self.product["id"])
        self.assertIn("売り切れ", str(ctx.exception))

    def test_own_product_rejected(self):
        with self.assertRaises(MallError) as ctx:
            self.svc.purchase(self.seller_token, self.product["id"])
        self.assertIn("自分の商品は購入できません", str(ctx.exception))

    def test_bad_token(self):
        with self.assertRaises(MallError):
            self.svc.get_me("not-a-real-token")
        with self.assertRaises(MallError):
            self.svc.create_shop("not-a-real-token", "偽の店")

    def test_cannot_list_in_others_shop(self):
        with self.assertRaises(MallError):
            self.svc.create_product(
                self.buyer_token, self.shop["id"], "乗っ取り商品", 100,
                stock=1)


class TestProductAdmin(unittest.TestCase):
    """Shop-owner administration: own products only, via the token."""

    def setUp(self):
        self.svc = MallService(MemoryStorage())
        seller = self.svc.create_account("売り手ミューズ")
        buyer = self.svc.create_account("買い手ミューズ")
        rival = self.svc.create_account("ライバルミューズ")
        self.seller_token = seller["token"]
        self.buyer_token = buyer["token"]
        self.rival_token = rival["token"]
        self.svc.charge_wallet(self.buyer_token, 10000)
        self.shop = self.svc.create_shop(self.seller_token, "環の雑貨店")
        self.rival_shop = self.svc.create_shop(
            self.rival_token, "ライバル商店")
        self.product = self.svc.create_product(
            self.seller_token, self.shop["id"], "双眼鏡", 3000, stock=5)
        self.rival_product = self.svc.create_product(
            self.rival_token, self.rival_shop["id"], "望遠鏡", 4000,
            stock=2)

    def test_list_my_products_only_own(self):
        mine = self.svc.list_my_products(self.seller_token)
        self.assertEqual([p["id"] for p in mine], [self.product["id"]])
        self.assertEqual(mine[0]["shop_name"], "環の雑貨店")
        # An account with no shop sees an empty admin list.
        self.assertEqual(self.svc.list_my_products(self.buyer_token), [])
        with self.assertRaises(MallError):
            self.svc.list_my_products("not-a-real-token")

    def test_update_price_and_stock_absolute(self):
        updated = self.svc.update_product(
            self.seller_token, self.product["id"], price=2500, stock=9)
        self.assertEqual(updated["price"], 2500)
        self.assertEqual(updated["stock"], 9)
        state = self.svc.list_state()
        mine = [p for p in state["products"]
                if p["id"] == self.product["id"]][0]
        self.assertEqual((mine["price"], mine["stock"]), (2500, 9))

    def test_update_stock_delta(self):
        updated = self.svc.update_product(
            self.seller_token, self.product["id"], stock_delta=3)
        self.assertEqual(updated["stock"], 8)
        updated = self.svc.update_product(
            self.seller_token, self.product["id"], stock_delta=-8)
        self.assertEqual(updated["stock"], 0)
        with self.assertRaises(MallError):
            self.svc.update_product(
                self.seller_token, self.product["id"], stock_delta=-1)

    def test_update_validation(self):
        pid = self.product["id"]
        for kwargs in ({"price": 0}, {"price": "3000"}, {"price": True},
                       {"stock": -1}, {"stock": 1.5},
                       {"stock": 1, "stock_delta": 1},
                       {"stock_delta": "1"}, {"suspended": "yes"}, {}):
            with self.assertRaises(MallError, msg=f"kwargs={kwargs!r}"):
                self.svc.update_product(self.seller_token, pid, **kwargs)
        # Nothing changed after all those rejected updates.
        mine = self.svc.list_my_products(self.seller_token)[0]
        self.assertEqual((mine["price"], mine["stock"]), (3000, 5))

    def test_update_unknown_product(self):
        with self.assertRaises(MallError) as ctx:
            self.svc.update_product(
                self.seller_token, "no-such-product", stock=1)
        self.assertEqual(ctx.exception.status, 404)

    def test_update_others_product_forbidden(self):
        # Neither a plain customer nor another shop owner may edit it.
        for token in (self.buyer_token, self.rival_token):
            with self.assertRaises(MallError) as ctx:
                self.svc.update_product(
                    token, self.product["id"], price=1, stock=99,
                    suspended=True)
            self.assertEqual(ctx.exception.status, 403)
        mine = self.svc.list_my_products(self.seller_token)[0]
        self.assertEqual((mine["price"], mine["stock"]), (3000, 5))
        self.assertFalse(mine["suspended"])
        with self.assertRaises(MallError):
            self.svc.update_product(
                "not-a-real-token", self.product["id"], stock=1)

    def test_suspend_blocks_purchase_and_resume_restores(self):
        updated = self.svc.update_product(
            self.seller_token, self.product["id"], suspended=True)
        self.assertTrue(updated["suspended"])
        self.assertEqual(updated["stock"], 5)  # stock count is kept
        with self.assertRaises(MallError) as ctx:
            self.svc.purchase(self.buyer_token, self.product["id"])
        self.assertIn("販売を停止しています", str(ctx.exception))
        self.svc.update_product(
            self.seller_token, self.product["id"], suspended=False)
        result = self.svc.purchase(self.buyer_token, self.product["id"])
        self.assertEqual(result["order"]["name"], "双眼鏡")
        mine = self.svc.list_my_products(self.seller_token)[0]
        self.assertEqual(mine["stock"], 4)


if __name__ == "__main__":
    unittest.main()
