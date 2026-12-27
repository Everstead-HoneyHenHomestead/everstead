"""Plain-language matching (horizon/assistant/closest.py, 0.6.26) with a
pretend model: the three outcomes, loading, the cache, and Home's use of it.
Nothing here can run anything: the model only returns answer ids."""

import json
import time

import numpy as np
import pytest

from horizon.assistant import closest as cl
from horizon.assistant.assistant import CLOSEST_QUESTION, closest_choices
from horizon.assistant.matcher import load_intents
from horizon.task_apps import TASKS

INTENTS = load_intents()


def test_sure_close_and_not_sure():
    assert cl.decide([("intent:wifi", 0.9), ("intent:no_sound", 0.5)], 0.48, 0.05) == \
        cl.Decision(cl.SURE, ("intent:wifi",), 0.9)
    close = cl.decide([("intent:wifi", 0.70), ("intent:updates", 0.68), ("task:email", 0.6), ("x", 0.3)], 0.48, 0.05)
    assert close.kind == cl.CLOSE and close.ids == ("intent:wifi", "intent:updates", "task:email")
    assert cl.decide([("intent:wifi", 0.40)], 0.48, 0.05).kind == cl.NOT_SURE
    assert cl.decide([], 0.48, 0.05).kind == cl.NOT_SURE


def test_close_leaves_out_answers_under_the_line():
    d = cl.decide([("a", 0.50), ("b", 0.49), ("c", 0.30)], 0.48, 0.05)
    assert d.kind == cl.CLOSE and d.ids == ("a", "b")


def test_manifest_names_the_model_its_licence_and_checksums():
    m = cl.load_manifest()
    assert m["name"] == "all-MiniLM-L6-v2" and m["licence"] == "Apache-2.0"
    assert m["source"].startswith("https://huggingface.co/sentence-transformers/")
    assert len(m["commit"]) == 40
    for info in m["files"].values():
        assert len(info["sha256"]) == 64 and info["name"]
    assert 0 < m["not_sure_below"] < 1 and 0 <= m["sure_lead"] < 0.5


def test_answer_phrases_cover_intents_tasks_and_examples():
    pairs = cl.answer_phrases(INTENTS, TASKS, {"intent:wifi": ["internet gone"], "intent:nonsense": ["x"]})
    ids = {a for a, _ in pairs}
    assert {"intent:" + i.id for i in INTENTS} <= ids and {"task:" + t.key for t in TASKS} <= ids
    assert ("intent:wifi", "internet gone") in pairs and "intent:nonsense" not in ids


def test_too_general_task_words_are_left_out_of_the_model_only():
    pairs = cl.answer_phrases(INTENTS, TASKS)
    assert ("task:files", "computer") not in pairs and ("task:files", "file manager") in pairs
    from horizon.task_apps import task_for
    assert task_for("computer").key == "files"            # typing it still opens Files


def test_examples_only_name_real_answers_and_never_copy_the_test_set():
    examples = cl.load_examples()
    known = {"intent:" + i.id for i in INTENTS} | {"task:" + t.key for t in TASKS}
    assert examples and set(examples) <= known
    data = json.load(open("tests/data/closest_eval.json"))
    unseen = {q.lower() for qs in data["messy"].values() for q in qs} | {q.lower() for q in data["off_topic"]}
    assert not [p for ps in examples.values() for p in ps if p.lower() in unseen]


class FakeEncoder:
    """Vectors from a fixed word list: enough to rank by shared words."""
    WORDS = ["wifi", "internet", "sound", "speaker", "slow", "email", "space", "full"]

    def __init__(self):
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        rows = []
        for t in texts:
            v = np.array([1.0 if w in t.lower() else 0.0 for w in self.WORDS] + [0.01])
            rows.append(v / np.linalg.norm(v))
        return np.array(rows, dtype=np.float32)


PAIRS = [("intent:wifi", "wifi broken"), ("intent:wifi", "no internet"), ("intent:no_sound", "no sound"),
         ("intent:pc_slow", "slow computer"), ("task:email", "email")]


def _closest(tmp_path, encoder=None, **kw):
    encoder = encoder or FakeEncoder()
    manifest = dict(cl.load_manifest())
    return cl.ClosestAnswers(lambda: PAIRS, manifest=manifest, folder=tmp_path, cache_dir=tmp_path / "cache",
                             encoder_factory=lambda m, f: encoder, check_files=False, **kw), encoder


def test_loads_ranks_and_caches(tmp_path):
    c, enc = _closest(tmp_path)
    assert not c.ready and c.load() and c.ready
    ranked = c.rank("my wifi has no internet")
    assert ranked[0][0] == "intent:wifi" and ranked[0][1] > ranked[1][1]
    assert c.decide("my wifi has no internet").ids == ("intent:wifi",)
    assert list((tmp_path / "cache").glob("closest-*.npy"))
    # A second start reads the phrase vectors from the cache: only questions are encoded.
    c2, enc2 = _closest(tmp_path)
    c2.load()
    assert enc2.calls == 0 and c2.rank("email")[0][0] == "task:email"


def test_not_ready_answers_nothing(tmp_path):
    c, _ = _closest(tmp_path)
    assert c.rank("wifi") == [] and c.decide("wifi").kind == cl.NOT_SURE


def test_missing_or_damaged_model_says_so(tmp_path):
    manifest = cl.load_manifest()
    c = cl.ClosestAnswers(lambda: PAIRS, manifest=manifest, folder=tmp_path, cache_dir=tmp_path / "c")
    assert c.load() is False and "isn't installed" in c.problem
    for info in manifest["files"].values():
        (tmp_path / info["name"]).write_bytes(b"not the model")
    c = cl.ClosestAnswers(lambda: PAIRS, manifest=manifest, folder=tmp_path, cache_dir=tmp_path / "c")
    assert c.load() is False and "damaged" in c.problem


def test_missing_library_says_which_python(tmp_path):
    def broken(m, f):
        raise ImportError("no onnxruntime")
    c = cl.ClosestAnswers(lambda: PAIRS, manifest=cl.load_manifest(), folder=tmp_path, cache_dir=tmp_path / "c",
                          encoder_factory=broken, check_files=False)
    assert c.load() is False and "Python" in c.problem


def test_closest_choices_ask_each_answers_own_phrase():
    choices = closest_choices(["intent:wifi", "task:email", "task:control", "intent:nonsense"], INTENTS)
    wifi = next(i for i in INTENTS if i.id == "wifi")
    assert choices[0] == {"key": "wifi", "label": wifi.phrases[0][:1].upper() + wifi.phrases[0][1:],
                          "question": wifi.phrases[0], "page": "", "app": ""}
    assert choices[1]["label"] == "Open your email app" and choices[1]["question"] == "email"
    assert choices[2]["label"] == "Control panel"
    assert len(choices) == 3


# Through Home itself, with a pretend model.

class _Settings:
    def value(self, key, default=None):
        return default

    def setValue(self, key, value):
        pass


class _Model:
    def __init__(self, decision):
        self.decision = decision
        self.ready = True

    def load(self):
        return True

    def decide(self, question):
        return self.decision


class _Apps:
    def find(self, question):
        return None

    def by_key(self, key):
        return {"task": key, "label": key, "open": {"id": key + ".desktop", "name": key.title()},
                "install": None, "folder": "", "page": "", "answer": f"Here's your {key}."}


def _ask(question, decision):
    from PySide6.QtCore import QCoreApplication, QThreadPool
    from horizon.assistant.assistant import AssistantService
    app = QCoreApplication.instance() or QCoreApplication([])
    pool = QThreadPool()
    service = AssistantService(settings=_Settings(), pool=pool, distro_name=lambda: "Zorin OS",
                               which=lambda n: None, launch=lambda a, c: False, help_topics=[],
                               task_apps=_Apps(), windows_apps=None, find_app=lambda n: None,
                               closest=_Model(decision))
    service.ask(question)
    end = time.monotonic() + 5
    while service.busy and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    pool.waitForDone()
    return service.answer


def test_home_sure_shows_that_answer():
    answer = _ask("the interwebs are kaput", cl.Decision(cl.SURE, ("intent:wifi",), 0.8))
    assert answer["intentId"] == "wifi" and answer["confident"]


def test_home_sure_task_opens_the_app():
    answer = _ask("i want to send a message to my mum", cl.Decision(cl.SURE, ("task:email",), 0.8))
    assert answer["taskApp"]["open"]["id"] == "email.desktop"


def test_home_close_shows_closest_matches():
    answer = _ask("computer weird", cl.Decision(cl.CLOSE, ("intent:check_problems", "intent:pc_slow"), 0.6))
    assert answer["intentId"] == "closest_matches" and answer["answer"] == CLOSEST_QUESTION
    assert [c["key"] for c in answer["choices"]] == ["check_problems", "pc_slow"]
    assert answer["actions"] == [] and answer["page"] == ""


def test_home_not_sure_stays_not_sure():
    answer = _ask("recipe for banana bread", cl.Decision(cl.NOT_SURE, (), 0.2))
    assert answer["confident"] is False


def test_word_for_word_phrases_skip_the_model():
    answer = _ask("free up space", cl.Decision(cl.SURE, ("intent:wifi",), 0.9))
    assert answer["intentId"] == "free_space"


def test_exact_rules_come_first():
    answer = _ask("send a huge video", cl.Decision(cl.SURE, ("intent:wifi",), 0.9))
    assert answer["intentId"] == "send_file"


def test_missing_numpy_names_the_package(tmp_path):
    def broken(m, f):
        raise ImportError("No module named 'numpy'", name="numpy")
    c = cl.ClosestAnswers(lambda: PAIRS, manifest=cl.load_manifest(), folder=tmp_path, cache_dir=tmp_path / "c",
                          encoder_factory=broken, check_files=False)
    assert c.load() is False and "python3-numpy" in c.problem
