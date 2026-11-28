"""Hebrew in the voice service: a phrase in Hebrew letters is answered in Hebrew (fixed phrases, live answers, weather, results,
questions, yes and no), whatever the house language; the Russian and English answers stay as they were."""
import ast
import os
import re
import sys
import time
import unittest
from unittest import mock

VAD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "plugins", "tools", "voice", "service", "vad")
sys.path.insert(0, VAD)
sys.dont_write_bytecode = True
import voice_he as HE  # noqa: E402
import voice_lang as L  # noqa: E402
import voice_llm as LLM  # noqa: E402
import voice_result as R  # noqa: E402
import voice_state as S  # noqa: E402
import voice_weather as W  # noqa: E402

DEVS = [{"id": "l1", "name": "\u041b\u044e\u0441\u0442\u0440\u0430", "controls": [{"kind": "switch", "code": "state", "label": "x"}]},  # i18n
        {"id": "t1", "name": "Termo", "controls": [{"kind": "sensor", "code": "temperature", "unit": "\u00b0C"}]}]
KITCHEN = "\u041a\u0443\u0445\u043d\u044f"  # i18n


def state(lang, on=True):
    HE.LANG.set(lang)
    vals = {"l1": {"state": on}, "t1": {"temperature": 22.4}}
    return S.State(DEVS, {"l1": KITCHEN, "t1": KITCHEN}, lambda did: {"online": True, "values": vals[did], "last_seen": None}, lang=lang)


class Language(unittest.TestCase):
    def tearDown(self):
        HE.LANG.set("")

    def test_hebrew_letters_make_a_hebrew_phrase_and_its_words_the_house_stems(self):
        self.assertEqual([L.lang_of(t) for t in ("\u05ea\u05d3\u05dc\u05d9\u05e7 \u05d0\u05ea \u05d4\u05d0\u05d5\u05e8 \u05d1\u05de\u05d8\u05d1\u05d7 \u05d5\u05d1\u05d7\u05d3\u05e8 \u05d4\u05e9\u05d9\u05e0\u05d4", "Wi-Fi " + "\u05ea\u05d3\u05dc\u05d9\u05e7 \u05d0\u05ea \u05d4\u05d0\u05d5\u05e8 \u05d1\u05de\u05d8\u05d1\u05d7 \u05d5\u05d1\u05d7\u05d3\u05e8 \u05d4\u05e9\u05d9\u05e0\u05d4", "turn on", "tv", "")], ["he", "he", "en", "ru", "ru"])
        self.assertEqual(L.he_stems("\u05ea\u05d3\u05dc\u05d9\u05e7 \u05d0\u05ea \u05d4\u05d0\u05d5\u05e8 \u05d1\u05de\u05d8\u05d1\u05d7 \u05d5\u05d1\u05d7\u05d3\u05e8 \u05d4\u05e9\u05d9\u05e0\u05d4"), L.en_stems("light kitchen bedroom"))     # prefixes off, two-word room names first
        self.assertEqual(L.tr("\u041d\u0435 \u043f\u043e\u043d\u044f\u043b\u0430.", "he"), "\u05dc\u05d0 \u05d4\u05d1\u05e0\u05ea\u05d9.")  # i18n
        self.assertEqual(L.tr("\u0421\u0434\u0435\u043b\u0430\u043d\u043e: x", "he"), "\u05d1\u05d5\u05e6\u05e2: " + "x")  # i18n

    def test_every_fixed_phrase_of_the_house_has_its_hebrew(self):
        src = open(os.path.join(VAD, "voice_vad.py"), encoding="utf-8").read()
        said = [ast.literal_eval(m) for m in re.findall(r'return ("[^"]*")  # i18n', src.split("def model_failed")[1].split("\ndef ")[0])]
        said += [ast.literal_eval(re.search(n + r' = ("[^"]*")', src).group(1)) for n in ("NOT_UNDERSTOOD", "NOT_SURE")]
        missing = [k for k in list(L.FIXED) + said if k not in HE.FIXED]
        self.assertEqual(missing, [])
        self.assertEqual([p for p, _ in L.PREFIX], [p for p, _ in HE.PREFIX])

    def test_every_template_the_answers_put_through_t_has_its_hebrew(self):
        missing = []
        for f in ("voice_state.py", "voice_weather.py", "voice_result.py", "voice_vad.py"):
            src = open(os.path.join(VAD, f), encoding="utf-8").read()
            for lit in re.findall(r'_t\(("(?:[^"\\\\]|\\\\.)*")\)', src) + re.findall(r'voice_he\.t\(("(?:[^"\\\\]|\\\\.)*")\)', src):
                s = ast.literal_eval(lit)
                if s not in HE.HE:
                    missing.append((f, s))
        self.assertEqual(missing, [])
        self.assertTrue(all(isinstance(v, str) and v for v in HE.HE.values()))

    def test_a_hebrew_question_is_a_question_and_never_acts(self):
        self.assertEqual([S.is_question(t) for t in ("\u05de\u05d4 \u05d3\u05dc\u05d5\u05e7 \u05d1\u05de\u05d8\u05d1\u05d7?", "\u05d4\u05d0\u05d5\u05e8 \u05d3\u05dc\u05d5\u05e7?", "\u05d0\u05d9\u05e4\u05d4 \u05d4\u05de\u05e4\u05ea\u05d7\u05d5\u05ea", "\u05ea\u05db\u05d1\u05d4 \u05d0\u05ea \u05d4\u05de\u05d6\u05d2\u05df")], [True, True, True, False])

    def test_yes_and_no_in_hebrew(self):
        self.assertEqual([LLM.confirmation(t) for t in ("\u05db\u05df", "\u05db\u05df, \u05d1\u05d8\u05d7", "\u05dc\u05d0 \u05ea\u05d5\u05d3\u05d4", "\u05e9\u05dc\u05d5\u05dd \u05e9\u05dc\u05d5\u05dd")], [True, True, False, None])
        self.assertIs(LLM.confirmation("\u0434\u0430"), True)  # i18n  Russian as before


class Answers(unittest.TestCase):
    def tearDown(self):
        HE.LANG.set("")

    def test_the_live_answers_in_hebrew_and_russian_names_read_in_hebrew_letters(self):
        s = state("he")
        self.assertEqual(s.room(KITCHEN, "on"), "\u05d3\u05dc\u05d5\u05e7 \u05d1\u05de\u05d8\u05d1\u05d7: \u05dc\u05d9\u05d5\u05e1\u05d8\u05e8\u05d0")
        self.assertEqual(s.all("lights"), "\u05d0\u05d5\u05e8\u05d5\u05ea \u05d3\u05d5\u05dc\u05e7\u05d9\u05dd: \u05dc\u05d9\u05d5\u05e1\u05d8\u05e8\u05d0")
        self.assertEqual(s.device("t1"), "Termo: \u05d8\u05de\u05e4\u05e8\u05d8\u05d5\u05e8\u05d4 22\u00b0")
        self.assertEqual(state("he", on=False).room(KITCHEN, "off"), "\u05d3\u05dc\u05d5\u05e7 \u05d1\u05de\u05d8\u05d1\u05d7: \u05dc\u05d9\u05d5\u05e1\u05d8\u05e8\u05d0".replace("\u05d3\u05dc\u05d5\u05e7", "\u05db\u05d1\u05d5\u05d9"))
        self.assertEqual(state("he").room(KITCHEN, "off"), "\u05e9\u05d5\u05dd \u05d3\u05d1\u05e8 \u05dc\u05d0 \u05db\u05d1\u05d5\u05d9 \u05d1\u05de\u05d8\u05d1\u05d7")
        self.assertEqual(S.clock("weekday", "he", now=1795000000), "\u05d4\u05d9\u05d5\u05dd \u05d9\u05d5\u05dd \u05e8\u05d1\u05d9\u05e2\u05d9, 18 \u05d1\u05e0\u05d5\u05d1\u05de\u05d1\u05e8.")
        self.assertEqual(S.cut(["\u05dc\u05d9\u05d5\u05e1\u05d8\u05e8\u05d0"] * 3, True, n=2), "\u05dc\u05d9\u05d5\u05e1\u05d8\u05e8\u05d0, \u05dc\u05d9\u05d5\u05e1\u05d8\u05e8\u05d0 \u05d5\u05e2\u05d5\u05d3 1")

    def test_russian_and_english_answers_are_unchanged(self):
        self.assertEqual(state("en").room(KITCHEN, "on"), "On in the kitchen: l1")
        self.assertEqual(S.clock("weekday", True, now=1795000000), "Today is Wednesday, 18 November.")
        self.assertTrue(state("ru").room(KITCHEN, "on").endswith("\u041b\u044e\u0441\u0442\u0440\u0430"))  # i18n
        self.assertEqual(S.cut(["a", "b", "c"], True, n=2), "a, b and 1 more")

    def test_weather_and_results_in_hebrew(self):
        w = {"current": {"weather_code": 61, "temperature_2m": 18, "precipitation": 0.2},
             "daily": {"weather_code": [61, 1], "temperature_2m_max": [20, 23], "temperature_2m_min": [12, 14], "precipitation_probability_max": [80, 10]}}
        HE.LANG.set("he")
        self.assertEqual(W.answer(w, {"day": "tomorrow"}, "he")[1], "\u05de\u05d7\u05e8 \u05e2\u05d3 23, \u05d1\u05dc\u05d9 \u05d2\u05e9\u05dd")
        items = [{"did": "l1", "code": "state", "value": "on", "before": False, "ok": True}, {"did": "b", "code": "state", "value": "off", "before": False, "ok": True},
                 {"did": "x", "code": "state", "value": "on", "ok": False}]
        name = lambda did, code, case: {"l1": "Lamp", "b": "Boiler", "x": "Fan"}[did]          # noqa: E731
        self.assertEqual(R.phrase(items, name, lambda did, code: "m", "he"), "\u05d4\u05d5\u05d3\u05dc\u05e7 Lamp. Boiler \u05db\u05d1\u05e8 \u05db\u05d1\u05d5\u05d9. Fan \u05dc\u05d0 \u05d4\u05d2\u05d9\u05d1")
        HE.LANG.set("en")
        self.assertEqual(W.answer(w, {"day": "tomorrow"}, "en")[1], "Tomorrow up to 23, no rain")


    def test_the_words_of_a_hebrew_question_pick_what_is_asked(self):
        q = lambda text: S.fix_aspect({"type": "room", "room": KITCHEN, "aspect": "x"}, text).get("aspect")          # noqa: E731
        self.assertEqual([q(t) for t in ("\u05de\u05d4 \u05d3\u05dc\u05d5\u05e7 \u05d1\u05de\u05d8\u05d1\u05d7?", "\u05de\u05d4 \u05d4\u05d8\u05de\u05e4\u05e8\u05d8\u05d5\u05e8\u05d4 \u05d1\u05d7\u05d3\u05e8 \u05d4\u05e9\u05d9\u05e0\u05d4?", "\u05de\u05d4 \u05db\u05d1\u05d5\u05d9 \u05d1\u05de\u05d8\u05d1\u05d7?", "\u05de\u05d4 \u05d4\u05dc\u05d7\u05d5\u05ea \u05d1\u05e1\u05dc\u05d5\u05df?", "\u05de\u05d4 \u05d1\u05de\u05d8\u05d1\u05d7?")], ["on", "temp", "off", "humidity", None])
        self.assertEqual(W.flags_of("\u05de\u05d4 \u05de\u05d6\u05d2 \u05d4\u05d0\u05d5\u05d5\u05d9\u05e8 \u05de\u05d7\u05e8?"), {"day": "tomorrow", "rain": False, "temp": False})
        self.assertEqual(W.flags_of("\u05d9\u05e8\u05d3 \u05d2\u05e9\u05dd \u05d4\u05e2\u05e8\u05d1?"), {"day": "evening", "rain": True, "temp": False})
        self.assertEqual(W.flags_of("\u05db\u05de\u05d4 \u05de\u05e2\u05dc\u05d5\u05ea \u05d1\u05d7\u05d5\u05e5 \u05e2\u05db\u05e9\u05d9\u05d5?"), {"day": "now", "rain": False, "temp": True})
        self.assertEqual(W.flags_of("will it rain tomorrow")["day"], "tomorrow")


vad = None


def setUpModule():
    global vad
    stubs = {"webrtcvad": mock.MagicMock(), "paho": mock.MagicMock(), "paho.mqtt": mock.MagicMock(), "paho.mqtt.client": mock.MagicMock()}
    try:
        import requests  # noqa: F401
    except ImportError:
        stubs["requests"] = mock.MagicMock()
    env = {"VA_COMMANDS": "/nonexistent/voice_commands.json", "VA_LLM_URL": "", "VA_BIG_URL": "", "DASHBOARD_TOKEN": "t", "VA_PHRASELOG_DIR": ""}
    with mock.patch.dict(sys.modules, stubs), mock.patch.dict(os.environ, env):
        import voice_vad
        vad = voice_vad


class Pipeline(unittest.TestCase):
    def tearDown(self):
        HE.LANG.set("")

    def test_a_hebrew_phrase_is_answered_in_hebrew_in_a_russian_house(self):
        with mock.patch.object(vad, "HOUSE_LANG", "ru"):
            self.assertEqual(vad._reply_lang("\u05de\u05d4 \u05d3\u05dc\u05d5\u05e7 \u05d1\u05de\u05d8\u05d1\u05d7?"), "he")
            self.assertTrue(HE.on())
            self.assertEqual(vad._reply_lang("\u0447\u0442\u043e \u0432\u043a\u043b\u044e\u0447\u0435\u043d\u043e"), "ru")  # i18n
            self.assertFalse(HE.on())
        with mock.patch.object(vad, "HOUSE_LANG", "he"):
            self.assertEqual(vad._reply_lang("turn on"), "he")

    def test_the_text_box_says_not_understood_in_hebrew(self):
        with mock.patch.object(vad, "HOUSE_LANG", "ru"), mock.patch.object(vad, "LLM_URL", ""), mock.patch.object(vad, "act", lambda cmd: False), \
                mock.patch.object(vad, "voice_state_is_question", lambda cmd: False):
            self.assertEqual(vad._ask_text("\u05e9\u05dc\u05d5\u05dd \u05e9\u05dc\u05d5\u05dd")["said"], "\u05dc\u05d0 \u05d4\u05d1\u05e0\u05ea\u05d9.")

    def test_the_clock_answers_in_hebrew(self):
        t = time.mktime((2026, 11, 18, 9, 5, 0, 0, 0, -1))
        with mock.patch.object(time, "time", lambda: t):
            self.assertEqual(vad.answer_query({"type": "clock", "what": "time"}, "he")[0], "\u05d4\u05e9\u05e2\u05d4 9:05.")

    def test_a_yes_in_hebrew_runs_the_waiting_plan(self):
        vad._pending["k"] = {"actions": [("l1", "state", "on")], "until": time.time() + 30, "q": "?", "learn": None, "lang": "he"}
        with mock.patch.object(vad, "_execute", lambda actions: len(actions)):
            r = vad.confirm_pending("k", "\u05db\u05df")
        self.assertTrue(r["ok"])
        self.assertEqual(r["said"], HE.FIXED["\u0421\u0434\u0435\u043b\u0430\u043d\u043e."])  # i18n

    def test_the_question_back_is_in_hebrew(self):
        HE.LANG.set("he")
        self.assertEqual(vad._ask_en(None, {"actions": []}, {"action": "all_off", "except": []}), "\u05dc\u05db\u05d1\u05d5\u05ea \u05d4\u05db\u05d5\u05dc?")


if __name__ == "__main__":
    unittest.main()
