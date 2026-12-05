<template>
  <div class="flex flex-wrap items-center justify-between gap-2">
    <div class="flex flex-wrap items-center gap-2">
      <!-- Group 1: Run operations (buttons 0, 1, 2) -->
      <el-button-group>
        <el-tooltip
          :content="ui.t('resRunSerial', 'Run Serial')"
          placement="top"
        >
          <el-button
            :disabled="!hasSelection || running"
            size="small"
            @click="emit('run-serial')"
          >
            <el-icon aria-hidden="true">
              <VideoPlay />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resRunParallel', 'Run Parallel')"
          placement="top"
        >
          <el-button
            :disabled="!hasSelection || running"
            size="small"
            @click="emit('run-parallel')"
          >
            <el-icon aria-hidden="true">
              <VideoPause />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resStopSelected', 'Stop Selected')"
          placement="top"
        >
          <el-button
            :disabled="!hasSelection"
            size="small"
            type="danger"
            plain
            @click="emit('stop-selected')"
          >
            <el-icon aria-hidden="true">
              <SwitchButton />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <!-- Group 2: Unit management (buttons 3, 4, 5, 6=import, 7=export) -->
      <el-button-group>
        <el-tooltip
          :content="ui.t('resReloadStrategy', 'Reload Strategy')"
          placement="top"
        >
          <el-button
            size="small"
            @click="emit('reload-strategy')"
          >
            <el-icon aria-hidden="true">
              <RefreshRight />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resCreateUnit', 'Create Unit')"
          placement="top"
        >
          <el-button
            size="small"
            type="primary"
            @click="emit('create-unit')"
          >
            <el-icon aria-hidden="true">
              <Plus />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resDeleteUnit', 'Delete Unit')"
          placement="top"
        >
          <el-button
            :disabled="!hasSelection"
            size="small"
            @click="emit('delete-selected')"
          >
            <el-icon aria-hidden="true">
              <Delete />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resImportUnits', 'Import Units')"
          placement="top"
        >
          <el-button
            size="small"
            @click="emit('import-units')"
          >
            <el-icon aria-hidden="true">
              <Upload />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resExportUnits', 'Export Units')"
          placement="top"
        >
          <el-button
            :disabled="!hasSelection"
            size="small"
            @click="emit('export-units')"
          >
            <el-icon aria-hidden="true">
              <Download />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <!-- Group 3: Config dialogs -->
      <el-button-group>
        <el-tooltip
          :content="ui.t('tipDataSource', 'Data Source')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('open-data-source')"
          >
            <el-icon aria-hidden="true">
              <DataLine />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipUnitSettings', 'Unit Settings')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('open-unit-settings')"
          >
            <el-icon aria-hidden="true">
              <Setting />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipStrategyParams', 'Strategy Params')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('open-strategy-params')"
          >
            <el-icon aria-hidden="true">
              <Document />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resSwitchSymbol', 'Switch Symbol')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('open-change-symbol')"
          >
            <el-icon aria-hidden="true">
              <Switch />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipOpenChart', 'Open K')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('open-kline')"
          >
            <el-icon aria-hidden="true">
              <TrendCharts />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resViewResults', 'View Results')"
          placement="top"
        >
          <el-button
            :disabled="!hasOpenableSelectedReport"
            size="small"
            @click="emit('open-selected-report')"
          >
            <el-icon aria-hidden="true">
              <View />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <!-- Group 4: Optimization -->
      <el-button-group>
        <el-tooltip
          :content="ui.t('resParamOpt', 'Parameter Optimization')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('open-opt-config')"
          >
            <el-icon aria-hidden="true">
              <Aim />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resThreadOpt', 'Optimization Threads')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('open-opt-thread')"
          >
            <el-icon aria-hidden="true">
              <Cpu />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resBatchParamOpt', 'Batch Optimization')"
          placement="top"
        >
          <el-button
            :disabled="!hasSelection"
            size="small"
            @click="emit('open-batch-opt-config')"
          >
            <el-icon aria-hidden="true">
              <Operation />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resSubmitBatchOpt', 'Submit Batch')"
          placement="top"
        >
          <el-button
            :disabled="!hasSelection || batchSubmittingOptimization"
            :loading="batchSubmittingOptimization"
            size="small"
            type="success"
            @click="emit('submit-batch-opt')"
          >
            <el-icon aria-hidden="true">
              <Promotion />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resCopyOptParams', 'Copy Params')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection || !hasSelection"
            size="small"
            @click="emit('copy-opt-params')"
          >
            <el-icon aria-hidden="true">
              <CopyDocument />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resOptResults', 'Optimization Results')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('open-opt-results')"
          >
            <el-icon aria-hidden="true">
              <Odometer />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('resMultiTaskReport', 'Multi-Task Report')"
          placement="top"
        >
          <el-button
            :disabled="!hasSelection"
            size="small"
            @click="emit('open-multi-task-report')"
          >
            <el-icon aria-hidden="true">
              <Notebook />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <!-- Group 5: Rename & Sort -->
      <el-button-group>
        <el-tooltip
          :content="ui.t('tipRenameGroup', 'Rename Group')"
          placement="top"
        >
          <el-button
            :disabled="!hasSelection"
            size="small"
            @click="emit('open-group-rename')"
          >
            <el-icon aria-hidden="true">
              <EditPen />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipRenameUnit', 'Rename Unit')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('open-unit-rename')"
          >
            <el-icon aria-hidden="true">
              <Edit />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <el-button-group>
        <el-tooltip
          :content="ui.t('tipMoveUp', 'Move Up')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('move-up')"
          >
            <el-icon aria-hidden="true">
              <Top />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipMoveDown', 'Move Down')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('move-down')"
          >
            <el-icon aria-hidden="true">
              <Bottom />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipMoveTop', 'Move Top')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('move-top')"
          >
            <el-icon aria-hidden="true">
              <Upload />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipMoveBottom', 'Move Bottom')"
          placement="top"
        >
          <el-button
            :disabled="!hasSingleSelection"
            size="small"
            @click="emit('move-bottom')"
          >
            <el-icon aria-hidden="true">
              <Download />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>
    </div>

    <span class="text-sm text-gray-400">
      {{ ui.t('resTotalUnits', `Total ${unitCount}`, { count: unitCount }) }}
    </span>
  </div>
</template>

<script setup lang="ts">
import {
  Aim,
  Bottom,
  CopyDocument,
  Cpu,
  DataLine,
  Delete,
  Document,
  Download,
  Edit,
  EditPen,
  Notebook,
  Odometer,
  Operation,
  Plus,
  Promotion,
  RefreshRight,
  Setting,
  Switch,
  SwitchButton,
  Top,
  TrendCharts,
  Upload,
  VideoPause,
  VideoPlay,
  View,
} from '@element-plus/icons-vue'
import { useWorkspaceI18n } from '../core/i18n'

withDefaults(
  defineProps<{
    compact?: boolean
    hasSelection: boolean
    hasSingleSelection: boolean
    hasOpenableSelectedReport: boolean
    running: boolean
    batchSubmittingOptimization: boolean
    unitCount: number
  }>(),
  {
    compact: true,
  },
)

const emit = defineEmits<{
  'run-serial': []
  'run-parallel': []
  'stop-selected': []
  'reload-strategy': []
  'create-unit': []
  'delete-selected': []
  'import-units': []
  'export-units': []
  'open-data-source': []
  'open-unit-settings': []
  'open-strategy-params': []
  'open-change-symbol': []
  'open-kline': []
  'open-selected-report': []
  'open-opt-config': []
  'open-opt-thread': []
  'open-batch-opt-config': []
  'submit-batch-opt': []
  'copy-opt-params': []
  'open-opt-results': []
  'open-multi-task-report': []
  'open-group-rename': []
  'open-unit-rename': []
  'move-up': []
  'move-down': []
  'move-top': []
  'move-bottom': []
}>()

const ui = useWorkspaceI18n()
</script>
