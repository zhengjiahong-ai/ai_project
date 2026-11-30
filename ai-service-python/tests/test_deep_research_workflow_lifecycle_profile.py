"""New-run activation is server-owned; persisted legacy runs are not migrated."""
from copy import deepcopy
import pytest
from services.deep_research.repository import DeepResearchRepository
from services.deep_research.facade import ResearchFacade
from services.deep_research.execution_workflow_blueprint import enabled
from services.deep_research.experiment_template import enabled as draft_enabled
from services.deep_research.experiment_repair import enabled as repair_enabled


def test_new_profile_is_consistent_and_does_not_rewrite_legacy_run(tmp_path):
    repo=DeepResearchRepository(tmp_path/'profile.sqlite3');repo.initialize()
    facade=ResearchFacade(repo,lambda **_:None,llm_client=object())
    try:
        first,_=facade.create({'workspaceTaskId':'t','operationKey':'first','question':'Design an experiment',
            'deferStart':True},start_async=False)
        assert first['promptVersion']=='dr-v2.20261116.488'
        assert first['workflowInitializationRecipeContractVersion']==1
        assert type(first['workflowMetadataPlanningOutputContractVersion']) is int and first['workflowMetadataPlanningOutputContractVersion']==1
        assert type(first['workflowMetadataInputContractVersion']) is int and first['workflowMetadataInputContractVersion']==1
        assert type(first['workflowMetadataEditsContractVersion']) is int and first['workflowMetadataEditsContractVersion']==2
        assert type(first['workflowRevisionReasoningContractVersion']) is int and first['workflowRevisionReasoningContractVersion']==0
        assert type(first['workflowRevisionInputContractVersion']) is int and first['workflowRevisionInputContractVersion']==1
        assert type(first['workflowMetadataEnvelopeContractVersion']) is int and first['workflowMetadataEnvelopeContractVersion']==1
        assert type(first['workflowMetadataOutputContractVersion']) is int and first['workflowMetadataOutputContractVersion']==1
        assert type(first['workflowPremiseAllocationContractVersion']) is int and first['workflowPremiseAllocationContractVersion']==1
        assert type(first['experimentStageAllocationContractVersion']) is int and first['experimentStageAllocationContractVersion']==1
        assert type(first['audienceMappedSourceContractVersion']) is int and first['audienceMappedSourceContractVersion']==6
        assert first['factualEnvelopeContractVersion']==2
        assert first['sourceGlyphContractVersion']==2
        assert first['diagnosticRepairRoutingContractVersion']==1
        assert first['sourceVersionReviewContractVersion']==1
        assert first['coverageLimitContractVersion']==1
        assert first['audienceBudgetContractVersion']==1
        assert first['plainCompactionContractVersion']==1
        assert first['coverageRepairRoutingContractVersion']==1
        assert first['audienceSingleSourceContractVersion']==1
        assert first['audiencePublicationBudgetContractVersion']==1
        assert first['premiseDraftContractVersion']==2
        assert first['reviewDiagnosticContractVersion']==2
        assert first['perClaimReviewFailureContractVersion']==1
        assert first['audienceEditableSourceContractVersion']==2
        assert first['audienceFirstContractVersion']==4
        assert first['audienceRequestContractVersion']==1
        assert first['repairInstructionsContractVersion']==5
        assert first['initialPlanResponseContractVersion']==1
        assert first['initialPlanInstructionsContractVersion']==3
        assert first['factualPromptContractVersion']==3
        assert first['recommendationRepairContractVersion']==1
        assert first['requestSemanticsContractVersion']==2
        assert first['answerPreservationContractVersion']==1
        assert first['accessRequestProjectionContractVersion']==4
        assert first['compactionEditorContractVersion']==8
        assert first['sourceWrapperIdentityContractVersion']==1
        assert first['mechanismEvidenceContractVersion']==4
        assert first['sectionPremisesContractVersion']==2
        assert first['localSectionContextContractVersion']==9
        assert first['processExplanationVocabularyVersion']==1
        assert first['namedBenchmarkNavigationVersion']==1
        assert first['singleBenchmarkCriteriaVersion']==2
        assert first['comparisonRepairBatchEnvelopeVersion']==5
        assert first['boundCompositeTableCellsVersion']==2
        with pytest.raises(ValueError, match='Immutable run field'):
            repo.update_run(first['runId'], lambda row: {**row, 'processExplanationVocabularyVersion': 0})
        assert first['auditSourceFieldsContractVersion']==4
        assert first['factualRepairGoalContractVersion']==5
        assert first['authoredBodyContractVersion']==3
        assert first['synthesisInputContractVersion']==2
        assert first['elapsedAccountingContractVersion']==1
        assert first['initialPlanModelContractVersion']==1
        assert first['verbatimRepairContractVersion']==1
        assert first['coverageInstructionsContractVersion']==3
        assert first['reportingOwnershipContractVersion']==1
        assert first['externalReadingContractVersion']==6
        assert first['scopeExpressionContractVersion']==5
        assert first['answerCoherenceContractVersion']==2
        assert first['identificationLocatorContractVersion']==1
        assert first['recommendationReviewContractVersion']==2
        assert first['quantitySpellingContractVersion']==23
        assert first['tableReferencesContractVersion']==4
        assert first['scientificOutlineContractVersion']==1
        assert first['workflowMetadataRowsContractVersion']==2
        assert first['workflowMetadataRepairContractVersion']==34
        assert first['workflowInitializationOutputContractVersion']==1
        assert first['workflowInitializationRepairContractVersion']==2
        assert (first['workflowContractVersion'],first['executionWorkflowContractVersion'])==(5,7)
        probe=deepcopy(first);probe['state']['outputKind']='experiment_design'
        assert enabled(probe) and draft_enabled(probe) and repair_enabled(probe)
        old=deepcopy(first);old.update(runId='legacy',idempotencyKey='legacy',
            promptVersion='dr-v2.20261023.257',workflowContractVersion=4,executionWorkflowContractVersion=6)
        old.pop('sourceGlyphContractVersion')
        old.pop('audienceMappedSourceContractVersion')
        old.pop('experimentPlanningReasoningContractVersion')
        old.pop('scientificOutlineContractVersion')
        old.pop('experimentStageAllocationContractVersion')
        old.pop('workflowPremiseAllocationContractVersion')
        old.pop('workflowMetadataRowsContractVersion')
        old.pop('workflowMetadataRepairContractVersion')
        old.pop('workflowMetadataOutputContractVersion')
        old.pop('workflowMetadataInputContractVersion')
        old.pop('workflowMetadataPlanningOutputContractVersion')
        old.pop('workflowMetadataEnvelopeContractVersion')
        old.pop('workflowRevisionContextContractVersion')
        old.pop('workflowRevisionInputContractVersion')
        old.pop('workflowRevisionReasoningContractVersion')
        old.pop('workflowMetadataEditsContractVersion')
        old.pop('workflowFitEditsContractVersion')
        old.pop('workflowInitializationOutputContractVersion')
        old.pop('workflowInitializationRepairContractVersion')
        old.pop('workflowInitializationContextContractVersion')
        old.pop('workflowInitializationRecipeContractVersion')
        old.pop('workflowInitializationStructuredRecipeContractVersion')
        old.pop('workflowInitializationDecisionInputContractVersion')
        old.pop('workflowInitializationNumericStateContractVersion')
        old.pop('workflowInitializationReasoningContractVersion')
        old.pop('workflowInitializationReadableInputContractVersion')
        old.pop('workflowInitializationObservationContractVersion')
        old.pop('answerPointIntentContractVersion')
        old.pop('scopeExpressionContractVersion')
        old.pop('scopeCompactionContractVersion')
        old.pop('repairCompactionContractVersion')
        old.pop('tableIdentityContextContractVersion')
        old.pop('coverageDiagnosticsContractVersion')
        old.pop('requestCoverageContractVersion')
        old.pop('processExplanationVocabularyVersion')
        old.pop('namedBenchmarkNavigationVersion')
        old.pop('singleBenchmarkCriteriaVersion')
        old.pop('comparisonRepairBatchEnvelopeVersion')
        old.pop('boundCompositeTableCellsVersion')
        old.pop('claimCheckContractVersion')
        old.pop('scopeObservationContractVersion')
        old.pop('scopeExpressionReviewContractVersion')
        old.pop('scopeEvidenceContractVersion')
        old.pop('factualDecisionContractVersion')
        repo.create_run(old);before=repo.require_run('legacy')
        facade.create({'workspaceTaskId':'t','operationKey':'second','question':'Design an experiment',
            'deferStart':True},start_async=False)
        assert repo.require_run('legacy')==before
        legacy=deepcopy(before);legacy['state']['outputKind']='experiment_design'
        assert enabled(legacy)
    finally:facade.shutdown()
