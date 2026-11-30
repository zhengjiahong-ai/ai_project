"""One joint wording edit; recompile authored scope and retain no old approval."""
from copy import deepcopy
import json

from services.deep_research.answer_constraints import requested_character_limit, visible_count, normalize_conditions
from services.deep_research.scope_expression import materialize, guidance


def enabled(record):
    return (type(record.get('scopeCompactionContractVersion')) is int
            and record['scopeCompactionContractVersion'] == 1
            and type(record.get('scopeExpressionContractVersion')) is int
            and record['scopeExpressionContractVersion'] in (2,3,4,5))


def fixed_factual_points(report, audits, limit, *, output_kind, evidence, presentation_version):
    """Keep the paper facts fixed when the comparison judgment has room to shorten."""
    if not limit:
        return set()
    scoped = {audit['claimId'] for audit in audits}
    review_only = {**report, 'claims': [c if c['claimId'] not in scoped else {**c, 'text': ''}
                                      for c in report['claims']]}
    fixed_cost = visible_count(review_only, limit, output_kind, evidence, presentation_version)
    # The remaining allowance is a scheduling heuristic, not a release check.
    if limit - fixed_cost < max(32, limit // 5):
        return set()
    return {c['claimId'] for c in report['claims']} - scoped


def compact(report, audits, question, invoke, parse, *, output_kind='', evidence=(), presentation_version=0,
            fixed_claims=(),measured_guidance=False,expression_version=2,fixed_scope_first=False,invoke_fixed=None,explicit_edit_scope=False,compact_layout=False,joint_layout=False,authored_body=False,budget_guidance=False,selective_editing=False,prefer_fixed_scope=False,selective_fixed_edit=False,
            reserve_scope_budget=False, preserve_measurement_display=False, defer_length_check=False,
            preserve_overbudget_draft=False, protect_comparison_text=False,
            measured_comparison_edit=False):
    """Return revised report and matching unchecked ASTs, or reject atomically.

    All existing points, kinds, citations, obligations and table bindings remain.
    Wording of ordinary facts and scope fields shares one rendered-length budget.
    Semantics are not certified here: the normal verifier checks the new wording.
    """
    if type(authored_body) is not bool or authored_body and expression_version!=5:raise ValueError('Invalid authored compaction policy')
    if type(budget_guidance) is not bool:raise ValueError('Invalid compaction budget guidance policy')
    if type(reserve_scope_budget) is not bool:raise ValueError('Invalid reserved scope budget policy')
    if type(selective_editing) is not bool:raise ValueError('Invalid selective compaction policy')
    if type(selective_fixed_edit) is not bool or selective_fixed_edit and not (selective_editing and prefer_fixed_scope and explicit_edit_scope):
        raise ValueError('Selective fixed editing requires explicit preferred scope policy')
    if type(prefer_fixed_scope) is not bool or prefer_fixed_scope and not selective_editing:
        raise ValueError('Fixed-scope preference requires selective editing')
    if type(joint_layout) is not bool:raise ValueError('Invalid joint short layout policy')
    if type(compact_layout) is not bool:raise ValueError('Invalid compact layout policy')
    if type(explicit_edit_scope) is not bool:raise ValueError('Invalid explicit edit scope policy')
    if type(measured_guidance) is not bool:raise ValueError('Invalid compaction measurement policy')
    if type(fixed_scope_first) is not bool or invoke_fixed is not None and not callable(invoke_fixed):
        raise ValueError('Invalid fixed scope compaction policy')
    if type(expression_version) is not int or expression_version not in (2,3,4,5):
        raise ValueError('Invalid compaction expression version')
    if (not isinstance(report,dict) or not isinstance(report.get('claims'),list)
            or not isinstance(audits,list)
            or any(not isinstance(c,dict) or not isinstance(c.get('claimId'),str)
                   or not c['claimId'].strip() or not isinstance(c.get('text'),str)
                   for c in report['claims'])
            or any(not isinstance(a,dict) for a in audits)):
        return None, audits
    source = normalize_conditions(deepcopy(report))
    if any(not isinstance(c.get('conditions',{}),dict) for c in source['claims']):
        return None, audits
    original = {c['claimId']:c for c in source['claims']}
    if len(original) != len(source['claims']): return None, audits
    fixed = deepcopy(list(fixed_claims))
    if (any(not isinstance(c,dict) or not isinstance(c.get('claimId'),str)
            or not isinstance(c.get('text'),str) or c['claimId'] in original for c in fixed)
            or len({c['claimId'] for c in fixed}) != len(fixed)):
        return None, audits
    expressions = {}
    for audit in audits:
        key = audit.get('claimId')
        if key not in original or key in expressions: return None, audits
        try:
            rebuilt, _ = materialize({**original[key], 'text':'',
                                      'scopeExpression':audit.get('expression')}, expression_version)
        except (ValueError, TypeError): return None, audits
        if rebuilt != original[key] or audit.get('renderedText') != rebuilt['text']:
            return None, audits
        expressions[key] = deepcopy(audit['expression'])
    limit = requested_character_limit(question)
    deferred_original = ((source, deepcopy(audits)) if defer_length_check and preserve_overbudget_draft
                         else (None, audits))
    def count(value):
        return visible_count({**value,'claims':[*fixed,*value['claims']]},limit,output_kind,evidence,presentation_version)
    if not limit or count(source) <= limit: return source, deepcopy(audits)
    direct_edit = fixed_scope_first and (not joint_layout or prefer_fixed_scope and bool(expressions))
    if (direct_edit or reserve_scope_budget and expressions) and len(expressions) < len(original):
        preview={**source,'claims':[c if c['claimId'] in expressions else {**c,'text':'','conditions':{}}
            for c in source['claims']]}
        fixed_cost = count(preview)
        # A short boundary can stay fixed. Keep the joint editor available
        # when the boundary itself needs most of the shortening.
        reserve_directly = reserve_scope_budget and bool(expressions) and fixed_cost <= limit // 2
        if (reserve_directly if reserve_scope_budget else direct_edit) and fixed_cost+len(original)-len(expressions)<=limit:
            from services.deep_research.answer_constraints import compact_answer
            def parse_edit(raw):
                value=parse(raw)
                if (not isinstance(value,dict) or set(value)!={'claims'} or not isinstance(value['claims'],list)
                        or any(not isinstance(c,dict) or set(c)!={'claimId','text','conditions'}
                            or not isinstance(c['claimId'],str) or not c['claimId'].strip()
                            or not isinstance(c['text'],str) or not isinstance(c['conditions'],dict)
                            for c in value['claims'])):
                    return None
                return value
            full={**source,'claims':[*fixed,*source['claims']]}
            edited=compact_answer(full,question,invoke_fixed or invoke,parse_edit,output_kind=output_kind,
                evidence=evidence,preserve_claims=True,presentation_version=presentation_version,
                preserve_measurement_display=preserve_measurement_display,
                defer_length_check=defer_length_check,
                fixed_claim_ids=[*expressions,*[c['claimId'] for c in fixed]],
                explicit_edit_scope=explicit_edit_scope or reserve_directly,compact_layout=compact_layout,
                **({'measured_edit_budget':True,'preserve_answers':True} if reserve_directly else {}),
                **({'selective_fixed_edit':True} if selective_fixed_edit or reserve_directly else {}))
            if edited is None:
                return deferred_original
            result={**source,'claims':[c for c in edited['claims'] if c['claimId'] in original]}
            if (any(not isinstance(c.get('text'),str) or not c['text'].strip() for c in result['claims'])
                    or (not defer_length_check and count(result)>limit)):return None,audits
            return result,[{**deepcopy(a),'verification':'unchecked'} for a in audits]
    from services.deep_research.comparison_measurement_display import COMPACTION_GUIDANCE, fixed_conditions, restore_conditions
    measurements = fixed_conditions(source['claims'], evidence) if preserve_measurement_display else {}
    overhead = count({**source,'claims':[{**c,'text':'','conditions':measurements.get(c['claimId'], {})}
                                         for c in source['claims']]})
    available = limit - overhead
    if available <= 0:
        # The original claims still need factual review, and publication will
        # enforce the cap even when no safe wording edit can be attempted.
        return deferred_original
    from services.deep_research.table_bindings import bound_table_context
    inputs = [{
        'claimId':key,'text':'' if key in expressions else c['text'],
        'conditions':{} if key in expressions else c.get('conditions',{}),
        'scopeExpression':expressions.get(key),
        'requiredTableContext':bound_table_context(c,evidence),
    } for key,c in original.items()]
    prompt = f'''Compress ALL answer points together in Chinese. Human question: {question}
The complete rendered answer must fit {limit} characters; headings/notices use
{overhead}, leaving {available} for text, conditions and compiled scope statements.
Share that allowance across ordinary facts AND scope statements. Do not preserve
a long scope statement at the expense of the answer. Do not add facts or delete,
merge or add points. Preserve every input claimId exactly once in input order.
Return ONLY {{"claims":[{{"claimId":"original ID","text":"...","conditions":{{}},
"scopeExpression":null}}]}}. These are the only four fields per row.
Ordinary points keep scopeExpression=null. Retain necessary labels, conditions,
method/group/metric/value identity from requiredTableContext when retaining numbers.
Scope points keep text="", conditions={{}} and a scopeExpression object. Shorten
its authored field wording, keeping the same observation and boundary counts,
quantifiers, actual domains, subjects, comparators and predicates. Do not replace
the question's criterion with a stronger and easier-to-reject guarantee. Do not
convert an epistemic boundary into a negative result or missing-experiment claim.
The service compiles each observation as subject，attribute=value under
所引来源报告的评估设置包括： and each boundary as
这些引用不足以证明：在范围「domain」内的所有情形中/至少一种情形中，subject相对于comparator，predicate。
These prefixes, punctuation and all field strings consume the shared allowance.
No old evidence verdict is retained: all new wording will be independently checked.
''' + guidance(expression_version)
    if expression_version in (3,4,5):
        prompt=prompt.replace('''The service compiles each observation as subject，attribute=value under
所引来源报告的评估设置包括： and each boundary as
这些引用不足以证明：在范围「domain」内的所有情形中/至少一种情形中，subject相对于comparator，predicate。''',
'''The service groups observations with the same subject as 已报告设置：subject（attribute：value；…）。
All boundaries render as 尚不能据此确认subject相对comparator的“predicate”在domain中普遍成立。
Existential boundaries render as 尚不能据此确认在domain中存在subject相对comparator“predicate”的情形。''')
    if expression_version==5:
        prompt=prompt.replace('All boundaries render as','Quantified universal boundaries render as')
        prompt+='\nEvidence-sufficiency boundaries render as 当前引用不足以比较subjects的quantity。 Keep their exact type, subjects and quantity; they are frozen comparison scope, not wording choices.\n'
    if authored_body:
        from services.deep_research.authored_body import GUIDANCE as body_guidance,scope_guidance as body_scope_guidance
        from services.deep_research.compaction_editing import HEADER,REPLACEMENT
        content_rule=REPLACEMENT if selective_editing else HEADER
        prompt=f'''Compress ALL existing points together in Chinese. Human question: {question}
Complete compiled answer must fit {limit} characters; fixed headings/points use {overhead}.
Return ONLY {{"claims":[{{"claimId":"original ID","body":{{"prose":{{"text":"...","conditions":{{}}}}}}}}]}}.
Each response row has exactly claimId and body. Keep each original ID once in input order.
{content_rule}
existing scope points use body.boundary. Preserve observation/boundary counts and quantifiers,
actual domains/subjects/comparators/predicates. For comparison_evidence keep exact type,
subjects and quantity. Shorten words, not requested scope, judgements or necessary conditions.
When retaining numbers preserve the baseline/group/metric/value identity from requiredTableContext.
No previous wording or metadata approves the edit; all compiled wording is independently checked.
'''+body_guidance+'\n'+body_scope_guidance(expression_version)
    if compact_layout:
        from services.deep_research.short_factual_layout import PROSE_GUIDANCE as GUIDANCE
        prompt+='\n'+GUIDANCE
    if measured_guidance:
        prompt+='\nCurrent complete rendered length: '+str(count(source))+'''. Rewrite substantially;
copying the input unchanged cannot fit. Character counts include Latin letters,
digits, punctuation and every compiled scope field, not only Chinese characters.
You may omit incidental numeric examples while retaining each requested point,
its actual judgement and necessary scientific conditions. If a number remains,
retain its exact baseline/group/metric/value identity. Do not shorten by deleting
requested points or by replacing the scientific predicate with a weaker one.
Use concise names consistently; the complete revised scope will be independently
checked against the original sources. No approval is inherited from this edit.
'''
    if budget_guidance:
        from services.deep_research.compaction_budget import guidance as publication_budget
        prompt+=publication_budget(source,set(expressions),count,limit)
    if measured_comparison_edit:
        from services.deep_research.compaction_budget import comparison_guidance
        prompt += comparison_guidance(source, set(expressions), count, limit)
    if selective_editing:
        from services.deep_research.compaction_editing import GUIDANCE as editing_permissions
        prompt+='\n'+editing_permissions
    if measurements:
        prompt += '\n' + COMPACTION_GUIDANCE
    prompt+='\nInput:\n'+json.dumps(inputs,ensure_ascii=False,separators=(',',':'))
    if fixed:
        prompt += '\nAlready accepted points are fixed outside this request; their full text and layout are included in overhead. Never return or rewrite them.\n'
    response = invoke(prompt)
    if response.get('finishReason',response.get('finish_reason')) == 'length': return None, audits
    value = parse(response.get('content',''))
    if not isinstance(value,dict) or set(value) != {'claims'} or not isinstance(value['claims'],list):
        return None, audits
    rows = value['claims']
    if authored_body:
        from services.deep_research.authored_body import decode
        if any(not isinstance(row,dict) or set(row)!={'claimId','body'} or row.get('claimId') not in original for row in rows):return None,audits
        try:
            rows=[{k:v for k,v in decode({**row,'kind':original[row['claimId']]['kind']}).items() if k!='kind'} for row in rows]
        except ValueError:return None,audits
    if (any(not isinstance(c,dict) or set(c) != {'claimId','text','conditions','scopeExpression'} for c in rows)
            or [c['claimId'] for c in rows] != list(original)): return None, audits
    revised, new_audits = [], []
    for row in rows:
        key = row['claimId']; old = expressions.get(key); expr = row['scopeExpression']
        if old is None and expr is not None: return None, audits
        if old is not None:
            if not isinstance(expr,dict) or set(expr) != set(old): return None, audits
            if any(not isinstance(expr[name],list) or len(expr[name]) != len(old[name]) for name in old):
                return None, audits
            for new,before in zip(expr['notEstablished'],old['notEstablished']):
                if expression_version==5 and before.get('type')=='comparison_evidence':
                    if new!=before:return None, audits
                elif not isinstance(new,dict) or new.get('quantifier')!=before['quantifier']:
                    return None, audits
        if not isinstance(row['text'],str) or not isinstance(row['conditions'],dict): return None, audits
        if (protect_comparison_text and old is None and len(original[key]['text'].strip()) >= 12
                and len(row['text'].strip()) < 4):
            return deferred_original
        try:
            if key in measurements:
                row = {**row, 'conditions': restore_conditions(row['conditions'], measurements[key])}
            claim,audit = materialize({**original[key],**row},expression_version)
        except (ValueError,TypeError): return None, audits
        if not claim['text'].strip(): return None, audits
        revised.append(claim)
        if audit: new_audits.append(audit)
    result = {**source,'claims':revised}
    if measured_comparison_edit and count(result) >= count(source):
        return deferred_original
    return (result,new_audits) if defer_length_check or count(result) <= limit else (None,audits)
