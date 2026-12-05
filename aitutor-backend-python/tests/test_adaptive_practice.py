"""Explicit synthetic unit fixtures; not real-model or retrieval evidence."""

import pytest

from landppt.adaptive_practice.diversity import compare, cosine, exact_hash, rank_candidates, structure_key
from landppt.adaptive_practice.strategy import advance, initial_strategy


def question(content='直角三角形两条直角边为3和4，求斜边长度。', **changes):
    return dict(id=1, content=content, subject='数学', gradeLevel='初中', knowledgePoint='勾股定理',
                questionType='SINGLE_CHOICE', difficulty='BASIC', status='ENABLED',
                options={'A': '5', 'B': '6', 'C': '7', 'D': '8'}, **changes)


def test_whitespace_and_width_are_exact():
    assert compare(question('求 ３ ＋ ４ 的和？'), question('求3+4的和?')).classification == 'EXACT_DUPLICATE'


@pytest.mark.parametrize('left,right', [('x²', 'x2'), ('x₁', 'x1'), ('-3', '+3'), ('x<3', 'x>3'), ('3cm', '3m'), ('1 2', '12')])
def test_math_meaning_preserved(left, right):
    assert exact_hash(question(left)) != exact_hash(question(right))


def test_option_semantics_preserved():
    a, b = question(), question()
    b['options']['A'] = '-5'
    assert exact_hash(a) != exact_hash(b)


def test_number_replacement_is_structural():
    assert compare(question(), question('直角三角形两条直角边为6和8，求斜边长度。')).classification == 'NEAR_DUPLICATE'


def test_supported_seed_derivative_matches_generated_structure():
    seed = question('函数 f(x)=x^2 在 x=2 处的导数是多少？')
    generated = question('函数 f(x)=3x^2，求 f′(4) 的值。', abilityTag='COMPUTATION')
    assert compare(seed, generated).classification == 'NEAR_DUPLICATE'
    assert structure_key(question('函数 f(x)=-3x^2，求 f′(4) 的值。')) is None


def test_different_target_preserved_even_with_high_similarity():
    a = question()
    b = question('判断边长3、4、5是否构成直角三角形？')
    assert compare(a, b, ([1., 0.], [1., 0.])).reason == 'DIFFERENT_TARGET'


def test_application_vs_computation_preserved():
    a, b = question(abilityTag='COMPUTATION'), question('梯子靠墙，计算墙上高度。', abilityTag='APPLICATION')
    assert compare(a, b, ([1., 0.], [1., 0.])).classification == 'DISTINCT'


def test_semantic_paraphrase_with_known_ability():
    a = question('计算直角三角形斜边。', abilityTag='COMPUTATION')
    b = question('求两直角边对应的最长边。', abilityTag='COMPUTATION')
    # Synthetic vectors exercise the decision boundary, not a semantic model.
    assert compare(a, b, ([1., 0.], [.99, .01])).reason == 'SEMANTIC_SAME_ABILITY'


def test_unknown_structure_is_not_claimed():
    q = question('解微分方程。')
    assert structure_key(q) is None
    assert compare(q, question('判断函数单调性。')).reason == 'LEXICAL_FALLBACK'
    assert compare(q, question('判断函数单调性。'), ([1.], [1.])).classification == 'UNCERTAIN'


@pytest.mark.parametrize('left,right', [([], []), ([1], [1, 2]), ([0], [1]), ([float('nan')], [1])])
def test_invalid_vectors_fail_explicitly(left, right):
    with pytest.raises(ValueError):
        cosine(left, right)


def test_hard_filters_and_batch_dedup():
    a, b, c = question(), question(), question('求正方形面积。')
    b['subject'] = '物理'
    c['status'] = 'DISABLED'
    result = rank_candidates([a, b, c, a], [], {'subject': '数学'}, 'BASIC')
    assert len(result) == 1
    assert result[0]['semanticAvailable'] is False
    assert rank_candidates([b, c], [], {'subject': '数学'}, 'BASIC') == []
    assert rank_candidates([a], [a], {'subject': '数学'}, 'BASIC') == []


def test_candidate_budget():
    with pytest.raises(ValueError):
        rank_candidates([question()] * 101, [], {}, 'BASIC')


def test_real_profile_contract_and_missing_profile():
    strong = {'status': 'READY', 'masteryScore': .9, 'confidence': .8, 'evidenceCount': 10}
    assert initial_strategy({}, strong)['difficulty'] == 'HARD'
    assert initial_strategy({}, {**strong, 'masteryScore': .2})['difficulty'] == 'BASIC'
    assert initial_strategy({}, {**strong, 'confidence': .1})['mastery'] is None
    assert initial_strategy({'initialDifficulty': 'ADVANCED'})['difficulty'] == 'ADVANCED'
    assert initial_strategy({})['degraded'] is True


def test_streak_does_not_replay_and_alternating_does_not_adjust():
    results = [{'recordId': 1, 'correct': True}, {'recordId': 2, 'correct': True}]
    state = advance(initial_strategy({}), results)
    assert state['difficulty'] == 'ADVANCED'
    assert advance(state, results) == state
    state = advance(state, [{'recordId': 3, 'correct': False}, {'recordId': 4, 'correct': True}])
    assert state['difficulty'] == 'ADVANCED'


def test_wrong_streak_fixed_and_bounds():
    results = [{'recordId': 1, 'correct': False}, {'recordId': 2, 'correct': False}]
    assert advance(initial_strategy({'initialDifficulty': 'ADVANCED'}), results)['difficulty'] == 'BASIC'
    assert advance(initial_strategy({}), results)['difficulty'] == 'BASIC'
    assert advance(initial_strategy({'difficulty': 'HARD'}), results)['difficulty'] == 'HARD'
    correct = [{'recordId': n, 'correct': True} for n in range(1, 7)]
    assert advance(initial_strategy({'maxDifficulty': 'ADVANCED'}), correct)['difficulty'] == 'ADVANCED'


def test_invalid_or_unsubmitted_results_do_not_count():
    state = initial_strategy({})
    assert advance(state, [{'recordId': 1}, {'recordId': 2, 'correct': 'false'}, {'correct': False}]) == state


@pytest.mark.parametrize('goal', [{'difficulty': 'EASY'}, {'minDifficulty': 'HARD', 'maxDifficulty': 'BASIC'}, {'difficulty': 'HARD', 'maxDifficulty': 'BASIC'}])
def test_invalid_goals_rejected(goal):
    with pytest.raises(ValueError):
        initial_strategy(goal)


def test_prior_reverse_question_is_deduped_without_session_template_metadata():
    previous = question('函数 f(x)=ax^2，已知 f′(2)=8，求系数 a。')
    candidate = question('函数 f(x)=ax^3，已知 f′(3)=81，求系数 a。')
    assert compare(previous,candidate).classification == 'NEAR_DUPLICATE'
