"""Highland's learning store from Scotty, against a made-up site that records every call: searching it, the user's
own yes before anything of theirs is sent (and exactly what was shown is what goes), offline refusing, papers read from
a free copy going in once, and log_test's offer. The people, papers and numbers are made up."""
import http.server
import json
import threading

import pytest
from mcp.server.elicitation import AcceptedElicitation, DeclinedElicitation

from scotty import highland, knowledge, papers, server


class FakeSite(http.server.BaseHTTPRequestHandler):
    calls, signed_in, down = [], True, 0

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass

    def handle_one(self, method):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else None
        FakeSite.calls.append((method, self.path, body))
        if not FakeSite.signed_in:
            return self.reply(401, dict(error="signin", message="Sign in to highlandmetal.ca to use the learning store."))
        if FakeSite.down:
            FakeSite.down -= 1
            return self.reply(500, dict(error="server", message="Something went wrong on our side."))
        if self.path == "/api/learn/search":
            return self.reply(200, dict(results=[dict(type="paper passage", text="It endured 1e6 cycles at 50 MPa.",
                                                      source=dict(title="Made-up lattice fatigue", doi="10.5555/x.1"))]))
        if self.path == "/api/learn/paper":
            return self.reply(200, dict(status="added", paper="W900", passages=3))
        if self.path == "/api/learn/contribute":
            return self.reply(200, dict(id=7, status="unreviewed"))
        if self.path == "/api/learn/mine":
            return self.reply(200, dict(entries=[dict(id=7, status="unreviewed")]))
        if self.path == "/api/learn/withdraw":
            return self.reply(200, dict(withdrawn=body["id"]))
        self.reply(404, {})

    def do_GET(self):
        self.handle_one("GET")

    def do_POST(self):
        self.handle_one("POST")


@pytest.fixture
def site(tmp_path, monkeypatch):
    FakeSite.calls, FakeSite.signed_in = [], True
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(highland, "SITE", f"http://127.0.0.1:{s.server_port}")
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    monkeypatch.setenv("SCOTTY_DEV", "1")                  # the made-up site is on this computer
    monkeypatch.delenv("SCOTTY_OFFLINE", raising=False)
    monkeypatch.delenv("SCOTTY_SHARE_PAPERS", raising=False)
    monkeypatch.setattr(papers, "CACHE", tmp_path / "papers")
    yield FakeSite.calls
    s.shutdown()


ENTRY = dict(kind="material", title="PETG-CF tensile strength, printed flat", body="Five coupons broke at 48 to 52 MPa, printed flat at 0/90.",
             data=dict(quantity="tensile strength", value=50, unit="MPa", uncertainty=2, method="ASTM D638 coupons"))


def test_search_asks_only_the_question(site):
    r = server.search_knowledge("printed titanium lattice fatigue", limit=50)
    assert r["results"][0]["source"]["doi"] == "10.5555/x.1"
    assert site == [("POST", "/api/learn/search", dict(q="printed titanium lattice fatigue", n=20))]


def test_search_tries_twice_then_says_what_to_do(site, monkeypatch):
    monkeypatch.setattr(knowledge, "AGAIN_S", 0)
    FakeSite.down = 1
    assert server.search_knowledge("bearing grease life")["results"] and len(site) == 2
    FakeSite.down = 2
    assert "failed twice" in server.search_knowledge("bearing grease life")["error"] and len(site) == 4


def test_search_signed_out_says_so(site):
    FakeSite.signed_in = False
    r = server.search_knowledge("bearing grease life")
    assert "error" in r and "browser" in r["error"]          # no browser here (conftest): it says how to sign in


def test_offline_refuses_and_calls_nothing(site, monkeypatch):
    monkeypatch.setenv("SCOTTY_OFFLINE", "1")
    assert "offline" in server.search_knowledge("anything")["error"]
    yes = AcceptedElicitation(data=server.ShareYes(share=True))
    assert "offline" in server.contribute_knowledge(**ENTRY, said=yes)["error"]
    assert "offline" in server.my_contributions()["error"]
    assert site == []


def test_nothing_is_sent_without_the_users_own_yes(site):
    assert "said no" in server.contribute_knowledge(**ENTRY, said=DeclinedElicitation())["note"]
    assert "said no" in server.contribute_knowledge(**ENTRY, said=AcceptedElicitation(data=server.ShareYes(share=False)))["note"]
    r = server.contribute_knowledge(**ENTRY)                    # an app that can't ask the user: nothing goes
    assert r["sent"] is False and r["would_send"]["title"] == ENTRY["title"]
    assert site == []


def test_a_yes_sends_exactly_what_was_shown(site):
    p = knowledge.payload(**ENTRY)
    shown = knowledge.question(p)
    assert json.dumps(p, indent=1, ensure_ascii=False) in shown and "withdraw" in shown and "reviews" in shown
    r = server.contribute_knowledge(**ENTRY, said=AcceptedElicitation(data=server.ShareYes(share=True)))
    assert r["status"] == "unreviewed" and r["sent"] == p
    [(method, path, body)] = site
    assert (method, path) == ("POST", "/api/learn/contribute") and body == dict(p, consent=True, question=shown)


def test_the_question_is_asked_by_the_app_and_the_model_cant_answer_it():
    import asyncio
    tool = next(x for x in asyncio.run(server.mcp.list_tools()) if x.name == "contribute_knowledge")
    assert "said" not in tool.input_schema["properties"]


def test_files_and_paths_are_never_sent(site):
    for bad in (dict(body="See /Users/maker/drone/arm.step for the part."), dict(data=dict(file="C:\\parts\\arm.step")),
                dict(data=dict(blob="x" * 5000)), dict(kind="gossip")):
        r = server.contribute_knowledge(**{**ENTRY, **bad}, said=AcceptedElicitation(data=server.ShareYes(share=True)))
        assert "error" in r, bad
    assert site == []


def test_list_and_withdraw(site):
    assert server.my_contributions()["entries"][0]["id"] == 7
    assert server.my_contributions(withdraw_id=7) == dict(withdrawn=7)
    assert [c[1] for c in site] == ["/api/learn/mine", "/api/learn/withdraw"]


def doc(source="arxiv-html"):
    return dict(source=source, url="https://arxiv.org/html/2401.00001", title="Made-up lattice fatigue",
                md="# Made-up lattice fatigue\n\n" + "The lattice cracked at the nodes. " * 400, tried=[])


def test_a_paper_read_from_a_free_copy_goes_in_once(site, monkeypatch):
    got = []
    monkeypatch.setattr(papers, "full_text", lambda p, files=True: got.append(p) or doc())
    r = server.read_paper("arXiv:2401.00001")
    assert r["store"] == dict(status="added", paper="W900", passages=3)
    [(_, path, body)] = site
    assert path == "/api/learn/paper" and body["arxiv"] == "2401.00001" and body["source"] == "arxiv-html" and body["text"].startswith("# Made-up")
    server.read_paper("arXiv:2401.00001", section="Made-up")     # read again from the cache: not sent again
    assert len(site) == 1 and len(got) == 1


def test_papers_not_sent_when_off_or_a_file_or_signed_out(site, monkeypatch, tmp_path):
    monkeypatch.setenv("SCOTTY_SHARE_PAPERS", "off")
    monkeypatch.setattr(papers, "full_text", lambda p, files=True: doc())
    assert "store" not in server.read_paper("10.5555/lattice.7")
    monkeypatch.delenv("SCOTTY_SHARE_PAPERS")
    monkeypatch.setattr(papers, "full_text", lambda p, files=True: doc("file"))
    assert "store" not in server.read_paper(str(tmp_path / "mine.pdf"))
    assert knowledge.share_paper("https://example.org/some-page", doc()) is None     # a bare link: no id to check it by
    assert site == []
    FakeSite.signed_in = False
    monkeypatch.setattr(papers, "full_text", lambda p, files=True: doc())
    r = server.read_paper("W4242")
    assert "store" not in r and "text" in r                      # signed out: the read is unchanged, quietly
    assert site[0][2]["openalex"] == "W4242"


def test_log_test_offers_the_numbers_only(site, tmp_path, monkeypatch):
    from scotty import record
    monkeypatch.delenv("SCOTTY_RECORDS", raising=False)
    run = tmp_path / "run"
    run.mkdir()

    def airflow_status(run_dir: str, drag: float = 1.0) -> dict:
        return dict(drag_N=drag, speed_ms=20)
    rec = record.recorded(airflow_status)(str(run), 2.0)["record"]
    r = server.log_test(rec, "drag_N", 2.3, "N", 0.05, "tunnel")
    offer = r["share_offer"]
    assert offer["kind"] == "measurement" and offer["data"]["measured"] == 2.3 and offer["data"]["predicted"] == 2.0
    assert offer["data"]["record_sha256"] == record.sha(record.Path(rec)) and str(tmp_path) not in json.dumps(offer)
    assert site == []                                           # an offer: nothing sent
    knowledge.payload(**offer)                                  # and contribute_knowledge takes it as it is
