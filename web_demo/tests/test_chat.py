"""Kiểm thử chat và lịch sử bằng RAG giả, không gọi dịch vụ thật."""

import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from emily_web.app import create_app
from rag_service import RAG_BASE_URL, ask_rag


class ChatTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.app = create_app({
            "TESTING": True,
            "EMILY_DB": root / "emily.db",
            "EMILY_RUNTIME": root / "runtime",
            "EMILY_RAG_URL": "http://rag.invalid:4040",
        })
        self.client = self.app.test_client()
        self.store = self.app.extensions["emily_store"]
        self.account_id = self.store.create_account("minh", "Minh Nguyễn", "mat-khau-dung")
        self.token = "csrf-test-token"
        with self.client.session_transaction() as session:
            session["account_id"] = self.account_id
            session["csrf_token"] = self.token

    def ask(self, question="Điều kiện hưởng lương hưu?", conversation_id=None):
        return self.client.post("/api/hoi", json={
            "question": question, "conversation_id": conversation_id,
        }, headers={"X-CSRF-Token": self.token})

    def web_conversation(self, question, answer="Trả lời", now=None):
        cid = self.store.new_conversation(self.account_id, "web", question, now=now)
        self.store.add_message(cid, question, answer, [], now=now)
        return cid

    def robot_conversation(self):
        cid = self.store.record_robot_turn("emily-test", None, "Câu hỏi robot", "Trả lời robot", [])
        code = self.store.new_pair_code("emily-test")
        self.store.redeem_pair_code(self.account_id, code)
        return cid

    def test_ask_creates_conversation(self):
        sources = ["Luật BHXH", {"title": "Điều 1", "text": "Nội dung căn cứ"}]
        with patch("emily_web.chat.ask_rag", return_value={"answer": "Câu trả lời", "sources": sources}) as rag:
            response = self.ask("  Điều kiện hưởng?  ")
        self.assertEqual(response.status_code, 200)
        rag.assert_called_once()
        self.assertEqual(rag.call_args.args, ("Điều kiện hưởng?",))
        self.assertEqual(rag.call_args.kwargs["user_id"], str(self.account_id))
        self.assertEqual(rag.call_args.kwargs["base_url"], self.app.config["EMILY_RAG_URL"])
        data = response.json
        self.assertEqual(data["answer"], "Câu trả lời")
        self.assertEqual(data["sources"], sources)
        self.assertEqual(data["remaining"], 49)
        conversation = self.store.get_conversation(self.account_id, data["conversation_id"])
        self.assertEqual(conversation["source"], "web")
        self.assertEqual(conversation["title"], "Điều kiện hưởng?")
        self.assertEqual(conversation["messages"][0]["sources"], sources)
        self.assertEqual(self.client.get(f'/api/cuoc/{data["conversation_id"]}').json, conversation)
        page = self.client.get(f'/chat/{data["conversation_id"]}').get_data(as_text=True)
        self.assertIn("Câu trả lời", page)
        self.assertIn("Luật BHXH", page)
        self.assertIn("Còn 49/50 câu hôm nay", page)

    def test_continue_conversation(self):
        with patch("emily_web.chat.ask_rag", return_value={"answer": "Trả lời", "sources": []}):
            first = self.ask().json
            second = self.ask("Câu thứ hai?", first["conversation_id"])
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json["conversation_id"], first["conversation_id"])
        conversation = self.store.get_conversation(self.account_id, first["conversation_id"])
        self.assertEqual(len(conversation["messages"]), 2)
        self.assertEqual(second.json["remaining"], 48)

    def test_chat_sends_conversation_history_and_session(self):
        cid = self.web_conversation("Câu 1", "Đáp 1")
        for i in (2, 3, 4):
            self.store.add_message(cid, f"Câu {i}", f"Đáp {i}" + ("x" * 2000 if i == 4 else ""), [])
        with patch("emily_web.chat.ask_rag", return_value={"answer": "Trả lời", "sources": []}) as rag:
            response = self.ask("cụ thể là bao nhiêu năm", cid)
        self.assertEqual(response.status_code, 200)
        kwargs = rag.call_args.kwargs
        self.assertEqual(kwargs["session"], f"web-{self.account_id}-{cid}")
        self.assertEqual([turn[0] for turn in kwargs["history"]], ["Câu 2", "Câu 3", "Câu 4"])
        self.assertEqual(kwargs["history"][0][1], "Đáp 2")
        self.assertEqual(kwargs["history"][2][1], "Đáp 4" + "x" * 2000)

    def test_new_conversation_gets_fresh_session_without_history(self):
        self.web_conversation("Câu cũ", "Đáp cũ")
        sessions = []
        with patch("emily_web.chat.ask_rag", return_value={"answer": "Trả lời", "sources": []}) as rag:
            for _ in range(2):
                reply = self.ask("Câu hỏi mới")
                sessions.append(rag.call_args.kwargs["session"])
                self.assertEqual(rag.call_args.kwargs["history"], [])
                self.assertEqual(sessions[-1], f"web-{self.account_id}-{reply.json['conversation_id']}")
        self.assertNotEqual(sessions[0], sessions[1])

    def test_daily_limit_50(self):
        cid = self.web_conversation("Câu 1")
        for index in range(48):
            self.store.add_message(cid, f"Câu {index + 2}", "Trả lời", [])
        with patch("emily_web.chat.ask_rag", return_value={"answer": "Câu thứ 50"}) as rag:
            response = self.ask(conversation_id=cid)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json["remaining"], 0)
            rag.reset_mock()
            response = self.ask(conversation_id=cid)
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.json, {"error": "Bạn đã hỏi đủ 50 câu hôm nay. Hãy quay lại vào ngày mai."})
            rag.assert_not_called()
        self.assertEqual(self.store.questions_today(self.account_id, time.time()), 50)

    def test_chat_backend_down(self):
        for error in (RuntimeError, ValueError, requests.ConnectionError, requests.Timeout):
            with self.subTest(error=error), patch("emily_web.chat.ask_rag", side_effect=error("http://private.invalid CÂU HỎI BÍ MẬT")):
                with self.assertLogs(self.app.logger, level="WARNING") as logs:
                    response = self.ask("CÂU HỎI BÍ MẬT")
                self.assertEqual(response.status_code, 502)
                self.assertEqual(response.json, {"error": "Emily chưa trả lời được lúc này. Bạn thử lại sau nhé."})
                self.assertNotIn("private.invalid", response.get_data(as_text=True) + str(logs.output))
                self.assertNotIn("CÂU HỎI BÍ MẬT", str(logs.output))
                self.assertEqual(self.store.list_conversations(self.account_id), [])
                self.assertEqual(self.store.questions_today(self.account_id, time.time()), 0)

    def test_failed_answer_gives_back_its_quota(self):
        cid = self.web_conversation("Câu 1")
        for index in range(48):
            self.store.add_message(cid, f"Câu {index + 2}", "Trả lời", [])
        with patch("emily_web.chat.ask_rag", side_effect=RuntimeError("lỗi")), \
                self.assertLogs(self.app.logger, level="WARNING"):
            self.assertEqual(self.ask(conversation_id=cid).status_code, 502)
        with patch("emily_web.chat.ask_rag", return_value={"answer": "Câu thứ 50"}):
            response = self.ask(conversation_id=cid)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["remaining"], 0)

    def test_quota_is_reserved_before_asking_rag(self):
        cid = self.web_conversation("Câu 1")
        for index in range(48):
            self.store.add_message(cid, f"Câu {index + 2}", "Trả lời", [])
        seen = []

        def rag(*args, **kwargs):
            # Trong lúc chờ RAG, yêu cầu song song khác không còn chỗ trong hạn mức.
            seen.append(self.store.reserve_question(self.account_id, time.time()))
            return {"answer": "Câu thứ 50"}

        with patch("emily_web.chat.ask_rag", side_effect=rag):
            self.assertEqual(self.ask(conversation_id=cid).status_code, 200)
        self.assertEqual(seen, [None])

    def test_invalid_rag_answers_do_not_save(self):
        cid = self.web_conversation("Câu đã có")
        for result in (None, [], {}, {"answer": ""}, {"answer": " \n "}, {"answer": 7}):
            for target in (None, cid):
                with self.subTest(result=result, target=target), patch("emily_web.chat.ask_rag", return_value=result):
                    with self.assertLogs(self.app.logger, level="WARNING"):
                        self.assertEqual(self.ask(conversation_id=target).status_code, 502)
        self.assertEqual(len(self.store.list_conversations(self.account_id)), 1)
        self.assertEqual(self.store.questions_today(self.account_id, time.time()), 1)

    def test_rag_http_error_with_non_object_json(self):
        response = Mock(ok=False, status_code=502)
        response.json.return_value = ["Backend error"]
        with patch("rag_service.requests.post", return_value=response):
            with self.assertLogs(self.app.logger, level="WARNING"):
                result = self.ask()
        self.assertEqual(result.status_code, 502)
        self.assertEqual(result.json, {"error": "Emily chưa trả lời được lúc này. Bạn thử lại sau nhé."})
        self.assertEqual(self.store.list_conversations(self.account_id), [])
        self.assertEqual(self.store.questions_today(self.account_id, time.time()), 0)

    def test_sources_normalized(self):
        for sources in (None, "Văn bản", {"title": "Luật"}):
            with self.subTest(sources=sources), patch("emily_web.chat.ask_rag", return_value={"answer": "Trả lời", "sources": sources}):
                response = self.ask()
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json["sources"], [])
                conversation = self.store.get_conversation(self.account_id, response.json["conversation_id"])
                self.assertEqual(conversation["messages"][0]["sources"], [])

    def test_history_search(self):
        vn = timezone(timedelta(hours=7))
        at = datetime(2026, 11, 20, 0, 15, tzinfo=vn).timestamp()
        first = self.web_conversation("Lương hưu", "Điều kiện đóng bảo hiểm", now=at)
        second = self.web_conversation("Thất nghiệp", now=at + 86400)
        robot = self.robot_conversation()
        def history(**query):
            response = self.client.get("/lich-su", query_string=query)
            self.assertEqual(response.status_code, 200)
            return response.get_data(as_text=True)
        page = history(q="bao hiem")
        self.assertIn(f'href="/chat/{first}"', page)
        self.assertNotIn(f'href="/chat/{second}"', page)
        self.assertIn('value="bao hiem"', page)
        page = history(nguon="robot")
        self.assertIn(f'href="/chat/{robot}"', page)
        self.assertNotIn(f'href="/chat/{first}"', page)
        self.assertIn('value="robot" selected', page)
        page = history(nguon="web", tu="2026-11-20", den="2026-11-20")
        self.assertIn(f'href="/chat/{first}"', page)
        self.assertNotIn(f'href="/chat/{second}"', page)
        self.assertNotIn(f'href="/chat/{robot}"', page)
        self.assertIn('value="2026-11-20"', page)
        self.assertIn("20/11/2026 00:15", page)
        for invalid in ("sai", "2026-02-30", "20261120", "2026-1-2"):
            page = history(nguon="khac", tu=invalid, den="2026-11-20")
            self.assertIn("Ngày không hợp lệ, đã bỏ qua.", page)
            self.assertIn(f'href="/chat/{first}"', page)
            self.assertNotIn(f'href="/chat/{second}"', page)
        page = history(q="x" * 201)
        self.assertIn('value="' + "x" * 200 + '"', page)
        self.assertIn("Chưa có cuộc trò chuyện nào phù hợp.", page)

    def test_robot_conversation_visible_and_continuable(self):
        cid = self.robot_conversation()
        before = self.store.get_conversation(self.account_id, cid)
        page = self.client.get(f"/chat/{cid}").get_data(as_text=True)
        self.assertIn("Trả lời robot", page)
        self.assertIn("Cuộc trò chuyện với robot chỉ để xem lại. Câu hỏi mới sẽ mở cuộc trò chuyện mới.", page)
        self.assertIn(f'href="/chat/{cid}"', self.client.get("/lich-su").get_data(as_text=True))
        with patch("emily_web.chat.ask_rag", return_value={"answer": "Trả lời riêng trên web"}):
            response = self.ask("Câu hỏi web riêng", cid)
        self.assertEqual(response.status_code, 200)
        new_id = response.json["conversation_id"]
        self.assertNotEqual(new_id, cid)
        self.assertEqual(self.store.get_conversation(self.account_id, cid), before)
        self.assertEqual(self.store.get_conversation(self.account_id, new_id)["source"], "web")
        self.assertEqual(response.json["remaining"], 49)
        other = self.store.create_account("lan", "Lan", "mat-khau-khac")
        self.store.unlink_device(self.account_id, "emily-test")
        self.store.redeem_pair_code(other, self.store.new_pair_code("emily-test"))
        self.assertIsNone(self.store.get_conversation(other, new_id))
        # Robot đổi chủ: lịch sử robot của chủ cũ ở lại với chủ cũ.
        self.assertIsNone(self.store.get_conversation(other, cid))
        self.assertEqual(len(self.store.get_conversation(self.account_id, cid)["messages"]), 1)

    def test_cannot_ask_in_other_account_conversation(self):
        other = self.store.create_account("lan", "Lan", "mat-khau-khac")
        cid = self.store.new_conversation(other, "web", "Bí mật")
        self.store.add_message(cid, "Câu hỏi bí mật", "Trả lời bí mật", [])
        with patch("emily_web.chat.ask_rag") as rag:
            for target in (cid, cid + 100):
                response = self.ask(conversation_id=target)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json, {"error": "Không tìm thấy cuộc trò chuyện."})
                self.assertEqual(self.client.get(f"/api/cuoc/{target}").status_code, 404)
                self.assertEqual(self.client.get(f"/chat/{target}").status_code, 404)
            rag.assert_not_called()
        self.assertNotIn("Bí mật", self.client.get("/lich-su").get_data(as_text=True))

    def test_question_length_and_csrf(self):
        with patch("emily_web.chat.ask_rag", return_value={"answer": "Trả lời"}) as rag:
            for question in ("", " \n ", "a" * 1001, None, 1, [], {}):
                response = self.ask(question)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json, {"error": "Câu hỏi phải có từ 1 đến 1000 ký tự."})
            response = self.client.post("/api/hoi", json={"question": "Hỏi"})
            self.assertEqual(response.status_code, 400)
            rag.assert_not_called()
            for question in ("a", "đ" * 1000):
                self.assertEqual(self.ask(question).status_code, 200)

    def test_invalid_body_and_conversation_id(self):
        with patch("emily_web.chat.ask_rag") as rag:
            for body in ("null", "[]", '"text"', "7", "{"):
                response = self.client.post("/api/hoi", data=body, content_type="application/json", headers={"X-CSRF-Token": self.token})
                self.assertEqual(response.status_code, 400)
            for cid in (True, "1", [], {}, 1.5, -1, 2 ** 80):
                self.assertEqual(self.ask(conversation_id=cid).status_code, 400)
            rag.assert_not_called()

    def test_answer_html_escaped(self):
        attack = '<script>alert("xss")</script>'
        with patch("emily_web.chat.ask_rag", return_value={"answer": attack, "sources": [attack, {"title": attack}]}):
            response = self.ask(attack)
        page = self.client.get(f'/chat/{response.json["conversation_id"]}').get_data(as_text=True)
        self.assertNotIn(attack, page)
        self.assertIn("&lt;script&gt;", page)
        self.assertRegex(page, r'<script src="/static/chat.js" defer></script>')
        self.assertNotRegex(page, r'\son\w+=')

    def test_empty_chat_and_login_required(self):
        response = self.client.get("/chat")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn(f'<meta name="csrf-token" content="{self.token}">', page)
        self.assertIn("Còn 50/50 câu hôm nay", page)
        self.assertIn('maxlength="1000"', page)
        self.assertNotIn("unsafe-inline", response.headers["Content-Security-Policy"])
        guest = self.app.test_client()
        for path in ("/chat", "/chat/1", "/lich-su"):
            self.assertEqual(guest.get(path).status_code, 302)
        self.assertEqual(guest.get("/api/cuoc/1").status_code, 401)
        self.assertEqual(guest.post("/api/hoi", json={"question": "Hỏi"}).status_code, 401)

    def test_rag_timeout_is_90s(self):
        response = Mock(ok=True, headers={"Content-Type": "application/json"})
        response.json.return_value = {"answer": "Trả lời", "sources": []}
        with patch("rag_service.requests.post", return_value=response) as post:
            ask_rag(" Hỏi ", user_id="12", base_url="http://fake.invalid:4040/")
            post.assert_called_once_with("http://fake.invalid:4040/api/chat", json={"text": "Hỏi", "user_id": "12", "device_id": ""}, timeout=90)
            post.reset_mock()
            ask_rag("Hỏi")
            self.assertEqual(post.call_args.args[0], RAG_BASE_URL + "/api/chat")
            self.assertEqual(post.call_args.kwargs["timeout"], 90)
            ask_rag("Hỏi", timeout=3)
            self.assertEqual(post.call_args.kwargs["timeout"], 3)
            ask_rag("Hỏi", session="web-1-2", history=[("Q", "A")])
            self.assertEqual(post.call_args.kwargs["json"]["session"], "web-1-2")
            self.assertEqual(post.call_args.kwargs["json"]["history"], [["Q", "A"]])
            self.assertNotIn("history_answer_hashes", post.call_args.kwargs["json"])
            from hashlib import sha256
            answer = "đ" * 1501
            ask_rag("Hỏi", session="web-1-2", history=[("Q", answer)])
            sent = post.call_args.kwargs["json"]
            self.assertEqual(sent["history"], [["Q", answer[:1500]]])
            self.assertEqual(sent["history_answer_hashes"], [sha256(answer.encode()).hexdigest()])


if __name__ == "__main__":
    unittest.main()
