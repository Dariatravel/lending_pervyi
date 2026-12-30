import ast
import unittest
from pathlib import Path


def load_policy(source):
    tree = ast.parse(source)
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "notification_mismatch_parts" or isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "LIVE_PRICE_SLUGS" for t in node.targets)]
    import runpy
    hotels = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/external_rates.py"))["LIVE_HOTELS"]
    scope = {"LIVE_HOTELS": hotels, "site_mismatch_parts": lambda row, text: list(text)}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<policy>", "exec"), scope)
    return scope["notification_mismatch_parts"], tree


class NotificationPolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy, cls.tree = load_policy(Path(__file__).resolve().parents[1].joinpath("tools/audit_site_vs_telegram.py").read_text())
        cls.policy = staticmethod(cls.policy)

    def test_live_price_only_is_quiet(self):
        for slug in ("gega-otel-s-basseynom-i-zavtrakami-5510", "shambala-eko-otel-na-beregu-morya-s-basseynom-5520"):
            with self.subTest(slug=slug):
                self.assertEqual(self.policy({"source_kind": "hotel", "slug": slug}, ["цены сайта"]), [])

    def test_other_content_still_alerts(self):
        self.assertEqual(self.policy({"source_kind": "hotel", "slug": "gega-otel-s-basseynom-i-zavtrakami-5510"}, ["цены сайта", "пляж сайта"]), ["пляж сайта"])

    def test_regular_hotel_price_still_alerts(self):
        self.assertEqual(self.policy({"source_kind": "hotel", "slug": "other"}, ["цены сайта"]), ["цены сайта"])

    def test_wrong_kind_and_missing_row_are_not_suppressed(self):
        for row in (None, {"source_kind": "kvartira", "slug": "gega-otel-s-basseynom-i-zavtrakami-5510"}):
            self.assertEqual(self.policy(row, ["цены сайта"]), ["цены сайта"])

    def test_audit_uses_notification_policy(self):
        run = next(node for node in self.tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "run")
        self.assertTrue(any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "notification_mismatch_parts" for node in ast.walk(run)))


if __name__ == "__main__":
    unittest.main()
