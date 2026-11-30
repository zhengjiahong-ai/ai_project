"""Explicit DeepSeek Responses adapter; no retry or chat fallback."""

API_KEY = '_deepseek_api'


def payload(messages, options, *, model, temperature):
    from llm.response_observation import OPTION as OBSERVATION_OPTION
    allowed={API_KEY,'response_format','thinking','reasoning_effort','max_tokens',
        'temperature','timeout_seconds','_workflow_init_target','_workflow_representation_target','_workflow_metadata_edits','_workflow_revision_source_refs','_workflow_fit_edits','_shared_review_check_ids',
        '_shared_scoped_repair_paths', OBSERVATION_OPTION}
    if OBSERVATION_OPTION in options and options[OBSERVATION_OPTION] is not True:
        raise ValueError('Invalid HTTP observation option')
    if set(options)-allowed or options.get(API_KEY)!='responses':
        raise ValueError('Invalid Responses transport options')
    fmt=options.get('response_format')
    if (not isinstance(fmt,dict) or set(fmt)!={'type','name','schema'}
            or fmt['type']!='json_schema' or not isinstance(fmt['name'],str)
            or not fmt['name'] or not isinstance(fmt['schema'],dict)):
        raise ValueError('Invalid Responses schema format')
    if '_workflow_init_target' in options:
        target = options['_workflow_init_target']
        if target not in ('baseline', 'component'):
            raise ValueError('Invalid initialization target binding')
        names = ('workflow_init_v2_' + target,'workflow_init_v2_state_' + target,'workflow_init_v3_recipe_' + target,'workflow_init_v4_semantics_' + target)
        if '_workflow_representation_target' in options:
            names += tuple('workflow_init_representation_v'+str(v)+'_' + target for v in (1,2,3,4))
        if target not in ('baseline', 'component') or fmt['name'] not in names:
            raise ValueError('Invalid initialization target binding')
    if '_workflow_representation_target' in options:
        declared = options['_workflow_representation_target']
        kind = 'baseline' if declared == 'baseline' else 'component'
        if (not isinstance(declared,str) or not declared.strip() or len(declared)>128
                or options.get('_workflow_init_target') != kind
                or fmt['name'] not in tuple('workflow_init_representation_v'+str(v)+'_' + kind for v in (1,2,3,4))):
            raise ValueError('Invalid shared representation binding')
    if '_workflow_metadata_edits' in options:
        if options['_workflow_metadata_edits'] is not True or fmt['name'] != 'metadata_explicit_read_edits_v1':
            raise ValueError('Invalid metadata edit binding')
    if '_workflow_fit_edits' in options:
        if options['_workflow_fit_edits'] is not True or fmt['name'] not in ('metadata_explicit_fit_edits_v1','metadata_explicit_fit_edits_v2'):
            raise ValueError('Invalid fit edit binding')
    if '_workflow_revision_source_refs' in options:
        refs=options['_workflow_revision_source_refs']
        if (not isinstance(refs,list) or len(refs)>20 or any(not isinstance(x,str) or not x or len(x)>128 for x in refs)
                or len(set(refs))!=len(refs) or fmt['name']!='metadata_symbolic_results_bound_refs_v1'
                or fmt['schema'].get('properties',{}).get('sourceRefs',{}).get('const')!=refs):
            raise ValueError('Invalid metadata source binding')
    if '_shared_review_check_ids' in options:
        ids = options['_shared_review_check_ids']
        checks = fmt['schema'].get('properties', {}).get('checks', {})
        items = checks.get('items', {})
        if fmt['name'] == 'shared_experiment_review_references_v1':
            supplied = items.get('properties', {}).get('checkId', {}).get('enum')
        elif fmt['name'] == 'shared_experiment_review_bound_facts_v1':
            variants = items.get('anyOf', [])
            bindings = [variant.get('properties', {}).get('checkId', {}).get('enum') for variant in variants]
            supplied = [row[0] for row in bindings] if all(isinstance(row, list) and len(row) == 1
                                                        for row in bindings) else None
        else:
            supplied = None
        if (not isinstance(ids, list) or not ids or supplied != ids
                or checks.get('minItems') != len(ids) or checks.get('maxItems') != len(ids)):
            raise ValueError('Invalid shared review check binding')
    cap=options.get('max_tokens')
    if type(cap) is not int or cap<=0:raise ValueError('Invalid Responses output cap')
    thinking=options.get('thinking')
    effort=options.get('reasoning_effort','low')
    if thinking=={'type':'disabled'}:effort='none'
    if effort not in ('none','low','high','max'):raise ValueError('Invalid Responses effort')
    if any(not isinstance(m.get('content'),str) or m.get('role') not in ('system','user','assistant')
           for m in messages):raise ValueError('Unsupported Responses message')
    return {'model':model,'input':messages,'temperature':options.get('temperature',temperature),
        'max_output_tokens':cap,'reasoning':{'effort':effort},'text':{'format':fmt},'stream':False}


def chat_view(data):
    """Preserve message text/usage; reasoning items never become answer text."""
    if (not isinstance(data,dict) or data.get('status') not in ('completed','incomplete','failed')
            or not isinstance(data.get('output'),list)):
        raise ValueError('Invalid Responses result')
    messages=[item for item in data['output'] if isinstance(item,dict) and item.get('type')=='message']
    if (len(messages)>1 or any(not isinstance(i,dict) or i.get('type') not in ('message','reasoning')
                              for i in data['output'])):
        raise ValueError('Unexpected Responses output items')
    parts=messages[0].get('content') if messages else []
    if (not isinstance(parts,list) or any(not isinstance(p,dict) or p.get('type')!='output_text'
        or not isinstance(p.get('text'),str) for p in parts)):
        raise ValueError('Invalid Responses message text')
    content=''.join(p['text'] for p in parts)
    finish={'completed':'stop','incomplete':'length','failed':'responses_failed'}[data['status']]
    usage=data.get('usage')
    mapped=({'prompt_tokens':usage.get('input_tokens'),'completion_tokens':usage.get('output_tokens'),
        'total_tokens':usage.get('total_tokens')} if isinstance(usage,dict) else None)
    if mapped is not None:
        values=list(mapped.values())
        if (any(type(v) is not int or v<0 for v in values) or values[2]!=values[0]+values[1]):mapped=None
        elif isinstance(usage.get('input_tokens_details'), dict):
            mapped['prompt_tokens_details'] = usage['input_tokens_details']
    return {**data,'choices':[{'message':{'content':content},'finish_reason':finish}],'usage':mapped}
