"""Faux fournisseurs pour les tests (cahier 3.3 : chaque fournisseur externe a un faux)."""

from apps.notifications.push import PushError, PushProvider


class FakePush(PushProvider):
    enabled = True
    sent: list = []
    invalid: set = set()
    receipt_errors: dict = {}
    down = False

    @classmethod
    def reset(cls):
        cls.sent, cls.invalid, cls.receipt_errors, cls.down = [], set(), {}, False

    def send(self, messages):
        if self.down:
            raise PushError("down")
        results = []
        for message in messages:
            if message["to"] in self.invalid:
                results.append({"ok": False, "error": "DeviceNotRegistered"})
            else:
                type(self).sent.append(message)
                results.append({"ok": True, "id": f"receipt-{len(self.sent)}"})
        return results

    def receipts(self, ids):
        return {i: {"ok": i not in self.receipt_errors, "error": self.receipt_errors.get(i, "")} for i in ids}
