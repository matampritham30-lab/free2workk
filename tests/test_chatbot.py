import chatbot


def test_every_quick_reply_has_an_answer():
    for qr in (chatbot.QUICK_REPLIES_CUSTOMER, chatbot.QUICK_REPLIES_WORKER):
        for lang, items in qr.items():
            for item in items:
                assert chatbot.match_intent(item["query"]) != "fallback", (lang, item)


def test_greeting_does_not_switch_language():
    for word in ("hi", "hello", "hey"):
        r = chatbot.process_chat_message(word, "en")
        assert r["language"] == "en" and r["intent"] == "greeting"


def test_word_boundaries():
    assert chatbot.match_intent("what location do you cover") == "areas"      # 'cat' inside 'location'
    assert chatbot.match_intent("highlight") == "fallback"
    assert chatbot.match_intent("carpet cleaning") == "service_house_cleaning"
    assert chatbot.match_intent("my AC is not cooling") == "service_ac_repair"


def test_explicit_switch_and_script_detection():
    assert chatbot.process_chat_message("switch to hindi", "en")["language"] == "hi"
    assert chatbot.process_chat_message("plumbing price in kannada", "en")["language"] == "kn"
    assert chatbot.process_chat_message("సేవలు", "en")["language"] == "te"


def test_worker_mode_and_actions():
    assert "Partner" in chatbot.process_chat_message("hello", "en", "worker")["reply"]
    r = chatbot.process_chat_message("plumbing", "en")
    assert {a["type"] for a in r["actions"]} == {"book_service", "view_service"}


def test_chat_endpoint(client):
    r = client.post("/api/chat", json={"message": "areas", "language": "xx", "role": "hacker"}).get_json()
    assert r["ok"] and r["language"] == "en" and r["role"] == "customer" and r["intent"] == "areas"
