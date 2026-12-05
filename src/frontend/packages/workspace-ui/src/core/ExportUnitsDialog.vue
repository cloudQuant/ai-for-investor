<template>
  <el-dialog
    :model-value="modelValue"
    :title="ui.t('tipExportUnits', 'Export Units')"
    width="720px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="space-y-4">
      <div class="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
        <span class="text-sm font-medium text-slate-700">
          {{ ui.t('metaSelected', 'Selected') }}: {{ units.length }}
        </span>
        <el-radio-group v-model="mode">
          <el-radio
            v-if="modes.includes('workspace')"
            value="workspace"
          >
            {{ targetWorkspaceLabel || ui.t('wsTarget', 'Workspace') }}
          </el-radio>
          <el-radio
            v-if="modes.includes('json')"
            value="json"
          >
            JSON
          </el-radio>
        </el-radio-group>
      </div>

      <el-select
        v-if="mode === 'workspace'"
        v-model="targetWorkspaceId"
        filterable
        clearable
        :placeholder="targetWorkspaceLabel || 'Workspace'"
        class="w-full"
      >
        <el-option
          v-for="ws in filteredWorkspaces"
          :key="ws.id"
          :label="ws.name"
          :value="ws.id"
        />
      </el-select>
    </div>

    <template #footer>
      <el-button @click="emit('update:modelValue', false)">
        {{ ui.t('cancel', 'Cancel') }}
      </el-button>
      <el-button
        type="primary"
        :loading="submitting"
        @click="handleSubmit"
      >
        {{ ui.t('confirm', 'Export') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useWorkspaceI18n } from './i18n'
import type {
  ExportToWorkspacePayload,
  WorkspaceSummaryItem,
  WorkspaceUnitRecord,
} from './types'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    workspaceId?: string
    workspaceSummary?: WorkspaceSummaryItem | null
    units: WorkspaceUnitRecord[]
    allWorkspaces: WorkspaceSummaryItem[]
    modes?: Array<'workspace' | 'json'>
    defaultMode?: 'workspace' | 'json'
    allowCreateNewWorkspace?: boolean
    acceptAllWorkspaceTargets?: boolean
    targetWorkspaceLabel?: string
    onExportToWorkspace: (payload: ExportToWorkspacePayload) => Promise<void>
    onExportFile: () => Promise<void>
  }>(),
  {
    workspaceId: '',
    workspaceSummary: null,
    modes: () => ['workspace', 'json'],
    defaultMode: 'workspace',
    allowCreateNewWorkspace: false,
    acceptAllWorkspaceTargets: true,
    targetWorkspaceLabel: '',
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
}>()

const ui = useWorkspaceI18n()
const mode = ref<'workspace' | 'json'>(props.defaultMode)
const targetWorkspaceId = ref('')
const submitting = ref(false)

const filteredWorkspaces = computed(() =>
  props.acceptAllWorkspaceTargets
    ? props.allWorkspaces
    : props.allWorkspaces.filter(ws => ws.id !== props.workspaceId),
)

async function handleSubmit(): Promise<void> {
  submitting.value = true
  try {
    if (mode.value === 'workspace') {
      await props.onExportToWorkspace({ target_workspace_id: targetWorkspaceId.value })
    } else {
      await props.onExportFile()
    }
    emit('update:modelValue', false)
  } catch {
    // Error reported by caller callback
  } finally {
    submitting.value = false
  }
}
</script>
