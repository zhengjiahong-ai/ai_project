"""Resolve shared-plan references before applying the canonical plan checks."""

from collections import defaultdict
from copy import deepcopy
from itertools import islice

from jsonschema import Draft202012Validator

from services.deep_research.shared_experiment_plan import GROUPS, _array, _object, schema, validate


def wire_schema(profile=3, *, derive_pairing=False, derive_analysis=False, evaluation_prepare=False):
    wire = schema(3 if profile == 8 else 2 if profile in (4, 6, 7) else 1, evaluation_prepare=evaluation_prepare)
    if profile == 8 and derive_pairing:
        pairing = wire['properties']['pairing']
        for name in ('sharedStateIds', 'cloneStepIds'):
            del pairing['properties'][name]
            pairing['required'].remove(name)
    if profile == 8 and derive_analysis:
        analysis = wire['properties']['analysis']
        del analysis['properties']['metricIds']
        analysis['required'].remove('metricIds')
    states = wire['properties']['states']['items']['properties']
    input_source = states['source']
    input_source['properties']['kind'] = {'const': 'input'}
    step = wire['properties']['steps']['items']
    steps = step['properties']
    operation = steps['operation']
    steps['operation'] = {'anyOf': [operation, {'type': 'null'}]}
    if profile in (7, 8):
        step.update({
            'if': {'properties': {'kind': {'const': 'intervene'}}},
            'then': {'properties': {'operation': {'type': 'null'}, 'groups': {'const': []},
                                    'scope': {'const': 'arm'}, 'factor': steps['factor']['anyOf'][1]}},
            'else': {'properties': {'operation': {'type': 'object'}, 'factor': {'type': 'null'}}},
        })
    if profile == 3:
        states['source'] = {'anyOf': [input_source, {'type': 'null'}]}
        return wire

    owned = {key: value for key, value in states.items() if key not in ('scope', 'groups', 'source')}
    wire['properties']['states']['items'] = _object({**owned, 'source': input_source})
    wire['properties']['states']['minItems'] = 0
    steps['creates'] = _array(_object(owned))
    del steps['metricIds']
    wire['properties']['steps']['items']['required'].remove('metricIds')
    metric = wire['properties']['metrics']['items']
    metric['properties']['measureOnSteps'] = _array(states['id'], minimum=1, unique=True)
    metric['required'].append('measureOnSteps')
    if profile in (6, 7, 8):
        root = wire['properties']
        del root['states']
        wire['required'].remove('states')
        data = root['data']
        inputs = data['properties'].pop('inputs')
        asset = inputs['items']['properties']
        del asset['availability']
        data['required'].remove('inputs')
        data['properties'].update(
            providedInputs=_array(_object({**asset, 'initialStates': _array(_object(owned))}),
                                  maximum=inputs['maxItems']),
            inputsToPrepare=_array(_object(asset), maximum=inputs['maxItems']),
        )
        data['required'].extend(('providedInputs', 'inputsToPrepare'))
    return wire


def partition_state_references(wire, *, require_evaluation_budget=False, require_clone_outputs=False):
    """Give constrained decoding separate reference types for training and held-out states."""
    defs = wire['$defs']
    defs['trainingStateId'] = {'type': 'string', 'pattern': r'^T_[A-Za-z0-9_-]{1,46}$'}
    defs['heldOutStateId'] = {'type': 'string', 'pattern': r'^E_[A-Za-z0-9_-]{1,46}$'}

    def ref(name):
        return {'$ref': f'#/$defs/{name}'}

    root = wire['properties']
    row = root['steps']['items']['properties']
    defs['operation'] = row['operation']['anyOf'][0]
    row['operation']['anyOf'][0] = ref('operation')
    factor = root['factors']['items']['properties']
    for name in ('offOperation', 'onOperation'):
        factor[name] = ref('operation')
    for name, key in (('stepOperation', 'operation'), ('stepFactor', 'factor'), ('stepGroups', 'groups')):
        defs[name] = row[key]
        row[key] = ref(name)
    created = row['creates']['items']['properties']
    for label, id_type in (('trainingStates', 'trainingStateId'), ('heldOutStates', 'heldOutStateId')):
        defs[label] = {**row['creates'], 'items': _object({**created, 'id': ref(id_type)})}
    defs['trainingReads'] = {**row['reads'], 'items': ref('trainingStateId')}
    defs['allStateReads'] = {**row['reads'], 'items': {'anyOf': [ref('trainingStateId'), ref('heldOutStateId')]}}
    initial = root['data']['properties']['providedInputs']['items']['properties']
    initial['initialStates'] = ref('trainingStates')
    if require_clone_outputs:
        defs['trainingState'] = defs['trainingStates']['items']
        defs['trainingStates']['items'] = ref('trainingState')
        defs['stepInputs'] = row['inputIds']
        row['inputIds'] = ref('stepInputs')
    fields_by_name = {name: value for name, value in row.items() if name != 'dataUse'}
    empty_states = {**row['reads'], 'maxItems': 0}

    def step(data_use, **fields):
        return _object({'dataUse': {'enum': data_use}, **fields_by_name, **fields})

    variants = [
        step(['training', 'none'], reads=ref('trainingReads'), creates=ref('trainingStates'),
             updates=ref('trainingReads')),
    ]
    if require_clone_outputs:
        variants[0]['properties']['kind'] = {'enum': ['prepare', 'intervene', 'fit', 'measure']}
        defs['emptyStepList'] = empty_states
        variants.append(step(
            ['none'], kind={'enum': ['clone']}, scope={'enum': ['arm']},
            reads={**defs['trainingReads'], 'minItems': 1},
            creates={**defs['trainingStates'], 'minItems': 1}, updates=ref('emptyStepList'),
        ))
    if require_evaluation_budget:
        defs['emptyStepList'] = empty_states
        variants.extend([
            step(['evaluation_prepare'], kind={'enum': ['prepare']}, scope={'enum': ['shared']},
                 reads=ref('allStateReads'), creates=ref('heldOutStates'), updates=ref('emptyStepList'),
                 budgetId=ref('id')),
            step(['evaluation'], kind={'enum': ['measure']}, reads=ref('allStateReads'),
                 creates=ref('emptyStepList'), updates=ref('emptyStepList')),
        ])
    else:
        variants.append(step(['evaluation_prepare', 'evaluation'], kind={'enum': ['prepare', 'measure']},
                             reads=ref('allStateReads'), creates=ref('heldOutStates'), updates=empty_states))
    root['steps']['items'] = {'anyOf': variants}


def _expand_asset_catalog(proposal):
    data = proposal['data']
    proposal['states'] = []
    data['inputs'] = []
    for entry in data.pop('providedInputs'):
        for state in entry.pop('initialStates'):
            proposal['states'].append({**state, 'source': {'kind': 'input', 'id': entry['id']}})
        data['inputs'].append({**entry, 'availability': 'provided'})
    for entry in data.pop('inputsToPrepare'):
        data['inputs'].append({**entry, 'availability': 'prepare'})


def _expand_owned_states(proposal, issues):
    """Keep both the original input IDs and the actual creator for local review."""
    for state in proposal['states']:
        state.update(scope='shared', groups=[])

    steps = {step['id']: step for step in proposal['steps']}
    for index, step in enumerate(proposal['steps']):
        definitions = step['creates']
        step['creates'] = [state['id'] for state in definitions]
        step['metricIds'] = []
        for state in definitions:
            proposal['states'].append({
                **state, 'scope': step['scope'], 'groups': list(step['groups']),
                'source': {'kind': 'step', 'id': step['id']},
            })
        if step['kind'] == 'measure' and (step['creates'] or step['updates']):
            issues.append({'code': 'plan.measurement_mutation', 'path': f'/steps/{index}'})

    for index, metric in enumerate(proposal['metrics']):
        for step_id in metric.pop('measureOnSteps'):
            step = steps.get(step_id)
            if step is None or step['kind'] != 'measure':
                issues.append({'code': 'plan.measurement_reference', 'path': f'/metrics/{index}/measureOnSteps'})
                continue
            step['metricIds'].append(metric['id'])


def _separate_fit_observations(proposal):
    """Resolve a fit's newly captured observation, which is an output of that fit."""
    steps = proposal['steps']
    creators = {state_id: [index for index, step in enumerate(steps) if state_id in step['creates']]
                for metric in proposal['metrics'] for capture in metric['fitMemoryCaptures']
                for state_id in (capture['recordStateId'],)}
    interventions = [(index, step) for index, step in enumerate(steps) if step['kind'] == 'intervene']
    for metric in proposal['metrics']:
        for capture in metric['fitMemoryCaptures']:
            state_id = capture['recordStateId']
            owners = creators[state_id]
            if len(owners) != 1:
                continue
            index, = owners
            fit = steps[index]
            if (fit['id'] != capture['stepId'] or fit['kind'] != 'fit'
                    or state_id in fit['reads']
                    or any(position >= index or state_id in step['reads'] or state_id in step['updates']
                           for position, step in interventions)):
                continue
            fit['updates'] = [sid for sid in fit['updates'] if sid != state_id]
            for factor in proposal['factors']:
                factor['affectedStateIds'] = [sid for sid in factor['affectedStateIds'] if sid != state_id]


def _derive_pairing(proposal):
    """Use the actual clone reads as the shared starting state."""
    clones = [step for step in proposal['steps'] if step['kind'] == 'clone' and step['scope'] == 'arm']
    declared = {state['id'] for state in proposal['states'] if state['scope'] == 'shared'}
    shared = declared.intersection(*(step['reads'] for step in clones)) if clones else set()
    proposal['pairing'].update(sharedStateIds=sorted(shared), cloneStepIds=[step['id'] for step in clones])


def _derive_clone_scope(steps):
    """Recover a sole clone's per-arm scope from its downstream consumers."""
    clones = [step for step in steps if step['kind'] == 'clone']
    if len(clones) != 1:
        return
    clone, = clones
    if (clone['scope'] != 'shared' or clone['groups'] or clone['budgetId'] is not None
            or clone['dataUse'] != 'none' or clone['updates'] or not clone['creates']):
        return
    outputs = {state['id']: set() for state in clone['creates']}
    for step in steps:
        used = outputs.keys() & set(step['reads'] + step['updates'])
        if used and step['scope'] != 'arm':
            return
        for state_id in used:
            outputs[state_id].update(step['groups'])
    if all(arms == set(GROUPS) for arms in outputs.values()):
        clone.update(scope='arm', groups=list(GROUPS))


def _combine_equal_fit_budgets(proposal):
    """Use one per-arm cap for four explicitly identical singleton caps."""
    budgets = proposal['budgets']
    if len({row['id'] for row in budgets}) != len(budgets):
        return []
    by_rule = defaultdict(list)
    for row in budgets:
        if len(row['groups']) != 1 or type(row['cap']) is not int:
            continue
        if (row['scope'], row['matching'], row['allocation'], row['unit']) == (
                'arm', 'equal', 'single', 'optimizer_steps'):
            by_rule[row['cap'], row['stopRule']].append(row)
    uses = defaultdict(list)
    for step in proposal['steps']:
        uses[step['budgetId']].append(step)

    removed = set()
    edits = []
    for rows in by_rule.values():
        if len(rows) != len(GROUPS) or {row['groups'][0] for row in rows} != set(GROUPS):
            continue
        if any(
            [(step['kind'], step['scope'], step['dataUse'], step['groups']) for step in uses[row['id']]]
            != [('fit', 'arm', 'training', row['groups'])]
            for row in rows
        ):
            continue
        canonical, *redundant = rows
        canonical['groups'] = list(GROUPS)
        for row in redundant:
            uses[row['id']][0]['budgetId'] = canonical['id']
        redundant_ids = [row['id'] for row in redundant]
        removed.update(redundant_ids)
        edits.append({'budgetId': canonical['id'], 'mergedBudgetIds': redundant_ids})
    if removed:
        proposal['budgets'] = [row for row in budgets if row['id'] not in removed]
    return edits


def compile_plan(value, evidence_ids, *, required_domains=(), profile=3, fit_observation_outputs=False,
                 derive_pairing=False, derive_analysis=False, evaluation_prepare=False, count_unique_operations=False,
                 derive_clone_scope=False, shared_prefit_window=False, shared_preparation_completion=False,
                 equal_fit_budget_edits=None):
    errors = Draft202012Validator(wire_schema(profile, derive_pairing=derive_pairing,
                                             derive_analysis=derive_analysis,
                                             evaluation_prepare=evaluation_prepare)).iter_errors(value)
    issues = [
        {'code': 'plan.wire_schema', 'path': '/' + '/'.join(map(str, error.absolute_path))}
        for error in islice(errors, 64)
    ]
    if issues:
        return None, issues

    proposal = deepcopy(value)
    if profile == 8 and equal_fit_budget_edits is not None:
        equal_fit_budget_edits.extend(_combine_equal_fit_budgets(proposal))
    if profile == 8 and derive_analysis:
        # Shared work runs once before cloning. An explicit listing of all
        # four arms repeats its scope. Subsets still fail canonical validation.
        groups = set(GROUPS)
        for collection in ('steps', 'budgets'):
            for row in proposal[collection]:
                if row['scope'] == 'shared' and len(row['groups']) == len(groups) and set(row['groups']) == groups:
                    row['groups'] = []
        proposal['analysis']['metricIds'] = [metric['id'] for metric in proposal['metrics']]
    if profile in (6, 7, 8):
        _expand_asset_catalog(proposal)
    if profile in (7, 8):
        for step in proposal['steps']:
            if step['kind'] == 'intervene':
                factor = step['factor']
                axis = 0 if factor['id'] == 'A' else 1
                step['groups'] = [group for group in GROUPS if int(group[axis]) == factor['level']]
    if profile == 8 and derive_pairing and derive_clone_scope:
        _derive_clone_scope(proposal['steps'])
    if profile in (4, 6, 7, 8):
        _expand_owned_states(proposal, issues)
    if profile == 8 and derive_pairing:
        _derive_pairing(proposal)
    if profile == 8 and fit_observation_outputs:
        _separate_fit_observations(proposal)
    factors = {row['id']: row for row in proposal['factors']}
    provided_inputs = {row['id'] for row in proposal['data']['inputs'] if row['availability'] == 'provided'}
    creators = {}
    for step in proposal['steps']:
        for state_id in step['creates']:
            creators.setdefault(state_id, []).append(step['id'])

    for index, state in enumerate(proposal['states']):
        owners = creators.get(state['id'], [])
        path = f'/states/{index}/source'
        if state['source'] is None:
            if len(owners) == 1:
                state['source'] = {'kind': 'step', 'id': owners[0]}
            else:
                issues.append({'code': 'plan.state_creator_reference', 'path': path})
        elif state['source']['kind'] == 'input':
            if owners:
                issues.append({'code': 'plan.state_input_also_created', 'path': path})
            elif state['source']['id'] not in provided_inputs:
                issues.append({'code': 'plan.state_input_unavailable', 'path': path})

    for index, step in enumerate(proposal['steps']):
        path = f'/steps/{index}'
        if step['kind'] != 'intervene':
            if step['operation'] is None:
                issues.append({'code': 'plan.operation_required', 'path': path + '/operation'})
            continue
        if step['operation'] is not None:
            issues.append({'code': 'plan.intervention_operation_reference', 'path': path + '/operation'})
            continue
        selection = step['factor']
        if selection is None or set(factors) != {'A', 'B'}:
            issues.append({'code': 'plan.intervention_factor_reference', 'path': path + '/factor'})
            continue
        level = 'onOperation' if selection['level'] else 'offOperation'
        step['operation'] = deepcopy(factors[selection['id']][level])

    if issues:
        return None, issues
    issues = validate(proposal, evidence_ids, required_domains=required_domains,
                      count_unique_operations=count_unique_operations, shared_prefit_window=shared_prefit_window,
                      shared_preparation_completion=shared_preparation_completion)
    return (None if issues else proposal), issues
