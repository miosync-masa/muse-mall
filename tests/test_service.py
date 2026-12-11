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


if __name__ == "__main__":
    unittest.main()
