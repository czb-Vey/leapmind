"""Difficulty decisions from authenticated M6 facts and committed M1 results."""

from .diversity import DIFFICULTIES


def initial_strategy(goal: dict, profile: dict | None = None) -> dict:
    low = goal.get('minDifficulty', 'BASIC')
    high = goal.get('maxDifficulty', 'HARD')
    start = goal.get('difficulty', goal.get('initialDifficulty', 'BASIC'))
    if any(d not in DIFFICULTIES for d in (low, high, start)) or DIFFICULTIES.index(low) > DIFFICULTIES.index(high):
        raise ValueError('Invalid difficulty range')
    profile = profile or {}
    confidence, mastery = profile.get('confidence'), profile.get('masteryScore')
    sufficient = (profile.get('status') == 'READY'
                  and profile.get('masteryStatus') != 'INSUFFICIENT_EVIDENCE'
                  and type(confidence) in (int, float) and .5 <= confidence <= 1
                  and type(mastery) in (int, float) and 0 <= mastery <= 1
                  and type(profile.get('evidenceCount')) is int and profile['evidenceCount'] >= 5)
    if sufficient and not goal.get('difficulty'):
        start = 'HARD' if mastery >= .8 else 'ADVANCED' if mastery >= .6 else 'BASIC'
    start = DIFFICULTIES[max(DIFFICULTIES.index(low), min(DIFFICULTIES.index(high), DIFFICULTIES.index(start)))]
    if goal.get('difficulty') and start != goal['difficulty']:
        raise ValueError('Fixed difficulty conflicts with range')
    return {'difficulty': start, 'initialDifficulty': start, 'minDifficulty': low, 'maxDifficulty': high,
            'fixed': bool(goal.get('difficulty')), 'mastery': mastery if sufficient else None,
            'reasonCode': 'PROFILE' if sufficient else 'PROFILE_INSUFFICIENT',
            'degraded': not sufficient, 'processedRecordIds': [], 'streak': 0}


def advance(strategy: dict, results: list[dict]) -> dict:
    state = {**strategy, 'processedRecordIds': list(strategy['processedRecordIds'])}
    for result in results:
        record_id = result.get('recordId')
        if type(record_id) is not int or record_id <= 0 or type(result.get('correct')) is not bool:
            continue
        if record_id in state['processedRecordIds']:
            continue
        if len(state['processedRecordIds']) >= 10:
            raise ValueError('Session result budget exceeded')
        state['processedRecordIds'].append(record_id)
        sign = 1 if result['correct'] else -1
        state['streak'] = state['streak'] + sign if state['streak'] * sign > 0 else sign
        if abs(state['streak']) < 2:
            continue
        if not state['fixed']:
            index = DIFFICULTIES.index(state['difficulty']) + sign
            index = max(DIFFICULTIES.index(state['minDifficulty']), min(DIFFICULTIES.index(state['maxDifficulty']), index))
            state['difficulty'] = DIFFICULTIES[index]
            state['reasonCode'] = 'CORRECT_STREAK' if sign > 0 else 'INCORRECT_STREAK'
        state['streak'] = 0
    return state
