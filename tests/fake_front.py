# A front-end for tests: records each opening, starts nothing.

from pathlib import Path

import front_end


class FakeFrontEnd:
    """Stands in for `front_end.open_managed`."""

    def __init__(self):
        self.opened, self.next_id, self.fail = [], "ses_abc123", None

    def open(self, loaded, cwd, name, model, text, instructions=None, **_):
        if self.fail:
            raise RuntimeError(self.fail)
        self.opened.append(
            {"title": name, "cwd": Path(cwd), "model": model, "text": text,
             "instructions": instructions}
        )  # fmt: skip
        return front_end.Opened(self.next_id, "thr_1")


def install(monkeypatch) -> FakeFrontEnd:
    fake = FakeFrontEnd()
    monkeypatch.setattr(front_end, "configured", lambda data: "t3code")
    monkeypatch.setattr(front_end, "open_managed", fake.open)
    return fake
