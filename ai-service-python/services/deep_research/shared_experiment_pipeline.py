"""Opt-in graph adapter, preserving the shared definition and all failed attempts."""
from copy import deepcopy
import re

from services.deep_research.contracts import DeepResearchError,digest
from services.deep_research.metric_scope import SHARED_SCOPE_MARKER

PROSPECTIVE_CONTEXT_MARKER = 'sharedExperimentProspectiveAnalysisContextVersion'
_ANALYSIS = re.compile(r'主效应|差中差|交互假设|\b(?:main effects?|difference[- ]in[- ]differences|interaction hypothesis)\b', re.I)
_PROSPECTIVE = re.compile(r'定义|预先规定|预注册|预设|拟议|\b(?:defin\w*|prespecif\w*|pre[- ]register\w*|prospective)\b', re.I)
_SOURCE_FACT = re.compile(r'原文|论文|文献|来源|作者|引用|报告|实测|观测|表\s*\d'
                          r'|\b(?:papers?|authors?|reported|observed|cited|sources?|table\s*\d)\b', re.I)


def _analysis_background(bundle, obligations):
    """A requested statistical decision remains a requirement, not a literature finding."""
    requirement = bundle.get('requirement') or ''
    return (obligations.get(bundle.get('obligationId'), {}).get('purpose') == 'supporting_research'
            and not any(bundle.get(key) for key in
                        ('literalQuotesSufficient', 'requiredContextByEvidenceId', 'navigationRole'))
            and bool(_ANALYSIS.search(requirement) and _PROSPECTIVE.search(requirement))
            and not _SOURCE_FACT.search(requirement))


def _save(update,rid,key):
    def save(value):
        update(rid,lambda r:{**r,'state':{**r.get('state',{}),key:deepcopy(value)}},expected_revision=None)
    return save


def synthesize(record,rows,aliases,sources,tables,bundles,update,invoke):
    from services.deep_research.shared_experiment_generation import prepare,instructions,NODE,MAX_INPUT
    from services.deep_research.shared_strings import input_text
    from services.deep_research.planning_transport import overhead_bytes
    from services.deep_research.synthesis_evidence import fit_premises
    from services.deep_research.design_drafting import synthesis_obligations
    from services.deep_research.request_context import effective_question
    rid=record['runId']; reverse={v:k for k,v in aliases.items()}
    wire_bundles=[{**b,'evidenceIds':[reverse.get(e,e) for e in b['evidenceIds']]} for b in bundles]
    plan = record['state'].get('plan', [])
    required_bundles, optional_bundles = wire_bundles, []
    if record.get(PROSPECTIVE_CONTEXT_MARKER) == 1:
        obligations = {o['obligationId']: o for item in plan for o in item.get('obligations', ())}
        required_bundles = []
        for bundle in wire_bundles:
            if _analysis_background(bundle, obligations):
                optional_bundles.append(bundle['evidenceIds'])
            else:
                required_bundles.append(bundle)
    required={e for b in required_bundles for e in b['evidenceIds']}
    requirements=synthesis_obligations(plan)
    domains = set()
    for metric in record['state'].get('metricDomains') or []:
        if isinstance(metric, dict):
            metric = metric.get('domain')
        elif record.get(SHARED_SCOPE_MARKER) != 1:
            continue
        if isinstance(metric, str) and metric in {'quality', 'storage', 'speed', 'memory'}:
            domains.add(metric)
    def data_for(selected):
        tids={row['tableDataRef'] for row in selected if row.get('tableDataRef')}
        return {'question':effective_question(record),'requirements':requirements,'sources':sources,
                'evidence':selected,'tables':{k:v for k,v in tables.items() if k in tids}}
    def render(selected):return instructions(record, required_domains=domains)+input_text(data_for(selected))
    # Preserve complete selected contexts; optional quotes cannot displace a
    # necessary context. Self-contained literal bundles can omit surrounding
    # text unless another required bundle depends on the same row.
    quote_only={e for b in wire_bundles if b.get('literalQuotesSufficient') for e in b['evidenceIds']}
    quote_only.difference_update(e for b in wire_bundles if not b.get('literalQuotesSufficient') for e in b['evidenceIds'])
    _,selected,missing=fit_premises(rows,render,required_bundles,max_bytes=MAX_INPUT-overhead_bytes(record,NODE),
                                    required_contexts={row['evidenceId']:row.get('sourceContext',{}) for row in rows
                                                       if row['evidenceId'] not in quote_only},
                                    optional_bundles=optional_bundles)
    if missing or not selected:
        return {'error_code':'synthesis_evidence_capacity'}
    selected_aliases={row['evidenceId']:aliases[row['evidenceId']] for row in selected}
    snapshot={'data':data_for(selected),'aliases':selected_aliases,'requiredDomains':sorted(domains)}
    prior=record['state'].get('sharedExperimentInput')
    if prior is not None and digest(prior)!=digest(snapshot):
        raise DeepResearchError('invalid_shared_experiment_input','已保存共享方案材料或目标已改变，不能重发。')
    _save(update,rid,'sharedExperimentInput')(snapshot)
    _save(update,rid,'sharedExperimentMaterialAllocation')({
        'requiredEvidenceIds':[aliases[e] for e in sorted(required)],
        'suppliedEvidenceIds':list(selected_aliases.values()),
        'optionalEvidenceIdsRetainedInRun':[aliases[row['evidenceId']] for row in rows if row['evidenceId'] not in selected_aliases],
        **({'prospectiveContextBundles': [[aliases[e] for e in group] for group in optional_bundles]}
           if optional_bundles else {}),
        'allFrozenPremiseBundlesRetained':not missing,'scientificApproval':False})
    record=update(rid,lambda r:r,expected_revision=None)
    result=prepare(record,snapshot['data'],snapshot['aliases'],required_domains=snapshot['requiredDomains'],
        invoke=lambda node,prompt,opts:invoke(rid,node,prompt,opts,use_reserve=True),
        checkpoint=_save(update,rid,'sharedExperimentGeneration'))
    if result is None:return {'error_code':'budget_exhausted'}
    version='report_'+rid+'_shared_'+result['bindingDigest'][:16]
    update(rid,lambda r:{**r,'state':{**r['state'],'reportVersionId':version}},expected_revision=None)
    return {'report_version_id':version}


def verify(record,update,invoke):
    from services.deep_research.shared_experiment_review import prepare as science,review_slot
    from services.deep_research.shared_experiment_answer import prepare as answer,slot as answer_slot,claim_for
    from services.deep_research.shared_experiment_revision import prepare as repair
    from services.deep_research.tools import TrackedLLMInvoker
    rid=record['runId']; snapshot=record['state']['sharedExperimentInput']; data=snapshot['data'];aliases=snapshot['aliases']
    def current():return update(rid,lambda r:r,expected_revision=None)
    def run_science():
        r=current()
        return science(r,data,aliases,required_domains=snapshot['requiredDomains'],
            invoke=lambda node,prompt,opts:invoke(rid,node,prompt,opts,use_reserve=True),
            checkpoint=_save(update,rid,review_slot(r)),
            can_count_input=isinstance(invoke,TrackedLLMInvoker) and invoke.supports_counted_experiment_review(r))
    def run_answer():
        r=current();return answer(r,data,aliases,invoke=invoke,checkpoint=_save(update,rid,answer_slot(r)))
    reviewed=run_science(); release=None
    if reviewed.get('assessment',{}).get('complete'): release=run_answer()
    eligible=(reviewed['status']=='not_started_precheck' or reviewed.get('assessment',{}).get('valid') is True
              and reviewed['assessment']['complete'] is False or bool(reviewed.get('verifiedPrefixFindings'))
              or release is not None and release['repairEligible'])
    if eligible and 'sharedExperimentRevision' not in current()['state']:
        revised=repair(current(),data,aliases,required_domains=snapshot['requiredDomains'],
            invoke=lambda node,prompt,opts:invoke(rid,node,prompt,opts,use_reserve=True),
            checkpoint=_save(update,rid,'sharedExperimentRevision'))
        if revised['status']=='awaiting_scientific_review':
            reviewed=run_science();release=run_answer() if reviewed.get('assessment',{}).get('complete') else None
        else:release=None
    complete=release is not None and release['complete'] is True
    certificate={'complete':complete,'repairAttempted':'sharedExperimentRevision' in current()['state']}
    if complete:
        certificate.update(candidateDigest=release['candidate']['candidateDigest'],certificateDigest=release['certificateDigest'])
        claims=[claim_for(release['candidate'])];version='report_'+rid+'_shared_'+release['candidate']['candidateDigest'][:16]
    else:
        if prefix := reviewed.get('verifiedPrefixFindings'):
            certificate['incompleteReview'] = {
                'identifiedChecks': len(prefix['checks']), 'uncheckedChecks': len(prefix['uncheckedIds']),
            }
        claims=[];version='report_'+rid+'_shared_incomplete'
    update(rid,lambda r:{**r,'state':{**r['state'],'sharedExperimentRelease':certificate,'reportVersionId':version}},expected_revision=None)
    return {'claim_ids':[c['claimId'] for c in claims],'report_version_id':version}


def publish(record,state,update,publish,scope_validator):
    from services.deep_research.shared_experiment_answer import validated_saved,claim_for
    from services.deep_research.reporting import render_report
    rid=record['runId']; release=record['state'].get('sharedExperimentRelease',{})
    if scope_validator is None:raise DeepResearchError('scope_revoked','发布前缺少材料范围确认。')
    check_run=getattr(scope_validator,'validate_run',None)
    if callable(check_run):
        allowed=check_run(rid) and all(scope_validator(rid,m['materialId']) for m in record.get('materials',[]))
    else:
        materials=record.get('materials',[])
        allowed=all(scope_validator(rid,m['materialId']) for m in materials) if materials else scope_validator(rid,'')
    if not allowed:raise DeepResearchError('scope_revoked','任务或材料范围已改变，不能发布。')
    claims=[];gaps=[];outcome='inconclusive'
    if release.get('complete') is True:
        snapshot=record['state']['sharedExperimentInput'];final=validated_saved(record,snapshot['data'],snapshot['aliases'])
        if (not final['complete'] or final['certificateDigest']!=release.get('certificateDigest')
                or final['candidate']['candidateDigest']!=release.get('candidateDigest')):
            raise DeepResearchError('invalid_shared_experiment_release','最终方案或审核身份已改变。')
        claims=[claim_for(final['candidate'])];outcome='complete'
    else:
        missing = '实验方案尚有未通过或未完成的核验，草稿与原材料已保留。'
        if counts := release.get('incompleteReview'):
            missing += f' 已定位 {counts["identifiedChecks"]} 项待修订检查，另有 {counts["uncheckedChecks"]} 项未获得有效结论。'
        gaps=[{'wholeQuestion':True,'question':record['question'],'missingEvidence':missing}]
    version=record['state'].get('reportVersionId') or 'report_'+rid+'_shared_incomplete'
    payload={'presentationVersion':4,'reportVersionId':version,'outputKind':'experiment_design',
        'sharedExperimentDocumentVersion':1,
        'summary':'四组实验方案已保存，训练与测量尚未执行。' if claims else '实验方案尚未完成，草稿与原材料已保留。',
        'sections':[{'title':'实验方案','claimIds':[c['claimId'] for c in claims]}] if claims else [],
        'claims':claims,'evidence':record['state'].get('evidence',[]),'limitations':'假设与实验建议尚未经过实验验证。' if claims else '',
        'gaps':gaps,'researchNotes':[],'outcome':outcome,'sharedExperimentCertificate':release}
    text=render_report(payload)
    pub,_=publish(run_id=rid,dedup_key=rid+':'+version,payload=payload,outcome=outcome,
                  expected_epoch=state.get('execution_epoch',record.get('executionEpoch',0)),report_text=text)
    update(rid,lambda r:{**r,'state':{**r['state'],'publicationId':pub.get('publicationId',''),'reportText':text}},expected_revision=None)
    return {'publication_id':pub.get('publicationId',''),'outcome':outcome}
