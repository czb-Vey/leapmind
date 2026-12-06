"""Unit fixtures are explicit; real retrieval evidence is produced separately by CLI."""

import numpy as np
import pytest

from landppt.adaptive_practice.retrieval import BankIndex, Embeddings
from landppt.adaptive_practice.generation import MathPlan, validate_plan
from landppt.adaptive_practice.diversity import cosine


def source(**changes):
    result = {'sourceId': 'fixture:1', 'sourceType': 'UNIT_FIXTURE', 'visibility': 'PUBLIC', 'status': 'ENABLED',
              'subject': '数学', 'gradeLevel': '大学', 'knowledgePoint': '导数计算', 'text': '函数 x^2 的导数是 2x。'}
    return {**result, **changes}


def test_index_round_trip_and_hash(tmp_path):
    index = BankIndex([source()])
    path = tmp_path / 'index.npz'
    index.save(path)
    loaded = BankIndex.load(path)
    assert loaded.version == index.version
    assert loaded.model == 'LEXICAL_FALLBACK'
    assert loaded.vectors is None
    assert loaded.sources == index.sources


@pytest.mark.parametrize('changes', [{'visibility': 'PRIVATE'}, {'ownerUserId': 4}, {'status': 'DISABLED'}, {'text': ''}])
def test_private_disabled_and_incomplete_rejected(changes):
    with pytest.raises(ValueError):
        BankIndex([source(**changes)])


@pytest.mark.asyncio
async def test_hard_filters_revocation_and_content_changes():
    index = BankIndex([source()])
    allowed = {s['sourceId']: s['contentHash'] for s in index.sources}
    result = await index.search('导数', {'subject': '数学'}, allowed)
    assert len(result['hits']) == 1 and result['mode'] == 'LEXICAL_FALLBACK'
    assert not (await index.search('导数', {'subject': '物理'}, allowed))['hits']
    assert not (await index.search('导数', {}, {}))['hits']
    assert not (await index.search('导数', {}, {'fixture:1': 'stale'}))['hits']


def test_vectors_round_trip(tmp_path):
    # Explicit numerical fixture tests persistence only, not semantic quality.
    index = BankIndex([source()], [[3., 4.]], 'unit-vector-fixture')
    index.save(tmp_path / 'v.npz')
    assert np.allclose(BankIndex.load(tmp_path / 'v.npz').vectors, [[.6, .8]])
    assert cosine(index.vectors[0], index.vectors[0]) == pytest.approx(1)
    with pytest.raises(ValueError):
        BankIndex([source()], [[0., 0.]], 'unit-vector-fixture')


@pytest.mark.asyncio
async def test_missing_credentials_are_explicit(monkeypatch):
    for name in ('M1_EMBEDDING_MODEL', 'M1_EMBEDDING_API_KEY', 'OPENAI_API_KEY'):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match='EMBEDDING_NOT_CONFIGURED'):
        await Embeddings().embed(['导数'])


def plan(**changes):
    return MathPlan.model_validate({'template': 'POWER_DERIVATIVE', 'coefficient': 2, 'exponent': 3,
                                   'point': 2, 'options': [12, 24, 8, 6], 'correctAnswer': 'B',
                                   'sourceIds': ['fixture:1'], **changes})


GOAL = {'subject': '数学', 'gradeLevel': '大学', 'knowledgePoint': '导数计算'}


@pytest.mark.parametrize('template,options,letter,tag', [
    ('POWER_DERIVATIVE', [12, 24, 8, 6], 'B', 'COMPUTATION'),
    ('RECOVER_COEFFICIENT', [2, 24, 8, 6], 'A', 'REVERSE'),
    ('VELOCITY', [12, 24, 8, 6], 'B', 'APPLICATION')])
def test_deterministic_templates(template, options, letter, tag):
    question = validate_plan(plan(template=template, options=options, correctAnswer=letter), [source()], GOAL, 'BASIC', [])
    assert question['abilityTag'] == tag
    assert question['validation'] == 'DETERMINISTIC_POWER_DERIVATIVE_V1'
    assert question['correctAnswer'] == letter


@pytest.mark.parametrize('changes', [{'correctAnswer': 'A'}, {'options': [24, 24, 1, 2]}, {'sourceIds': ['invented']}])
def test_bad_answer_and_fabricated_sources_rejected(changes):
    with pytest.raises(ValueError):
        validate_plan(plan(**changes), [source()], GOAL, 'BASIC', [])


def test_no_evidence_and_unsupported_goal_and_duplicate_rejected():
    with pytest.raises(ValueError):
        validate_plan(plan(), [], GOAL, 'BASIC', [])
    with pytest.raises(ValueError):
        validate_plan(plan(), [source()], {**GOAL, 'subject': '物理'}, 'BASIC', [])
    with pytest.raises(ValueError, match='DUPLICATE_GENERATION'):
        validate_plan(plan(), [source()], GOAL, 'BASIC', [{'generationTemplate': 'POWER_DERIVATIVE'}])


def test_symbolic_distractors_still_require_unique_verified_answer():
    from landppt.adaptive_practice.generation import GenerationSpec
    spec=GenerationSpec(template='VELOCITY', coefficient=3, exponent=3, point=2,
        distractorStep=3, correctAnswer='C', sourceIds=['question:1'])
    assert spec.materialize().options == [33,39,36,42]
    with pytest.raises(ValueError):
        GenerationSpec.model_validate({**spec.model_dump(), 'distractorStep': 0})
