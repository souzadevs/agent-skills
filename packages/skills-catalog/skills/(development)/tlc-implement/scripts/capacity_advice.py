"""Informative capacity advice from a validated dispatch snapshot; no side effects.

remaining_sessions is the budget for NEW sessions, including decision.dispatch.
Pool supply is evidence about this snapshot only, never a promise of availability.
"""
from collections import Counter


def advice(plan, state, decision, remaining_sessions):
    """Describe useful extra codex-exec slots without authorizing or launching them.

    Inputs plan/state/decision must describe the same call to dispatch.decide.
    Running plan sessions already consume shared and physical pool capacity.
    """
    if type(remaining_sessions) is not int or remaining_sessions < 0:
        raise ValueError('remaining_sessions must be an integer >= 0')
    dispatched = set(decision['dispatch'])
    waiting = [fid for fid in decision['ready'] if fid not in dispatched]
    fronts = {front['id']: front for front in plan['fronts']}
    eligible = [fid for fid in waiting
                if state.get('fronts', {}).get(fid, {}).get('pool') in (None, 'codex-exec')]
    capacity = decision['capacity']
    pool = state['pools']['codex-exec']
    supply = capacity['remaining_by_pool']['codex-exec']
    budget = max(0, remaining_sessions - len(dispatched))
    useful = min(len(eligible), budget)
    physical_extra = max(0, useful - supply)
    suggested = min(useful, supply)
    if not waiting:
        reason = 'dependencies_only' if decision['blocked'] else 'no_ready_waiting'
    elif not eligible:
        reason = 'no_codex_exec_work'
    elif not budget:
        reason = 'session_budget_exhausted'
    elif pool['capacity'] == 0:
        reason = 'no_backend_capacity'
        suggested = 0
    elif pool['occupied']:
        reason = 'external_capacity_occupied'
        suggested = 0
    elif not supply:
        reason = 'physical_slots_required'
    else:
        reason = 'useful_ready_work'
    ids = eligible[:suggested]
    counts = Counter(fronts[fid].get('route', {}).get('model') or 'unspecified' for fid in ids)
    # When the only evidence is the configured ceiling, report latent demand
    # separately. A proposed experiment is never treated as observed capacity.
    candidates = eligible[:useful] if pool['capacity'] and not pool['occupied'] else []
    trial = capacity['running'] + len(dispatched) + len(candidates)
    trial_counts = Counter(fronts[fid].get('route', {}).get('model') or 'unspecified'
                           for fid in candidates)
    return {
        'informational_only': True,
        'backend': 'codex-exec',
        'snapshot_only': True,
        'availability_confirmed': False,
        'ready_waiting': {'count': len(waiting), 'ids': waiting},
        'blocked': {'count': len(decision['blocked']), 'ids': list(decision['blocked'])},
        'running': capacity['running'],
        'current_ceiling': capacity['shared_budget'],
        'approved_plan_ceiling': plan['capacity'],
        'remaining_sessions': remaining_sessions,
        'extra_session_budget': budget,
        'known_free_slots_snapshot': supply,
        'external_occupied': pool['occupied'],
        'suggested_extra_slots': suggested,
        'trial_ceiling': trial if trial > capacity['shared_budget'] else None,
        'trial_models': dict(sorted(trial_counts.items())),
        'requires_ceiling_change': (capacity['running'] + len(dispatched) + suggested
                                    > capacity['shared_budget']),
        'suggested_fronts': ids,
        'physical_extra_slots_needed': physical_extra,
        'reason': reason,
        'extra_models': [{'model': model, 'count': count}
                         for model, count in sorted(counts.items())],
    }
