<template>
  <div class="bt-trading-toolbar">
    <div class="bt-trading-toolbar__groups">
      <el-button-group class="toolbar-group">
        <el-tooltip
          :content="ui.t('tipSelectToggle', 'Select / Deselect All')"
          placement="top"
        >
          <el-button
            size="small"
            @click="emit('select-all-toggle')"
          >
            <el-icon aria-hidden="true">
              <Select />
            </el-icon>
          </el-button>
        </el-tooltip>
        <template v-if="capabilities.autoTrading">
          <el-tooltip
            :content="ui.t('tipAutoEnable', 'Enable Auto Trading')"
            placement="top"
          >
            <el-button
              size="small"
              type="success"
              plain
              :loading="autoTradingLoading"
              :disabled="autoTradingEnabled"
              @click="emit('enable-auto-trading')"
            >
              <el-icon aria-hidden="true">
                <Timer />
              </el-icon>
            </el-button>
          </el-tooltip>
          <el-tooltip
            :content="ui.t('tipAutoDisable', 'Disable Auto Trading')"
            placement="top"
          >
            <el-button
              size="small"
              type="warning"
              plain
              :loading="autoTradingLoading"
              :disabled="!autoTradingEnabled"
              @click="emit('disable-auto-trading')"
            >
              <el-icon aria-hidden="true">
                <SwitchButton />
              </el-icon>
            </el-button>
          </el-tooltip>
        </template>
      </el-button-group>

      <el-button-group
        v-if="capabilities.locks"
        class="toolbar-group"
      >
        <el-tooltip
          :content="ui.t('tipLockTrading', 'Lock Trading')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="!hasSelection"
            @click="emit('lock-trading')"
          >
            <el-icon aria-hidden="true">
              <Lock />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipLockRunning', 'Lock Running')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="!hasSelection"
            @click="emit('lock-running')"
          >
            <el-icon aria-hidden="true">
              <Files />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipUnlock', 'Unlock')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="!hasSelection"
            @click="emit('unlock')"
          >
            <el-icon aria-hidden="true">
              <Unlock />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <el-button-group
        v-if="capabilities.startStop"
        class="toolbar-group"
      >
        <el-tooltip
          :content="ui.t('tipStartSelected', 'Start Units')"
          placement="top"
        >
          <el-button
            size="small"
            type="success"
            :disabled="!hasSelection || running"
            @click="emit('start-selected')"
          >
            <el-icon aria-hidden="true">
              <VideoPlay />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          :content="ui.t('tipStopSelected', 'Stop Units')"
          placement="top"
        >
          <el-button
            size="small"
            type="danger"
            plain
            :disabled="!hasSelection"
            @click="emit('stop-selected')"
          >
            <el-icon aria-hidden="true">
              <CircleCloseFilled />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <el-button-group
        v-if="capabilities.unitCrud || capabilities.importExport"
        class="toolbar-group"
      >
        <el-tooltip
          v-if="capabilities.unitCrud"
          :content="ui.t('tipAddUnits', 'Add Unit')"
          placement="top"
        >
          <el-button
            size="small"
            type="primary"
            @click="emit('add-units')"
          >
            <el-icon aria-hidden="true">
              <Plus />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          v-if="capabilities.unitCrud"
          :content="ui.t('tipRemoveUnits', 'Remove Units')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="!hasSelection"
            @click="emit('remove-selected')"
          >
            <el-icon aria-hidden="true">
              <Delete />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          v-if="capabilities.importExport"
          :content="ui.t('tipImportUnits', 'Import Units')"
          placement="top"
        >
          <el-button
            size="small"
            @click="emit('import-units')"
          >
            <el-icon aria-hidden="true">
              <FolderOpened />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          v-if="capabilities.importExport"
          :content="ui.t('tipExportUnits', 'Export Units')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="exportRequiresSelection ? !hasSelection : unitCount === 0"
            @click="emit('export-units')"
          >
            <el-icon aria-hidden="true">
              <Download />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <el-button-group
        v-if="capabilities.unitConfig"
        class="toolbar-group"
      >
        <el-tooltip
          :content="ui.t('tipDataSource', 'Data Source')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="!hasSingleSelection"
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
            size="small"
            :disabled="!hasSingleSelection"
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
            size="small"
            :disabled="!hasSingleSelection"
            @click="emit('open-strategy-params')"
          >
            <el-icon aria-hidden="true">
              <Document />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <el-button-group class="toolbar-group">
        <el-tooltip
          v-if="capabilities.positions"
          :content="ui.t('tipPositionManager', 'Position Manager')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="unitCount === 0"
            @click="emit('open-position-manager')"
          >
            <el-icon aria-hidden="true">
              <Wallet />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          v-if="capabilities.chart"
          :content="ui.t('tipOpenChart', 'Open K')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="!hasSingleSelection"
            @click="emit('open-market-chart')"
          >
            <el-icon aria-hidden="true">
              <TrendCharts />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          v-if="capabilities.report"
          :content="ui.t('tipOpenReport', 'Open Report')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="!hasSelection"
            @click="emit('open-report')"
          >
            <el-icon aria-hidden="true">
              <PieChart />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>

      <el-button-group class="toolbar-group">
        <el-tooltip
          v-if="capabilities.autoTrading"
          :content="ui.t('tipAutoConfig', 'Auto Trading Config')"
          placement="top"
        >
          <el-button
            size="small"
            @click="emit('open-auto-trading-config')"
          >
            <el-icon aria-hidden="true">
              <Tools />
            </el-icon>
          </el-button>
        </el-tooltip>
        <slot name="optimization-actions" />
        <el-tooltip
          v-if="capabilities.dailyStats"
          :content="ui.t('tipDailyStats', 'Daily Stats')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="unitCount === 0"
            @click="emit('open-daily-stats')"
          >
            <el-icon aria-hidden="true">
              <Histogram />
            </el-icon>
          </el-button>
        </el-tooltip>
        <el-tooltip
          v-if="capabilities.groupLink"
          :content="ui.t('tipGroupLink', 'Group Link')"
          placement="top"
        >
          <el-button
            size="small"
            :disabled="!hasSelection"
            @click="emit('open-group-link')"
          >
            <el-icon aria-hidden="true">
              <Share />
            </el-icon>
          </el-button>
        </el-tooltip>
      </el-button-group>
    </div>

    <slot name="meta" />
  </div>
</template>

<script setup lang="ts">
import {
  CircleCloseFilled,
  DataLine,
  Delete,
  Document,
  Download,
  Files,
  FolderOpened,
  Histogram,
  Lock,
  PieChart,
  Plus,
  Select,
  Setting,
  Share,
  SwitchButton,
  Timer,
  Tools,
  TrendCharts,
  Unlock,
  VideoPlay,
  Wallet,
} from '@element-plus/icons-vue'
import { TRADING_FULL_CAPABILITIES, useWorkspaceI18n } from '../core/i18n'
import type { TradingToolbarCapabilities } from '../core/types'

withDefaults(
  defineProps<{
    compact?: boolean
    hasSelection: boolean
    hasSingleSelection: boolean
    running: boolean
    autoTradingEnabled: boolean
    autoTradingLoading: boolean
    autoTradingScheduleSummary?: string
    selectedCount: number
    unitCount: number
    exportRequiresSelection?: boolean
    capabilities?: TradingToolbarCapabilities
  }>(),
  {
    compact: true,
    autoTradingScheduleSummary: '',
    exportRequiresSelection: true,
    capabilities: () => TRADING_FULL_CAPABILITIES,
  },
)

const emit = defineEmits<{
  'select-all-toggle': []
  'enable-auto-trading': []
  'disable-auto-trading': []
  'lock-trading': []
  'lock-running': []
  unlock: []
  'start-selected': []
  'stop-selected': []
  'add-units': []
  'remove-selected': []
  'import-units': []
  'export-units': []
  'open-data-source': []
  'open-unit-settings': []
  'open-strategy-params': []
  'open-position-manager': []
  'open-market-chart': []
  'open-report': []
  'open-auto-trading-config': []
  'open-daily-stats': []
  'open-group-link': []
}>()

const ui = useWorkspaceI18n()
</script>

<style scoped>
.bt-trading-toolbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.bt-trading-toolbar__groups {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.toolbar-group {
  box-shadow: 0 1px 2px rgb(15 23 42 / 0.08);
}
</style>
