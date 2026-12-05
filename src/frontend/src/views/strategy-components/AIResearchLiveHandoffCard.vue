<template>
  <template v-if="aiResearchResult">
    <div
      v-if="aiResearchCurrentLiveHandoff"
      class="ai-research-paper-review ai-research-live-handoff"
      data-test="ai-research-current-live-handoff"
    >
      <div class="ai-research-paper-review-head">
        <el-tag
          size="small"
          :type="aiResearchCurrentLiveHandoff.ready_for_live ? 'success' : 'danger'"
        >
          {{ liveHandoffStatusLabel(aiResearchCurrentLiveHandoff.status) }}
        </el-tag>
        <span>
          {{ aiResearchCurrentLiveHandoff.approval_required ? t('strategy.aiResearchUiApprovalRequired') : t('strategy.aiResearchUiNoExtraApproval') }}
        </span>
      </div>
      <div class="ai-research-paper-review-rules">
        <span>{{ t('strategy.aiResearchUiSymbolLabel') }} {{ aiResearchCurrentLiveHandoff.symbol }}</span>
        <span>Sharpe {{ formatMetric(aiResearchCurrentLiveHandoff.best_sharpe) }}</span>
        <span v-if="aiResearchCurrentLiveHandoff.expires_at">
          {{ t('strategy.aiResearchUiCandidateExpiresAt') }} {{ formatDateTime(aiResearchCurrentLiveHandoff.expires_at) }}
        </span>
        <span v-if="Object.keys(aiResearchCurrentLiveHandoff.asset_specs || {}).length">
          {{ t('strategy.aiResearchUiAssetSpecsPinned') }}
        </span>
      </div>
      <div
        v-if="aiResearchCurrentLiveHandoff.approvals_required.length"
        class="ai-research-live-readiness"
        data-test="ai-research-current-live-handoff-approvals"
      >
        <strong>{{ t('strategy.aiResearchUiApprovalItems') }}</strong>
        <span
          v-for="item in aiResearchCurrentLiveHandoff.approvals_required"
          :key="item.key"
        >
          {{ item.label }} {{ liveReadinessStatusLabel(item.status) }}：{{ item.action || item.evidence }}
        </span>
      </div>
      <div
        v-if="aiResearchCurrentLiveHandoff.deployment_blockers.length"
        class="ai-research-paper-review-actions"
        data-test="ai-research-current-live-handoff-blockers"
      >
        <span
          v-for="blocker in aiResearchCurrentLiveHandoff.deployment_blockers"
          :key="blocker"
        >
          {{ blocker }}
        </span>
      </div>
      <div
        v-if="aiResearchCurrentLiveHandoff.approval"
        class="ai-research-live-readiness"
        data-test="ai-research-current-live-handoff-approval"
      >
        <strong>{{ t('strategy.aiResearchUiApprovalResult') }}</strong>
        <span>
          {{ liveHandoffApprovalLabel(aiResearchCurrentLiveHandoff) }}
          {{ aiResearchCurrentLiveHandoff.approval.decided_by }}
          {{ formatDateTime(aiResearchCurrentLiveHandoff.approval.decided_at) }}
        </span>
        <span v-if="aiResearchCurrentLiveHandoff.approval.comment">
          {{ aiResearchCurrentLiveHandoff.approval.comment }}
        </span>
      </div>
      <div
        v-if="canApproveLiveHandoff(aiResearchCurrentLiveHandoff)"
        class="ai-research-paper-review-actions"
        data-test="ai-research-current-live-handoff-actions"
      >
        <el-button
          size="small"
          type="success"
          plain
          :loading="aiResearchLiveHandoffApprovingRunId === `${aiResearchCurrentLiveHandoff.run_id}:approved`"
          data-test="ai-research-current-live-handoff-approve"
          @click="approveCurrentLiveHandoff('approved')"
        >
          {{ t('strategy.aiResearchUiApproveHandoff') }}
        </el-button>
        <el-button
          size="small"
          type="danger"
          plain
          :loading="aiResearchLiveHandoffApprovingRunId === `${aiResearchCurrentLiveHandoff.run_id}:rejected`"
          data-test="ai-research-current-live-handoff-reject"
          @click="approveCurrentLiveHandoff('rejected')"
        >
          {{ t('strategy.aiResearchUiReject') }}
        </el-button>
      </div>
      <div
        v-if="isLiveTradingPreparedForRecord(aiResearchResult.run_record)"
        class="ai-research-live-readiness"
        data-test="ai-research-current-live-prepare-status"
      >
        <strong>{{ t('strategy.aiResearchUiLiveUnit') }}</strong>
        <span>{{ liveTradingPrepareSummary(aiResearchResult.run_record) }}</span>
        <el-button
          size="small"
          type="primary"
          plain
          data-test="ai-research-current-open-live"
          @click="openLiveWorkspaceFromCurrentResult"
        >
          {{ t('strategy.aiResearchUiOpenLiveWorkspace') }}
        </el-button>
        <el-button
          v-if="aiResearchResult.run_record && canActivateLiveTradingFromRecord(aiResearchResult.run_record)"
          size="small"
          type="success"
          plain
          :loading="aiResearchLiveTradingActivatingRunId === aiResearchResult.run_id"
          data-test="ai-research-current-live-activate"
          @click="activateLiveTradingFromCurrentResult"
        >
          {{ t('strategy.aiResearchUiActivateLiveControlled') }}
        </el-button>
        <el-button
          v-if="aiResearchResult.run_record && canDeactivateLiveTradingFromRecord(aiResearchResult.run_record)"
          size="small"
          type="danger"
          plain
          :loading="aiResearchLiveTradingDeactivatingRunId === aiResearchResult.run_id"
          data-test="ai-research-current-live-deactivate"
          @click="deactivateLiveTradingFromCurrentResult"
        >
          {{ t('strategy.aiResearchUiStopAndRevoke') }}
        </el-button>
      </div>
      <div
        v-else-if="aiResearchResult.run_record && canPrepareLiveTradingFromRecord(aiResearchResult.run_record)"
        class="ai-research-paper-review-actions"
        data-test="ai-research-current-live-prepare-actions"
      >
        <el-button
          size="small"
          type="success"
          plain
          :loading="aiResearchLiveTradingPreparingRunId === aiResearchResult.run_id"
          data-test="ai-research-current-live-prepare"
          @click="prepareLiveTradingFromCurrentResult"
        >
          {{ t('strategy.aiResearchUiPrepareLiveUnit') }}
        </el-button>
      </div>
    </div>

    <div
      v-if="aiResearchCurrentRuntimeEnvironment.length"
      class="ai-research-paper-env"
      data-test="ai-research-current-runtime-env"
    >
      <strong>{{ t('strategy.aiResearchUiBacktestEnv') }}</strong>
      <span
        v-for="item in aiResearchCurrentRuntimeEnvironment"
        :key="item.key"
      >
        {{ item.label }} {{ item.value }}
      </span>
    </div>

    <div
      v-if="aiResearchCurrentPaperEnvironment.length"
      class="ai-research-paper-env"
      data-test="ai-research-current-paper-env"
    >
      <strong>{{ t('strategy.aiResearchUiPaperEnv') }}</strong>
      <span
        v-for="item in aiResearchCurrentPaperEnvironment"
        :key="item.key"
      >
        {{ item.label }} {{ item.value }}
      </span>
    </div>

    <div
      v-if="aiResearchCurrentPaperReview"
      class="ai-research-paper-review ai-research-current-paper-review"
      data-test="ai-research-current-paper-review"
    >
      <div class="ai-research-paper-review-head">
        <el-tag
          size="small"
          :type="aiResearchCurrentPaperReview.ready_for_live ? 'success' : 'warning'"
        >
          {{ paperReviewStatusLabel(aiResearchCurrentPaperReview.status) }}
        </el-tag>
        <span>
          {{ paperReviewDispositionLabel(aiResearchCurrentPaperReview) }}
        </span>
      </div>
      <div class="ai-research-paper-review-rules">
        <span
          v-for="rule in aiResearchCurrentPaperReview.evaluations"
          :key="rule.key"
        >
          {{ rule.label }} {{ paperReviewRuleStatusLabel(rule.status) }}
          {{ formatMetric(rule.actual) }} / {{ formatMetric(rule.threshold) }}
          {{ paperReviewRuleGapText(rule) }}
        </span>
        <span v-if="aiResearchCurrentPaperReview.live_readiness_expires_at">
          {{ t('strategy.aiResearchUiCandidateExpiresAt') }} {{ formatDateTime(aiResearchCurrentPaperReview.live_readiness_expires_at) }}
        </span>
      </div>
      <div
        v-if="liveReadinessChecklistForReview(aiResearchCurrentPaperReview).length"
        class="ai-research-live-readiness"
        data-test="ai-research-current-live-readiness"
      >
        <strong>{{ t('strategy.aiResearchUiLiveReadinessChecklist') }}</strong>
        <span
          v-for="item in liveReadinessChecklistForReview(aiResearchCurrentPaperReview)"
          :key="item.key"
        >
          {{ item.label }} {{ liveReadinessStatusLabel(item.status) }}：{{ item.evidence }}
        </span>
      </div>
      <div
        v-if="aiResearchCurrentPaperReviewLock"
        class="ai-research-live-readiness"
        data-test="ai-research-current-paper-review-lock"
      >
        <strong>{{ t('strategy.aiResearchUiPaperUnitProtection') }}</strong>
        <span>{{ paperReviewLockSummary(aiResearchCurrentPaperReviewLock) }}</span>
        <span v-if="aiResearchCurrentPaperReviewLock.reviewed_at">
          {{ t('strategy.aiResearchUiReviewedAt') }} {{ formatDateTime(aiResearchCurrentPaperReviewLock.reviewed_at) }}
        </span>
        <span v-if="paperReviewLockStopResultText(aiResearchCurrentPaperReviewLock)">
          {{ t('strategy.aiResearchUiStopResult') }} {{ paperReviewLockStopResultText(aiResearchCurrentPaperReviewLock) }}
        </span>
      </div>
      <div
        v-if="aiResearchCurrentPaperReview.next_actions?.length"
        class="ai-research-paper-review-actions"
        data-test="ai-research-current-paper-review-actions"
      >
        <span
          v-for="action in aiResearchCurrentPaperReview.next_actions"
          :key="action"
        >
          {{ action }}
        </span>
      </div>
      <el-button
        v-if="canContinueResearchFromCurrentPaperReview"
        size="small"
        type="warning"
        plain
        :loading="aiResearchRunning && aiResearchForm.continue_from_run_id === aiResearchResult.run_id"
        class="ai-research-current-paper-review-action"
        data-test="ai-research-current-continue-paper-review"
        @click="continueResearchFromCurrentPaperReview"
      >
        <el-icon
          class="mr-1"
          aria-hidden="true"
        >
          <MagicStick />
        </el-icon>
        {{ t('strategy.aiResearchUiContinueImprove') }}
      </el-button>
    </div>
  </template>
</template>

<script setup lang="ts">
import { MagicStick } from '@element-plus/icons-vue'
import { useStrategyPageContext } from '../strategy/strategyPageContext'

const {
  t,
  aiResearchRunning,
  aiResearchResult,
  aiResearchLiveHandoffApprovingRunId,
  aiResearchLiveTradingPreparingRunId,
  aiResearchLiveTradingActivatingRunId,
  aiResearchLiveTradingDeactivatingRunId,
  aiResearchForm,
  canContinueResearchFromCurrentPaperReview,
  aiResearchCurrentPaperReview,
  aiResearchCurrentPaperReviewLock,
  aiResearchCurrentLiveHandoff,
  aiResearchCurrentPaperEnvironment,
  aiResearchCurrentRuntimeEnvironment,
  formatMetric,
  formatDateTime,
  canApproveLiveHandoff,
  canPrepareLiveTradingFromRecord,
  canActivateLiveTradingFromRecord,
  canDeactivateLiveTradingFromRecord,
  liveHandoffApprovalLabel,
  liveTradingPrepareSummary,
  isLiveTradingPreparedForRecord,
  paperReviewStatusLabel,
  paperReviewRuleStatusLabel,
  paperReviewRuleGapText,
  paperReviewDispositionLabel,
  liveReadinessStatusLabel,
  liveHandoffStatusLabel,
  liveReadinessChecklistForReview,
  paperReviewLockSummary,
  paperReviewLockStopResultText,
  approveCurrentLiveHandoff,
  prepareLiveTradingFromCurrentResult,
  activateLiveTradingFromCurrentResult,
  deactivateLiveTradingFromCurrentResult,
  continueResearchFromCurrentPaperReview,
  openLiveWorkspaceFromCurrentResult,
} = useStrategyPageContext()
</script>

<style scoped src="../StrategyPage.css" />
