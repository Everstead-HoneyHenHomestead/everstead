"""How well plain-language matching understands questions (0.6.26), with the
real model on this PC (build/models/, or the installed copy). Skipped only if
the model files aren't there. Targets agreed Dec 27."""

import json
from pathlib import Path

import pytest

from horizon.assistant import closest as cl
from horizon.assistant.matcher import load_intents
from horizon.task_apps import TASKS

DATA = json.loads((Path(__file__).parent / "data" / "closest_eval.json").read_text())


@pytest.fixture(scope="module")
def model(tmp_path_factory):
    pairs = cl.answer_phrases(load_intents(), TASKS)
    c = cl.ClosestAnswers(lambda: pairs, cache_dir=tmp_path_factory.mktemp("cache"))
    if not c.load():
        pytest.skip(c.problem)
    return c


def test_own_phrases_find_their_answer_without_themselves(model):
    ids, vectors = model._ids, model._vectors
    counted = right = 0
    for n, answer in enumerate(ids):
        if ids.count(answer) < 2:
            continue
        scores = vectors @ vectors[n]
        scores[n] = -1
        best = {}
        for other, score in zip(ids, scores):
            best[other] = max(best.get(other, -2), score)
        counted += 1
        right += max(best, key=best.get) == answer
    assert right / counted >= 0.90


def _messy():
    return [(label, q) for label, qs in DATA["messy"].items() for q in qs]


def test_messy_questions(model):
    messy = _messy()
    first = top3 = 0
    for label, q in messy:
        ranked = [a for a, _ in model.rank(q)[:3]]
        first += ranked[0] == label
        top3 += label in ranked
    assert first / len(messy) >= 0.80
    assert top3 / len(messy) >= 0.95


def test_sure_answers_are_rarely_wrong(model):
    wrong = sum(1 for label, q in _messy()
                if (d := model.decide(q)).kind == cl.SURE and d.ids[0] != label)
    assert wrong / len(_messy()) <= 0.02


def test_off_topic_questions_are_not_sure(model):
    not_sure = sum(model.decide(q).kind == cl.NOT_SURE for q in DATA["off_topic"])
    assert not_sure / len(DATA["off_topic"]) >= 0.95


def test_fast_enough(model):
    import time
    start = time.perf_counter()
    for _, q in _messy()[:50]:
        model.rank(q)
    assert (time.perf_counter() - start) / 50 < 0.05          # under 50 ms a question
